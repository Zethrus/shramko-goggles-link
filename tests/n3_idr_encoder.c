// SPDX-License-Identifier: AGPL-3.0-or-later
// PC loopback only. Each raw picture is preceded by a one-byte IDR request.
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <libavcodec/avcodec.h>
#include <libavutil/intreadwrite.h>
#include <libavutil/opt.h>

int main(int argc, char **argv)
{
    assert(argc == 2 || (argc == 3 && !strcmp(argv[2], "nv12")));
    int nv12 = argc == 3;
    const AVCodec *codec = avcodec_find_encoder_by_name(argv[1]);
    assert(codec && (codec->id == AV_CODEC_ID_HEVC || codec->id == AV_CODEC_ID_H264));
    AVCodecContext *enc = avcodec_alloc_context3(codec);
    AVFrame *frame = av_frame_alloc();
    AVPacket *packet = av_packet_alloc();
    assert(enc && frame && packet);
    enc->width = frame->width = 1920;
    enc->height = frame->height = 1080;
    enc->pix_fmt = frame->format = nv12 ? AV_PIX_FMT_NV12 : AV_PIX_FMT_YUV420P;
    enc->time_base = (AVRational){1, 60};
    enc->framerate = (AVRational){60, 1};
    enc->bit_rate = enc->rc_max_rate = 12000000;
    enc->rc_buffer_size = 3000000;
    enc->gop_size = 120;
    enc->max_b_frames = 0;
    assert(!av_opt_set(enc->priv_data, "forced-idr", "1", 0));
    if (!strcmp(argv[1], "libx265") || !strcmp(argv[1], "libx264")) {
        assert(!av_opt_set(enc->priv_data, "preset", "ultrafast", 0));
        assert(!av_opt_set(enc->priv_data, "tune", "zerolatency", 0));
        if (codec->id == AV_CODEC_ID_H264)
            assert(!av_opt_set(enc->priv_data, "x264-params", "aud=1:repeat-headers=1:scenecut=0", 0));
        else
            assert(!av_opt_set(enc->priv_data, "x265-params",
                               "pools=2:log-level=error:aud=1:open-gop=0:repeat-headers=1:scenecut=0", 0));
    } else {
        assert(!strcmp(argv[1], "hevc_nvenc") || !strcmp(argv[1], "h264_nvenc"));
        assert(!av_opt_set(enc->priv_data, "preset", "p1", 0));
        assert(!av_opt_set(enc->priv_data, "tune", "ull", 0));
        assert(!av_opt_set(enc->priv_data, "rc", "cbr", 0));
        assert(!av_opt_set(enc->priv_data, "aud", "1", 0));
        assert(!av_opt_set(enc->priv_data, "zerolatency", "1", 0));
        assert(!av_opt_set(enc->priv_data, "delay", "0", 0));
    }
    assert(!avcodec_open2(enc, codec, NULL));
    assert(!av_frame_get_buffer(frame, 0));
    int force;
    int64_t pts = 0;
    while ((force = getchar()) != EOF) {
        assert(force == 0 || force == 1);
        assert(!av_frame_make_writable(frame));
        for (int plane = 0; plane < (nv12 ? 2 : 3); plane++) {
            int width = plane && !nv12 ? 960 : 1920, height = plane ? 540 : 1080;
            for (int y = 0; y < height; y++)
                assert(fread(frame->data[plane] + y * frame->linesize[plane], width, 1, stdin) == 1);
        }
        frame->pts = pts++;
        frame->pict_type = force ? AV_PICTURE_TYPE_I : AV_PICTURE_TYPE_NONE;
        assert(!avcodec_send_frame(enc, frame));
        assert(!avcodec_receive_packet(enc, packet));
        assert(packet->pts == frame->pts && packet->size > 0 && packet->size <= 1048576);
        uint8_t header[4];
        AV_WL32(header, packet->size);
        assert(fwrite(header, sizeof header, 1, stdout) == 1);
        assert(fwrite(packet->data, packet->size, 1, stdout) == 1 && !fflush(stdout));
        av_packet_unref(packet);
    }
    assert(!ferror(stdin));
    assert(!avcodec_send_frame(enc, NULL) && avcodec_receive_packet(enc, packet) == AVERROR_EOF);
    av_packet_free(&packet);
    av_frame_free(&frame);
    avcodec_free_context(&enc);
    return 0;
}
