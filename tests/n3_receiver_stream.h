// SPDX-License-Identifier: AGPL-3.0-or-later
// Included only by the Linux loopback build of n3_receiver_pipeline.c.
#include <semaphore.h>
#include <libavcodec/avcodec.h>
#include <libavutil/adler32.h>
#include <libswscale/swscale.h>

static AVCodecContext *decoder;
static AVFrame *picture;
static struct SwsContext *convert;
static sem_t available[8];
static int recovery, attempts, output_index;
static int automatic, client, watchdog;
static uint32_t first_sums[5];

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
    assert(i >= 0 && plane == 4);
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
    PUT_U32(desc, 0x50, 1);
    PUT_U32(desc, 0x6c, 1);
    cb_frame_full(ctx, desc);
    if (watchdog && !automatic && recovery && i == 4) log_stats(ctx, "display full");
    // Acknowledge the newest held frame. The return worker must drain the mailbox.
    if (!automatic && recovery && i == 5) return_display_frame(ctx->disp_inst, 4, ctx->frm_desc[3]);
    return 0;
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
    watchdog = getenv("N3_WATCHDOG_PROGRESS") != NULL;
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
    for (int i = 0; i < 8; i++) {
        assert(!ctx->strm_busy[i] && !ctx->held[i].in_use);
        sem_destroy(&available[i]);
    }
    ctx->sym.vdec_decstrm = submit;
    sws_freeContext(convert);
    av_frame_free(&picture);
    avcodec_free_context(&decoder);
}
