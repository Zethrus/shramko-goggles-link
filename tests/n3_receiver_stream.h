// SPDX-License-Identifier: AGPL-3.0-or-later
// Included only by the Linux loopback build of n3_receiver_pipeline.c.
#include <semaphore.h>
#include <libavcodec/avcodec.h>
#include <libavutil/adler32.h>
#include <libswscale/swscale.h>
#include "n3_receiver_completion.h"

static AVCodecContext *decoder;
static AVFrame *picture;
static struct SwsContext *convert;
static sem_t available[8];
static int recovery, attempts, output_index;
static int automatic, client, watchdog;
static enum { PINNED, DELAYED, MISSING, BLOCKED, RELEASE, INCOMPLETE, STALE, STALE_ONLY } callback_case;
static sigset_t stop_signal;
static uint32_t first_sums[5];

static int release_test(void)
{
    return callback_case == RELEASE || callback_case == INCOMPLETE;
}

static void prepare_stream(void)
{
    const char *progress = getenv("N3_WATCHDOG_PROGRESS");
    watchdog = progress != NULL;
    if (!watchdog) return;
    if (!strcmp(progress, "delayed")) callback_case = DELAYED;
    if (!strcmp(progress, "missing")) callback_case = MISSING;
    if (!strcmp(progress, "blocked")) callback_case = BLOCKED;
    if (!strcmp(progress, "stale")) callback_case = STALE;
    if (!strcmp(progress, "stale-only")) callback_case = STALE_ONLY;
    if (!strcmp(progress, "release")) callback_case = RELEASE;
    if (!strcmp(progress, "incomplete")) callback_case = INCOMPLETE;
    if (release_test()) {
        // The return worker must inherit this mask and stay alive through plane release.
        sigemptyset(&stop_signal);
        sigaddset(&stop_signal, SIGTERM);
        assert(pthread_sigmask(SIG_BLOCK, &stop_signal, NULL) == 0);
        signal(SIGPIPE, SIG_IGN);
    }
}

static void report_completion(int i, void *desc)
{
    assert(complete_frame(ctx, ctx->disp_inst, ctx->plane, desc));
    // The watchdog can close its progress pipe before the final callbacks arrive.
    if (write(STDOUT_FILENO, &"ABCDEFGH"[i], 1) < 0)
        assert(release_test() && errno == EPIPE);
}

static uint32_t nv12_sum(int i)
{
    const uint8_t *row = ctx->frm_va[i];
    uint32_t sum = 1;
    for (int y = 0; y < 1080 + 540; y++, row += ctx->stride)
        sum = av_adler32_update(sum, row, 1920);
    return sum;
}

static int return_display_frame(void *dev, int8_t plane, void *desc)
{
    if (!watchdog) return on_disp_pop(dev, plane, desc, ctx);
    unsigned long before = __atomic_load_n(&ctx->st_popped, __ATOMIC_RELAXED);
    int rc = on_disp_pop(dev, plane, desc, ctx);
    assert(!rc && __atomic_load_n(&ctx->st_popped, __ATOMIC_RELAXED) > before);
    // Notify immediately, without stdio buffering. Reclaimed buffers do not count.
    assert(write(STDOUT_FILENO, ".", 1) == 1);
    return rc;
}

static int display(void *dev, int8_t plane, void *desc)
{
    int i = find_frm_idx(ctx, desc);
    assert(dev == ctx->disp_inst && i >= 0 && plane == 4);
    assert(GET_U32(desc, 0x50) == 2048 * 1080 && GET_U32(desc, 0x60) == GET_U32(desc, 0x50));
    assert(GET_U32(desc, 0x6c) == 2048 * 540);
    if (callback_case != PINNED) {
        assert(write(STDOUT_FILENO, &"01234567"[i], 1) == 1);
        if (release_test()) {
            if (i == 0) assert(complete_frame(ctx, dev, plane, desc));
            return 0;
        }
        if (callback_case == STALE || callback_case == STALE_ONLY) {
            static display_desc_t copies[10];
            desc = display_copy(ctx, desc, copies, 10);
            assert(desc && !memcmp(desc, ctx->frm_desc[i], FRM_DESC_SZ));
            if (ctx->st_decoded == 9) {
                assert(i == 0 && !complete_frame(ctx, dev, plane, copies[0].bytes));
                assert(sem_trywait(&available[i]) == -1 && errno == EAGAIN);
                fprintf(stderr, "ignored duplicate for picture 1 during picture 9\n");
                if (callback_case == STALE_ONLY) return 0;
            }
        } else if (ctx->st_decoded == 1 && callback_case != BLOCKED) {
            return 0;
        }
        report_completion(i, desc);
        return 0;
    }
    if (automatic) {
        if (ctx->st_decoded == 12) assert(shutdown(client, SHUT_RDWR) == 0);
        return return_display_frame(dev, plane, desc);
    }
    if (recovery && i >= 1 && i <= 3) return 0; // Hold the three display slots.
    if (!recovery) {
        uint64_t displayed = now_us();
        uint32_t sum = 1;
        if (ctx->st_decoded <= 5) {
            sum = nv12_sum(i);
            first_sums[ctx->st_decoded - 1] = sum;
        }
        if (!watchdog) printf("%llu %u\n", (unsigned long long)displayed, sum);
    }
    return return_display_frame(dev, plane, desc);
}

static int decode(void *dev, void *req[2])
{
    assert(dev == ctx->vdec);
    if (req[0]) {
        int i = find_frm_idx(ctx, req[0]);
        // Only the return thread executes this branch.
        static int released;
        if (callback_case == DELAYED && i == 4 && !released) {
            report_completion(0, ctx->frm_desc[0]);
            released = 1;
        }
        if (i == 0 && (callback_case == DELAYED || callback_case == MISSING || callback_case == BLOCKED)) {
            if (callback_case == BLOCKED) {
                fprintf(stderr, "return worker blocked\n");
                for (;;) pause();
            }
            assert(released && callback_case == DELAYED);
        }
        assert(i >= 0 && sem_post(&available[i]) == 0);
        return 0;
    }
    static uint64_t last_pts;
    uint64_t pts;
    memcpy(&pts, (uint8_t *)req[1] + 0x1c0, sizeof pts);
    assert(pts >= last_pts);
    last_pts = pts;
    if (recovery && ++attempts == 2) return -1; // Refuse one reference frame.

    int slot = 0;
    while (slot < 8 && ctx->strm_desc[slot] != req[1]) slot++;
    assert(slot < 8);
    int len = GET_U32(req[1], 0x40);
    if (automatic && recovery && (attempts == 1 || attempts == 3))
        assert(v0_au_kind(ctx->strm_va[slot], len) == V0_AU_IDR);
    AVPacket *packet = av_packet_alloc();
    assert(packet && av_new_packet(packet, len) == 0);
    memcpy(packet->data, ctx->strm_va[slot], len);
    cb_strm_empty(ctx, req[1]);
    assert(avcodec_send_packet(decoder, packet) == 0);
    av_packet_free(&packet);
    assert(avcodec_receive_frame(decoder, picture) == 0);
    assert(picture->width == 1920 && picture->height == 1080 && picture->format == AV_PIX_FMT_YUV420P);
    assert(!picture->decode_error_flags);

    int i = output_index++ % 8;
    if ((callback_case == MISSING || callback_case == BLOCKED) && output_index == 9) {
        assert(sem_trywait(&available[0]) == -1 && errno == EAGAIN);
        fprintf(stderr, "decoder waiting for frame 0\n");
    }
    assert(i < 8 && sem_wait(&available[i]) == 0);
    void *desc = ctx->frm_desc[i];
    uint8_t *y = ctx->frm_va[i];
    uint8_t *dst[4] = {y, y + GET_U32(desc, 0x60)};
    int strides[4] = {ctx->stride, ctx->stride};
    assert(sws_scale(convert, (const uint8_t *const *)picture->data, picture->linesize,
                     0, 1080, dst, strides) == 1080);
    // After the refusal, the scripted client replays the first five pictures from an IDR.
    if (recovery && !automatic && attempts >= 3)
        assert(attempts <= 7 && nv12_sum(i) == first_sums[attempts - 3]);
    // The 0600 decoder writes plane extents, including the first extent as the UV offset.
    PUT_U32(desc, 0x50, strides[0] * picture->height);
    PUT_U32(desc, 0x60, GET_U32(desc, 0x50));
    PUT_U32(desc, 0x6c, strides[1] * (picture->height / 2));
    cb_frame_full(ctx, desc);
    if (release_test() && i == 4) {
        // Delay reporting the first return until three frames are held and one is parked.
        assert(ctx->st_pushed == 4 && ctx->st_popped == 1);
        assert(write(STDOUT_FILENO, "A", 1) == 1);
        int sig;
        assert(sigwait(&stop_signal, &sig) == 0 && sig == SIGTERM);
        assert(shutdown(client, SHUT_RDWR) == 0);
    }
    if (watchdog && !automatic && recovery && i == 4) log_stats(ctx, "display full");
    // Acknowledge the newest held frame. The return worker must drain the mailbox.
    if (!automatic && recovery && i == 5) return_display_frame(ctx->disp_inst, 4, ctx->frm_desc[3]);
    return 0;
}

static void release_plane(void)
{
    // Stop the mailbox before callbacks can wake the worker and submit another frame.
    pthread_mutex_lock(&ctx->present_mtx);
    int parked = v0_mbox_take(&ctx->mbox);
    pthread_mutex_unlock(&ctx->present_mtx);
    assert(parked == 4);
    enqueue_return(ctx, parked);
    report_completion(3, ctx->frm_desc[3]);
    report_completion(1, ctx->frm_desc[1]);
    assert(!complete_frame(ctx, ctx->disp_inst, 4, ctx->frm_desc[3]));
    assert(!complete_frame(ctx, ctx->disp_inst, 4, ctx->frm_desc[parked]));
    if (callback_case == RELEASE) report_completion(2, ctx->frm_desc[2]);

    struct timespec limit;
    assert(clock_gettime(CLOCK_MONOTONIC, &limit) == 0);
    limit.tv_nsec += 80000000;
    limit.tv_sec += limit.tv_nsec / 1000000000;
    limit.tv_nsec %= 1000000000;
    for (int i = 0; i < 8; i++) {
        if (sem_clockwait(&available[i], CLOCK_MONOTONIC, &limit) != 0) {
            assert(errno == ETIMEDOUT && callback_case == INCOMPLETE && i == 2);
            assert(ctx->st_popped == 3 && ctx->st_pushed == 4 && !ctx->st_reclaimed);
            fprintf(stderr, "release unconfirmed: frame 2 still held\n");
            _Exit(4); // Discard this process without recycling or freeing the held frame.
        }
        assert(sem_trywait(&available[i]) == -1 && errno == EAGAIN);
    }
    assert(callback_case == RELEASE && ctx->st_popped == 4 && ctx->st_pushed == 4);
    assert(ctx->st_decoded == 5 && !ctx->st_reclaimed && !ctx->st_errors);
}

static void check_stream(void)
{
    decoder = avcodec_alloc_context3(NULL);
    assert(decoder);
    decoder->thread_count = 1;
    decoder->err_recognition = AV_EF_EXPLODE;
    assert(avcodec_open2(decoder, avcodec_find_decoder(AV_CODEC_ID_H264), NULL) == 0);
    picture = av_frame_alloc();
    convert = sws_getContext(1920, 1080, AV_PIX_FMT_YUV420P, 1920, 1080, AV_PIX_FMT_NV12,
                             SWS_POINT, NULL, NULL, NULL);
    assert(picture && convert);
    pthread_mutex_init(&ctx->held_mtx, NULL);
    pthread_mutex_init(&ctx->present_mtx, NULL);
    v0_mbox_init(&ctx->mbox);
    ctx->sym.vdec_decstrm = decode;
    ctx->sym.disp_push = display;
    for (int i = 0; i < 8; i++) assert(sem_init(&available[i], 0, 1) == 0);

    unsigned long clean = 0;
    automatic = getenv("N3_AUTO_RECOVERY") != NULL;
    // Like serve_tcp, keep one decoder and one timestamp origin across client connections.
    const uint64_t t0 = now_us();
    for (recovery = 0; recovery <= 1; recovery++) {
        struct sockaddr_in peer;
        socklen_t size = sizeof peer;
        client = accept(STDIN_FILENO, (struct sockaddr *)&peer, &size);
        assert(client >= 0 && peer.sin_addr.s_addr == htonl(INADDR_LOOPBACK));
        assert(ntohs(peer.sin_port) == atoi(getenv(recovery ? "N3_SECOND" : "N3_FIRST")));
        output_index = 0;
        serve_client(ctx, client, -1, t0);
        close(client);
        if (release_test()) {
            release_plane();
            return;
        }
        for (int i = 0; i < 8; i++) assert(sem_wait(&available[i]) == 0);
        if (!recovery) {
            clean = ctx->st_submitted;
            assert(clean && ctx->st_decoded == clean && ctx->st_pushed == clean && ctx->st_popped == clean);
            assert(!ctx->st_errors && !ctx->st_gated && !ctx->st_dropped && !ctx->st_skipped && !ctx->st_idr_req);
            for (int i = 0; i < 8; i++) assert(sem_post(&available[i]) == 0);
        }
    }
    assert(ctx->st_errors == 1 && ctx->st_idr_req >= 1 && !ctx->st_dropped);
    if (automatic) {
        // Linux may deliver bytes already buffered when shutdown was called at frame 12.
        assert(clean >= 12 && attempts >= 3 && ctx->st_gated < 118);
        assert(ctx->st_submitted == ctx->st_decoded && ctx->st_decoded == ctx->st_popped);
        log_stats(ctx, "recovered");
        // With a watchdog, stdout carries only frame returns.
        fprintf(watchdog ? stderr : stdout, "%lu %lu %lu\n", clean, ctx->st_decoded, ctx->st_gated);
    } else {
        assert(attempts == 7 && ctx->st_gated == 2 && ctx->st_submitted == clean + 6 && ctx->st_decoded == clean + 6);
        assert(ctx->st_pushed == clean + 5 && ctx->st_skipped == 1 && ctx->st_reclaimed == 2);
        assert(ctx->st_popped == clean + 3);
    }
}

static void close_stream(void)
{
    for (int i = 0; i < MAX_HELD_SLOTS; i++) assert(!ctx->held[i].in_use);
    for (int i = 0; i < 8; i++) {
        assert(!ctx->strm_busy[i]);
        assert(sem_trywait(&available[i]) == -1 && errno == EAGAIN);
        assert(sem_destroy(&available[i]) == 0);
    }
    sws_freeContext(convert);
    av_frame_free(&picture);
    avcodec_free_context(&decoder);
}
