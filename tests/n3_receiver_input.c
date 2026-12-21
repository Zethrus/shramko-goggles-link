// SPDX-License-Identifier: AGPL-3.0-or-later
// Run the pinned receiver's socket reader without entering its device startup code.
#define main n3_device_main
#include "n3_video0_rx.c"
#undef main

static int capture_input(void *user, void *req[2])
{
    rx_ctx_t *ctx = user;
    uint32_t len = GET_U32(req[1], 0x40);
    // Synchronous completion means only the first buffer can be in use.
    if (req[1] != ctx->strm_desc[0] || !len || len > MAX_AU_BYTES ||
        fwrite(ctx->strm_va[0], 1, len, stdout) != len)
        exit(1);
    return cb_strm_empty(ctx, req[1]);
}

int main(void)
{
    static uint8_t data[MAX_AU_BYTES];
    rx_ctx_t ctx = {
        .strm_mtx = PTHREAD_MUTEX_INITIALIZER, .strm_cv = PTHREAD_COND_INITIALIZER,
        .strm_va = {data}, .sym.vdec_decstrm = capture_input,
    };
    ctx.strm_desc[0] = calloc(1, STRM_DESC_SZ);
    if (!ctx.strm_desc[0]) return 1;
    ctx.vdec = &ctx;
    serve_client(&ctx, STDIN_FILENO, -1, now_us());
    free(ctx.strm_desc[0]);
    return fflush(stdout) != 0 || (!ctx.st_submitted && !ctx.st_gated) || ctx.st_errors || ctx.st_dropped;
}
