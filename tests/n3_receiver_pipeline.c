// SPDX-License-Identifier: AGPL-3.0-or-later
// Exercise the pinned 1080p startup code with host memory and simulated DJI devices.
#define _GNU_SOURCE
#include <assert.h>
#include <pthread.h>
#include <stddef.h>
#include <stdlib.h>
#include <sys/mman.h>

static int step, fail_at, pause_after = -1;
static int fail(void);
static void *test_calloc(size_t count, size_t size);

#ifdef N3_TEST_HEVC
#include "v0_link.h"
// Only the loopback executable substitutes the classifier for the generated HEVC profile.
static int hevc_kind(const uint8_t *au, size_t len)
{
    int next = 32;
    for (size_t i = 0; i + 5 < len; i++) {
        if (au[i] || au[i + 1] || au[i + 2] != 1) continue;
        assert(!(au[i + 3] & 0x81) && au[i + 4] == 1);
        int type = au[i + 3] >> 1;
        if (type == 35 || type == 39) continue; // AUD or prefix SEI
        if (type >= 32 && type <= 34) {
            assert(type == next);
            next++;
            continue;
        }
        assert(au[i + 5] & 0x80); // first slice
        if (type == 19 || type == 20) {
            assert(next == 35);
            return V0_AU_IDR;
        }
        assert(next == 32 && type <= 1);
        return V0_AU_NONIDR;
    }
    abort();
}
#define v0_au_kind hevc_kind
#endif

#define main n3_device_main
#define calloc test_calloc
#define dlopen test_open
#define dlsym test_symbol
#define socket test_socket
#define fork test_fork
#define pthread_create(...) (fail() ? EAGAIN : pthread_create(__VA_ARGS__))
#include "n3_video0_rx.c"
#undef pthread_create
#undef fork
#undef socket
#undef dlsym
#undef dlopen
#undef calloc
#undef main

static void startup_boundary(void)
{
    if (step != pause_after) return;
    fprintf(stderr, "paused after startup step %d\n", step);
    raise(SIGSTOP);
    abort();  // A paused test receiver must never continue into playback.
}

static int fail(void)
{
    startup_boundary();
    return ++step == fail_at;
}

_Static_assert(sizeof(duss_vdec_open_cfg_t) == 80 && sizeof(duss_vdec_start_cfg_t) == 48,
               "expected the 64-bit decoder configuration");
_Static_assert(sizeof(duss_hal_dev_desc_t) == 32 && sizeof(duss_vdec_pool_t) == 24 &&
               sizeof(duss_disp_blend_t) == 24, "unexpected device, pool or blend layout");
// The simulated library shares these declarations with the receiver, so field swaps can pass both sides.
_Static_assert(offsetof(duss_hal_dev_desc_t, attach) == 8 && offsetof(duss_hal_dev_desc_t, detach) == 16,
               "unexpected device callbacks");
_Static_assert(offsetof(duss_vdec_open_cfg_t, strm_empty_cb) == 8 &&
               offsetof(duss_vdec_open_cfg_t, frame_full_cb) == 24 &&
               offsetof(duss_vdec_open_cfg_t, user) == 40, "unexpected decoder callbacks");
_Static_assert(offsetof(duss_vdec_start_cfg_t, pool) == 16 && offsetof(duss_vdec_start_cfg_t, no_reorder) == 40 &&
               sizeof(((duss_vdec_start_cfg_t *)0)->no_reorder) == 1 &&
               offsetof(duss_vdec_start_cfg_t, stride_align) == 32 &&
               offsetof(duss_vdec_pool_t, frames) == 0 && offsetof(duss_vdec_pool_t, strms) == 8 &&
               offsetof(duss_vdec_pool_t, nframes) == 16 && offsetof(duss_vdec_pool_t, nstrm) == 20,
               "unexpected decoder buffer layout");
_Static_assert(offsetof(duss_disp_blend_t, hoffset) == 16 && offsetof(duss_disp_blend_t, voffset) == 20,
               "unexpected display offsets");
_Static_assert(STRM_DESC_SZ == 456 && FRM_DESC_SZ == 816, "unexpected descriptor sizes");

static rx_ctx_t *ctx;
static int display_opened, plane_acquired;
enum { POOL_SLOTS = 16 };
static void *blocks[POOL_SLOTS];
static void *shared_frame;
static int pool_reserved, allocated, submitted;
static size_t pool_bytes;

static size_t pool_block_size(int slot)
{
    return slot < 8 ? 1048576 : 3346432;
}

static int free_buffers(void **buffers, int count)
{
    int freed = 0;
    for (int i = 0; i < count; i++) {
        if (!buffers[i]) continue;
        if (buffers[i] == shared_frame) {
            assert(buffers == blocks && i == 8);
            assert(munmap(shared_frame, pool_block_size(i)) == 0);
            shared_frame = NULL;
        } else {
            free(buffers[i]);
        }
        buffers[i] = NULL;
        freed++;
    }
    return freed;
}

static void *test_calloc(size_t count, size_t size)
{
    if (ctx) return fail() ? NULL : calloc(count, size);
    // The real entry point allocates the context before the 66 pipeline steps.
    assert(count == 1 && size == sizeof(*ctx));
    ctx = calloc(count, size);
    return ctx;
}

static int dev_open(const char *name, void *config, void **out)
{
    if (!strcmp(name, "/dev/vdec0")) {
        // Build the expected bytes independently of the receiver's packed types.
        uint32_t expected[20] = {0, 1};
        void *callbacks[] = {cb_strm_empty, cb_frame_start, cb_frame_full, cb_vdec_error, ctx, ctx, ctx, ctx};
        memcpy(expected + 2, callbacks, sizeof callbacks);
        assert(allocated == POOL_SLOTS && !memcmp(config, expected, sizeof expected));
        for (int i = 0; i < 8; i++)
            assert(ctx->strm_va[i] == blocks[i] && ctx->frm_va[i] == blocks[i + 8]);
    } else {
        assert(!strcmp(name, "/dev/ion0") || !strcmp(name, "/dev/dji_display"));
    }
    if (fail()) return -1;
    *out = (void *)name;
    return 0;
}

static int dev_start(void *dev, void *config)
{
    if (!strcmp(dev, "/dev/ion0")) return fail();
    assert(!strcmp(dev, "/dev/vdec0"));
    duss_vdec_pool_t *pool = &ctx->pool;
    uint32_t expected[12] = {[8] = 256};
    memcpy(expected + 4, &pool, sizeof pool);
    ((uint8_t *)expected)[40] = 1;  // no_reorder
    assert(!memcmp(config, expected, sizeof expected));
    assert(pool->frames == ctx->frm_desc && pool->strms == ctx->strm_desc);
    assert(pool->nstrm == 8 && pool->nframes == 8);
    assert(pool_bytes == 35160064);
    for (int i = 0; i < 8; i++) {
        void *s = pool->strms[i], *f = pool->frames[i];
        assert(*(void **)((uint8_t *)s + 0x20) == &blocks[i]);
        assert(*(void **)((uint8_t *)f + 0x20) == &blocks[i + 8]);
        assert(GET_U32(s, 0x30) == 1920 && GET_U32(s, 0x34) == 1080);
        assert(GET_U32(f, 0x28) == 2 && GET_U32(f, 0xb0) == 2);
        assert(GET_U32(f, 0x38) == 1920 && GET_U32(f, 0x3c) == 1080);
        assert(GET_U32(f, 0x40) == 2048 && GET_U32(f, 0x5c) == 2048);
        assert(GET_U32(f, 0x4c) == 1080 && GET_U32(f, 0x68) == 540);
        // Match test_vdec's plane extent calculation, independent of the C declarations.
        size_t uv = (size_t)GET_U32(f, 0x40) * GET_U32(f, 0x4c);
        assert(!GET_U32(f, 0x44) && GET_U32(f, 0x60) == uv);
        size_t end = uv + (size_t)GET_U32(f, 0x5c) * GET_U32(f, 0x68);
        assert(end == 3317760 && end <= 3346432);
    }
    return fail();
}

static int disp_open(void *dev, void **out, uint32_t vop)
{
    assert(!strcmp(dev, "/dev/dji_display") && vop == 0);
    *out = dev;  // A failed open can leave a non-null output in this mock.
    if (fail()) return -1;
    display_opened = 1;
    return 0;
}

static int acquire(void *dev, uint32_t mode, int8_t *plane)
{
    assert(display_opened && dev == ctx->disp_inst && mode == 6 && *plane == 4);
    if (fail()) return -1;
    plane_acquired = 1;
    return 0;
}

static void confirm_plane_release(void)
{
    assert(display_opened && plane_acquired && ctx->plane == 4);
    assert(ctx->st_pushed == ctx->st_popped);
    plane_acquired = 0;
    fprintf(stderr, "mock plane 4 released\n");
}

// A non-final close leaves the instance intact. The 0600 HAL hides the driver close result.
enum close_result { FINAL_CLOSE, CLOSE_ERROR, CLOSE_SHARED, CLOSE_UNVERIFIED };
static void check_display_close(enum close_result result)
{
    assert(display_opened && !plane_acquired && ctx->disp_inst);
    int status = result == CLOSE_ERROR ? -1 : 0;
    if (!status && result != CLOSE_SHARED) ctx->disp_inst = NULL;
    int driver_confirmed = result == FINAL_CLOSE;
    fprintf(stderr, "mock close status %d, instance %s, driver %d\n",
            status, ctx->disp_inst ? "retained" : "cleared", driver_confirmed);
    if (status || ctx->disp_inst || !driver_confirmed) {
        fprintf(stderr, "release unconfirmed: %s\n", status ? "display close failed" :
                ctx->disp_inst ? "shared display still open" : "driver close unconfirmed");
        _Exit(4);
    }
    display_opened = 0;
}

static int blend(void *dev, int8_t plane, duss_disp_blend_t *b)
{
    const uint8_t expected[24] = {1, 1, [4] = 255};
    assert(dev == ctx->disp_inst && plane == 4 && !memcmp(b, expected, sizeof expected));
    return fail();
}

static int register_pop(void *dev, int8_t plane, void *cb, void *user)
{
    assert(dev == ctx->disp_inst && plane == 4 && cb == on_disp_pop && user == ctx);
    return fail();
}

static int allocate(void *dev, void **handle, size_t bytes, uint32_t alignment, uint32_t heap_id, uint32_t flags)
{
    assert(!strcmp(dev, "/dev/ion0") && alignment == 0x80 && !heap_id && !flags);
    assert(allocated < POOL_SLOTS && bytes == pool_block_size(allocated));
    if (fail()) return -1;
    if (!pool_reserved) blocks[allocated] = allocated == 8 && shared_frame ? shared_frame : malloc(bytes);
    assert(blocks[allocated]);
    pool_bytes += bytes;
    *handle = &blocks[allocated++];
    return 0;
}

static int map(void *handle, void **address)
{
    assert(handle == &blocks[allocated - 1]);
    if (fail()) return -1;
    *address = *(void **)handle;
    return 0;
}

static int submit(void *dev, void *req[2])
{
    assert(dev == ctx->vdec && !req[1]);
    // Eight initial output buffers, then one recycled by the receiver's worker.
    assert(submitted <= 8 && req[0] == ctx->frm_desc[submitted % 8]);
    int rc = submitted < 8 ? fail() : 0;
    submitted++;
    return rc;
}

// Run the receiver entry point, but never open a library, listen or launch a shell.
void *test_open(const char *name, int flags) { return (void *)name; }
static int initialize(duss_hal_dev_desc_t *devs) { return 0; }

void *test_symbol(void *lib, const char *name)
{
    if (!strcmp(name, "duss_hal_initialize")) return initialize;
    if (!strcmp(name, "duss_hal_device_open")) return dev_open;
    if (!strcmp(name, "duss_hal_device_start")) return dev_start;
    if (!strcmp(name, "duss_hal_display_open")) return disp_open;
    if (!strcmp(name, "duss_hal_display_aquire_plane")) return acquire;
    if (!strcmp(name, "duss_hal_display_plane_blending_set")) return blend;
    if (!strcmp(name, "duss_hal_display_register_frame_cycle_callback")) return register_pop;
    if (!strcmp(name, "duss_hal_mem_alloc")) return allocate;
    if (!strcmp(name, "duss_hal_mem_map")) return map;
    if (!strcmp(name, "duss_hal_vdec_decstrm")) return submit;
    return lib; // The remaining names are checked but never called during initialization.
}

int test_socket(int domain, int type, int protocol)
{
    assert(step == 66 && submitted == 8);
    fprintf(stderr, "test: socket failed\n");
    errno = EMFILE;
    return -1;
}

pid_t test_fork(void)
{
    fprintf(stderr, "test: restore fork failed\n");
    errno = EAGAIN;
    return -1;
}

static void check_buffers(void)
{
    for (int i = 0; i < 8; i++) {
        assert(acquire_strm_buf(ctx, 0) == i);
        memset(ctx->strm_va[i], i, 1048576);
        memset(ctx->frm_va[i], i + 8, 3346432);
    }
    assert(acquire_strm_buf(ctx, 0) == -2);
    cb_strm_empty(ctx, ctx->strm_desc[3]);
    assert(acquire_strm_buf(ctx, 0) == 3);
    for (int i = 0; i < 8; i++) {
        assert(((uint8_t *)ctx->strm_va[i])[1048575] == i);
        assert(((uint8_t *)ctx->frm_va[i])[3346431] == i + 8);
        cb_strm_empty(ctx, ctx->strm_desc[i]);
    }
}

#ifdef N3_TEST_STREAM
#include "n3_receiver_stream.h"
#endif

static void run(int fault)
{
    rx_ctx_t c = {
        .width = 1920, .height = 1080, .nframes = 8, .max_queued = 3,
        .strm_mtx = PTHREAD_MUTEX_INITIALIZER, .strm_cv = PTHREAD_COND_INITIALIZER,
        .ret_mtx = PTHREAD_MUTEX_INITIALIZER, .ret_cv = PTHREAD_COND_INITIALIZER,
        .sym = {.dev_open = dev_open, .dev_start = dev_start, .disp_open = disp_open,
                .disp_acquire = acquire, .disp_blend = blend, .disp_reg_cb = register_pop,
                .mem_alloc = allocate, .mem_map = map, .vdec_decstrm = submit},
    };
    ctx = &c;
    fail_at = fault;
    step = pool_reserved = allocated = submitted = g_stop = 0;
    display_opened = plane_acquired = 0;
    pool_bytes = 0;
#ifdef N3_TEST_STREAM
    prepare_stream();
#endif
    int rc = init_pipeline(&c);
    startup_boundary();  // No further startup call follows the last prime.
    // Priming begins only after thread creation succeeds, even if the first prime fails.
    int worker_started = submitted > 0;
    if (fail_at) {
        assert(rc != 0 && step == fail_at);
    } else {
        assert(rc == 0 && step == 66 && submitted == 8);
        check_buffers();
#ifdef N3_TEST_STREAM
        check_stream();
#else
        // An empty frame goes straight back to the decoder without display submission.
        PUT_U32(c.frm_desc[0], 0x50, 0);
        cb_frame_full(&c, c.frm_desc[0]);
#endif
    }

    if (worker_started) {
        pthread_mutex_lock(&c.ret_mtx);
        g_stop = 1;
        pthread_cond_signal(&c.ret_cv);
        pthread_mutex_unlock(&c.ret_mtx);
        assert(pthread_join(c.ret_thr, NULL) == 0);
    }
    if (fail_at) {
        assert(!c.st_pushed && !c.st_submitted);
        assert(display_opened == (step > 4) && plane_acquired == (step > 5));
        if (plane_acquired) confirm_plane_release();
        if (display_opened) check_display_close(FINAL_CLOSE);
    }
#ifdef N3_TEST_STREAM
    assert(!c.ret_count);
    close_stream();
    if (!fail_at) {
        assert(submitted == 8);
        pthread_mutex_destroy(&c.present_mtx);
        pthread_mutex_destroy(&c.held_mtx);
    }
#else
    if (!fault) assert(submitted == 9 && c.ret_count == 0);
#endif
    pthread_cond_destroy(&c.strm_cv);
    pthread_mutex_destroy(&c.strm_mtx);
    pthread_cond_destroy(&c.ret_cv);
    pthread_mutex_destroy(&c.ret_mtx);
    int freed = free_buffers(blocks, POOL_SLOTS);
    assert(freed == (pool_reserved ? POOL_SLOTS : allocated));
    int descriptors = free_buffers(c.strm_desc, 8) + free_buffers(c.frm_desc, 8);
    assert(descriptors <= allocated);
#ifdef N3_TEST_STREAM
    if (fail_at) {
        assert(pool_reserved && !c.st_submitted && !c.st_pushed);
        fprintf(stderr, "burst startup failed at step %d, joined %d, freed %d buffers and %d descriptors\n",
                step, worker_started, freed + BURST_FRAMES, descriptors);
        exit(3);
    }
#endif
}

int main(int argc, char **argv)
{
    if (argc == 2) {
        if (!strcmp(argv[1], "--smoke-test") || !strcmp(argv[1], "--no-restore-ui"))
            return n3_device_main(argc, argv);
        assert(parse_int_range(argv[1], 0, 66, &fail_at) == 0);
        return n3_device_main(1, argv);
    }
    run(0);
#ifndef N3_TEST_STREAM
    for (int i = 1; i <= 66; i++) run(i);
#endif
    return 0;
}
