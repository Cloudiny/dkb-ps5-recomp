/*
 * dkb-ps5-recomp — PS5 VP9 video decoder shim backed by static FFmpeg libavcodec.
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Implements the <vpx/vpx_decoder.h> and <vpx/vp8dx.h> interface for runtime
 * movie playback using the PS5 SDK kit's static libavcodec.a / libdav1d.a /
 * libavutil.a archives. Configures multi-threaded slice decoding for low-latency
 * frame delivery and exports decoded YUV420P frames as VPX_IMG_FMT_I420 planes.
 */
#include <vpx/vp8dx.h>
#include <vpx/vpx_decoder.h>

#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern void rt_log(const char *fmt, ...) __attribute__((weak, format(printf, 1, 2)));

/* ---- Minimal FFmpeg ABI declarations matching third_party/ps5-sdk/kit/lib/ ---- */

typedef struct AVCodec AVCodec;
typedef struct AVCodecContext AVCodecContext;
typedef struct AVDictionary AVDictionary;

/* ABI-stable leading fields of FFmpeg AVPacket and AVFrame. */
typedef struct DkbAVPacketHead {
    void *buf;
    int64_t pts;
    int64_t dts;
    uint8_t *data;
    int size;
} DkbAVPacketHead;

typedef struct DkbAVFrameHead {
    uint8_t *data[8];
    int linesize[8];
    uint8_t **extended_data;
    int width;
    int height;
    int nb_samples;
    int format;
} DkbAVFrameHead;

extern const AVCodec ff_vp9_decoder;
extern AVCodecContext *avcodec_alloc_context3(const AVCodec *codec);
extern int avcodec_open2(AVCodecContext *avctx, const AVCodec *codec, AVDictionary **options);
extern void avcodec_free_context(AVCodecContext **avctx);
extern int avcodec_send_packet(AVCodecContext *avctx, const void *avpkt);
extern int avcodec_receive_frame(AVCodecContext *avctx, void *frame);
extern void avcodec_flush_buffers(AVCodecContext *avctx);

extern void *av_packet_alloc(void);
extern void av_packet_free(void **pkt);
extern int av_new_packet(void *pkt, int size);
extern void av_packet_unref(void *pkt);

extern void *av_frame_alloc(void);
extern void av_frame_free(void **frame);
extern void av_frame_unref(void *frame);
extern int av_opt_set(void *obj, const char *name, const char *val, int search_flags);
extern int av_opt_set_int(void *obj, const char *name, int64_t val, int search_flags);
extern int av_strerror(int errnum, char *errbuf, size_t errbuf_size);
extern void av_log_set_level(int level);

/* PS5 has no interactive TTY (stderr routes to klog); libavutil/log.o calls isatty(). */
int isatty(int fd);
int isatty(int fd) {
    (void)fd;
    return 0;
}

enum {
    DKB_AVERROR_EAGAIN_LINUX = -11,
    DKB_AVERROR_EAGAIN_PS5 = -35,
    DKB_AVERROR_ENOMEM = -12,
    DKB_AVERROR_EOF = -541478725, /* MKTAG('E','O','F',' ') negated */
    DKB_AV_PIX_FMT_YUV420P = 0,
    DKB_AV_PIX_FMT_YUVJ420P = 12
};

typedef struct DkbVpxPriv {
    AVCodecContext *avctx;
    void *pkt;
    void *frame;
    int last_err;
    char err_detail[128];
} DkbVpxPriv;

static int g_dkb_vp9_iface_tag = 0;

vpx_codec_iface_t *vpx_codec_vp9_dx(void) {
    return (vpx_codec_iface_t *)&g_dkb_vp9_iface_tag;
}

vpx_codec_err_t vpx_codec_dec_init_ver(
    vpx_codec_ctx_t *ctx,
    vpx_codec_iface_t *iface,
    const vpx_codec_dec_cfg_t *cfg,
    long flags,
    int ver
) {
    (void)iface;
    (void)flags;
    (void)ver;

    if (ctx == NULL) {
        return VPX_CODEC_ERROR;
    }
    memset(ctx, 0, sizeof(*ctx));
    unsigned int threads = 4u;
    if (cfg != NULL) {
        ctx->w = cfg->w;
        ctx->h = cfg->h;
        if (cfg->threads >= 1u && cfg->threads <= 8u) {
            threads = cfg->threads;
        }
    }

    const AVCodec *codec = &ff_vp9_decoder;
    av_log_set_level(16); /* AV_LOG_ERROR */
    DkbVpxPriv *p = (DkbVpxPriv *)calloc(1, sizeof(*p));
    if (p == NULL) {
        return VPX_CODEC_ERROR;
    }

    p->avctx = avcodec_alloc_context3(codec);
    p->pkt = av_packet_alloc();
    p->frame = av_frame_alloc();
    if (p->avctx == NULL || p->pkt == NULL || p->frame == NULL) {
        if (p->frame != NULL) av_frame_free(&p->frame);
        if (p->pkt != NULL) av_packet_free(&p->pkt);
        if (p->avctx != NULL) avcodec_free_context(&p->avctx);
        free(p);
        return VPX_CODEC_ERROR;
    }

    /* Multi-threaded VP9 tile/slice decoding for immediate frame output without frame-queue lag. */
    (void)av_opt_set_int(p->avctx, "threads", (int64_t)threads, 0);
    (void)av_opt_set(p->avctx, "thread_type", "slice", 0);
    (void)av_opt_set(p->avctx, "skip_loop_filter", "default", 0);

    const int rc = avcodec_open2(p->avctx, codec, NULL);
    if (rc < 0) {
        if (rt_log != NULL) {
            rt_log("ps5-video: avcodec_open2(vp9) failed (%d)", rc);
        }
        av_frame_free(&p->frame);
        av_packet_free(&p->pkt);
        avcodec_free_context(&p->avctx);
        free(p);
        return VPX_CODEC_ERROR;
    }

    ctx->priv = p;
    if (rt_log != NULL) {
        rt_log("ps5-video: FFmpeg VP9 decoder initialized (%ux%u, %u slice threads)",
               ctx->w, ctx->h, threads);
    }
    return VPX_CODEC_OK;
}

vpx_codec_err_t vpx_codec_dec_init(
    vpx_codec_ctx_t *ctx,
    vpx_codec_iface_t *iface,
    const vpx_codec_dec_cfg_t *cfg,
    long flags
) {
    return vpx_codec_dec_init_ver(ctx, iface, cfg, flags, 0);
}

vpx_codec_err_t vpx_codec_control_(vpx_codec_ctx_t *ctx, int ctrl_id, ...) {
    (void)ctx;
    (void)ctrl_id;
    return VPX_CODEC_OK;
}

vpx_codec_err_t vpx_codec_control(vpx_codec_ctx_t *ctx, int ctrl_id, ...) {
    (void)ctx;
    (void)ctrl_id;
    return VPX_CODEC_OK;
}

vpx_codec_err_t vpx_codec_decode(
    vpx_codec_ctx_t *ctx,
    const uint8_t *data,
    unsigned int data_sz,
    void *user_priv,
    long deadline
) {
    (void)user_priv;
    (void)deadline;

    if (ctx == NULL || ctx->priv == NULL) {
        return VPX_CODEC_ERROR;
    }
    DkbVpxPriv *p = (DkbVpxPriv *)ctx->priv;

    if (data == NULL || data_sz == 0u) {
        const int rc = avcodec_send_packet(p->avctx, NULL);
        p->last_err = rc;
        return (rc < 0 && rc != DKB_AVERROR_EOF) ? VPX_CODEC_ERROR : VPX_CODEC_OK;
    }

    av_packet_unref(p->pkt);
    if (av_new_packet(p->pkt, (int)data_sz) < 0) {
        p->last_err = DKB_AVERROR_ENOMEM;
        return VPX_CODEC_ERROR;
    }

    DkbAVPacketHead *ph = (DkbAVPacketHead *)p->pkt;
    memcpy(ph->data, data, (size_t)data_sz);

    int rc = avcodec_send_packet(p->avctx, p->pkt);
    if (rc == DKB_AVERROR_EAGAIN_LINUX || rc == DKB_AVERROR_EAGAIN_PS5) {
        av_frame_unref(p->frame);
        while (avcodec_receive_frame(p->avctx, p->frame) == 0) {
            av_frame_unref(p->frame);
        }
        rc = avcodec_send_packet(p->avctx, p->pkt);
    } else if (rc == DKB_AVERROR_EOF) {
        avcodec_flush_buffers(p->avctx);
        rc = avcodec_send_packet(p->avctx, p->pkt);
    }

    av_packet_unref(p->pkt);
    p->last_err = rc;
    if (rc < 0) {
        p->err_detail[0] = '\0';
        (void)av_strerror(rc, p->err_detail, sizeof(p->err_detail));
        return VPX_CODEC_ERROR;
    }
    return VPX_CODEC_OK;
}

vpx_image_t *vpx_codec_get_frame(vpx_codec_ctx_t *ctx, vpx_codec_iter_t *iter) {
    (void)iter;
    if (ctx == NULL || ctx->priv == NULL) {
        return NULL;
    }
    DkbVpxPriv *p = (DkbVpxPriv *)ctx->priv;

    av_frame_unref(p->frame);
    const int rc = avcodec_receive_frame(p->avctx, p->frame);
    if (rc != 0) {
        return NULL;
    }

    const DkbAVFrameHead *fh = (const DkbAVFrameHead *)p->frame;
    if (fh->width <= 0 || fh->height <= 0 ||
        (fh->format != DKB_AV_PIX_FMT_YUV420P && fh->format != DKB_AV_PIX_FMT_YUVJ420P)) {
        return NULL;
    }

    ctx->frame.fmt = VPX_IMG_FMT_I420;
    ctx->frame.d_w = (unsigned int)fh->width;
    ctx->frame.d_h = (unsigned int)fh->height;
    ctx->frame.planes[0] = fh->data[0];
    ctx->frame.planes[1] = fh->data[1];
    ctx->frame.planes[2] = fh->data[2];
    ctx->frame.planes[3] = NULL;
    ctx->frame.stride[0] = fh->linesize[0];
    ctx->frame.stride[1] = fh->linesize[1];
    ctx->frame.stride[2] = fh->linesize[2];
    ctx->frame.stride[3] = 0;
    return &ctx->frame;
}

vpx_codec_err_t vpx_codec_destroy(vpx_codec_ctx_t *ctx) {
    if (ctx == NULL) {
        return VPX_CODEC_OK;
    }
    DkbVpxPriv *p = (DkbVpxPriv *)ctx->priv;
    if (p != NULL) {
        if (p->frame != NULL) av_frame_free(&p->frame);
        if (p->pkt != NULL) av_packet_free(&p->pkt);
        if (p->avctx != NULL) avcodec_free_context(&p->avctx);
        free(p);
        ctx->priv = NULL;
    }
    return VPX_CODEC_OK;
}

const char *vpx_codec_error(const vpx_codec_ctx_t *ctx) {
    if (ctx == NULL || ctx->priv == NULL) {
        return "Decoder not initialized";
    }
    const DkbVpxPriv *p = (const DkbVpxPriv *)ctx->priv;
    return (p->last_err == 0) ? "Success" : "FFmpeg VP9 decode error";
}

const char *vpx_codec_error_detail(const vpx_codec_ctx_t *ctx) {
    if (ctx == NULL || ctx->priv == NULL) {
        return "decoder not initialized";
    }
    const DkbVpxPriv *p = (const DkbVpxPriv *)ctx->priv;
    if (p->err_detail[0] != '\0') {
        return p->err_detail;
    }
    return "FFmpeg VP9 decode error";
}

const char *vpx_codec_err_to_string(vpx_codec_err_t err) {
    switch (err) {
    case VPX_CODEC_OK:
        return "Success";
    case VPX_CODEC_UNSUP_FEATURE:
        return "Unsupported feature";
    default:
        return "Codec error";
    }
}

const char *vpx_codec_version_str(void) {
    return "ps5-ffmpeg-vp9";
}
