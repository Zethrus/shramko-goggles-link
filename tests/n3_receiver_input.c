// SPDX-License-Identifier: AGPL-3.0-or-later
// Run the pinned receiver's socket reader without entering its device startup code.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <unistd.h>

// Use only the ephemeral loopback socket supplied by pytest, never the wildcard address.
static int bind_local(int fd)
{
    struct sockaddr_in addr = {0};
    socklen_t size = sizeof addr;
    if (getsockname(STDIN_FILENO, (struct sockaddr *)&addr, &size) ||
        addr.sin_family != AF_INET || addr.sin_addr.s_addr != htonl(INADDR_LOOPBACK) ||
        !addr.sin_port || dup2(STDIN_FILENO, fd) < 0) return -1;
    return close(STDIN_FILENO);
}

#define bind(fd, addr, size) bind_local(fd)
#define main n3_device_main
#include "n3_video0_rx.c"
#undef main
#undef bind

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

int main(int argc, char **argv)
{
    static uint8_t data[MAX_AU_BYTES];
    rx_ctx_t ctx = {
        .strm_mtx = PTHREAD_MUTEX_INITIALIZER, .strm_cv = PTHREAD_COND_INITIALIZER,
        .strm_va = {data}, .sym.vdec_decstrm = capture_input,
    };
    ctx.strm_desc[0] = calloc(1, STRM_DESC_SZ);
    if (!ctx.strm_desc[0]) return 1;
    ctx.vdec = &ctx;
    if (argc == 2 && !strcmp(argv[1], "server")) {
        struct sigaction sa = {.sa_handler = on_sig};
        sigemptyset(&sa.sa_mask);
        if (pipe(g_sig_pipe) || sigaction(SIGTERM, &sa, NULL)) return 1;
        int restore = serve_tcp(&ctx, 0, GRACE_MS_DEFAULT, 1);
        fprintf(stderr, "restore requested=%d\n", restore);
        free(ctx.strm_desc[0]);
        return fflush(stdout) != 0 || ctx.strm_busy[0] || ctx.st_errors || ctx.st_dropped;
    }
    serve_client(&ctx, STDIN_FILENO, -1, now_us());
    free(ctx.strm_desc[0]);
    return fflush(stdout) != 0 || (!ctx.st_submitted && !ctx.st_gated) || ctx.st_errors || ctx.st_dropped;
}
