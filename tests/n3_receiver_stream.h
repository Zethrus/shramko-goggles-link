// SPDX-License-Identifier: AGPL-3.0-or-later
// Included only by the Linux loopback build of n3_receiver_pipeline.c.
#include <limits.h>
#include <semaphore.h>
#include <sys/stat.h>
#include <libavcodec/avcodec.h>
#include <libavutil/adler32.h>
#include <libswscale/swscale.h>
#include "n3_receiver_completion.h"
#include "n3_omx_copy.h"

static AVCodecContext *decoder;
static AVFrame *picture;
static struct SwsContext *convert;
static sem_t available[8];
static int recovery, attempts, output_index;
static unsigned long refusal_interval, refusals;
static uint64_t refused_at;
static int automatic, client, watchdog;
static int frame_owner = -1;
static int lifetime_fd = -1;
static const char *sample_pattern;
static enum { PINNED, ONE_SLOT, ONE_SLOT_HELD, DELAYED, MISSING, BLOCKED, STALE, STALE_ONLY, GUARDED_REUSE, GUARDED_ERROR,
              BURST, BURST_MISSING, BURST_ERROR, BURST_KILLED, BURST_LOCAL_RETURN, BURST_BLOCKED,
              SINGLE, SINGLE_MISSING, SINGLE_FROZEN, SINGLE_BLOCKED, SINGLE_LOCAL_RETURN, SINGLE_BAD_HANDLE,
              COPY, COPY_ALLOC, COPY_PUSH, COPY_NO_SOURCE, COPY_MISSING, COPY_ERROR,
              COPY_DELAYED, COPY_READER, COPY_BLOCKED, COPY_LINK, COPY_LINK_BLOCKED, COPY_RESET,
              RELEASE, INCOMPLETE, RELEASE_ERROR, OVERSIZED, REWRITTEN, LATE_READER, BLOCKED_READER,
              SPLIT_POP, SPLIT_BLOCKED, SPLIT_ERROR,
              CLOSE_ONLY, DRAINED_ERROR, DRAINED_CLOSE, DRAINED_OK, GUARDED_STOP, GUARDED_BLOCKED,
              JOIN_IGNORED } callback_case;
static enum close_result close_fault = FINAL_CLOSE;
enum { BURST_FRAMES = 10, BURST_BYTES = NV12_BYTES, BURST_SLOTS = BURST_FRAMES + POOL_SLOTS };
static display_desc_t copies[BURST_FRAMES];
static void *burst_pixels[BURST_FRAMES];
static uint8_t *shared_burst;
static int burst_used;
static struct { display_desc_t desc; void *pixels; int held; } last;
static sigset_t stop_signal;
static uint32_t first_sums[5];

static int one_slot_test(void)
{
    return callback_case == ONE_SLOT || callback_case == ONE_SLOT_HELD;
}

static int burst_test(void)
{
    return callback_case >= BURST && callback_case <= BURST_BLOCKED;
}

static int single_test(void)
{
    return callback_case >= SINGLE && callback_case < RELEASE;
}

static int release_test(void)
{
    return callback_case >= RELEASE;
}

static int guarded_shutdown(void)
{
    return callback_case == GUARDED_STOP || callback_case == GUARDED_BLOCKED;
}

static int copied_descriptors(void)
{
    return release_test() || burst_test() || callback_case == STALE || callback_case == STALE_ONLY ||
           callback_case == GUARDED_REUSE || callback_case == GUARDED_ERROR;
}

static int copy_link_loss(void)
{
    return callback_case == COPY_LINK || callback_case == COPY_LINK_BLOCKED || callback_case == COPY_RESET;
}

static int free_burst_pixels(void)
{
    if (!shared_burst) return free_buffers(burst_pixels, BURST_FRAMES);
    assert(munmap(shared_burst, BURST_FRAMES * BURST_BYTES) == 0);
    shared_burst = NULL;
    memset(burst_pixels, 0, sizeof burst_pixels);
    return BURST_FRAMES;
}

static void reserve_burst(int fail_slot)
{
    assert(!step && !submitted && !allocated);
    size_t total = 0;
    for (int k = 0; k < BURST_SLOTS; k++) {
        int i = k - BURST_FRAMES;
        void **slot = i < 0 ? &burst_pixels[k] : &blocks[i];
        size_t bytes = i < 0 ? BURST_BYTES : pool_block_size(i);
        assert(!*slot);
        if (k + 1 != fail_slot)
            *slot = i < 0 && shared_burst ? shared_burst + k * BURST_BYTES : malloc(bytes);
        if (!*slot) {
            int freed = free_buffers(blocks, POOL_SLOTS) + free_burst_pixels();
            fprintf(stderr, "burst reservation failed at slot %d, freed %d\n", k + 1, freed);
            exit(4);
        }
        // Touch every page before starting the mock display. malloc alone can be lazy.
        memset(*slot, 0xa5, bytes);
        total += bytes;
    }
    assert(total == 68337664);
    pool_reserved = 1;
    fprintf(stderr, "burst reserved %zu bytes\n", total);
}

static void prepare_stream(void)
{
    const char *progress = getenv("N3_WATCHDOG_PROGRESS");
    watchdog = progress != NULL;
    if (!watchdog) return;
    if (!strncmp(progress, "single-close-", 13)) {
        callback_case = SINGLE;
        progress += 7;
    }
    if (!strcmp(progress, "single-copy-close-unverified")) {
        callback_case = COPY;
        progress = "close-unverified";
    }
    if (!strcmp(progress, "burst-close-unverified")) {
        callback_case = BURST;
        progress = "close-unverified";
    }
    if (!strcmp(progress, "delayed")) callback_case = DELAYED;
    if (!strcmp(progress, "one-slot")) callback_case = ONE_SLOT;
    if (!strcmp(progress, "one-slot-held")) callback_case = ONE_SLOT_HELD;
    if (one_slot_test()) ctx->max_queued = 1;
    if (!strcmp(progress, "missing")) callback_case = MISSING;
    if (!strcmp(progress, "blocked")) callback_case = BLOCKED;
    if (!strcmp(progress, "stale")) callback_case = STALE;
    if (!strcmp(progress, "stale-only")) callback_case = STALE_ONLY;
    if (!strcmp(progress, "guarded-reuse")) callback_case = GUARDED_REUSE;
    if (!strcmp(progress, "guarded-error")) callback_case = GUARDED_ERROR;
    if (!strcmp(progress, "guarded-stop")) callback_case = GUARDED_STOP;
    if (!strcmp(progress, "guarded-blocked")) callback_case = GUARDED_BLOCKED;
    if (!strcmp(progress, "burst")) callback_case = BURST;
    int fail_slot = 0;
    if (!strncmp(progress, "burst-alloc-", 12)) {
        assert(parse_int_range(progress + 12, 1, BURST_SLOTS, &fail_slot) == 0);
        callback_case = BURST;
    }
    if (!strncmp(progress, "burst-init-", 11)) {
        assert(parse_int_range(progress + 11, 1, 66, &fail_at) == 0);
        callback_case = BURST;
    }
    if (!strncmp(progress, "burst-pause-", 12)) {
        assert(parse_int_range(progress + 12, 0, 66, &pause_after) == 0);
        callback_case = BURST;
    }
    if (!strcmp(progress, "burst-missing")) callback_case = BURST_MISSING;
    if (!strcmp(progress, "burst-error")) callback_case = BURST_ERROR;
    if (!strcmp(progress, "burst-killed")) callback_case = BURST_KILLED;
    if (!strcmp(progress, "burst-local-return")) callback_case = BURST_LOCAL_RETURN;
    if (!strcmp(progress, "burst-blocked")) callback_case = BURST_BLOCKED;
    if (!strcmp(progress, "single")) callback_case = SINGLE;
    if (!strcmp(progress, "single-missing")) callback_case = SINGLE_MISSING;
    if (!strcmp(progress, "single-frozen")) callback_case = SINGLE_FROZEN;
    if (!strcmp(progress, "single-local-return")) callback_case = SINGLE_LOCAL_RETURN;
    if (!strcmp(progress, "single-bad-handle")) callback_case = SINGLE_BAD_HANDLE;
    if (!strcmp(progress, "single-copy")) callback_case = COPY;
    if (!strcmp(progress, "single-copy-alloc")) callback_case = COPY_ALLOC;
    if (!strcmp(progress, "single-copy-push")) callback_case = COPY_PUSH;
    if (!strcmp(progress, "single-copy-no-source")) callback_case = COPY_NO_SOURCE;
    if (!strcmp(progress, "single-copy-missing")) callback_case = COPY_MISSING;
    if (!strcmp(progress, "single-copy-error")) callback_case = COPY_ERROR;
    if (!strcmp(progress, "single-copy-delayed")) callback_case = COPY_DELAYED;
    if (!strcmp(progress, "single-copy-reader")) callback_case = COPY_READER;
    if (!strcmp(progress, "single-copy-blocked")) callback_case = COPY_BLOCKED;
    if (!strcmp(progress, "single-copy-link")) callback_case = COPY_LINK;
    if (!strcmp(progress, "single-copy-link-blocked")) callback_case = COPY_LINK_BLOCKED;
    if (!strcmp(progress, "single-copy-reset")) callback_case = COPY_RESET;
    const char *frame = getenv("N3_TEST_FRAME_FD");
    if (frame) {
        // The recovery process fixes the allocation size before the simulated display opens.
        int fd;
        struct stat info;
        int seals = parse_int_range(frame, 3, INT_MAX, &fd) ? -1 : fcntl(fd, F_GET_SEALS);
        size_t size = burst_test() ? BURST_FRAMES * BURST_BYTES : pool_block_size(8);
        if ((!burst_test() && !single_test()) || callback_case >= COPY || seals < 0 || !(seals & F_SEAL_GROW) ||
            !(seals & F_SEAL_SHRINK) || fstat(fd, &info) || info.st_size != (off_t)size) {
            fprintf(stderr, "invalid shared frame\n");
            _Exit(4);
        }
        void *pixels = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (close(fd) || pixels == MAP_FAILED) {
            fprintf(stderr, "shared frame mapping failed\n");
            _Exit(4);
        }
        if (burst_test()) shared_burst = pixels;
        else shared_frame = pixels;
        const char *owner = getenv("N3_TEST_OWNER_FD");
        if (!owner || parse_int_range(owner, 3, INT_MAX, &frame_owner)) {
            fprintf(stderr, "missing frame owner\n");
            _Exit(4);
        }
        const char *lifetime = getenv("N3_TEST_LIFETIME_FD");
        struct sockaddr peer;
        socklen_t peer_len = sizeof peer;
        int type;
        socklen_t len = sizeof type;
        if (!lifetime || parse_int_range(lifetime, 3, INT_MAX, &lifetime_fd) || lifetime_fd == frame_owner ||
            getpeername(lifetime_fd, &peer, &peer_len) || peer.sa_family != AF_UNIX ||
            getsockopt(lifetime_fd, SOL_SOCKET, SO_TYPE, &type, &len) || type != SOCK_STREAM) {
            fprintf(stderr, "invalid supervision socket\n");
            _Exit(4);
        }
    }
    if (burst_test()) reserve_burst(fail_slot);
    if (single_test() || burst_test()) assert(pipe(g_sig_pipe) == 0);
    if (!strcmp(progress, "release")) callback_case = RELEASE;
    if (!strcmp(progress, "incomplete")) callback_case = INCOMPLETE;
    if (!strcmp(progress, "release-error")) callback_case = RELEASE_ERROR;
    if (!strcmp(progress, "drained-error")) callback_case = DRAINED_ERROR;
    if (!strcmp(progress, "drained-close")) callback_case = DRAINED_CLOSE;
    if (!strcmp(progress, "drained-ok")) callback_case = DRAINED_OK;
    if (!strcmp(progress, "oversized")) callback_case = OVERSIZED;
    if (!strcmp(progress, "rewritten")) callback_case = REWRITTEN;
    if (!strcmp(progress, "late-reader")) callback_case = LATE_READER;
    if (!strcmp(progress, "blocked-reader")) callback_case = BLOCKED_READER;
    if (!strcmp(progress, "split-pop")) callback_case = SPLIT_POP;
    if (!strcmp(progress, "split-blocked")) callback_case = SPLIT_BLOCKED;
    if (!strcmp(progress, "split-error")) callback_case = SPLIT_ERROR;
    if (!strcmp(progress, "close-only")) callback_case = CLOSE_ONLY;
    if (!strcmp(progress, "close-error")) close_fault = CLOSE_ERROR;
    if (!strcmp(progress, "close-shared")) close_fault = CLOSE_SHARED;
    if (!strcmp(progress, "close-unverified")) close_fault = CLOSE_UNVERIFIED;
    if (close_fault != FINAL_CLOSE && callback_case == PINNED) callback_case = RELEASE;
    if (!strcmp(progress, "close-ignored-join")) callback_case = single_test() ? SINGLE_BLOCKED : JOIN_IGNORED;
    if (release_test() || copy_link_loss()) {
        // The return worker must inherit this mask and stay alive through plane release.
        sigemptyset(&stop_signal);
        sigaddset(&stop_signal, SIGTERM);
        assert(pthread_sigmask(SIG_BLOCK, &stop_signal, NULL) == 0);
        signal(SIGPIPE, SIG_IGN);
    }
}

static void notify_completion(int i)
{
    // The watchdog can close its progress pipe before the final callbacks arrive.
    if (write(STDOUT_FILENO, &"ABCDEFGH"[i], 1) < 0)
        assert(release_test() && errno == EPIPE);
}

// The 0600 HAL reads all handles before invoking any callbacks. Only test-owned pointers enter here.
typedef struct { uint32_t count; void *frames[6]; } return_batch_t;
_Static_assert(sizeof(return_batch_t) == 56 && offsetof(return_batch_t, frames) == 8, "0600 return batch");

static int dispatch_batch(return_batch_t batch, int failed)
{
    if (batch.count > 6) return -1;
    int indices[6];
    for (unsigned n = 0; n < batch.count; n++) {
        void *handle;
        memcpy(&handle, (uint8_t *)batch.frames[n] + 0x20, sizeof handle);
        if (burst_test()) {
            int k = 0;
            while (k < BURST_FRAMES && handle != &burst_pixels[k]) k++;
            assert(k < BURST_FRAMES && burst_pixels[k] && batch.frames[n] == copies[k].bytes);
            indices[n] = k % 8;
            continue;
        }
        if (handle == &last.pixels) {
            assert(last.pixels);
            indices[n] = -1;
            continue;
        }
        int i = 0;
        while (i < 8 && ctx->frm_mem[i] != handle) i++;
        assert(i < 8 && *(void **)handle == ctx->frm_va[i]);
        indices[n] = i;
    }
    if (failed) return -1; // Release can fail after the batch has been read.
    int accepted = 0;
    for (unsigned n = 0; n < batch.count; n++) {
        if (indices[n] < 0) {
            // A display-only frame never enters the decoder return queue.
            if (batch.frames[n] == last.desc.bytes) last.held = 0;
            continue;
        }
        enum frame_event event = copied_descriptors() ? COPY_RETURN : ORIGINAL_RETURN;
        if (single_test() && !last.pixels) event = RETAIN_ORIGINAL;
        if (!complete_frame(ctx, ctx->disp_inst, ctx->plane, batch.frames[n], event)) continue;
        accepted++;
        // Delay the first progress report until the scripted shutdown point.
        if (indices[n] != 0 || (!release_test() && !copy_link_loss())) notify_completion(indices[n]);
    }
    return accepted;
}

static uint32_t row_sum(uint32_t sum, const uint8_t *row, int rows)
{
    for (int y = 0; y < rows; y++, row += ctx->stride)
        sum = av_adler32_update(sum, row, 1920);
    return sum;
}

static uint32_t nv12_sum(const uint8_t *row)
{
    return row_sum(1, row, 1080 + 540);
}

static const uint8_t *last_frame_pixels(void)
{
    void **handle;
    memcpy(&handle, last.desc.bytes + 0x20, sizeof handle);
    assert(handle == &last.pixels && *handle != ctx->frm_va[0]);
    return *handle;
}

static int return_display_frame(void *dev, int8_t plane, void *desc)
{
    if (!watchdog) return on_disp_pop(dev, plane, desc, ctx);
    unsigned long before = __atomic_load_n(&ctx->st_popped, __ATOMIC_RELAXED);
    int rc = on_disp_pop(dev, plane, desc, ctx);
    assert(!rc && __atomic_load_n(&ctx->st_popped, __ATOMIC_RELAXED) > before);
    // Notify immediately, without stdio buffering. Reclaimed buffers do not count.
    if (one_slot_test()) notify_completion(find_frm_idx(ctx, desc));
    else assert(write(STDOUT_FILENO, ".", 1) == 1);
    return rc;
}

static struct timespec release_deadline(void);
static void begin_pixel_read(void);
static void end_pixel_read(struct timespec limit);

static void owner_request(const void *message, size_t size)
{
    char ack;
    if (send(frame_owner, message, size, MSG_NOSIGNAL) != (ssize_t)size ||
        recv(frame_owner, &ack, 1, MSG_TRUNC) != 1 || ack != 'Y') {
        fprintf(stderr, "frame owner unconfirmed\n");
        _Exit(4);
    }
}

static void owner_submit(int slot, const void *desc)
{
    // Only the owner can bind a handle in its own address space.
    uint8_t packet[1 + FRM_DESC_SZ] = {slot};
    memcpy(packet + 1, desc, FRM_DESC_SZ);
    memset(packet + 1 + 0x20, 0, sizeof(void *));
    if (callback_case == SINGLE_BAD_HANDLE) packet[1 + 0x20] = 1;
    owner_request(packet, sizeof packet);
}

static int display_burst(int i, void *original)
{
    int k = output_index - 1;
    assert(k == burst_used && k < BURST_FRAMES && i == k % 8 && burst_pixels[k]);
    assert(GET_U32(original, 0x60) == 2048 * 1080 && GET_U32(original, 0x6c) == 2048 * 540);
    assert(ctx->stride == NV12_STRIDE && GET_U32(original, 0x50) == GET_U32(original, 0x60));
    assert(copy_nv12(burst_pixels[k], BURST_BYTES, ctx->frm_va[i],
                     GET_U32(original, 0x50) + GET_U32(original, 0x6c)));
    burst_used++;
    void *copy = display_copy(ctx, original, copies, BURST_FRAMES, 0);
    assert(copy == copies[k].bytes);
    void *handle = &burst_pixels[k];
    memcpy(copies[k].bytes + 0x20, &handle, sizeof handle);
    if (shared_burst) {
        owner_submit(k, copy);
        // Hold all eight display copies until the decoder has reused slot zero.
        if (k == 8) {
            if (callback_case == BURST_KILLED) raise(SIGKILL);
            const uint8_t first[] = {'R', 7, 6, 5, 4, 3, 2}, second[] = {'R', 1, 0, 7};
            owner_request(first, sizeof first);
            owner_request(second, sizeof second);
        }
    }
    // This reader holds only the private display copy. Its lifetime extends through release.
    if (!k) begin_pixel_read();
    assert(!complete_frame(ctx, ctx->disp_inst, 4, copy, PUSH_OK));
    if (k < BURST_FRAMES - 2)
        assert(dispatch_batch((return_batch_t){2, {copy, copy}}, 0) == 1);
    return 0;
}

static int display(void *dev, int8_t plane, void *desc)
{
    if (desc == last.desc.bytes) {
        assert(dev == ctx->disp_inst && plane == ctx->plane && !last.held);
        assert(nv12_sum(last_frame_pixels()) == first_sums[0]);
        if (callback_case == COPY_PUSH) return -1;
        last.held = 1;
        return 0;
    }
    int i = find_frm_idx(ctx, desc);
    assert(dev == ctx->disp_inst && i >= 0 && plane == 4);
    assert(GET_U32(desc, 0x50) == 2048 * 1080 && GET_U32(desc, 0x60) == GET_U32(desc, 0x50));
    assert(GET_U32(desc, 0x6c) == 2048 * 540);
    if (sample_pattern) {
        // Sample the two halves of the submitted NV12 picture before returning its buffer.
        const uint8_t *y = ctx->frm_va[i];
        y += 540 * ctx->stride;
        // Stamp at submission so a queued sample cannot pass as a later observation.
        struct timespec ts;
        assert(clock_gettime(CLOCK_MONOTONIC, &ts) == 0);
        uint64_t sampled_ns = (uint64_t)ts.tv_sec * 1000000000ULL + ts.tv_nsec;
        uint8_t sample[sizeof(sampled_ns) + 2];
        memcpy(sample, &sampled_ns, sizeof(sampled_ns));
        sample[sizeof(sampled_ns)] = y[480];
        sample[sizeof(sampled_ns) + 1] = y[1440];
        int second = ctx->st_decoded == 2;
        ssize_t count = sizeof(sample) - (second && !strcmp(sample_pattern, "probe short reply"));
        assert(write(STDOUT_FILENO, sample, count) == count);
        // Both pixels can arrive even if the last buffer never comes back.
        if (second && !strcmp(sample_pattern, "probe stalled")) raise(SIGSTOP);
        if (second && !strcmp(sample_pattern, "probe crashed")) raise(SIGKILL);
        return return_display_frame(dev, plane, desc);
    }
    if (callback_case != PINNED) {
        if (single_test()) {
            assert(i == 0 && ctx->st_decoded == 1);
            first_sums[0] = nv12_sum(ctx->frm_va[i]);
            if (frame_owner >= 0) owner_submit(0, desc);
            assert(write(STDOUT_FILENO, "0", 1) == 1);
            if (callback_case == SINGLE_FROZEN) raise(SIGSTOP);
            return 0;
        }
        assert(write(STDOUT_FILENO, &"01234567"[i], 1) == 1);
        if (one_slot_test()) {
            assert(i == 0 || (i == 4 && callback_case == ONE_SLOT));
            fprintf(stderr, "one-slot picture %d checksum %u\n", i + 1, nv12_sum(ctx->frm_va[i]));
            if (!i) return 0;  // Hold the first picture through four further decodes.
            return return_display_frame(dev, plane, desc);
        }
        if (burst_test()) return display_burst(i, desc);
        if (copied_descriptors()) {
            if (ctx->st_decoded == 9)
                assert(dispatch_batch((return_batch_t){2, {desc, copies[0].bytes}}, 0) == 0);
            int guarded = callback_case == GUARDED_ERROR || (callback_case == GUARDED_REUSE && ctx->st_decoded == 1) ||
                          (guarded_shutdown() && i == 2);
            desc = display_copy(ctx, desc, copies, BURST_FRAMES, guarded);
            assert(desc && !memcmp(desc, ctx->frm_desc[i], FRM_DESC_SZ));
            if (guarded || (!release_test() && ctx->st_decoded == 1)) begin_pixel_read();
            if (ctx->st_decoded == 9) {
                if (callback_case != GUARDED_REUSE) end_pixel_read(release_deadline());
                assert(i == 0 && sem_trywait(&available[i]) == -1 && errno == EAGAIN);
            }
            int inline_pop = !(release_test() && i != 0) && !(ctx->st_decoded == 9 && callback_case == STALE_ONLY);
            if (inline_pop || guarded)
                assert(dispatch_batch((return_batch_t){2, {desc, desc}}, 0) == 0);
            if (callback_case == GUARDED_ERROR) {
                complete_frame(ctx, dev, plane, desc, PUSH_ERROR);
                abort(); // The error path must stop before the pinned queue can recycle the slot.
            }
            int queued = complete_frame(ctx, dev, plane, desc, PUSH_OK);
            assert(queued == (inline_pop && !guarded));
            if (queued && !release_test()) notify_completion(i);
            return 0;
        }
        if (ctx->st_decoded == 1 && callback_case != BLOCKED) return 0;
        assert(complete_frame(ctx, dev, plane, desc, ORIGINAL_RETURN));
        notify_completion(i);
        return 0;
    }
    if (automatic) {
        if (ctx->st_decoded == 12) assert(shutdown(client, SHUT_RDWR) == 0);
        if (refusal_interval && refused_at) {
            uint64_t displayed = now_us();
            fprintf(watchdog ? stderr : stdout, "%lu %llu %llu %u\n", attempts + ctx->st_gated - 1,
                    (unsigned long long)refused_at, (unsigned long long)displayed, nv12_sum(ctx->frm_va[i]));
            refused_at = 0;
        }
        return return_display_frame(dev, plane, desc);
    }
    if (recovery && attempts == 3 && getenv("N3_REPLAY_GOP"))
        printf("%llu %llu\n", (unsigned long long)refused_at, (unsigned long long)now_us());
    if (recovery && i >= 1 && i <= 3) return 0; // Hold the three display slots.
    if (!recovery) {
        uint64_t displayed = now_us();
        uint32_t sum = 1;
        if (ctx->st_decoded <= 5) {
            sum = nv12_sum(ctx->frm_va[i]);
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
        assert(!single_test() || callback_case >= COPY);
        static int released;
        if (callback_case == DELAYED && i == 4 && !released) {
            assert(complete_frame(ctx, ctx->disp_inst, ctx->plane, ctx->frm_desc[0], ORIGINAL_RETURN));
            notify_completion(0);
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
    // Close admission at the configured limit, before any display callback for that picture.
    // The stop pipe wakes the packet reader without shutting down the return worker.
    if (single_test() || (burst_test() && output_index == BURST_FRAMES - 1))
        assert(write(g_sig_pipe[1], "S", 1) == 1);
    static uint64_t last_pts;
    uint64_t pts;
    memcpy(&pts, (uint8_t *)req[1] + 0x1c0, sizeof pts);
    assert(pts >= last_pts);
    last_pts = pts;
    int slot = 0;
    while (slot < 8 && ctx->strm_desc[slot] != req[1]) slot++;
    assert(slot < 8);
    int len = GET_U32(req[1], 0x40);
    if (recovery) {
        attempts++;
        // Count gated packets too, so the two codecs lose the same source pictures.
        if (attempts == 2 || (refusal_interval && (attempts + ctx->st_gated) % refusal_interval == 2)) {
            if (refusal_interval)
                assert(!refused_at && v0_au_kind(ctx->strm_va[slot], len) == V0_AU_NONIDR);
            refused_at = now_us();
            refusals++;
            return -1;
        }
        if (attempts == 1 || attempts == 3 || (refusal_interval && refused_at))
            assert(v0_au_kind(ctx->strm_va[slot], len) == V0_AU_IDR);
    }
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
    if (callback_case == GUARDED_REUSE && output_index == 9) end_pixel_read(release_deadline());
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
        assert(attempts <= 7 && nv12_sum(ctx->frm_va[i]) == first_sums[attempts - 3]);
    // The 0600 decoder writes plane extents, including the first extent as the UV offset.
    PUT_U32(desc, 0x50, strides[0] * picture->height);
    PUT_U32(desc, 0x60, GET_U32(desc, 0x50));
    PUT_U32(desc, 0x6c, strides[1] * (picture->height / 2));
    cb_frame_full(ctx, desc);
    if (one_slot_test() && i == 4) {
        assert(ctx->mbox.idx == 4 && ctx->st_pushed == 1 && !ctx->st_popped && ctx->st_skipped == 3);
        log_stats(ctx, "one-slot waiting");
        if (callback_case == ONE_SLOT) return_display_frame(ctx->disp_inst, 4, ctx->frm_desc[0]);
    }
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

static sem_t reader_ready, resume_reader;

static void *pending_pixels(void *unused)
{
    // Hold a real pixel pointer across release, even if the callback already ran.
    const uint8_t *pixels = last.pixels ? last_frame_pixels() : ctx->frm_va[0];
    const void *desc = last.pixels ? last.desc.bytes : ctx->frm_desc[0];
    uint32_t sum = row_sum(1, pixels, 1080);
    assert(sem_post(&reader_ready) == 0);
    assert(sem_wait(&resume_reader) == 0);
    sum = row_sum(sum, pixels + GET_U32(desc, 0x60), 540);
    assert(sum == first_sums[0]);
    if (last.pixels) {
        assert(dispatch_batch((return_batch_t){1, {last.desc.bytes}}, 0) == 0);
        fprintf(stderr, "overlapping NV12 checksum %u\n", sum);
    } else {
        assert(!ctx->disp_inst && !ctx->ret_count);
        fprintf(stderr, "retained NV12 checksum after close %u\n", sum);
    }
    return NULL;
}

static void *pending_pop(void *unused)
{
    // The normal path already has these addresses when plane release starts.
    return_batch_t batch = {3, {copies[1].bytes, copies[2].bytes, copies[3].bytes}};
    assert(sem_post(&reader_ready) == 0);
    assert(sem_wait(&resume_reader) == 0);
    int accepted = dispatch_batch(batch, 0);
    assert(accepted == (callback_case == SPLIT_POP ? 1 : callback_case == SPLIT_ERROR ? 3 : 0));
    fprintf(stderr, "late pop read three handles without returning a frame twice\n");
    return NULL;
}

static pthread_t start_reader(void *(*read_frame)(void *))
{
    pthread_t reader;
    assert(sem_init(&reader_ready, 0, 0) == 0 && sem_init(&resume_reader, 0, 0) == 0);
    assert(pthread_create(&reader, NULL, read_frame, NULL) == 0);
    assert(sem_wait(&reader_ready) == 0);
    return reader;
}

static struct timespec release_deadline(void)
{
    struct timespec limit;
    assert(clock_gettime(CLOCK_MONOTONIC, &limit) == 0);
    limit.tv_nsec += 80000000;
    limit.tv_sec += limit.tv_nsec / 1000000000;
    limit.tv_nsec %= 1000000000;
    return limit;
}

static void finish_reader(pthread_t reader, int blocked, struct timespec limit)
{
    if (!blocked) assert(sem_post(&resume_reader) == 0);
    int rc = pthread_clockjoin_np(reader, NULL, CLOCK_MONOTONIC, &limit);
    if (rc == ETIMEDOUT) {
        fprintf(stderr, "release unconfirmed: pop reader still active\n");
        _Exit(4);
    }
    assert(rc == 0 && !blocked);
    assert(sem_destroy(&reader_ready) == 0 && sem_destroy(&resume_reader) == 0);
}

static pthread_t pixel_reader;
static int pixel_slot;

static void *read_across_reuse(void *unused)
{
    // Force a late read without racing the decoder's writes. Keep an independent copy as a control.
    uint8_t *desc = copies[pixel_slot].bytes;
    void **handle;
    memcpy(&handle, desc + 0x20, sizeof handle);
    const uint8_t *pixels = *handle;
    assert(pixels == (burst_test() ? burst_pixels[pixel_slot] : ctx->frm_va[pixel_slot]));
    size_t uv = GET_U32(desc, 0x60);
    size_t bytes = uv + GET_U32(desc, 0x6c);
    uint8_t *snapshot = malloc(bytes);
    assert(snapshot);
    memcpy(snapshot, pixels, bytes);
    uint32_t y = row_sum(1, pixels, 1080);
    assert(sem_post(&reader_ready) == 0);
    assert(sem_wait(&resume_reader) == 0);
    uint32_t shared = row_sum(y, pixels + uv, 540);
    uint32_t retained = nv12_sum(snapshot);
    free(snapshot);
    assert((shared != retained) == (callback_case == STALE || callback_case == STALE_ONLY));
    assert(dispatch_batch((return_batch_t){1, {desc}}, 0) == 0);
    fprintf(stderr, "late NV12 shared %u retained %u\n", shared, retained);
    return NULL;
}

static void begin_pixel_read(void)
{
    pixel_slot = release_test() ? 2 : 0;
    pixel_reader = start_reader(read_across_reuse);
}

static void end_pixel_read(struct timespec limit)
{
    int i = pixel_slot;
    assert(sem_trywait(&available[i]) == -1 && errno == EAGAIN);
    finish_reader(pixel_reader, callback_case == GUARDED_BLOCKED, limit);
    if (callback_case != STALE && callback_case != STALE_ONLY) {
        assert(complete_frame(ctx, ctx->disp_inst, ctx->plane, copies[i].bytes, READER_DONE));
        notify_completion(i);
    }
}

static void release_burst(void)
{
    if (output_index != BURST_FRAMES) {
        fprintf(stderr, "incomplete burst: %d pictures\n", output_index);
        _Exit(5);
    }
    // The last two decoder slots are still held. Replay a stale and a duplicate address.
    void *last_copy = copies[BURST_FRAMES - 1].bytes;
    return_batch_t batch = {4, {last_copy, copies[0].bytes, last_copy, copies[BURST_FRAMES - 2].bytes}};
    if (callback_case == BURST_MISSING) batch.count--;
    int returned = dispatch_batch(batch, callback_case == BURST_ERROR);
    if (shared_burst && returned >= 0) {
        const uint8_t slots[] = {'R', 9, 0, 9, 8};
        owner_request(slots, 1 + batch.count - (callback_case == BURST_LOCAL_RETURN));
    }
    finish_reader(pixel_reader, callback_case == BURST_BLOCKED, release_deadline());
    if (returned != 2) {
        fprintf(stderr, "burst release unconfirmed: %d\n", returned);
        _Exit(4);
    }
}

static void release_plane(void)
{
    // Stop the mailbox before callbacks can wake the worker and submit another frame.
    pthread_mutex_lock(&ctx->present_mtx);
    int parked = v0_mbox_take(&ctx->mbox);
    pthread_mutex_unlock(&ctx->present_mtx);
    assert(parked == 4);
    enqueue_return(ctx, parked);
    int split = callback_case == SPLIT_POP || callback_case == SPLIT_BLOCKED || callback_case == SPLIT_ERROR;
    int pending = split || callback_case == LATE_READER || callback_case == BLOCKED_READER;
    pthread_t reader = (pending || callback_case == JOIN_IGNORED) ? start_reader(pending_pop) : 0;
    return_batch_t batch = {6, {copies[3].bytes, copies[1].bytes, copies[3].bytes,
                                copies[0].bytes, copies[1].bytes, copies[2].bytes}};
    if (callback_case == INCOMPLETE) batch.count = 5;
    if (split) batch.frames[5] = copies[3].bytes; // Full batch, but only the normal pop can return slot 2.
    if (callback_case == OVERSIZED) batch.count = 7;
    if (callback_case == REWRITTEN) {
        // Identical contents and memory handle, different address from the submitted copy.
        assert(!memcmp(ctx->frm_desc[2], copies[2].bytes, FRM_DESC_SZ));
        batch.frames[5] = ctx->frm_desc[2];
    }
    int returned = -1; // Zero is a successful explicit release with no new returns.
    if (callback_case == DRAINED_ERROR || callback_case == DRAINED_CLOSE || callback_case == DRAINED_OK) {
        // All normal returns arrive before the release or close request.
        assert(dispatch_batch(batch, 0) == 3);
        batch.count = 0;
    }
    int close_only = callback_case == CLOSE_ONLY || callback_case == DRAINED_CLOSE;
    if (close_only) {
        // The 0600 close fallback supplies no result buffer and ignores the helper error.
        fprintf(stderr, "display close returned zero without release callbacks\n");
    } else {
        int failed = callback_case == RELEASE_ERROR || callback_case == DRAINED_ERROR || callback_case == SPLIT_ERROR;
        returned = dispatch_batch(batch, failed);
        if (failed || callback_case == OVERSIZED) assert(returned == -1);
        else if (callback_case == DRAINED_OK) assert(returned == 0);
        else if (split || callback_case == INCOMPLETE || callback_case == REWRITTEN || guarded_shutdown())
            assert(returned == 2);
        else assert(returned == 3);
    }
    assert(!complete_frame(ctx, ctx->disp_inst, 4, ctx->frm_desc[parked], COPY_RETURN));

    struct timespec limit = release_deadline();
    // A pending pop can own the only return for a slot. Drain it before waiting for decoder slots.
    if (pending && returned < 3) {
        finish_reader(reader, callback_case == SPLIT_BLOCKED, limit);
        pending = 0;
    }
    if (guarded_shutdown()) {
        assert(returned == 2 && ctx->st_popped == 3);
        end_pixel_read(limit);
    }
    for (int i = 0; i < 8; i++) {
        if (sem_clockwait(&available[i], CLOCK_MONOTONIC, &limit) != 0) {
            assert(errno == ETIMEDOUT && returned != 3);
            assert(i == (returned <= 0 ? 1 : 2));
            assert(ctx->st_popped == (returned <= 0 ? 1 : 3) && ctx->st_pushed == 4 && !ctx->st_reclaimed);
            fprintf(stderr, "release unconfirmed: frame %d still held\n", i);
            _Exit(4); // Discard this process without recycling or freeing the held frame.
        }
        assert(sem_trywait(&available[i]) == -1 && errno == EAGAIN);
    }
    if (pending) finish_reader(reader, callback_case == BLOCKED_READER, limit);
    assert(ctx->st_popped == 4 && ctx->st_pushed == 4);
    if (returned < 0) {
        fprintf(stderr, "release unconfirmed: plane release %s after all frame returns\n",
                close_only ? "missing" : "failed");
        _Exit(4);
    }
    assert(ctx->st_decoded == 5 && !ctx->st_reclaimed && !ctx->st_errors);
    confirm_plane_release();
    check_display_close(close_fault);
    // Even a cleared instance and a successful driver close cannot stand in for joining the pop worker.
    if (callback_case == JOIN_IGNORED) finish_reader(reader, 1, limit);
}

static void replace_last_frame(void *original)
{
    // The mock display verified both padded plane extents before holding this frame.
    size_t bytes = GET_U32(original, 0x60) + GET_U32(original, 0x6c);
    assert(bytes == 3317760 && !ctx->st_popped);
    last.pixels = callback_case == COPY_ALLOC ? NULL : malloc(bytes);
    if (!last.pixels) {
        fprintf(stderr, "release unconfirmed: last frame allocation failed\n");
        _Exit(4);
    }
    memcpy(last.pixels, ctx->frm_va[0], bytes);
    memcpy(last.desc.bytes, original, FRM_DESC_SZ);
    void *handle = &last.pixels;
    memcpy(last.desc.bytes + 0x20, &handle, sizeof handle);
    if (ctx->sym.disp_push(ctx->disp_inst, ctx->plane, last.desc.bytes)) {
        fprintf(stderr, "release unconfirmed: last frame push failed\n");
        _Exit(4);
    }
    assert(last.held && !ctx->st_popped && sem_trywait(&available[0]) == -1 && errno == EAGAIN);
}

static void release_last_frame(void)
{
    // Only after the worker hands back slot 0 can the decoder overwrite it.
    assert(last.held && ctx->st_popped == 1);
    memset(ctx->frm_va[0], 0xa5, 3317760);
    assert(nv12_sum(ctx->frm_va[0]) != first_sums[0]);
    uint32_t sum = nv12_sum(last_frame_pixels());
    assert(sum == first_sums[0]);
    fprintf(stderr, "independent NV12 checksum %u\n", sum);

    int reading = callback_case >= COPY_DELAYED;
    pthread_t reader = reading ? start_reader(pending_pixels) : 0;
    if (copy_link_loss()) {
        // The guard drops control after seeing slot 0 return. No further video is needed.
        notify_completion(0);
        int sig;
        assert(sigwait(&stop_signal, &sig) == 0 && sig == SIGTERM);
        char byte;
        assert(recv(client, &byte, 1, MSG_DONTWAIT) == -1);
        assert(errno == (callback_case == COPY_RESET ? ECONNRESET : EAGAIN));
        close(client);
        fprintf(stderr, "control lost during copy read, video %s\n",
                callback_case == COPY_RESET ? "reset" : "silent");
    }

    // A stale source and a byte-identical descriptor at a different address cannot release the copy.
    copies[0] = last.desc;
    int delayed = callback_case == COPY_DELAYED || callback_case == COPY_LINK;
    return_batch_t batch = {callback_case == COPY_MISSING || delayed ? 2 : 4,
                            {ctx->frm_desc[0], copies[0].bytes, last.desc.bytes, last.desc.bytes}};
    int result = dispatch_batch(batch, callback_case == COPY_ERROR);
    if (reading) {
        assert(last.held == delayed);
        finish_reader(reader, callback_case == COPY_BLOCKED || callback_case == COPY_LINK_BLOCKED,
                      release_deadline());
    }
    assert(ctx->st_popped == 1);
    if (result < 0 || last.held) {
        fprintf(stderr, "release unconfirmed: last frame %s\n", result < 0 ? "release failed" : "still held");
        _Exit(4);
    }
    assert(result == 0);
}

static void check_stream(void)
{
    if (burst_test()) assert(pool_reserved && pool_bytes + BURST_FRAMES * BURST_BYTES == 68337664);
    decoder = avcodec_alloc_context3(NULL);
    assert(decoder);
    decoder->thread_count = 1;
    decoder->err_recognition = AV_EF_EXPLODE;
#ifdef N3_TEST_HEVC
    const enum AVCodecID codec = AV_CODEC_ID_HEVC;
#else
    const enum AVCodecID codec = AV_CODEC_ID_H264;
#endif
    assert(avcodec_open2(decoder, avcodec_find_decoder(codec), NULL) == 0);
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
    sample_pattern = getenv("N3_TEST_PATTERN");
    assert(!sample_pattern || (!automatic && !watchdog));
    const char *interval = getenv("N3_REFUSAL_INTERVAL");
    if (interval) {
        refusal_interval = strtoul(interval, NULL, 10);
        assert(automatic && refusal_interval > 2);
    }
    // Like serve_tcp, keep one decoder and one timestamp origin across client connections.
    const uint64_t t0 = now_us();
    for (recovery = 0; recovery <= 1; recovery++) {
        struct sockaddr_in peer;
        socklen_t size = sizeof peer;
        // Bounded playback uses the spare handover poll slot to wake on loss of both supervisors.
        if (lifetime_fd >= 0) {
            // An aborted pending connection must not strand accept after the poll.
            assert(fcntl(STDIN_FILENO, F_SETFL, O_NONBLOCK) == 0);
            if (wait_fd_or_stop(STDIN_FILENO, lifetime_fd, -1) != W_READY) {
                fprintf(stderr, "supervision lost before connection\n");
                _Exit(4);
            }
        }
        client = accept(STDIN_FILENO, (struct sockaddr *)&peer, &size);
        assert(client >= 0 && peer.sin_addr.s_addr == htonl(INADDR_LOOPBACK));
        assert(ntohs(peer.sin_port) == atoi(getenv(recovery ? "N3_SECOND" : "N3_FIRST")));
        output_index = 0;
        if (serve_client(ctx, client, lifetime_fd, t0)) {
            fprintf(stderr, "supervision lost, release unconfirmed\n");
            _Exit(4);
        }
        if (lifetime_fd >= 0) close(lifetime_fd);
        if (burst_test()) {
            close(g_sig_pipe[0]);
            close(g_sig_pipe[1]);
            release_burst();
        }
        if (single_test()) {
            if (!ctx->st_submitted) {
                fprintf(stderr, "no complete picture submitted\n");
                _Exit(5);
            }
            // EOF or extra data ends the hold early. Never wait for a sender to disconnect.
            struct pollfd peer_state = {.fd = client, .events = POLLIN};
            assert(poll(&peer_state, 1, 250) >= 0);
            close(g_sig_pipe[0]);
            close(g_sig_pipe[1]);
        }
        if (!copy_link_loss()) close(client);
        if (single_test()) {
            assert(ctx->st_submitted == 1 && ctx->st_pushed == 1 && !ctx->st_popped && !ctx->st_reclaimed);
            assert(sem_trywait(&available[0]) == -1 && errno == EAGAIN);
            assert(nv12_sum(ctx->frm_va[0]) == first_sums[0]);
            fprintf(stderr, "single NV12 checksum %u\n", first_sums[0]);
            void *original = ctx->frm_desc[0];
            if (callback_case >= COPY) replace_last_frame(original);
            else pixel_reader = start_reader(pending_pixels);
            int missing = callback_case == SINGLE_MISSING || callback_case == COPY_NO_SOURCE;
            // A local callback alone must never release the owner's descriptor.
            if (frame_owner >= 0 && !missing && callback_case != SINGLE_LOCAL_RETURN) owner_request("R\0", 2);
            return_batch_t batch = {missing ? 0 : 2, {original, original}};
            if (!dispatch_batch(batch, 0)) {
                assert(sem_trywait(&available[0]) == -1 && errno == EAGAIN);
                fprintf(stderr, "release unconfirmed: frame 0 still held\n");
                _Exit(4);
            }
        }
        if (release_test()) {
            release_plane();
            return;
        }
        int retained = single_test() && !last.pixels;
        // Slot zero stays unavailable through close when it holds the single original.
        for (int i = retained ? 1 : 0; i < 8; i++) assert(sem_wait(&available[i]) == 0);
        if (!recovery) {
            clean = ctx->st_submitted;
            assert(clean && ctx->st_decoded == clean && ctx->st_pushed == clean && ctx->st_popped == clean);
            assert(!ctx->st_errors && !ctx->st_gated && !ctx->st_dropped && !ctx->st_skipped && !ctx->st_idr_req);
            if (sample_pattern) {
                if (clean == 1) _Exit(5);  // EOF during the second picture.
                assert(clean == 2);
                return;
            }
            if (single_test() || burst_test()) {
                if (last.pixels) release_last_frame();
                confirm_plane_release();
                check_display_close(close_fault);
                if (retained) {
                    finish_reader(pixel_reader, callback_case == SINGLE_BLOCKED, release_deadline());
                    assert(sem_trywait(&available[0]) == -1 && errno == EAGAIN);
                }
                if (single_test()) return;
            }
            if (burst_test()) {
                // Overwrite every recycled decoder slot before checking the retained display memories.
                for (int i = 0; i < 8; i++) memset(ctx->frm_va[i], 0xa5, 3317760);
                for (int k = 0; k < BURST_FRAMES; k++) {
                    void **handle;
                    memcpy(&handle, copies[k].bytes + 0x20, sizeof handle);
                    assert(handle == &burst_pixels[k] && !copies[k].pending);
                    fprintf(stderr, "burst picture %d checksum %u\n", k + 1, nv12_sum(*handle));
                }
                return;
            }
            for (int i = 0; i < 8; i++) assert(sem_post(&available[i]) == 0);
        }
    }
    assert(refusals && ctx->st_errors == refusals && ctx->st_idr_req >= refusals && !ctx->st_dropped);
    if (automatic) {
        // Linux may deliver bytes already buffered when shutdown was called at frame 12.
        assert(clean >= 12 && attempts >= 3);
        if (refusal_interval) assert(!refused_at && ctx->st_gated <= 118 * refusals);
        else assert(ctx->st_gated < 118);
        assert(ctx->st_submitted == ctx->st_decoded && ctx->st_decoded == ctx->st_popped);
        log_stats(ctx, "recovered");
        // With a watchdog, stdout carries only frame returns.
        fprintf(watchdog ? stderr : stdout, "%lu %lu %lu\n", clean, ctx->st_decoded, ctx->st_gated);
    } else {
        const char *gop = getenv("N3_REPLAY_GOP");
        assert(ctx->st_gated == (gop ? strtoul(gop, NULL, 10) - 1 : 2));
        assert(attempts == 7 && ctx->st_submitted == clean + 6 && ctx->st_decoded == clean + 6);
        assert(ctx->st_pushed == clean + 5 && ctx->st_skipped == 1 && ctx->st_reclaimed == 2);
        assert(ctx->st_popped == clean + 3);
    }
}

static void close_stream(void)
{
    if (single_test() || burst_test()) assert(!display_opened && !plane_acquired);
    if (burst_test()) {
        int freed = free_burst_pixels();
        assert(freed == BURST_FRAMES && burst_used == (fail_at ? 0 : BURST_FRAMES));
    }
    if (fail_at) {
        // prepare_stream opened the stop pipe, but check_stream never ran.
        assert(close(g_sig_pipe[0]) == 0);
        assert(close(g_sig_pipe[1]) == 0);
        return;
    }
    assert(!last.held);
    free(last.pixels);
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
