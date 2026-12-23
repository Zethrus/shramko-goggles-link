// SPDX-License-Identifier: AGPL-3.0-or-later
// Run the pinned receiver's decisions with stand-ins for the Android loader and display.
#define main n3_device_main
#define dlopen test_open
#define dlsym test_symbol
#define dlerror test_error
#define socket test_socket
#define fork test_fork
#include "n3_video0_rx.c"
#undef main
#include <assert.h>

// Startup failures must exit before listening or spawning the UI restore helper.
int test_socket(int domain, int type, int protocol) { abort(); }
pid_t test_fork(void) { abort(); }

static const char *missing = "";
static int initialized, init_result;

void *test_open(const char *name, int flags)
{
    assert(!strcmp(name, "libduml_hal.so") || !strcmp(name, "libduml_vcodec.so"));
    return !strcmp(name, missing) ? NULL : (void *)name;
}

char *test_error(void) { return "absent in test"; }

static int initialize(duss_hal_dev_desc_t *devs)
{
    assert(!strcmp(devs[0].name, "/dev/vdec0") && devs[0].attach);
    assert(!strcmp(devs[1].name, "/dev/ion0") && devs[1].attach);
    assert(!strcmp(devs[2].name, "/dev/dji_display") && devs[2].attach);
    assert(!devs[3].name);
    initialized++;
    return init_result;
}

static int fail_device_open(const char *name, void *config, void **out)
{
    assert(!strcmp(name, "/dev/ion0"));
    return -1;
}

void *test_symbol(void *lib, const char *name)
{
    assert(!strcmp(lib, strstr(name, "vdec") ? "libduml_vcodec.so" : "libduml_hal.so"));
    if (!strcmp(name, missing)) return NULL;
    if (!strcmp(name, "duss_hal_initialize")) return initialize;
    if (!strcmp(name, "duss_hal_device_open")) return fail_device_open;
    return lib; // Other symbols are checked for presence only.
}

static void check_loader(void)
{
    const char *required[] = {
        "libduml_hal.so", "libduml_vcodec.so",
        "duss_hal_initialize", "duss_hal_device_open", "duss_hal_device_start",
        "duss_hal_mem_alloc", "duss_hal_mem_map", "duss_hal_attach_ion_mem",
        "duss_hal_attach_disp", "duss_hal_display_open", "duss_hal_display_aquire_plane",
        "duss_hal_display_plane_blending_set", "duss_hal_display_register_frame_cycle_callback",
        "duss_hal_display_push_frame", "duss_hal_attach_vdec", "duss_hal_vdec_decstrm",
    };
    rx_ctx_t ctx = {0};
    for (size_t i = 0; i < sizeof(required) / sizeof(*required); i++) {
        missing = required[i];
        assert(load_hal(&ctx) != 0 && initialized == 0);
    }
    missing = "";
    init_result = -1;
    assert(load_hal(&ctx) != 0 && initialized == 1);
    init_result = 0;
    assert(load_hal(&ctx) == 0 && initialized == 2);
    missing = "duss_hal_detach_ion_mem";
    assert(load_hal(&ctx) == 0 && !ctx.sym.detach_ion);
    missing = "duss_hal_detach_disp";
    assert(load_hal(&ctx) == 0 && !ctx.sym.detach_disp);
    missing = "duss_hal_detach_vdec";
    assert(load_hal(&ctx) == 0 && !ctx.sym.detach_vdec);
}

static void check_deadlines(void)
{
    v0_sess_t s;
    int wait;
    v0_sess_init(&s, 0, ACCEPT_WAIT_MS);
    assert(v0_sess_next(&s, 0, 0, 0, 1, POLL_CAP_MS, &wait) == V0_ACT_ACCEPT_WAIT && wait == 500);
    assert(v0_sess_next(&s, 60000000, 0, 0, 1, POLL_CAP_MS, &wait) == V0_ACT_RESTORE_EXIT);

    v0_sess_init(&s, 0, ACCEPT_WAIT_MS);
    v0_sess_on_accept(&s);
    v0_sess_on_client_gone(&s, 1000000, GRACE_MS_DEFAULT);
    assert(v0_sess_next(&s, 3999999, 0, 0, 1, POLL_CAP_MS, &wait) == V0_ACT_ACCEPT_WAIT && wait == 1);
    v0_sess_on_accept(&s);
    assert(s.reconnects == 1 && s.sessions == 2);
    v0_sess_on_client_gone(&s, 5000000, GRACE_MS_DEFAULT);
    assert(v0_sess_next(&s, 5000000, 1, 1, 1, POLL_CAP_MS, &wait) == V0_ACT_EXIT_NO_RESTORE);
    assert(v0_sess_next(&s, 7999999, 0, 0, 1, POLL_CAP_MS, &wait) == V0_ACT_ACCEPT_WAIT);
    assert(v0_sess_next(&s, 8000000, 0, 0, 1, POLL_CAP_MS, &wait) == V0_ACT_RESTORE_EXIT);
}

static int push(void *inst, int8_t plane, void *desc)
{
    rx_ctx_t *ctx = inst;
    const int expected[] = {0, 1, 2, 4, 5};
    assert(ctx->st_pushed < 5 && desc == ctx->frm_desc[expected[ctx->st_pushed]]);
    return desc == ctx->frm_desc[5] ? -1 : 0;
}

static void check_slow_display(void)
{
    rx_ctx_t ctx = {
        .held_mtx = PTHREAD_MUTEX_INITIALIZER, .present_mtx = PTHREAD_MUTEX_INITIALIZER,
        .ret_mtx = PTHREAD_MUTEX_INITIALIZER, .ret_cv = PTHREAD_COND_INITIALIZER,
        .nframes = 6, .max_queued = 3, .sym.disp_push = push, .disp_inst = &ctx,
    };
    uint32_t frames[6][FRM_DESC_SZ / sizeof(uint32_t)] = {0};
    v0_mbox_init(&ctx.mbox);
    for (int i = 0; i < ctx.nframes; i++) {
        ctx.frm_desc[i] = frames[i];
        PUT_U32(frames[i], 0x50, 1);
        PUT_U32(frames[i], 0x6c, 1);
    }
    for (int i = 0; i < 5; i++) cb_frame_full(&ctx, frames[i]);
    assert(ctx.st_pushed == 3 && ctx.st_skipped == 1 && ctx.ret_count == 1);

    // A late duplicate must not recycle a frame twice. Drain manually instead of starting a worker.
    on_disp_pop(NULL, 0, frames[1], &ctx);
    on_disp_pop(NULL, 0, frames[1], &ctx);
    assert(ctx.st_popped == 1 && ctx.st_reclaimed == 1 && ctx.drain_pending);
    present_frame(&ctx, -1);
    assert(ctx.st_pushed == 4);
    cb_frame_full(&ctx, frames[5]);
    assert(ctx.st_errors == 1 && ctx.st_pushed == 4);
    on_disp_pop(NULL, 0, frames[2], &ctx);
    on_disp_pop(NULL, 0, frames[4], &ctx);
    assert(ctx.ret_count == ctx.nframes);
    unsigned returned = 0;
    for (int i = 0; i < ctx.ret_count; i++) returned |= 1u << ctx.ret_q[i];
    assert(returned == (1u << ctx.nframes) - 1);
}

static int accept_frame(void *inst, int8_t plane, void *desc)
{
    assert(inst && plane == 4 && desc);
    return 0;
}

static int pop_then_fail(void *inst, int8_t plane, void *desc)
{
    on_disp_pop(inst, plane, desc, inst);
    return -1;
}

static void check_inline_pop_then_error(void)
{
    rx_ctx_t ctx = {
        .held_mtx = PTHREAD_MUTEX_INITIALIZER, .present_mtx = PTHREAD_MUTEX_INITIALIZER,
        .ret_mtx = PTHREAD_MUTEX_INITIALIZER, .ret_cv = PTHREAD_COND_INITIALIZER,
        .nframes = 2, .max_queued = 3, .sym.disp_push = pop_then_fail, .disp_inst = &ctx, .plane = 4,
    };
    uint32_t frame[FRM_DESC_SZ / sizeof(uint32_t)] = {0};
    ctx.frm_desc[1] = frame;
    v0_mbox_init(&ctx.mbox);
    present_frame(&ctx, 1);
    // Pinned behavior if a callback precedes a push error. Never drain these into a decoder.
    assert(ctx.st_popped == 1 && ctx.st_errors == 1 && !ctx.st_pushed);
    assert(ctx.ret_count == 2 && ctx.ret_q[0] == 1 && ctx.ret_q[1] == 1);
}

// Characterize the pinned receiver's FIFO assumption. The 0600 callback has no submission ID.
static void check_delayed_pop(int after_reuse)
{
    rx_ctx_t ctx = {
        .held_mtx = PTHREAD_MUTEX_INITIALIZER, .present_mtx = PTHREAD_MUTEX_INITIALIZER,
        .ret_mtx = PTHREAD_MUTEX_INITIALIZER, .ret_cv = PTHREAD_COND_INITIALIZER,
        .nframes = 2, .max_queued = 3, .sym.disp_push = accept_frame, .disp_inst = &ctx, .plane = 4,
    };
    uint32_t frames[2][FRM_DESC_SZ / sizeof(uint32_t)] = {0};
    v0_mbox_init(&ctx.mbox);
    for (int i = 0; i < 2; i++) {
        ctx.frm_desc[i] = frames[i];
        PUT_U32(frames[i], 0x50, 2048 * 1080);
        PUT_U32(frames[i], 0x6c, 2048 * 540);
        cb_frame_full(&ctx, frames[i]);
    }
    // B completes before A. The receiver also returns A without seeing its callback.
    assert(ctx.st_pushed == 2 && !ctx.ret_count);
    on_disp_pop(&ctx, 4, frames[1], &ctx);
    assert(ctx.st_reclaimed == 1 && ctx.ret_count == 2 && ctx.ret_q[0] == 1 && ctx.ret_q[1] == 0);
    ctx.ret_head = ctx.ret_tail; // Simulate the worker returning both descriptors.
    ctx.ret_count = ctx.drain_pending = 0;
    if (!after_reuse) on_disp_pop(&ctx, 4, frames[0], &ctx);
    assert(!ctx.ret_count);
    cb_frame_full(&ctx, frames[0]);
    assert(ctx.st_pushed == 3 && !ctx.ret_count);
    if (after_reuse) on_disp_pop(&ctx, 4, frames[0], &ctx);
    // Known limitation: a late callback after reuse releases the newer A prematurely.
    assert(ctx.ret_count == after_reuse && ctx.st_popped == 1u + after_reuse);
}

int main(int argc, char **argv)
{
    if (argc == 2) {
        if (!strcmp(argv[1], "loader")) missing = "libduml_hal.so";
        else assert(!strcmp(argv[1], "pipeline"));
        return n3_device_main(1, argv);
    }
    check_loader();
    check_deadlines();
    check_slow_display();
    check_inline_pop_then_error();
    check_delayed_pop(0);
    check_delayed_pop(1);
    return 0;
}
