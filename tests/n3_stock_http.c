// SPDX-License-Identifier: AGPL-3.0-or-later
// ARM64 test client for the pinned 0600 FFmpeg library, inside a private network namespace.
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#ifdef NDEBUG
#error This test requires assertions
#endif

#define AVERROR_EOF (-0x20464f45)
enum { AV_CODEC_ID_H264 = 27, AV_CODEC_ID_HEVC = 173 };

// Prefixes of library-allocated objects from the pinned FFmpeg 4.2.2 public ABI.
typedef struct AVPacket {
    void *buf;
    int64_t pts, dts;
    uint8_t *data;
    int size, stream_index;
} AVPacket;

typedef struct AVFormatContext AVFormatContext;
typedef struct AVCodec AVCodec;
typedef struct AVInputFormat AVInputFormat;
typedef struct AVDictionary AVDictionary;
extern AVCodec *avcodec_find_decoder_by_name(const char *);
extern AVCodec *avcodec_find_decoder(int);
extern unsigned avformat_version(void);
extern unsigned avcodec_version(void);
extern int avformat_network_init(void);
extern int avformat_network_deinit(void);
extern int avformat_open_input(AVFormatContext **, const char *, AVInputFormat *, AVDictionary **);
extern int avformat_find_stream_info(AVFormatContext *, AVDictionary **);
extern int av_find_best_stream(AVFormatContext *, int, int, int, AVCodec **, int);
extern int av_read_frame(AVFormatContext *, AVPacket *);
extern AVPacket *av_packet_alloc(void);
extern void av_packet_free(AVPacket **);
extern void av_packet_unref(AVPacket *);
extern void avformat_close_input(AVFormatContext **);

typedef struct AVFrame {
    uint8_t *data[8];
    int linesize[8];
    uint8_t **extended_data;
    int width, height, nb_samples, format;
} AVFrame;
typedef struct AVCodecContext AVCodecContext;
extern AVCodecContext *avcodec_alloc_context3(const AVCodec *);
extern int avcodec_open2(AVCodecContext *, const AVCodec *, AVDictionary **);
extern int avcodec_send_packet(AVCodecContext *, const AVPacket *);
extern int avcodec_receive_frame(AVCodecContext *, AVFrame *);
extern void avcodec_free_context(AVCodecContext **);
extern AVFrame *av_frame_alloc(void);
extern void av_frame_free(AVFrame **);
extern void av_frame_unref(AVFrame *);
extern const char *av_get_pix_fmt_name(int);
extern void *av_sha_alloc(void);
extern int av_sha_init(void *, int);
extern void av_sha_update(void *, const uint8_t *, unsigned int);
extern void av_sha_final(void *, uint8_t *);
extern void av_free(void *);

static void hash_picture(const AVFrame *frame)
{
    assert(frame->width == 1920 && frame->height == 1080);
    const char *format = av_get_pix_fmt_name(frame->format);
    assert(format && !strcmp(format, "yuv420p"));
    void *hash = av_sha_alloc();
    uint8_t digest[32];
    assert(hash && av_sha_init(hash, 256) == 0);
    for (int plane = 0; plane < 3; ++plane) {
        int scale = plane ? 2 : 1;
        assert(frame->data[plane] && frame->linesize[plane] >= frame->width / scale);
        for (int y = 0; y < frame->height / scale; ++y)
            av_sha_update(hash, frame->data[plane] + y * frame->linesize[plane], frame->width / scale);
    }
    av_sha_final(hash, digest);
    av_free(hash);
    for (size_t i = 0; i < sizeof(digest); i++) printf("%02x", digest[i]);
    puts("");
    assert(fflush(stdout) == 0);
}

static void decode(AVCodecContext *decoder, AVFrame *frame, AVPacket *packet)
{
    assert(avcodec_send_packet(decoder, packet) == 0);
    int rc;
    while ((rc = avcodec_receive_frame(decoder, frame)) == 0) {
        hash_picture(frame);
        av_frame_unref(frame);
    }
    assert(rc == (packet ? -EAGAIN : AVERROR_EOF));
}

static int interrupt_response;

static void *serve(void *arg)
{
    int fd = accept(*(int *)arg, NULL, NULL);
    assert(fd >= 0);
    FILE *http = fdopen(dup(fd), "r");
    assert(http);
    char line[1024];
    assert(fgets(line, sizeof(line), http) && strncmp(line, "GET /video ", 11) == 0);
    do {
        assert(fgets(line, sizeof(line), http));
    } while (strcmp(line, "\r\n"));
    assert(fclose(http) == 0);
    http = fdopen(fd, "w");
    assert(http);
    fprintf(http, "HTTP/1.1 200 OK\r\nContent-Type: video/mp2t\r\n"
                  "Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n");
    assert(fflush(http) == 0);
    char block[32768];
    ssize_t n;
    while ((n = read(STDIN_FILENO, block, sizeof(block))) > 0) {
        fprintf(http, "%zx\r\n", (size_t)n);
        assert(fwrite(block, 1, n, http) == (size_t)n);
        fputs("\r\n", http);
        assert(fflush(http) == 0);
    }
    assert(n == 0);
    if (!interrupt_response) fputs("0\r\n\r\n", http);
    assert(fclose(http) == 0);
    return NULL;
}

int main(int argc, char **argv)
{
    interrupt_response = argc == 2 && !strcmp(argv[1], "--interrupt");
    assert(argc == 1 || interrupt_response);
    assert(getuid() != 0 && avformat_version() == 0x3a1d64 && avcodec_version() == 0x3a3664);
    const AVCodec *codec = avcodec_find_decoder_by_name("h264");
    assert(codec && avcodec_find_decoder(AV_CODEC_ID_H264) && avcodec_find_decoder_by_name("aac"));
    assert(!avcodec_find_decoder_by_name("hevc") && !avcodec_find_decoder(AV_CODEC_ID_HEVC));
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    socklen_t length = sizeof(addr);
    assert(bind(listener, (struct sockaddr *)&addr, length) == 0);
    assert(listen(listener, 1) == 0 && getsockname(listener, (struct sockaddr *)&addr, &length) == 0);
    char url[64];
    snprintf(url, sizeof(url), "http://127.0.0.1:%u/video", ntohs(addr.sin_port));
    pthread_t thread;
    assert(pthread_create(&thread, NULL, serve, &listener) == 0);
    assert(avformat_network_init() == 0);
    AVFormatContext *ctx = NULL;
    assert(avformat_open_input(&ctx, url, NULL, NULL) == 0);
    assert(avformat_find_stream_info(ctx, NULL) == 0);
    int video = av_find_best_stream(ctx, 0, -1, -1, NULL, 0);
    int audio = av_find_best_stream(ctx, 1, -1, -1, NULL, 0);
    assert(video >= 0);
    if (audio < 0) return 4;  // Require the same two tracks as the candidate stream.
    AVCodecContext *decoder = avcodec_alloc_context3(codec);
    AVFrame *frame = av_frame_alloc();
    assert(frame && decoder && avcodec_open2(decoder, codec, NULL) == 0);
    AVPacket *packet = av_packet_alloc();
    assert(packet);
    int rc, count = 0, sound = 0;
    while ((rc = av_read_frame(ctx, packet)) >= 0) {
        assert(packet->size > 0);
        if (packet->stream_index == video) {
            decode(decoder, frame, packet);
            count++;
        } else if (packet->stream_index == audio) sound++;
        av_packet_unref(packet);
    }
    assert(rc == AVERROR_EOF && count && sound);
    decode(decoder, frame, NULL);
    av_frame_free(&frame);
    avcodec_free_context(&decoder);
    av_packet_free(&packet);
    avformat_close_input(&ctx);
    assert(avformat_network_deinit() == 0);
    assert(pthread_join(thread, NULL) == 0);
    close(listener);
    fprintf(stderr, "video packets=%d audio packets=%d\n", count, sound);
    return 0;
}
