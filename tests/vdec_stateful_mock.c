// SPDX-License-Identifier: GPL-2.0-only
/*
 * Host unit-test harness for drivers/media/platform/hisilicon/gk-vdec/gk-vdec-stateful.c.
 * Compiles the real kernel stateful state-machine implementation directly against
 * deterministic V4L2/VB2 stubs to verify all DRC, STREAMOFF, 10-bit, and
 * buffer-before-event publication invariants without hardware.
 */

#include <assert.h>
#include <endian.h>
#include <errno.h>
#include <linux/const.h>
#include <linux/videodev2.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int8_t s8;
typedef int16_t s16;
typedef int32_t s32;
typedef int64_t s64;

#define S32_MAX INT32_MAX
#define U16_MAX UINT16_MAX
#define U32_MAX UINT32_MAX
#define BIT(n) (1U << (n))
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))

#define ALIGN(x, a) (((x) + ((a) - 1U)) & ~((a) - 1U))
#define max(a, b) ((a) > (b) ? (a) : (b))

enum vb2_buffer_state {
	VB2_BUF_STATE_DONE = 0,
	VB2_BUF_STATE_ERROR = 1,
};

struct mutex {
	int locked;
};

static void mutex_lock(struct mutex *m)
{
	assert(!m->locked);
	m->locked = 1;
}

static void mutex_unlock(struct mutex *m)
{
	assert(m->locked);
	m->locked = 0;
}

#define guard(type) (void)
#define spin_lock_irqsave(l, f) do { (void)(l); (f) = 0; } while (0)
#define spin_unlock_irqrestore(l, f) do { (void)(l); (void)(f); } while (0)

struct vb2_buffer {
	struct vb2_queue *vb2_queue;
	u32 num_planes;
	u32 bytesused;
	u64 timestamp;
	bool copied_timestamp;
	void *vaddr;
	struct { u32 length, min_length, data_offset; } planes[1];
};

struct vb2_queue {
	struct gk_vdec_ctx *ctx;
	u32 type;
	u32 subsystem_flags;
	bool supports_requests, requires_requests, allow_zero_bytesused;
	struct vb2_buffer bufs[4];
	u32 num_buffers, max_num_buffers, min_reqbufs_allocation;
	bool streaming;
	bool busy;
	bool last_buffer_dequeued;
	u32 done[8];
	u32 head, tail;
};

struct v4l2_m2m_ctx {
	struct vb2_queue src_vq;
	struct vb2_queue dst_vq;
	u32 dst_ready, schedules;
	bool stopped;
	bool is_draining;
	bool ignore_cap_streaming;
	struct vb2_v4l2_buffer *last_src_buf;
	struct vb2_v4l2_buffer *src;
	struct vb2_v4l2_buffer *tail;
};

struct v4l2_fh {
	struct v4l2_m2m_ctx *m2m_ctx;
};

struct vb2_v4l2_buffer {
	struct v4l2_timecode timecode;
	struct vb2_buffer vb2_buf;
	bool is_held;
	u32 sequence, field;
	u32 flags;
};

struct gk_vdec_dev {
	struct mutex hw_lock;
	void *m2m_dev;
	bool vpss, hfbc_vpss_broken;
	u32 pending_reset, failed_resets, jobs_err;
	bool clock_gated;
};

struct gk_vdec_dma_buf {
	u8 *cpu;
	u64 dma;
	u32 size;
};

union v4l2_ctrl_ptr {
	struct v4l2_ctrl_hevc_sps *p_hevc_sps;
	struct v4l2_ctrl_vp9_frame *p_vp9_frame;
};

struct v4l2_ctrl {
	struct mutex lock; /* Protects the current control value. */
	struct gk_vdec_ctx *priv;
	u32 id;
	union v4l2_ctrl_ptr p_cur, p_new;
};

#define GK_VDEC_DPB_SIZE V4L2_HEVC_DPB_ENTRIES_NUM_MAX

struct gk_vdec_ctx {
	struct gk_vdec_dev *vdec;
	struct mutex cap_buf_lock;
	struct { struct gk_vdec_frame_buf *cur; } job_repair;
	bool job_ref_error, h264_partial, h264_pending_field;
	struct { u32 flags; } h264_decode;
	struct vb2_v4l2_buffer *h264_partial_dst;
	u64 h264_partial_ts, decode_gen;
	struct v4l2_fh fh;
	struct v4l2_ctrl ctrl_handler;
	u32 job_total_units;
	bool job_inner_ram;
	int state_lock;
	struct v4l2_pix_format src_fmt;
	struct v4l2_pix_format dst_fmt;
	u32 src_seq, dst_seq, cap_sizeimage, stale_last;
	bool drc_last_pending;
	struct gk_vdec_avs2 *avs2;
	struct gk_vdec_mpeg1 *mpeg1;
	struct gk_vdec_mpeg4 *mpeg4;
	struct gk_vdec_vc1 *vc1;
	struct gk_vdec_vp6 *vp6;
	struct gk_vdec_dma_buf bitstream;
	struct gk_vdec_dma_buf down_msg;
	struct gk_vdec_frame_buf *apc[GK_VDEC_DPB_SIZE];
#include "vp9-state.inc"
};

/* Event / call log for strict ordering verification */
enum trace_op {
	OP_MARK_STOPPED = 1,
	OP_BUF_DONE = 2,
	OP_EVENT_EOS = 3,
	OP_EVENT_SOURCE_CHANGE = 4,
};

static enum trace_op g_trace[64];
static u32 g_trace_len;
static u32 g_src_change_count;
static u32 g_eos_count;
static u32 g_last_buf_flags;
static enum vb2_buffer_state g_last_buf_state;

static void trace_reset(void)
{
	g_trace_len = 0;
	g_src_change_count = 0;
	g_eos_count = 0;
	g_last_buf_flags = 0;
	g_last_buf_state = VB2_BUF_STATE_DONE;
}

static void trace_push(enum trace_op op)
{
	assert(g_trace_len < 64);
	g_trace[g_trace_len++] = op;
}

const struct v4l2_event gk_vdec_eos_event = { .type = V4L2_EVENT_EOS };

static struct vb2_queue *v4l2_m2m_get_src_vq(struct v4l2_m2m_ctx *m) { return &m->src_vq; }
static struct vb2_queue *v4l2_m2m_get_dst_vq(struct v4l2_m2m_ctx *m) { return &m->dst_vq; }
static bool vb2_is_streaming(const struct vb2_queue *q) { return q->streaming; }
static bool vb2_is_busy(const struct vb2_queue *q) { return q->busy; }
static unsigned int vb2_get_num_buffers(struct vb2_queue *q)
{
	return q->num_buffers;
}

static struct vb2_buffer *vb2_get_buffer(struct vb2_queue *q, unsigned int i)
{
	return i < q->num_buffers ? &q->bufs[i] : NULL;
}

#define vb2_plane_size(vb, plane) ((vb)->planes[plane].length)

static u32 v4l2_m2m_num_dst_bufs_ready(const struct v4l2_m2m_ctx *m) { return m->dst_ready; }

static void v4l2_m2m_mark_stopped(struct v4l2_m2m_ctx *m)
{
	m->is_draining = false;
	m->stopped = true;
	trace_push(OP_MARK_STOPPED);
}

static void v4l2_m2m_buf_done(struct vb2_v4l2_buffer *vb, enum vb2_buffer_state st)
{
	struct vb2_queue *q = vb->vb2_buf.vb2_queue;

	if (q) {
		assert(q->tail < ARRAY_SIZE(q->done));
		q->done[q->tail++] = vb->flags;
	}
	g_last_buf_flags = vb->flags;
	g_last_buf_state = st;
	trace_push(OP_BUF_DONE);
}

static void v4l2_event_queue_fh(struct v4l2_fh *fh, const struct v4l2_event *ev)
{
	(void)fh;
	if (ev->type == V4L2_EVENT_SOURCE_CHANGE) {
		assert(ev->u.src_change.changes == V4L2_EVENT_SRC_CH_RESOLUTION);
		g_src_change_count++;
		trace_push(OP_EVENT_SOURCE_CHANGE);
	} else if (ev->type == V4L2_EVENT_EOS) {
		g_eos_count++;
		trace_push(OP_EVENT_EOS);
	}
}

#define SZ_1K 1024U
#include "vdec-layout.inc"

static int gk_vdec_force_linear;
static int gk_vdec_hfbc;

static void gk_vdec_fill_cap_fmt(struct v4l2_pix_format *pix,
				 const struct v4l2_pix_format *src);

/* Prevent kernel headers inside gk-vdec-stateful.{h,c} from being re-included */
#define GK_VDEC_H
#define _V4L2_EVENT_H
#define _MEDIA_V4L2_MEM2MEM_H
#define _MEDIA_VIDEOBUF2_V4L2_H

#define min(a, b) ((a) < (b) ? (a) : (b))
#define v4l2_m2m_has_stopped(m) ((m)->stopped)

static void vb2_set_plane_payload(struct vb2_buffer *vb, u32 plane, u32 used)
{
	assert(!plane);
	vb->bytesused = used;
}

static struct vb2_v4l2_buffer capture;
static struct vb2_v4l2_buffer *v4l2_m2m_next_dst_buf(struct v4l2_m2m_ctx *m)
{
	return m->dst_ready ? &capture : NULL;
}

static struct vb2_v4l2_buffer *v4l2_m2m_dst_buf_remove(struct v4l2_m2m_ctx *m)
{
	if (!m->dst_ready)
		return NULL;
	m->dst_ready--;
	return &capture;
}

#define v4l2_m2m_last_src_buf(m) ((m)->tail)
#define v4l2_m2m_try_schedule(m) ((m)->schedules++)
#define v4l2_m2m_num_src_bufs_ready(m) ((m)->src != NULL)
#define vb2_clear_last_buffer_dequeued(q) ((q)->last_buffer_dequeued = false)

static void v4l2_m2m_clear_state(struct v4l2_m2m_ctx *m)
{
	m->stopped = false;
	m->is_draining = false;
}

static struct vb2_v4l2_buffer *v4l2_m2m_src_buf_remove(struct v4l2_m2m_ctx *m)
{
	struct vb2_v4l2_buffer *src = m->src;

	if (m->tail == src)
		m->tail = NULL;
	m->src = NULL;
	return src;
}

#include "vdec-queue.inc"
#include "gk-vdec-stateful.c"

static void alloc_capture(struct vb2_queue *q, u32 size)
{
	u32 i;

	q->max_num_buffers = ARRAY_SIZE(q->bufs);
	q->num_buffers = 3;
	q->min_reqbufs_allocation = 1;
	for (i = 0; i < q->num_buffers; i++) {
		q->bufs[i].planes[0].length = size;
		q->bufs[i].planes[0].min_length = size;
	}
}

static void init_ctx(struct gk_vdec_ctx *ctx, struct v4l2_m2m_ctx *m2m,
		     u32 src_w, u32 src_h, u32 dst_w, u32 dst_h, u32 pixfmt)
{
	memset(ctx, 0, sizeof(*ctx));
	memset(m2m, 0, sizeof(*m2m));
	ctx->fh.m2m_ctx = m2m;
	m2m->dst_vq.ctx = ctx;
	m2m->dst_vq.type = 1;
	ctx->src_fmt.pixelformat = V4L2_PIX_FMT_AVS2;
	ctx->src_fmt.width = src_w;
	ctx->src_fmt.height = src_h;
	ctx->dst_fmt.width = dst_w;
	ctx->dst_fmt.height = dst_h;
	ctx->dst_fmt.pixelformat = pixfmt;
	gk_vdec_fill_cap_fmt(&ctx->dst_fmt, &ctx->src_fmt);
	alloc_capture(&m2m->dst_vq, ctx->dst_fmt.sizeimage);
	trace_reset();
}

static void test_initial_header_and_busy_cap_no_clobber(void)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_sf sf;
	struct mutex lock = { 0 };
	struct gk_vdec_sf_geom g = { 320, 240, 320, 240, 320, 240, false, false };
	struct v4l2_pix_format fmt;

	init_ctx(&ctx, &m2m, 1280, 720, 1280, 720, V4L2_PIX_FMT_NV12);
	gk_vdec_sf_init(&sf, 16U, false, false);
	m2m.src_vq.streaming = true;

	/* Header-only 320x240 before CAPTURE allocated -> SOURCE_CHANGE #1 */
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &g, NULL, NULL, NULL));
	assert(g_src_change_count == 1);
	assert(ctx.dst_fmt.width == 320 && ctx.dst_fmt.height == 240);
	assert(sf.format_reported && !sf.capture_configured);

	/* Client allocates larger 1024x512 buffers (busy, not streaming yet) */
	fmt = ctx.dst_fmt;
	fmt.width = 1024;
	fmt.height = 512;
	gk_vdec_sf_s_cap_fmt(&ctx, &sf, &lock, &fmt, NULL, NULL);
	assert(ctx.dst_fmt.width == 1024 && ctx.dst_fmt.height == 512);
	assert(ctx.dst_fmt.bytesperline == 1024);
	m2m.dst_vq.busy = true;

	/* Same-resolution keyframe arrives before STREAMON(CAPTURE):
	 * MUST NOT clobber 1024x512 and MUST NOT emit duplicate SOURCE_CHANGE.
	 */
	assert(!gk_vdec_sf_needs_reconf(&ctx, &sf, 320, 240, 320, 240, false));
	assert(!gk_vdec_sf_apply_geometry(&ctx, &sf, &g, NULL, NULL, NULL));
	assert(g_src_change_count == 1);
	assert(ctx.dst_fmt.width == 1024 && ctx.dst_fmt.height == 512);
	assert(ctx.dst_fmt.bytesperline == 1024);
	assert(!gk_vdec_sf_capture_ready(&ctx, &sf));

	/* STREAMON(CAPTURE) latches 1024x512 cleanly */
	assert(gk_vdec_sf_start_cap(&ctx, &sf) == 0);
	m2m.dst_vq.streaming = true;
	m2m.dst_ready = 1;
	assert(gk_vdec_sf_capture_ready(&ctx, &sf));
	assert(sf.cap_width == 1024 && sf.cap_height == 512);
}

static void test_preconfigured_matching_vs_mismatched(void)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_sf sf;
	struct gk_vdec_sf_geom g = { 640, 368, 640, 360, 640, 368, false, false };

	/* Matching preconfigured startup -> zero SOURCE_CHANGE, stays ready */
	init_ctx(&ctx, &m2m, 640, 360, 640, 368, V4L2_PIX_FMT_NV12);
	gk_vdec_sf_init(&sf, 16U, false, false);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.busy = true;
	m2m.dst_vq.streaming = true;
	m2m.dst_ready = 2;
	assert(gk_vdec_sf_start_cap(&ctx, &sf) == 0);
	assert(!gk_vdec_sf_apply_geometry(&ctx, &sf, &g, NULL, NULL, NULL));
	assert(g_src_change_count == 0);
	assert(sf.capture_configured && gk_vdec_sf_capture_ready(&ctx, &sf));

	/* Mismatched OUTPUT (1280x720) with matching CAPTURE (640x368) -> pauses */
	init_ctx(&ctx, &m2m, 1280, 720, 640, 368, V4L2_PIX_FMT_NV12);
	gk_vdec_sf_init(&sf, 16U, false, false);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.busy = true;
	m2m.dst_vq.streaming = true;
	m2m.dst_ready = 2;
	assert(gk_vdec_sf_start_cap(&ctx, &sf) == 0);
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &g, NULL, NULL, NULL));
	assert(g_src_change_count == 1);
	assert(!sf.capture_configured);
	/* DEC_CMD_START resumes cleanly without STREAMOFF */
	assert(gk_vdec_sf_resume_cap_locked(&ctx, &sf));
	assert(gk_vdec_sf_capture_ready(&ctx, &sf));
}

static void test_midstream_drc_no_duplicate_and_same_grid_display(void)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_sf sf;
	struct gk_vdec_sf_geom g1 = { 704, 480, 704, 480, 704, 480, false, false };
	struct gk_vdec_sf_geom g2 = { 704, 480, 700, 476, 704, 480, false, false };
	struct gk_vdec_sf_geom g3 = { 1280, 720, 1280, 720, 1280, 720, false, false };
	struct gk_vdec_sf_geom g4 = { 320, 240, 320, 240, 320, 240, false, false };
	u32 dw = 0, dh = 0;

	init_ctx(&ctx, &m2m, 704, 480, 704, 480, V4L2_PIX_FMT_NV12);
	gk_vdec_sf_init(&sf, 16U, false, false);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.busy = true;
	m2m.dst_vq.streaming = true;
	m2m.dst_ready = 2;
	assert(gk_vdec_sf_start_cap(&ctx, &sf) == 0);
	assert(!gk_vdec_sf_apply_geometry(&ctx, &sf, &g1, NULL, NULL, NULL));

	/* Same-grid display-only change 704x480 -> 700x476 */
	assert(gk_vdec_sf_geom_changed(&ctx, &sf, 704, 480, 700, 476, false,
				       NULL, NULL, NULL));
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &g2, NULL, NULL, NULL));
	assert(g_src_change_count == 1);
	assert(!sf.capture_configured);
	assert(ctx.dst_fmt.width == 704 && ctx.dst_fmt.height == 480);
	assert(gk_vdec_sf_get_display_size(&ctx, &sf, &dw, &dh));
	assert(dw == 700 && dh == 476);

	/* Immediate re-parse of same 700x476 AU while paused -> NO duplicate event */
	assert(!gk_vdec_sf_apply_geometry(&ctx, &sf, &g2, NULL, NULL, NULL));
	assert(g_src_change_count == 1);

	/* DEC_CMD_START resumes on same 704x480 buffers */
	assert(gk_vdec_sf_resume_cap_locked(&ctx, &sf));
	assert(sf.capture_configured);

	/* Grow DRC 704x480 -> 1280x720 (incompatible with busy 704x480 -> updates dst_fmt) */
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &g3, NULL, NULL, NULL));
	assert(g_src_change_count == 2);
	assert(!sf.capture_configured);
	assert(ctx.dst_fmt.width == 1280 && ctx.dst_fmt.height == 720);
	/* Re-parse while paused -> still no duplicate */
	assert(!gk_vdec_sf_apply_geometry(&ctx, &sf, &g3, NULL, NULL, NULL));
	assert(g_src_change_count == 2);

	/* Reallocate and resume at 1280x720 */
	alloc_capture(&m2m.dst_vq, ctx.dst_fmt.sizeimage);
	assert(gk_vdec_sf_start_cap(&ctx, &sf) == 0);

	/* Shrink DRC 1280x720 -> 320x240 while 1280x720 buffers busy -> keeps dst_fmt 1280x720 */
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &g4, NULL, NULL, NULL));
	assert(g_src_change_count == 3);
	assert(!sf.capture_configured);
	assert(ctx.dst_fmt.width == 1280 && ctx.dst_fmt.height == 720);
	assert(gk_vdec_sf_get_display_size(&ctx, &sf, &dw, &dh));
	assert(dw == 320 && dh == 240);
	assert(gk_vdec_sf_resume_cap_locked(&ctx, &sf));
}

static void test_streamoff_semantics_and_full_reset(void)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_sf sf;
	struct gk_vdec_sf_geom g1 = { 320, 240, 320, 230, 320, 240, false, false };
	struct gk_vdec_sf_geom g2 = { 320, 240, 320, 226, 320, 240, false, false };
	u32 dw = 0, dh = 0;

	init_ctx(&ctx, &m2m, 320, 240, 320, 240, V4L2_PIX_FMT_NV12);
	gk_vdec_sf_init(&sf, 16U, false, false);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.busy = true;
	m2m.dst_vq.streaming = true;
	m2m.dst_ready = 1;
	assert(gk_vdec_sf_start_cap(&ctx, &sf) == 0);
	assert(!gk_vdec_sf_apply_geometry(&ctx, &sf, &g1, NULL, NULL, NULL));

	/* STREAMOFF(OUTPUT) while CAPTURE stays streaming: preserves display_size & triggers DRC on 320x226 */
	m2m.src_vq.streaming = false;
	gk_vdec_sf_stop_out(&ctx, &sf);
	assert(gk_vdec_sf_get_display_size(&ctx, &sf, &dw, &dh));
	assert(dw == 320 && dh == 230);
	m2m.src_vq.streaming = true;
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &g2, NULL, NULL, NULL));
	assert(g_src_change_count == 1);
	assert(gk_vdec_sf_resume_cap_locked(&ctx, &sf));

	/* STREAMOFF(CAPTURE) while OUTPUT stays streaming: preserves format_reported */
	m2m.dst_vq.streaming = false;
	gk_vdec_sf_stop_cap(&ctx, &sf);
	assert(sf.format_reported && !sf.capture_configured);
	assert(!gk_vdec_sf_apply_geometry(&ctx, &sf, &g2, NULL, NULL, NULL));
	assert(g_src_change_count == 1);

	/*
	 * Canonical teardown: STREAMOFF(CAPTURE) -> STREAMOFF(OUTPUT) while
	 * CAPTURE buffers are still allocated (busy == true), then REQBUFS(0).
	 * Must clear format_reported on STREAMOFF(OUTPUT) so restarting a
	 * same-geometry stream emits V4L2_EVENT_SOURCE_CHANGE cleanly.
	 */
	m2m.src_vq.streaming = false;
	gk_vdec_sf_stop_out(&ctx, &sf);
	assert(!sf.format_reported);
	m2m.dst_vq.busy = false;
	m2m.src_vq.streaming = true;
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &g2, NULL, NULL, NULL));
	assert(g_src_change_count == 2);

	/*
	 * Reuse-buffers restart: STREAMOFF(CAP) -> STREAMOFF(OUT) ->
	 * STREAMON(OUT) + STREAMON(CAP) with existing compatible buffers must
	 * decode directly via preconf_ok without a spurious SOURCE_CHANGE.
	 */
	m2m.dst_vq.busy = true;
	m2m.dst_vq.streaming = true;
	assert(gk_vdec_sf_start_cap(&ctx, &sf) == 0);
	m2m.dst_vq.streaming = false;
	gk_vdec_sf_stop_cap(&ctx, &sf);
	m2m.src_vq.streaming = false;
	gk_vdec_sf_stop_out(&ctx, &sf);
	assert(!sf.format_reported);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.streaming = true;
	assert(gk_vdec_sf_start_cap(&ctx, &sf) == 0);
	assert(!gk_vdec_sf_apply_geometry(&ctx, &sf, &g2, NULL, NULL, NULL));
	assert(g_src_change_count == 2);

	/*
	 * Stop-both then OUTPUT-only probe while larger CAPTURE buffers remain
	 * busy: emits SOURCE_CHANGE without clobbering busy compatible dst_fmt.
	 */
	m2m.dst_vq.streaming = false;
	gk_vdec_sf_stop_cap(&ctx, &sf);
	m2m.src_vq.streaming = false;
	gk_vdec_sf_stop_out(&ctx, &sf);
	ctx.dst_fmt.width = 640;
	ctx.dst_fmt.height = 480;
	m2m.src_vq.streaming = true;
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &g2, NULL, NULL, NULL));
	assert(g_src_change_count == 3);
	assert(ctx.dst_fmt.width == 640 && ctx.dst_fmt.height == 480);
}

static void test_avs2_10bit_and_eos_ordering(void)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_sf sf;
	struct gk_vdec_sf_geom g8 = { 640, 360, 640, 360, 640, 360, false, false };
	struct gk_vdec_sf_geom g10 = { 640, 360, 640, 360, 640, 360, true, false };
	struct vb2_v4l2_buffer dst = { 0 };

	init_ctx(&ctx, &m2m, 640, 360, 640, 360, V4L2_PIX_FMT_NV12);
	gk_vdec_sf_init(&sf, 8U, false, true);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.busy = true;
	m2m.dst_vq.streaming = true;
	m2m.dst_ready = 1;
	assert(gk_vdec_sf_start_cap(&ctx, &sf) == 0);
	assert(!gk_vdec_sf_apply_geometry(&ctx, &sf, &g8, NULL, NULL, NULL));

	/* 8-bit -> 10-bit DRC forces dst_fmt update to P010 even while busy */
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &g10, NULL, NULL, NULL));
	assert(g_src_change_count == 1);
	assert(ctx.dst_fmt.pixelformat == V4L2_PIX_FMT_P010);
	assert(!sf.capture_configured);

	/* Strict EOS ordering: mark_stopped -> buf_done(LAST) -> V4L2_EVENT_EOS */
	trace_reset();
	gk_vdec_sf_finish_dst(&ctx, &dst, false, true);
	assert(g_trace_len == 3);
	assert(g_trace[0] == OP_MARK_STOPPED);
	assert(g_trace[1] == OP_BUF_DONE);
	assert(g_trace[2] == OP_EVENT_EOS);
	assert(g_last_buf_flags & V4L2_BUF_FLAG_LAST);
	assert(g_last_buf_state == VB2_BUF_STATE_DONE);
}

static int original_tests(void)
{
	test_initial_header_and_busy_cap_no_clobber();
	test_preconfigured_matching_vs_mismatched();
	test_midstream_drc_no_duplicate_and_same_grid_display();
	test_streamoff_semantics_and_full_reset();
	test_avs2_10bit_and_eos_ordering();
	puts("vdec_stateful_mock: ALL 5 TEST GROUPS PASSED");
	return 0;
}

#include "../histb-vdec-mpeg1.h"
#include "../histb-vdec-mpeg4.h"

#define GK_VP6_SLOTS 3
#define GK_VP6_PREFIX 16U
#define GK_VP6_MAX_PACKET ((4U << 20) - 1U)
#define GK_VP9_SLOT_IDS 15
#define GK_VDEC_APC_INVALID (-1)
#define GK_MPEG1_SLOTS HISTB_MPEG1_SLOTS
#define GK_MPEG4_SLOTS 8
#define GK_MPEG4_MAX_SLICES HISTB_MPEG4_MAX_SLICES

#define max_t(type, a, b) max((type)(a), (type)(b))
#define clamp(x, lo, hi) min(max(x, lo), hi)
#include "../histb-vdec-vp6.c"

struct gk_vdec_frame_buf {
	bool decode_error, recon_valid, linear, hfbc, ten_bit;
	struct gk_vdec_avs_meta avs;
	u32 width, height, pitch, y_bytes;
	u32 head_y_size, stride_2b, offset_2b, y_bytes_2b;
	s8 apc_slot, vp9_slot_id;
	u64 ref_ts, decode_gen;
	struct gk_vdec_dma_buf recon, pmv;
};

#include "gk-vdec-avs2-internal.h"

#define gk_vdec_dma_free(vdec, buf) ((void)(vdec), (buf)->size = 0)

static int gk_vdec_present_frame(struct gk_vdec_ctx *ctx, struct gk_vdec_frame_buf *surface,
				 struct vb2_v4l2_buffer *dst)
{
	assert(surface);
	vb2_set_plane_payload(&dst->vb2_buf, 0, ctx->dst_fmt.sizeimage);
	return 0;
}

/* Hardware stubs for the recovery and held-picture paths. */
struct gk_vdec_hw_result {
	bool needs_repair;
	int repair_result;
};

static struct gk_vdec_frame_buf held;
static int submissions;

#define WARN_ON_ONCE(x) (x)
#define atomic64_inc(p) (++*(p))
#define dev_warn_ratelimited(...) ((void)0)
#define dev_err_ratelimited(...) ((void)0)
#define lockdep_assert_held(lock) assert((lock)->locked)
#define __ffs(x) __builtin_ctz(x)
#define gk_vdec_close_clock(vdec) ((vdec)->clock_gated = true)
#define gk_vdec_wrap_reset_bit(vdec, bit, name) ((void)(name), (vdec)->failed_resets & (bit))
#define gk_vdec_hw_reset(vdec) ((vdec)->failed_resets & GK_WRAP_RESET_VDH)
#define gk_vdec_repair_ranges(ctx, res) \
	(assert((ctx)->job_repair.cur->decode_error), (res)->repair_result)

#define vb2_to_gk_frame(dst) (assert((dst) == &capture), &held)
#define to_vb2_v4l2_buffer(vb) ((vb)->vaddr)
#define gk_vdec_frame_dma(frame) ((frame)->recon.dma)
#define gk_h264_partial_valid(ctx, frame) ((ctx)->h264_partial && (frame) == &held)
#define gk_vdec_h264_reset_state(ctx) ((ctx)->h264_partial = false)
#define gk_vdec_invalidate_frame(ctx, frame) \
	(lockdep_assert_held(&(ctx)->cap_buf_lock), (frame)->recon_valid = false)

static int gk_h264_submit_partial(struct gk_vdec_ctx *ctx,
				  struct gk_vdec_frame_buf *frame)
{
	assert(ctx->h264_partial);
	frame->recon_valid = true;
	submissions++;
	return 0;
}

struct file { struct gk_vdec_ctx *ctx; };
#define gk_vdec_cap_formats_count ARRAY_SIZE(gk_vdec_cap_formats)

#define file_to_v4l2_fh(file) ((file)->ctx)
#define fh_to_gk_ctx(fh) (fh)
#define VB2_V4L2_FL_SUPPORTS_M2M_HOLD_CAPTURE_BUF BIT(0)
#define v4l2_m2m_set_src_buffered(m, b) ((void)(m), (void)(b))
#define v4l2_m2m_set_dst_buffered(m, b) ((void)(m), (void)(b))
#define v4l2_ctrl_lock(ctrl) mutex_lock(&(ctrl)->lock)
#define v4l2_ctrl_unlock(ctrl) mutex_unlock(&(ctrl)->lock)
#define gk_vdec_out_fmt_enabled(dev, fmt) ((void)(dev), (void)(fmt), true)
#define gk_vdec_avs2_free(ctx) assert(!(ctx)->avs2)
#define gk_vdec_mpeg1_free(ctx) assert(!(ctx)->mpeg1)
#define gk_vdec_mpeg4_free(ctx) assert(!(ctx)->mpeg4)
#define gk_vdec_vc1_free(ctx) assert(!(ctx)->vc1)
#define gk_vdec_vp6_free(ctx) assert(!(ctx)->vp6)
#define gk_vdec_mpeg1_try_cap_fmt(...) assert(0)
#define gk_vdec_mpeg4_try_cap_fmt(...) assert(0)
#define gk_vdec_vc1_try_cap_fmt(...) assert(0)
#define gk_vdec_vp6_try_cap_fmt(...) assert(0)
#define gk_avs2_on_clear_seq NULL
#define gk_vdec_mpeg1_s_cap_fmt(...) assert(0)
#define gk_vdec_mpeg4_s_cap_fmt(...) assert(0)
#define gk_vdec_vc1_s_cap_fmt(...) assert(0)
#define gk_vdec_vp6_s_cap_fmt(...) assert(0)

static struct vb2_queue *v4l2_m2m_get_vq(struct v4l2_m2m_ctx *m, u32 type)
{
	return V4L2_TYPE_IS_OUTPUT(type) ? &m->src_vq : &m->dst_vq;
}

static struct v4l2_ctrl *v4l2_ctrl_find(struct v4l2_ctrl *ctrl, u32 id)
{
	assert(ctrl->id == id);
	return ctrl;
}

/* VB2 checks the LAST latch before looking for newer completed buffers. */
static int v4l2_m2m_ioctl_dqbuf(struct file *file, void *priv, struct v4l2_buffer *buf)
{
	struct v4l2_m2m_ctx *m2m = file->ctx->fh.m2m_ctx;
	struct vb2_queue *q = V4L2_TYPE_IS_OUTPUT(buf->type) ? &m2m->src_vq : &m2m->dst_vq;

	(void)priv;
	if (q->last_buffer_dequeued)
		return -EPIPE;
	if (q->head == q->tail)
		return -EAGAIN;
	buf->flags = q->done[q->head++];
	if (!V4L2_TYPE_IS_OUTPUT(buf->type) && (buf->flags & V4L2_BUF_FLAG_LAST))
		q->last_buffer_dequeued = true;
	return 0;
}

/* VC-1 tests use native-size surfaces without range mapping. */
#include "gk-vdec-vc1-internal.h"

#define min_t(type, a, b) min((type)(a), (type)(b))
#define DIV_ROUND_UP __KERNEL_DIV_ROUND_UP
#define gk_vc1_on_geom_change NULL
#define gk_vdec_present_frame_rect(ctx, fb, dst, sw, sh, dw, dh, scale) \
	(assert(!(scale) && (sw) == (dw) && (sh) == (dh)), gk_vdec_present_frame(ctx, fb, dst))

typedef u64 dma_addr_t;
#define vb2_get_drv_priv(q) ((q)->ctx)
#define gk_vdec_capture_dma(vb) ((vb)->vaddr ? 0x100000U : 0)
#define gk_vdec_dma_ok(dma, size) ((dma) && (size))
#define IS_ALIGNED(x, a) (!((x) % (a)))
#define SZ_4K 4096U
#define SZ_64K BIT(16)
#define SZ_1M BIT(20)
#define SZ_2M BIT(21)
#define SZ_8M (8U << 20)
#define clamp_t(type, x, lo, hi) min_t(type, max((type)(x), (type)(lo)), hi)
#define vb2_plane_vaddr(vb, plane) (assert(!(plane)), (vb)->vaddr)
#define vb2_get_plane_payload(vb, plane) (assert(!(plane)), (vb)->bytesused)
#define gk_vdec_vb2_begin_cpu_access(vb, ...) ((vb)->vaddr ? 0 : -EIO)
#define gk_vdec_vb2_end_cpu_access(vb, ...) assert((vb)->vaddr)
#define gk_vdec_ensure_bitstream(ctx, len, preserve) \
	(assert(!(preserve)), (ctx)->bitstream.size >= (len) ? 0 : -ENOMEM)

#define kmalloc(size, ...) malloc(size)
#define kcalloc(n, size, ...) calloc(n, size)
#define kfree(ptr) free(ptr)
#define cpu_to_le32(x) htole32(x)
#define lower_32_bits(x) ((u32)(x))
#define upper_32_bits(x) ((u32)((u64)(x) >> 32))
#define v4l2_m2m_next_src_buf(m) ((m)->src)
#define v4l2_m2m_job_finish(dev, m) ((void)sizeof(dev), (void)(m))
#define gk_vdec_dma_sync_for_device(dev, buf) ((void)(dev), assert((buf)->cpu))
#define check_add_overflow __builtin_add_overflow
#define gk_vc1_decode_smp_au(...) (-EOPNOTSUPP)
#define gk_vc1_ensure_stage(ctx, vc, size_) \
	((void)(ctx), (vc)->stage.size >= (size_) ? 0 : -ENOMEM)

/* Each progressive I/P test picture has one raw bitplane. */
static int gk_vc1_run_bpd(struct gk_vdec_ctx *ctx, struct gk_vdec_vc1 *vc,
			  const struct histb_vc1_bpd_regs *regs, u32 available,
			  struct histb_vc1_bpd_result *result)
{
	assert(ctx->vc1 == vc && regs->cfg[1] == vc->stage.dma);
	return histb_vc1_parse_bpd_result(HISTB_VC1_BPD_STATE_DONE, 5, 0, available, result);
}

static int gk_vc1_submit_adv_pic(struct gk_vdec_ctx *ctx, struct gk_vdec_vc1 *vc,
				 const struct histb_vc1_parsed_picture *picture,
				 struct gk_vc1_slot *cur, struct histb_vc1_slice_part *parts,
				 u32 count, struct histb_vc1_slice *slices, u32 bytes, bool field)
{
	assert(picture->complete && !field && cur->display_width);
	assert(!gk_vc1_stage_slices(ctx, vc, bytes, parts, count));
	return histb_vc1_finalize_slices(parts, count, vc->entry.coded_width / 16,
					 vc->entry.coded_height / 16, slices, HISTB_VC1_MAX_SLICES);
}

int gk_vc1_ensure_slot(struct gk_vdec_ctx *ctx, struct gk_vc1_slot *slot,
		       u32 coded_w, u32 coded_h, u32 disp_w, u32 disp_h)
{
	assert(ctx->vc1 && coded_w == disp_w && coded_h == disp_h);
	slot->display_width = disp_w;
	slot->display_height = disp_h;
	return 0;
}

static int vp6_hw_result;

#define gk_vp6_ensure_surface(ctx, vp6, slot, ...) \
	((vp6)->surface[slot].recon.cpu = (ctx)->bitstream.cpu, 0)
#define gk_vp6_write_common(...) ((void)0)
#define gk_vdec_set_job_repair(...) ((void)0)
#define gk_vp6_check_report(...) 0
#define gk_vp6_flip_capture(...) (-EINVAL)

/* The MPEG-1 seek tests must never submit the discarded picture. */
#define gk_mpeg1_ensure_surface(...) (assert(0), -EIO)
#define gk_mpeg1_build_msg(...) (assert(0), -EIO)
#define gk_mpeg1_check_report(...) (assert(0), -EIO)

static int gk_vdec_hw_submit(struct gk_vdec_dev *dev, u64 dma, bool inner,
			     struct gk_vdec_hw_result *res)
{
	assert(!dev && !dma && !inner);
	*res = (struct gk_vdec_hw_result){ 0 };
	return vp6_hw_result;
}

/* Production codec helpers selected by test_vdec_stateful.py. */
#include "vdec-codec.inc"

static struct cv200_vp6_pending vp6_geometry(u8 cols, u8 rows)
{
	return (struct cv200_vp6_pending) {
		.model = {
			.coded_cols = cols, .display_cols = cols,
			.coded_rows = rows, .display_rows = rows,
		},
	};
}

static void test_streamon_parse_first(bool prealloc)
{
	struct gk_vdec_sf_geom hd = { 1280, 720, 1280, 720, 1280, 720, false, false };
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_sf sf;
	struct vb2_queue *cap = &m2m.dst_vq;

	init_ctx(&ctx, &m2m, 640, 480, 640, 480, V4L2_PIX_FMT_NV12);
	gk_vdec_sf_init(&sf, 16, false, false);
	m2m.src_vq.streaming = true;
	cap->busy = true;
	if (prealloc) {
		alloc_capture(cap, 1280 * 720 * 3 / 2);
		/* A detached DMABUF can be queued after STREAMON. */
		cap->bufs[0].planes[0].length = 0;
	}
	assert(gk_vdec_queue_fits(cap, ctx.dst_fmt.sizeimage));

	/* OUTPUT publishes the new size while STREAMON waits for the codec mutex. */
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &hd, NULL, NULL, NULL));
	assert(ctx.dst_fmt.sizeimage == 1280 * 720 * 3 / 2);
	assert(!cap->streaming && g_src_change_count == 1 && !m2m.stopped);
	assert(!ctx.drc_last_pending && !ctx.cap_sizeimage);
	if (prealloc) {
		assert(!gk_vdec_sf_start_cap(&ctx, &sf));
		assert(sf.capture_configured && ctx.cap_sizeimage == ctx.dst_fmt.sizeimage);
	} else {
		assert(gk_vdec_sf_start_cap(&ctx, &sf) == -EINVAL);
		assert(!sf.capture_configured && !ctx.cap_sizeimage);
	}
}

static void test_streamon_latch_first(bool late_qbuf)
{
	struct gk_vdec_sf_geom hd = { 1280, 720, 1280, 720, 1280, 720, false, false };
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_sf sf;
	struct vb2_queue *cap = &m2m.dst_vq;
	struct vb2_buffer *vb = &capture.vb2_buf;

	init_ctx(&ctx, &m2m, 640, 480, 640, 480, V4L2_PIX_FMT_NV12);
	gk_vdec_sf_init(&sf, 16, false, false);
	m2m.src_vq.streaming = true;
	cap->busy = true;
	vb->vb2_queue = cap;
	vb->num_planes = 1;
	vb->vaddr = &capture;
	vb->planes[0].length = ctx.dst_fmt.sizeimage;
	if (!late_qbuf) {
		assert(!gk_vdec_buf_prepare(vb));
		m2m.dst_ready = 1;
	}
	assert(!gk_vdec_sf_start_cap(&ctx, &sf));
	assert(sf.capture_configured && ctx.cap_sizeimage == 640 * 480 * 3 / 2);

	/* The codec mutex is released before VB2 publishes q->streaming. */
	assert(gk_vdec_sf_apply_geometry(&ctx, &sf, &hd, NULL, NULL, NULL));
	assert(!cap->streaming && m2m.stopped && !sf.capture_configured);
	assert(ctx.dst_fmt.sizeimage == 1280 * 720 * 3 / 2);
	assert(g_src_change_count == 1 && !g_eos_count);
	assert(ctx.drc_last_pending == late_qbuf && ctx.cap_sizeimage == vb->planes[0].length);
	cap->streaming = true;
	if (late_qbuf) {
		assert(g_trace_len == 2 && !cap->tail);
		assert(!gk_vdec_buf_prepare(vb));
		m2m.dst_ready = 1;
		gk_vdec_sf_try_last(&ctx);
	}
	assert(!ctx.drc_last_pending && !m2m.dst_ready && !vb->bytesused);
	assert(cap->tail == 1 && (cap->done[0] & V4L2_BUF_FLAG_LAST));
	assert(g_last_buf_state == VB2_BUF_STATE_DONE);
	assert(g_trace_len == 3 && g_trace[0] == OP_EVENT_SOURCE_CHANGE);
	assert(g_trace[1] == OP_MARK_STOPPED && g_trace[2] == OP_BUF_DONE);
	m2m.dst_ready = 1;
	gk_vdec_sf_try_last(&ctx);
	assert(cap->tail == 1 && m2m.dst_ready && !gk_vdec_sf_capture_ready(&ctx, &sf));
}

static void test_drc(const char *name)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_mpeg1 mp = { 0 };
	struct gk_vdec_vp6 vp6 = { 0 };
	struct cv200_vp6_pending pending = vp6_geometry(40, 30);
	bool is_vp6, delayed, late_qbuf;
	struct gk_vdec_sf *sf;
	u32 old_size;

	is_vp6 = !strncmp(name, "vp6", 3);
	delayed = !strcmp(name, "mpeg1-delayed");
	late_qbuf = !strcmp(name, "vp6-late-qbuf");
	sf = is_vp6 ? &vp6.sf : &mp.sf;
	init_ctx(&ctx, &m2m, 640, 480, 640, 480, V4L2_PIX_FMT_NV12);
	gk_vdec_sf_init(sf, 16, is_vp6, false);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.streaming = true;
	m2m.dst_vq.busy = true;
	m2m.dst_ready = late_qbuf ? 0 : 2;
	assert(!gk_vdec_sf_start_cap(&ctx, sf));
	old_size = ctx.dst_fmt.sizeimage;
	capture.vb2_buf.bytesused = old_size;
	if (!strstr(name, "initial")) {
		if (is_vp6)
			gk_vp6_set_geometry(&ctx, &vp6, &pending);
		else
			gk_mpeg1_update_format(&ctx, &mp, 640, 480, 640, 480, NULL);
	}
	assert(!g_trace_len && !m2m.stopped);

	if (is_vp6) {
		pending.model.coded_cols = pending.model.display_cols = 80;
		gk_vp6_set_geometry(&ctx, &vp6, &pending);
	} else if (delayed) {
		mp.output_valid = mp.sf.reorder = mp.source_change = true;
		mp.pending_width = 1280;
		mp.pending_height = 480;
		mp.output.timestamp = 77;
		gk_mpeg1_emit(&ctx, &mp);
		assert(capture.vb2_buf.timestamp == 77);
	} else {
		gk_mpeg1_update_format(&ctx, &mp, 1280, 480, 1280, 480, NULL);
	}
	assert(m2m.stopped && !sf->capture_configured);
	assert(g_src_change_count == 1 && !g_eos_count);
	assert(ctx.dst_fmt.width == 1280);
	if (late_qbuf) {
		struct mutex lock = { 0 };

		assert(ctx.drc_last_pending && ctx.cap_sizeimage == old_size && !g_last_buf_flags);
		assert(gk_vdec_sf_decoder_cmd(&ctx, sf, &lock, V4L2_DEC_CMD_START) == -EBUSY);
		assert(m2m.stopped && ctx.drc_last_pending && ctx.cap_sizeimage == old_size);
		m2m.dst_ready = 2;
		gk_vdec_sf_try_last(&ctx);
	}
	assert(g_trace_len == 3 && g_trace[0] == OP_EVENT_SOURCE_CHANGE);
	assert(g_trace[1] == OP_MARK_STOPPED && g_trace[2] == OP_BUF_DONE);
	assert(g_last_buf_flags & V4L2_BUF_FLAG_LAST);
	assert(g_last_buf_state == VB2_BUF_STATE_DONE);
	assert(capture.vb2_buf.bytesused == (delayed ? old_size : 0));
	assert(!ctx.drc_last_pending);
	gk_vdec_sf_try_last(&ctx);
	assert(g_trace_len == 3 && m2m.dst_ready == 1);
}

static void test_vp6_instant_start(bool stop)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_vp6 vp6 = { 0 };
	struct mutex lock = { 0 };
	struct vb2_v4l2_buffer src = { 0 };
	struct cv200_vp6_pending hd = vp6_geometry(80, 45);
	struct cv200_vp6_pending sd = vp6_geometry(40, 30);

	init_ctx(&ctx, &m2m, 1280, 720, 1280, 720, V4L2_PIX_FMT_NV12);
	ctx.vp6 = &vp6;
	gk_vdec_sf_init(&vp6.sf, 16, true, false);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.streaming = true;
	m2m.dst_vq.busy = true;
	assert(!gk_vdec_sf_start_cap(&ctx, &vp6.sf));
	gk_vp6_set_geometry(&ctx, &vp6, &hd);
	m2m.src = &src;
	m2m.tail = &src;
	if (stop)
		assert(!gk_vdec_sf_decoder_cmd(&ctx, &vp6.sf, &lock, V4L2_DEC_CMD_STOP));

	/* Userspace holds every CAPTURE buffer across the source change. */
	vp6.staged = true;
	gk_vp6_set_geometry(&ctx, &vp6, &sd);
	assert(g_src_change_count == 1 && m2m.stopped && ctx.drc_last_pending);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &vp6.sf, &lock, V4L2_DEC_CMD_START));
	assert(!ctx.drc_last_pending && !ctx.stale_last && !m2m.stopped);
	assert(vp6.sf.capture_configured && !gk_vdec_vp6_job_ready(&ctx));
	assert(vp6.sf.display_width == 640 && vp6.sf.display_height == 480);
	assert(m2m.is_draining == stop && m2m.last_src_buf == (stop ? &src : NULL));

	m2m.dst_ready = 1;
	gk_vdec_sf_try_last(&ctx);
	assert(g_trace_len == 2 && m2m.dst_ready == 1 && gk_vdec_vp6_job_ready(&ctx));
	if (stop) {
		gk_vdec_sf_finish_src(&ctx, &vp6.sf, &src, 0);
		assert(gk_vdec_sf_end_drain(&ctx, &vp6.sf, NULL));
		assert(g_eos_count == 1 && (g_last_buf_flags & V4L2_BUF_FLAG_LAST));
	}
}

static void start_stream(struct gk_vdec_ctx *ctx, struct v4l2_m2m_ctx *m2m,
			 struct gk_vdec_sf *sf)
{
	init_ctx(ctx, m2m, 640, 480, 640, 480, V4L2_PIX_FMT_NV12);
	gk_vdec_sf_init(sf, 16, false, false);
	m2m->src_vq.streaming = m2m->dst_vq.streaming = m2m->dst_vq.busy = true;
	m2m->dst_ready = 3;
	assert(!gk_vdec_sf_start_cap(ctx, sf));
	ctx->src_seq = 1;
}

static void seek_mpeg1(struct gk_vdec_ctx *ctx)
{
	struct v4l2_m2m_ctx *m2m = ctx->fh.m2m_ctx;

	gk_vdec_mpeg1_stop_streaming(ctx, true);
	if (m2m->src)
		v4l2_m2m_buf_done(v4l2_m2m_src_buf_remove(m2m), VB2_BUF_STATE_ERROR);
	m2m->src_vq.streaming = false;
	assert(m2m->dst_vq.streaming && !m2m->stopped);
	ctx->src_seq = 0;
	assert(!gk_vdec_mpeg1_start_streaming(ctx, true));
	m2m->src_vq.streaming = true;
}

static void test_mpeg1_zero_eos(bool seek)
{
	u8 sd[] = {
		0, 0, 1, 0xb3, 0x28, 0x01, 0xe0, 0x13, 0xff, 0xff, 0xe0, 0x18,
		0, 0, 1, 0xb7,
	};
	u8 hd[] = {
		0, 0, 1, 0xb3, 0x50, 0x02, 0xd0, 0x13, 0xff, 0xff, 0xe0, 0x18,
		0, 0, 1, 0, 0, 0x0f, 0xff, 0xf8, 0, 0, 1, 1, 0x0b,
	};
	u8 data[sizeof(hd) + GK_VDEC_STREAM_GUARD];
	struct vb2_v4l2_buffer src = {
		.vb2_buf = { .vaddr = sd, .bytesused = sizeof(sd) },
	};
	struct gk_vdec_mpeg1 mp = { 0 };
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_ctx ctx;
	struct file file = { .ctx = &ctx };
	struct v4l2_buffer buf = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE };

	start_stream(&ctx, &m2m, &mp.sf);
	ctx.src_fmt.pixelformat = V4L2_PIX_FMT_MPEG1;
	ctx.mpeg1 = &mp;
	histb_mpeg1_init(&mp.decoder);
	ctx.bitstream.cpu = data;
	ctx.bitstream.size = sizeof(data);
	capture.vb2_buf.vb2_queue = &m2m.dst_vq;
	src.vb2_buf.planes[0].length = sizeof(sd);
	m2m.src = &src;
	gk_vdec_mpeg1_device_run(&ctx);
	assert(!m2m.src && mp.au.sequence_present && mp.au.sequence_end && !g_src_change_count);
	if (seek) {
		/* Discard the staged 720p I picture while 640x480 CAPTURE stays live. */
		src.vb2_buf.vaddr = hd;
		src.vb2_buf.bytesused = sizeof(hd);
		src.vb2_buf.planes[0].length = sizeof(hd);
		m2m.src = &src;
		gk_vdec_mpeg1_device_run(&ctx);
		assert(mp.au_valid && mp.au.sequence_present && m2m.stopped);
		assert(ctx.dst_fmt.width == 1280 && ctx.dst_fmt.height == 720);
		assert(g_src_change_count == 1 && !g_eos_count);
		assert(!gk_vdec_dqbuf(&file, NULL, &buf) && (buf.flags & V4L2_BUF_FLAG_LAST));
		seek_mpeg1(&ctx);
		assert(!m2m.src && !mp.au_valid && !mp.au.sequence_present);
		assert(!mp.sf.format_reported && !mp.sf.capture_configured);
	}

	trace_reset();
	capture.flags = 0;
	capture.vb2_buf.bytesused = ctx.cap_sizeimage;
	src.vb2_buf.bytesused = 0;
	m2m.src = &src;
	assert(gk_vdec_mpeg1_job_ready(&ctx));
	gk_vdec_mpeg1_device_run(&ctx);
	assert(!g_src_change_count && !m2m.stopped && g_last_buf_state == VB2_BUF_STATE_DONE);
	assert(!m2m.src && m2m.is_draining && gk_vdec_mpeg1_job_ready(&ctx));
	assert(!mp.au.sequence_present && !mp.au.sequence_end);
	gk_vdec_mpeg1_device_run(&ctx);
	assert(!g_src_change_count && g_eos_count == 1 && m2m.stopped && !m2m.is_draining);
	assert(g_trace_len == 4 && g_trace[1] == OP_MARK_STOPPED);
	assert(g_trace[2] == OP_BUF_DONE && g_trace[3] == OP_EVENT_EOS);
	assert(!capture.vb2_buf.bytesused && !ctx.drc_last_pending);
	assert(!gk_vdec_dqbuf(&file, NULL, &buf) && (buf.flags & V4L2_BUF_FLAG_LAST));
	assert(gk_vdec_dqbuf(&file, NULL, &buf) == -EPIPE);
}

static void test_start_drc(const char *name)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_mpeg1 mp = { 0 };
	struct vb2_v4l2_buffer keyframe = { 0 };
	struct file file = { .ctx = &ctx };
	struct v4l2_buffer buf = { .type = 1 };
	struct vb2_queue *cap = &m2m.dst_vq;
	bool grow = !strcmp(name, "start-drc-too-small");
	bool seek = strstr(name, "-seek");
	bool prealloc = strstr(name, "-prealloc");
	bool count = !strcmp(name, "start-drc-count");
	bool short_plane = !strcmp(name, "start-drc-short-plane");
	u32 old_w = prealloc ? 640 : 1280, old_h = prealloc ? 480 : 720;
	u32 width = grow || prealloc ? 1280 : 640;
	u32 height = prealloc ? 720 : 1088;
	u32 capacity = 1280 * 720 * 3 / 2;

	init_ctx(&ctx, &m2m, old_w, old_h, old_w, old_h, V4L2_PIX_FMT_NV12);
	if (prealloc)
		alloc_capture(cap, capacity);
	ctx.mpeg1 = &mp;
	gk_vdec_sf_init(&mp.sf, 16, false, false);
	m2m.src_vq.streaming = true;
	cap->streaming = true;
	cap->busy = true;
	m2m.dst_ready = cap->num_buffers;
	capture.vb2_buf.vb2_queue = cap;
	assert(!gk_vdec_mpeg1_start_streaming(&ctx, false));
	assert((ctx.cap_sizeimage < capacity) == prealloc);
	gk_mpeg1_update_format(&ctx, &mp, old_w, old_h, old_w, old_h, NULL);
	gk_mpeg1_update_format(&ctx, &mp, width, height, width, height, NULL);
	assert(g_src_change_count == 1 && m2m.stopped && !mp.sf.capture_configured);
	assert(g_last_buf_flags & V4L2_BUF_FLAG_LAST);
	assert(ctx.dst_fmt.width == width && ctx.dst_fmt.height == height);
	assert((ctx.dst_fmt.sizeimage > capacity) == grow);
	assert(!gk_vdec_mpeg1_job_ready(&ctx));

	if (count)
		cap->min_reqbufs_allocation = cap->num_buffers + 1;
	if (short_plane)
		cap->bufs[1].planes[0].length = ctx.dst_fmt.sizeimage - 1;
	if (grow || count || short_plane) {
		assert(gk_vdec_sf_decoder_cmd(&ctx, &mp.sf, &mp.lock,
					      V4L2_DEC_CMD_START) == -EBUSY);
		assert(m2m.stopped && !mp.sf.capture_configured && !m2m.schedules);
		assert(!ctx.stale_last && mp.sf.cap_width == 1280 && mp.sf.cap_height == 720);
		if (!count)
			return;
		cap->bufs[cap->num_buffers++] = cap->bufs[0];
	}

	if (seek) {
		seek_mpeg1(&ctx);
	} else {
		assert(!gk_vdec_sf_decoder_cmd(&ctx, &mp.sf, &mp.lock, V4L2_DEC_CMD_START));
		assert(m2m.schedules == 1);
	}
	assert(!m2m.stopped && mp.sf.capture_configured && mp.sf.format_reported);
	assert(mp.sf.cap_width == width && mp.sf.cap_height == height);
	assert(ctx.cap_sizeimage == ctx.dst_fmt.sizeimage);
	assert(mp.sf.cap_pixfmt == V4L2_PIX_FMT_NV12 && cap->bufs[0].planes[0].length == capacity);
	assert(ctx.stale_last == 1 && !gk_vdec_dqbuf(&file, NULL, &buf));
	assert((buf.flags & V4L2_BUF_FLAG_LAST) && !cap->last_buffer_dequeued);
	m2m.src = &keyframe;
	mp.au_valid = true;
	assert(gk_vdec_mpeg1_job_ready(&ctx));

	if (prealloc) {
		/* A late QBUF at the next DRC belongs to the resumed 720p format. */
		m2m.dst_ready = 0;
		gk_mpeg1_update_format(&ctx, &mp, 1920, 1088, 1920, 1088, NULL);
		assert(g_src_change_count == 2 && m2m.stopped);
		assert(ctx.drc_last_pending && ctx.cap_sizeimage == capacity);
		return;
	}

	/* The initial allocation also fits a second change back to 1280x720. */
	gk_mpeg1_update_format(&ctx, &mp, 1280, 720, 1280, 720, NULL);
	assert(g_src_change_count == 2 && m2m.stopped);
	assert(!gk_vdec_dqbuf(&file, NULL, &buf) && cap->last_buffer_dequeued);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &mp.sf, &mp.lock, V4L2_DEC_CMD_START));
	assert(!cap->last_buffer_dequeued && !ctx.stale_last && gk_vdec_mpeg1_job_ready(&ctx));
}

static void avs2_sequence(struct gk_vdec_ctx *ctx, u16 width, u16 height, u8 depth,
			  bool progressive)
{
	struct gk_avs2_dpb *dpb = &ctx->avs2->dpb;

	dpb->sequence.width = width;
	dpb->sequence.height = height;
	dpb->sequence.display_width = width;
	dpb->sequence.display_height = height;
	dpb->sequence.bit_depth = depth;
	dpb->sequence.progressive = progressive;
	dpb->sequence_valid = true;
	gk_avs2_apply_seq_format(ctx, NULL);
}

static void check_cap_formats(struct gk_vdec_ctx *ctx, const u32 *formats, u32 count)
{
	struct file file = { .ctx = ctx };
	struct v4l2_fmtdesc fmt = { 0 };

	for (; fmt.index < count; fmt.index++) {
		assert(!gk_vdec_enum_fmt_cap(&file, NULL, &fmt));
		assert(fmt.pixelformat == formats[fmt.index]);
	}
	assert(gk_vdec_enum_fmt_cap(&file, NULL, &fmt) == -EINVAL);
}

static void test_output_zero_bytesused(void)
{
	static const u32 codecs[] = {
		V4L2_PIX_FMT_MPEG1, V4L2_PIX_FMT_MPEG4, V4L2_PIX_FMT_AVS2,
		V4L2_PIX_FMT_VC1_ANNEX_G, V4L2_PIX_FMT_VC1_ANNEX_L,
		V4L2_PIX_FMT_VP6, V4L2_PIX_FMT_VP6F, V4L2_PIX_FMT_VP6A,
	};
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct file file = { .ctx = &ctx };
	struct v4l2_format fmt = { .type = 2 };
	struct vb2_queue *src = &m2m.src_vq;
	u32 i;

	init_ctx(&ctx, &m2m, 640, 480, 640, 480, V4L2_PIX_FMT_NV12);
	fmt.fmt.pix = ctx.src_fmt;
	for (i = 0; i < ARRAY_SIZE(codecs); i++) {
		fmt.fmt.pix.pixelformat = codecs[i];
		assert(!gk_vdec_s_fmt(&file, NULL, &fmt));
		assert(src->allow_zero_bytesused && !src->requires_requests);
		fmt.fmt.pix.pixelformat = V4L2_PIX_FMT_H264_SLICE;
		assert(!gk_vdec_s_fmt(&file, NULL, &fmt));
		assert(!src->allow_zero_bytesused && src->requires_requests);
	}
}

static void init_reference(struct gk_vdec_ctx *ctx, struct v4l2_m2m_ctx *m2m,
			   struct gk_vdec_dev *dev)
{
	struct vb2_buffer *vb = &m2m->dst_vq.bufs[0];

	init_ctx(ctx, m2m, 640, 480, 640, 480, V4L2_PIX_FMT_NV12);
	ctx->vdec = dev;
	m2m->dst_vq.num_buffers = 1;
	vb->copied_timestamp = true;
	vb->vaddr = &capture;
	held.recon_valid = true;
	held.decode_gen = 1;
	held.pmv.cpu = (u8 *)&held;
	held.recon.dma = SZ_1M;
	held.width = 640;
	held.height = 480;
	held.pitch = gk_vdec_vdh_pitch(held.width);
	held.y_bytes = held.pitch * ALIGN(held.height, 64U);
}

static void test_hevc_linear(void)
{
	static const struct {
		u32 height, log2_ctu, rows;
	} cases[] = {
		{ 720, 4, 720 }, { 720, 5, 736 }, { 720, 6, 768 },
		{ 1080, 6, 1088 }, { 1088, 6, 1088 },
	};
	struct v4l2_ctrl_hevc_decode_params decode = { .num_active_dpb_entries = 1 };
	struct gk_vdec_frame_buf *planned[GK_VDEC_DPB_SIZE], cur = {};
	struct gk_vdec_dev dev = { .vpss = true };
	s8 slots[V4L2_HEVC_DPB_ENTRIES_NUM_MAX];
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	unsigned int i;

	for (i = 0; i < ARRAY_SIZE(cases); i++) {
		struct gk_hevc_pic_cfg cfg = {
			.height = cases[i].height,
			.ctb_log2 = cases[i].log2_ctu,
			.ctb_h = DIV_ROUND_UP(cases[i].height, BIT(cases[i].log2_ctu)),
		};

		assert(gk_hevc_recon_height(&cfg) == cfg.height);
		cfg.linear_en = true;
		assert(gk_hevc_recon_height(&cfg) == cases[i].rows);
	}

	init_reference(&ctx, &m2m, &dev);
	ctx.src_fmt.pixelformat = V4L2_PIX_FMT_HEVC_SLICE;
	assert(!gk_hevc_plan_apc(&ctx, &cur, &decode, planned, slots));
	assert(slots[0] == 0 && planned[0] == &held);
	held.linear = true;
	assert(gk_hevc_plan_apc(&ctx, &cur, &decode, planned, slots) == -EINVAL);
}

static void test_reference_layout(void)
{
	static const u32 codecs[] = {
		V4L2_PIX_FMT_AVS2, V4L2_PIX_FMT_H264_MVC, V4L2_PIX_FMT_H264_SLICE,
		V4L2_PIX_FMT_HEVC_SLICE, V4L2_PIX_FMT_VP9_FRAME, V4L2_PIX_FMT_VP8_FRAME,
		V4L2_PIX_FMT_MPEG2_SLICE, V4L2_PIX_FMT_AVS_SLICE,
	};
	struct gk_vdec_dev dev = { .vpss = true };
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	unsigned int i;
	int mode;

	init_reference(&ctx, &m2m, &dev);
	for (mode = -1; mode <= 1; mode++) {
		gk_vdec_force_linear = mode;
		for (i = 0; i < ARRAY_SIZE(codecs); i++) {
			bool linear = mode == 1 && codecs[i] != V4L2_PIX_FMT_AVS2 &&
				      codecs[i] != V4L2_PIX_FMT_H264_MVC;
			u32 size = linear ? gk_vdec_recon_size(768, 480, false) : 640 * 480 * 3 / 2;

			ctx.src_fmt.pixelformat = codecs[i];
			gk_vdec_fill_cap_fmt(&ctx.dst_fmt, &ctx.src_fmt);
			assert(ctx.dst_fmt.bytesperline == (linear ? 768 : 640));
			assert(ctx.dst_fmt.sizeimage == size);
			assert(gk_vdec_want_linear(&ctx, 640, 480, false, true, false) == linear);
		}
		ctx.src_fmt.pixelformat = V4L2_PIX_FMT_AVS2;
		gk_vdec_hfbc = -1;
		assert(!gk_vdec_want_hfbc(&ctx, 640, 480, true));
		gk_vdec_hfbc = 1;
		assert(gk_vdec_want_hfbc(&ctx, 640, 480, true));
	}

	ctx.src_fmt.pixelformat = V4L2_PIX_FMT_VP8_FRAME;
	assert(gk_vdec_find_ref_by_ts(&ctx, 0) == &held);
	held.linear = true;
	assert(!gk_vdec_find_ref_by_ts(&ctx, 0));
}

static int vp9_layout(struct gk_vdec_ctx *ctx, struct gk_vdec_frame_buf *frame,
		      u32 flags, u8 refresh_flags)
{
	const struct v4l2_ctrl_vp9_frame control = { .flags = flags };
	const struct v4l2_ctrl_vp9_frame *vp9 = &control;
	struct gk_vp9_pic_cfg cfg = { .width = 640, .height = 480 };
	struct gk_vdec_frame_buf *repair_ref = NULL;
	struct v4l2_vp9_segmentation seg = {};
	bool ten_bit = false, refresh_parsed = true;
	const u64 *ref_ts;
	u32 i;

#include "vp9-layout.inc"
	frame->linear = cfg.linear_en;
	gk_vdec_vp9_commit_state(ctx);
	return 0;
}

static void test_vp9_linear_refresh(void)
{
	struct gk_vdec_dev dev = { .vpss = true };
	struct gk_vdec_frame_buf other = {};
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;

	init_reference(&ctx, &m2m, &dev);
	ctx.src_fmt.pixelformat = V4L2_PIX_FMT_VP9_FRAME;
	gk_vdec_force_linear = 1;
	assert(!vp9_layout(&ctx, &held, V4L2_VP9_FRAME_FLAG_KEY_FRAME, 0xff));
	assert(held.linear && ctx.vp9_gop_linear);
	gk_vdec_force_linear = 0;
	assert(!vp9_layout(&ctx, &other, V4L2_VP9_FRAME_FLAG_INTRA_ONLY, 0));
	assert(!other.linear && ctx.vp9_gop_linear && ctx.vp9_dpb[0] == &held);
	assert(!vp9_layout(&ctx, &held, V4L2_VP9_FRAME_FLAG_INTRA_ONLY, 1));
	assert(!held.linear && !ctx.vp9_gop_linear && ctx.vp9_dpb[0] == &held);
	assert(!vp9_layout(&ctx, &other, 0, 0));
	assert(!other.linear);
}

static int avs_layout(struct gk_vdec_ctx *ctx, u8 type, u32 flags)
{
	const struct v4l2_ctrl_avs_picture picture = {
		.picture_coding_type = type, .picture_structure = V4L2_AVS_PICTURE_STRUCTURE_FRAME,
		.flags = V4L2_AVS_PICTURE_FLAG_PROGRESSIVE_FRAME,
	};
	const struct v4l2_ctrl_avs_decode_params params = { .flags = flags };
	const struct v4l2_ctrl_avs_decode_params *dec = &params;
	const struct v4l2_ctrl_avs_picture *p = &picture;
	struct gk_vdec_frame_buf current_frame = {}, *frame = &current_frame;
	struct gk_vdec_frame_buf *repair_ref = NULL;
	struct gk_avs_pic_cfg cfg = { .width = 640, .height = 480 };
	bool progressive_seq = true;
	u32 i;
	int ret;

#include "avs-layout.inc"
	return cfg.linear_en;
}

static void test_avs_inter_refs(void)
{
	struct gk_vdec_dev dev = { .vpss = true };
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	u32 back = V4L2_AVS_DECODE_PARAM_FLAG_BACKWARD_REF;
	u32 fwd = V4L2_AVS_DECODE_PARAM_FLAG_FORWARD_REF0;

	init_reference(&ctx, &m2m, &dev);
	ctx.src_fmt.pixelformat = V4L2_PIX_FMT_AVS_SLICE;
	held.avs.valid = true;
	held.avs.anchor = true;
	gk_vdec_force_linear = 1;
	assert(avs_layout(&ctx, V4L2_AVS_PICTURE_TYPE_I, 0) == 1);
	assert(avs_layout(&ctx, V4L2_AVS_PICTURE_TYPE_P, 0) == -EINVAL);
	assert(avs_layout(&ctx, V4L2_AVS_PICTURE_TYPE_B, 0) == -EINVAL);
	assert(avs_layout(&ctx, V4L2_AVS_PICTURE_TYPE_P, back) == -EINVAL);
	assert(!avs_layout(&ctx, V4L2_AVS_PICTURE_TYPE_P, fwd));
	assert(!avs_layout(&ctx, V4L2_AVS_PICTURE_TYPE_P, V4L2_AVS_DECODE_PARAM_FLAG_FORWARD_REF1));
	assert(!avs_layout(&ctx, V4L2_AVS_PICTURE_TYPE_B, back));
	assert(!avs_layout(&ctx, V4L2_AVS_PICTURE_TYPE_B, fwd));
	held.y_bytes = held.pitch * held.height;
	assert(avs_layout(&ctx, V4L2_AVS_PICTURE_TYPE_P, fwd) == -EINVAL);
}

static void test_capture_geometry(const char *name)
{
	struct v4l2_ctrl_hevc_sps sps = {
		.bit_depth_luma_minus8 = 2, .bit_depth_chroma_minus8 = 2,
	};
	struct v4l2_ctrl_vp9_frame vp9 = { .profile = 2, .bit_depth = 10 };
	struct v4l2_format out = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT };
	struct v4l2_format cap = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE };
	struct v4l2_selection sel = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE };
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct file file = { .ctx = &ctx };
	bool stateful = !strcmp(name, "geometry-stateful");
	u32 count = gk_vdec_cap_formats_count;
	unsigned int i;

	init_ctx(&ctx, &m2m, 1280, 720, 1280, 720, V4L2_PIX_FMT_NV12);
	gk_vdec_force_linear = -1;
	out.fmt.pix = ctx.src_fmt;
	if (!strcmp(name, "geometry-hevc")) {
		out.fmt.pix.pixelformat = V4L2_PIX_FMT_HEVC_SLICE;
		ctx.ctrl_handler.id = V4L2_CID_STATELESS_HEVC_SPS;
		ctx.ctrl_handler.p_cur.p_hevc_sps = &sps;
	} else if (!strcmp(name, "geometry-vp9")) {
		out.fmt.pix.pixelformat = V4L2_PIX_FMT_VP9_FRAME;
		ctx.ctrl_handler.id = V4L2_CID_STATELESS_VP9_FRAME;
		ctx.ctrl_handler.p_cur.p_vp9_frame = &vp9;
	} else if (!stateful) {
		out.fmt.pix.pixelformat = V4L2_PIX_FMT_H264_SLICE;
		out.fmt.pix.width = 1279;
		out.fmt.pix.height = 711;
		count = 2;
	}
	assert(!gk_vdec_s_fmt(&file, NULL, &out));
	assert(out.fmt.pix.width == 1280 && out.fmt.pix.height == 720);
	for (i = 0; i < count; i++) {
		u32 fmt = gk_vdec_cap_formats[i];
		u32 width = stateful ? 1920 : 1280;
		u32 height = stateful ? 1080 : 720;
		u32 pitch = fmt == V4L2_PIX_FMT_P010 ? width * 2 : ALIGN(width, 64);
		u32 size = pitch * height * 3 / 2;
		struct v4l2_pix_format request = {
			.pixelformat = fmt, .width = 1920, .height = 1080,
		};

		if (fmt == V4L2_PIX_FMT_HISTB_TILED_10) {
			pitch = gk_vdec_vdh_pitch(width);
			size = gk_vdec_recon_size(pitch, height, true);
		}
		cap.fmt.pix = request;
		assert(!gk_vdec_try_fmt(&file, NULL, &cap));
		assert(cap.fmt.pix.width == width && cap.fmt.pix.height == height);
		assert(cap.fmt.pix.bytesperline == pitch && cap.fmt.pix.sizeimage == size);
		cap.fmt.pix = request;
		assert(!gk_vdec_s_fmt(&file, NULL, &cap));
		assert(cap.fmt.pix.width == width && cap.fmt.pix.height == height);
		assert(!gk_vdec_g_fmt(&file, NULL, &cap));
		assert(cap.fmt.pix.pixelformat == fmt && cap.fmt.pix.bytesperline == pitch);
		assert(cap.fmt.pix.sizeimage == size);
		for (sel.target = V4L2_SEL_TGT_COMPOSE; sel.target <= V4L2_SEL_TGT_COMPOSE_PADDED;
		     sel.target++) {
			assert(!gk_vdec_g_selection(&file, NULL, &sel));
			assert(sel.r.width == width && sel.r.height == height);
		}
	}
}

static void test_stateless_depth(bool hevc)
{
	struct v4l2_ctrl_hevc_sps sps = { 0 };
	struct v4l2_ctrl_hevc_sps main10 = { .bit_depth_luma_minus8 = 2 };
	struct v4l2_ctrl_vp9_frame vp9 = { .bit_depth = 8 };
	struct v4l2_ctrl_vp9_frame profile2 = { .profile = 2, .bit_depth = 8 };
	union v4l2_ctrl_ptr low;
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct file file = { .ctx = &ctx };
	struct v4l2_ctrl *ctrl = &ctx.ctrl_handler;
	struct v4l2_format fmt = { .type = 2 };
	u32 i;

	init_ctx(&ctx, &m2m, 640, 480, 640, 480, V4L2_PIX_FMT_P010);
	ctrl->priv = &ctx;
	fmt.fmt.pix = ctx.src_fmt;
	if (hevc) {
		fmt.fmt.pix.pixelformat = V4L2_PIX_FMT_HEVC_SLICE;
		ctrl->id = V4L2_CID_STATELESS_HEVC_SPS;
		low.p_hevc_sps = &sps;
		ctrl->p_new.p_hevc_sps = &main10;
	} else {
		fmt.fmt.pix.pixelformat = V4L2_PIX_FMT_VP9_FRAME;
		ctrl->id = V4L2_CID_STATELESS_VP9_FRAME;
		low.p_vp9_frame = &vp9;
		ctrl->p_new.p_vp9_frame = &profile2;
	}
	ctrl->p_cur = low;
	assert(!gk_vdec_s_fmt(&file, NULL, &fmt));
	assert(ctx.dst_fmt.pixelformat == V4L2_PIX_FMT_NV12);
	fmt.type = 1;
	check_cap_formats(&ctx, gk_vdec_cap_formats, 2);
	for (i = 2; i < gk_vdec_cap_formats_count; i++) {
		fmt.fmt.pix = ctx.dst_fmt;
		fmt.fmt.pix.pixelformat = gk_vdec_cap_formats[i];
		assert(!gk_vdec_try_fmt(&file, NULL, &fmt));
		assert(fmt.fmt.pix.pixelformat == V4L2_PIX_FMT_NV12);
		fmt.fmt.pix.pixelformat = gk_vdec_cap_formats[i];
		assert(!gk_vdec_s_fmt(&file, NULL, &fmt));
		assert(ctx.dst_fmt.pixelformat == V4L2_PIX_FMT_NV12);
	}

	assert(gk_vdec_s_ctrl(ctrl) == -EINVAL);
	main10.bit_depth_chroma_minus8 = 2;
	profile2.bit_depth = 10;
	assert(!gk_vdec_s_ctrl(ctrl));
	ctrl->p_cur = ctrl->p_new;
	check_cap_formats(&ctx, gk_vdec_cap_formats, 4);
	for (i = 0; i < gk_vdec_cap_formats_count; i++) {
		fmt.fmt.pix.pixelformat = gk_vdec_cap_formats[i];
		assert(!gk_vdec_try_fmt(&file, NULL, &fmt));
		assert(fmt.fmt.pix.pixelformat == gk_vdec_cap_formats[i]);
		assert(!gk_vdec_s_fmt(&file, NULL, &fmt));
		assert(ctx.dst_fmt.pixelformat == gk_vdec_cap_formats[i]);
	}
	ctrl->p_new = low;
	m2m.dst_vq.busy = true;
	assert(gk_vdec_s_ctrl(ctrl) == -EBUSY);
	assert(ctx.dst_fmt.pixelformat == V4L2_PIX_FMT_HISTB_TILED_10);
	check_cap_formats(&ctx, gk_vdec_cap_formats, 4);
	m2m.dst_vq.busy = false;
	assert(!gk_vdec_s_ctrl(ctrl));
	ctrl->p_cur = low;
	check_cap_formats(&ctx, gk_vdec_cap_formats, 2);
	assert(!gk_vdec_g_fmt(&file, NULL, &fmt));
	assert(fmt.fmt.pix.pixelformat == V4L2_PIX_FMT_NV12);
}

static void test_avs2_enum_fmt(void)
{
	static const u32 formats[] = {
		V4L2_PIX_FMT_NV12, V4L2_PIX_FMT_NV21,
		V4L2_PIX_FMT_P010, V4L2_PIX_FMT_HISTB_TILED_10,
	};
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_avs2 avs = { 0 };

	init_ctx(&ctx, &m2m, 640, 480, 640, 480, V4L2_PIX_FMT_NV12);
	ctx.src_fmt.pixelformat = V4L2_PIX_FMT_MPEG1;
	check_cap_formats(&ctx, formats, 2);

	ctx.src_fmt.pixelformat = V4L2_PIX_FMT_AVS2;
	check_cap_formats(&ctx, formats, 4);
	ctx.avs2 = &avs;
	gk_vdec_sf_init(&avs.sf, 8, false, true);
	m2m.src_vq.streaming = true;
	check_cap_formats(&ctx, formats, 4);
	avs2_sequence(&ctx, 640, 480, 10, true);
	check_cap_formats(&ctx, formats + 2, 2);
	avs2_sequence(&ctx, 640, 480, 8, true);
	check_cap_formats(&ctx, formats, 2);
}

static void test_avs2_seek_retained_sequence(void)
{
	/* Progressive I picture and one slice, with no sequence header. */
	u8 picture[] = {
		0, 0, 1, 0xb3, 0xff, 0xff, 0xff, 0xff, 0, 0x28, 0x19, 0x2d, 0xc0,
		0, 0, 1, 0, 0, 0x80,
	};
	u8 data[sizeof(picture) + SZ_4K];
	struct vb2_v4l2_buffer src = {
		.vb2_buf = { .vaddr = picture, .bytesused = sizeof(picture) },
	};
	struct gk_vdec_avs2 avs = { 0 };
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct file file = { .ctx = &ctx };
	struct v4l2_buffer buf = { .type = 1 };

	init_ctx(&ctx, &m2m, 640, 480, 640, 480, V4L2_PIX_FMT_NV12);
	ctx.avs2 = &avs;
	ctx.bitstream.cpu = data;
	ctx.bitstream.size = sizeof(data);
	gk_avs2_dpb_init(&avs.dpb);
	gk_vdec_sf_init(&avs.sf, 8, false, true);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.streaming = true;
	m2m.dst_vq.busy = true;
	m2m.dst_ready = 2;
	capture.vb2_buf.vb2_queue = &m2m.dst_vq;
	assert(!gk_vdec_avs2_start_streaming(&ctx, false));
	avs2_sequence(&ctx, 640, 480, 8, true);
	avs2_sequence(&ctx, 1280, 720, 8, true);
	avs.dpb.sequence.lcu_log2 = 6;
	assert(g_src_change_count == 1 && m2m.stopped);
	assert(!gk_vdec_dqbuf(&file, NULL, &buf) && (buf.flags & V4L2_BUF_FLAG_LAST));

	gk_vdec_avs2_stop_streaming(&ctx, true);
	m2m.src_vq.streaming = false;
	assert(avs.dpb.sequence_valid && !avs.sf.format_reported && !avs.sf.capture_configured);
	assert(!gk_vdec_avs2_start_streaming(&ctx, true));
	m2m.src_vq.streaming = true;
	capture.flags = 0;
	capture.vb2_buf.bytesused = ctx.cap_sizeimage;
	m2m.src = &src;
	assert(gk_vdec_avs2_job_ready(&ctx));
	assert(gk_avs2_parse_source(&ctx, &src) == 1);
	assert(avs.au_valid && !avs.au.sequence_present && avs.au.picture.type == GK_AVS2_I);
	assert(avs.sf.format_reported && !avs.sf.capture_configured);
	assert(ctx.dst_fmt.width == 1280 && ctx.dst_fmt.height == 720);
	assert(g_src_change_count == 2 && m2m.stopped && !gk_vdec_avs2_job_ready(&ctx));
	assert(!gk_vdec_dqbuf(&file, NULL, &buf) && (buf.flags & V4L2_BUF_FLAG_LAST));
	assert(!g_eos_count && !capture.vb2_buf.bytesused && !m2m.dst_ready);
	assert(g_trace_len == 6 && g_trace[3] == OP_EVENT_SOURCE_CHANGE);
	assert(g_trace[4] == OP_MARK_STOPPED && g_trace[5] == OP_BUF_DONE);
}

static void test_start_drc_10bit(u32 pixfmt, u8 depth)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_avs2 avs = { 0 };
	struct gk_vdec_sf *sf = &avs.sf;

	init_ctx(&ctx, &m2m, 1280, 720, 1280, 720, pixfmt);
	ctx.avs2 = &avs;
	gk_vdec_sf_init(sf, 8, false, true);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.streaming = true;
	m2m.dst_vq.busy = true;
	m2m.dst_ready = 2;
	assert(!gk_vdec_sf_start_cap(&ctx, sf));
	avs2_sequence(&ctx, 1280, 720, 10, true);
	assert(!g_src_change_count);
	avs2_sequence(&ctx, 640, 480, depth, true);
	assert(g_src_change_count == 1 && m2m.stopped && (g_last_buf_flags & V4L2_BUF_FLAG_LAST));
	assert(ctx.dst_fmt.sizeimage < ctx.cap_sizeimage);
	assert(ctx.dst_fmt.pixelformat == (depth == 10 ? pixfmt : V4L2_PIX_FMT_NV12));
	if (depth == 10)
		assert(ctx.dst_fmt.bytesperline == gk_vdec_vdh_pitch(640));
	assert(!gk_vdec_sf_decoder_cmd(&ctx, sf, &avs.lock, V4L2_DEC_CMD_START));
	assert(sf->cap_width == 640 && sf->cap_height == 480);
	assert(sf->cap_pixfmt == ctx.dst_fmt.pixelformat);
	assert(gk_vdec_sf_capture_ready(&ctx, sf) && !m2m.stopped && m2m.schedules == 1);

	/* Growing past the original allocation still requires new buffers. */
	avs2_sequence(&ctx, 1920, 1088, 10, true);
	assert(g_src_change_count == 2 && !m2m.dst_ready);
	assert(ctx.dst_fmt.pixelformat == (depth == 10 ? pixfmt : V4L2_PIX_FMT_P010));
	assert(ctx.dst_fmt.sizeimage > m2m.dst_vq.bufs[0].planes[0].length);
	assert(gk_vdec_sf_decoder_cmd(&ctx, sf, &avs.lock, V4L2_DEC_CMD_START) == -EBUSY);
	assert(m2m.stopped && !sf->capture_configured && ctx.stale_last == 1);
	assert(m2m.schedules == 1);
}

static void test_seek_drc(bool grow)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_mpeg1 mp = { 0 };
	struct vb2_v4l2_buffer keyframe = { 0 };
	u32 w = grow ? 1280 : 320;
	u32 old_size;

	start_stream(&ctx, &m2m, &mp.sf);
	ctx.mpeg1 = &mp;
	old_size = ctx.dst_fmt.sizeimage;
	gk_mpeg1_update_format(&ctx, &mp, 640, 480, 640, 480, NULL);
	if (grow)
		m2m.dst_ready = 0;
	gk_mpeg1_update_format(&ctx, &mp, w, 480, w, 480, NULL);
	assert(m2m.stopped && !mp.sf.capture_configured && g_src_change_count == 1);
	seek_mpeg1(&ctx);
	assert(!ctx.drc_last_pending);
	m2m.src = &keyframe;
	mp.au_valid = true;
	gk_mpeg1_update_format(&ctx, &mp, w, 480, w, 480, NULL);
	if (grow) {
		assert(!ctx.stale_last && g_src_change_count == 2);
		assert(ctx.drc_last_pending && ctx.cap_sizeimage == old_size);
		assert(!gk_vdec_mpeg1_job_ready(&ctx));
		m2m.dst_ready = 1;
		gk_vdec_sf_try_last(&ctx);
		assert(g_last_buf_flags & V4L2_BUF_FLAG_LAST);
		assert(!ctx.drc_last_pending && !mp.sf.capture_configured);
	} else {
		assert(ctx.stale_last == 1 && g_src_change_count == 1);
		assert(mp.sf.capture_configured && gk_vdec_mpeg1_job_ready(&ctx));
	}
}

static void test_unread_last(const char *name)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_mpeg1 mp = { 0 };
	struct file file = { .ctx = &ctx };
	struct v4l2_buffer buf = { .type = 1 };
	struct vb2_v4l2_buffer fresh = { .flags = V4L2_BUF_FLAG_PFRAME };
	bool start = !strcmp(name, "start-unread-last");
	bool read = !strcmp(name, "seek-dequeued-last");
	u32 count = !strcmp(name, "seek-multiple-last") ? 2 : 1;
	u32 schedules, i;

	start_stream(&ctx, &m2m, &mp.sf);
	ctx.mpeg1 = &mp;
	capture.vb2_buf.vb2_queue = fresh.vb2_buf.vb2_queue = &m2m.dst_vq;
	for (i = 0; i < count; i++) {
		assert(!gk_vdec_sf_decoder_cmd(&ctx, &mp.sf, &mp.lock, V4L2_DEC_CMD_STOP));
		assert(gk_vdec_sf_end_drain(&ctx, &mp.sf, NULL));
		if (read) {
			assert(!gk_vdec_dqbuf(&file, NULL, &buf));
			assert(buf.flags & V4L2_BUF_FLAG_LAST);
			assert(gk_vdec_dqbuf(&file, NULL, &buf) == -EPIPE);
		}
		if (start)
			assert(!gk_vdec_sf_decoder_cmd(&ctx, &mp.sf, &mp.lock, V4L2_DEC_CMD_START));
		else
			seek_mpeg1(&ctx);
		assert(!m2m.dst_vq.last_buffer_dequeued);
	}
	assert(ctx.stale_last == (read ? 0 : count));
	if (!strcmp(name, "seek-capture-off")) {
		gk_vdec_mpeg1_stop_streaming(&ctx, false);
		m2m.dst_vq.head = m2m.dst_vq.tail = 0;
		assert(!ctx.stale_last && !gk_vdec_mpeg1_start_streaming(&ctx, false));
	}

	/* Finish a fresh frame and a new STOP before reading the previous run. */
	gk_vdec_sf_finish_dst(&ctx, &fresh, false, false);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &mp.sf, &mp.lock, V4L2_DEC_CMD_STOP));
	assert(gk_vdec_sf_end_drain(&ctx, &mp.sf, NULL));
	schedules = m2m.schedules;
	count = ctx.stale_last;
	for (i = 0; i < count; i++) {
		assert(!gk_vdec_dqbuf(&file, NULL, &buf) && (buf.flags & V4L2_BUF_FLAG_LAST));
		assert(!m2m.dst_vq.last_buffer_dequeued);
	}
	assert(!ctx.stale_last && m2m.schedules == schedules + count);
	assert(!gk_vdec_dqbuf(&file, NULL, &buf) && buf.flags == V4L2_BUF_FLAG_PFRAME);
	assert(!gk_vdec_dqbuf(&file, NULL, &buf) && (buf.flags & V4L2_BUF_FLAG_LAST));
	assert(gk_vdec_dqbuf(&file, NULL, &buf) == -EPIPE);
}

static void test_stop_noop(void)
{
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_ctx ctx;
	struct gk_vdec_sf sf;
	struct mutex lock = { 0 };

	init_ctx(&ctx, &m2m, 640, 480, 640, 480, V4L2_PIX_FMT_NV12);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, NULL, NULL, V4L2_DEC_CMD_STOP));
	assert(!m2m.is_draining && !g_trace_len);
	gk_vdec_sf_init(&sf, 16, false, false);
	m2m.src_vq.streaming = true;
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &sf, &lock, V4L2_DEC_CMD_STOP));
	m2m.src_vq.streaming = false;
	m2m.dst_vq.streaming = true;
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &sf, &lock, V4L2_DEC_CMD_STOP));
	assert(!m2m.is_draining && !g_trace_len && sf.stop == GK_STOP_NONE);
}

static void test_stop_empty(const char *name)
{
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_ctx ctx;
	struct gk_vdec_mpeg1 mp = { 0 };
	struct file file = { .ctx = &ctx };
	struct v4l2_buffer buf = { .type = 1 };

	start_stream(&ctx, &m2m, &mp.sf);
	ctx.mpeg1 = &mp;
	histb_mpeg1_init(&mp.decoder);
	capture.vb2_buf.vb2_queue = &m2m.dst_vq;
	if (!strncmp(name, "stop-seek-grow", 14)) {
		gk_mpeg1_update_format(&ctx, &mp, 640, 480, 640, 480, NULL);
		gk_mpeg1_update_format(&ctx, &mp, 1280, 720, 1280, 720, NULL);
		assert(m2m.stopped && g_src_change_count == 1);
		assert(!gk_vdec_dqbuf(&file, NULL, &buf) && (buf.flags & V4L2_BUF_FLAG_LAST));
		seek_mpeg1(&ctx);
		assert(!mp.sf.capture_configured && !mp.sf.format_reported);
		assert(!gk_vdec_sf_capture_ready(&ctx, &mp.sf));
		trace_reset();
	} else if (!strcmp(name, "stop-seek-eof")) {
		gk_mpeg1_update_format(&ctx, &mp, 640, 480, 640, 480, NULL);
		seek_mpeg1(&ctx);
	} else {
		ctx.src_seq = 0;
	}
	capture.flags = 0;
	capture.vb2_buf.bytesused = m2m.dst_vq.bufs[0].planes[0].length;
	if (!strcmp(name, "stop-late-capture") || !strcmp(name, "stop-seek-grow-late"))
		m2m.dst_ready = 0;

	assert(!ctx.src_seq && !m2m.src);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &mp.sf, &mp.lock, V4L2_DEC_CMD_STOP));
	assert(mp.sf.stop == GK_STOP_DRAINING && m2m.is_draining && m2m.schedules == 1);
	if (!m2m.dst_ready) {
		struct vb2_buffer *vb = &capture.vb2_buf;

		assert(!gk_vdec_mpeg1_job_ready(&ctx) && !g_trace_len);
		vb->num_planes = 1;
		vb->vaddr = &capture;
		vb->bytesused = 0;
		vb->planes[0].length = m2m.dst_vq.bufs[0].planes[0].length - 1;
		assert(gk_vdec_buf_prepare(vb) == -EINVAL);
		vb->planes[0].length++;
		assert(!gk_vdec_buf_prepare(vb) && vb->bytesused == vb->planes[0].length);
		m2m.dst_ready++;
	}
	assert(gk_vdec_mpeg1_job_ready(&ctx));
	assert(!histb_mpeg1_next_output(&mp.decoder, true, &mp.output));
	assert(gk_mpeg1_end_drain(&ctx, &mp, NULL));
	assert(!capture.vb2_buf.bytesused && m2m.stopped && !m2m.is_draining);
	assert(g_trace_len == 3 && g_trace[0] == OP_MARK_STOPPED);
	assert(g_trace[1] == OP_BUF_DONE && g_trace[2] == OP_EVENT_EOS);
	assert(!gk_vdec_dqbuf(&file, NULL, &buf) && (buf.flags & V4L2_BUF_FLAG_LAST));
	assert(gk_vdec_dqbuf(&file, NULL, &buf) == -EPIPE);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &mp.sf, &mp.lock, V4L2_DEC_CMD_STOP));
	assert(g_eos_count == 1 && m2m.schedules == 1 && !gk_vdec_mpeg1_job_ready(&ctx));
}

static void test_stop_pending_frames(void)
{
	struct gk_vdec_avs2 avs = { 0 };
	struct gk_vdec_mpeg1 mp1 = { 0 };
	struct gk_vdec_mpeg4 mp4 = { 0 };
	struct gk_vdec_vc1 vc = { .pending_disp = -1 };
	struct gk_vdec_vp6 vp6 = { 0 };
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_ctx ctx;

	init_ctx(&ctx, &m2m, 1280, 720, 640, 480, V4L2_PIX_FMT_NV12);
	m2m.src_vq.streaming = true;
	m2m.dst_vq.streaming = true;
	m2m.dst_ready = 1;
	ctx.avs2 = &avs;
	ctx.mpeg1 = &mp1;
	ctx.mpeg4 = &mp4;
	ctx.vc1 = &vc;
	ctx.vp6 = &vp6;
	avs.sf.stop = GK_STOP_DRAINING;
	avs.dpb.frame[0].reference = true;
	mp1.sf.stop = GK_STOP_DRAINING;
	mp4.sf.stop = GK_STOP_DRAINING;
	vc.sf.stop = GK_STOP_DRAINING;
	vp6.sf.stop = GK_STOP_DRAINING;
	assert(gk_vdec_avs2_job_ready(&ctx) && gk_vdec_mpeg1_job_ready(&ctx));
	assert(gk_vdec_mpeg4_job_ready(&ctx) && gk_vdec_vc1_job_ready(&ctx));
	assert(gk_vdec_vp6_job_ready(&ctx));

	/* A delayed frame still needs a compatible destination, even during STOP. */
	avs.dpb.frame[0].output = true;
	mp1.decoder.frame[0].output = true;
	mp4.display.pending = true;
	vc.pending_disp = 0;
	vp6.output_valid = true;
	assert(!gk_vdec_avs2_job_ready(&ctx) && !gk_vdec_mpeg1_job_ready(&ctx));
	assert(!gk_vdec_mpeg4_job_ready(&ctx) && !gk_vdec_vc1_job_ready(&ctx));
	assert(!gk_vdec_vp6_job_ready(&ctx));
}

static void test_stop_cancel(void)
{
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_ctx ctx;
	struct gk_vdec_sf sf;
	struct mutex lock = { 0 };
	struct vb2_v4l2_buffer boundary = { 0 };

	start_stream(&ctx, &m2m, &sf);
	m2m.src = m2m.tail = &boundary;
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &sf, &lock, V4L2_DEC_CMD_STOP));
	assert(sf.stop == GK_STOP_QUEUED && m2m.last_src_buf == &boundary);
	m2m.dst_vq.streaming = false;
	gk_vdec_sf_stop_cap(&ctx, &sf);
	assert(!m2m.is_draining && !m2m.last_src_buf && sf.stop == GK_STOP_NONE);
	m2m.dst_vq.streaming = true;
	assert(!gk_vdec_sf_start_cap(&ctx, &sf));
	gk_vdec_sf_finish_src(&ctx, &sf, &boundary, 0);
	assert(!gk_vdec_sf_draining(&sf));
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &sf, &lock, V4L2_DEC_CMD_STOP));
	assert(sf.stop == GK_STOP_DRAINING);
	m2m.dst_vq.streaming = false;
	gk_vdec_sf_stop_cap(&ctx, &sf);
	m2m.dst_vq.streaming = true;
	assert(!gk_vdec_sf_start_cap(&ctx, &sf));
	assert(!m2m.is_draining && !gk_vdec_sf_draining(&sf));
	assert(!g_eos_count && !g_last_buf_flags && !ctx.drc_last_pending);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &sf, &lock, V4L2_DEC_CMD_STOP));
}

static void test_stop_drc(void)
{
	struct gk_vdec_vp6 vp6 = { 0 };
	struct cv200_vp6_pending pending = vp6_geometry(40, 30);
	struct vb2_v4l2_buffer boundary = { 0 }, post = { 0 };
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_ctx ctx;
	struct mutex lock = { 0 };

	start_stream(&ctx, &m2m, &vp6.sf);
	vp6.sf.cap_uses_display = true;
	gk_vp6_set_geometry(&ctx, &vp6, &pending);
	m2m.src = m2m.tail = &boundary;
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &vp6.sf, &lock, V4L2_DEC_CMD_STOP));
	m2m.tail = &post;
	pending.model.coded_cols = pending.model.display_cols = 20;
	pending.model.coded_rows = pending.model.display_rows = 15;
	gk_vp6_set_geometry(&ctx, &vp6, &pending);
	assert(g_src_change_count == 1 && !g_eos_count);
	assert(m2m.stopped && !m2m.is_draining && g_last_buf_flags & V4L2_BUF_FLAG_LAST);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &vp6.sf, &lock, V4L2_DEC_CMD_START));
	assert(!m2m.stopped && m2m.is_draining && m2m.last_src_buf == &boundary);
	gk_vdec_sf_finish_src(&ctx, &vp6.sf, &boundary, 0);
	assert(vp6.sf.stop == GK_STOP_DRAINING);
	capture.flags = 0;
	assert(gk_vdec_sf_end_drain(&ctx, &vp6.sf, NULL));
	assert(g_eos_count == 1 && m2m.stopped && g_last_buf_flags & V4L2_BUF_FLAG_LAST);
	assert(m2m.dst_ready == 1 && m2m.tail == &post && !m2m.last_src_buf);
}

static void restart_after_last(struct gk_vdec_ctx *ctx, struct gk_vdec_sf *sf,
			       struct mutex *lock)
{
	assert(g_last_buf_flags & V4L2_BUF_FLAG_LAST);
	assert(g_last_buf_state == VB2_BUF_STATE_DONE && g_eos_count == 1);
	assert(ctx->fh.m2m_ctx->stopped);
	assert(!gk_vdec_sf_decoder_cmd(ctx, sf, lock, V4L2_DEC_CMD_START));
	assert(!ctx->fh.m2m_ctx->stopped && !gk_vdec_sf_draining(sf));
}

static void test_mpeg1_anchor(void)
{
	struct gk_vdec_mpeg1 mp = { 0 };
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_ctx ctx;

	start_stream(&ctx, &m2m, &mp.sf);
	histb_mpeg1_init(&mp.decoder);
	mp.au.picture_present = true;
	mp.au.slice_count = 1;
	mp.au.picture.picture_coding_type = V4L2_MPEG2_PIC_CODING_TYPE_I;
	assert(!histb_mpeg1_prepare(&mp.decoder, &mp.au, 0, 77, &mp.job));
	histb_mpeg1_complete(&mp.decoder, &mp.job, true);
	mp.surface[0].recon_valid = true;
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &mp.sf, &mp.lock, V4L2_DEC_CMD_STOP));
	assert(histb_mpeg1_next_output(&mp.decoder, true, &mp.output) == 1);
	mp.output_valid = true;
	gk_mpeg1_emit(&ctx, &mp);
	restart_after_last(&ctx, &mp.sf, &mp.lock);
	mp.au.picture.picture_coding_type = V4L2_MPEG2_PIC_CODING_TYPE_P;
	assert(!histb_mpeg1_prepare(&mp.decoder, &mp.au, 1, 88, &mp.job));
	assert(mp.job.forward == 0 && mp.surface[0].recon_valid);
}

static void test_mpeg4_anchor(void)
{
	struct gk_vdec_mpeg4 mp = { 0 };
	struct histb_mpeg4_display_plan plan;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_ctx ctx;

	start_stream(&ctx, &m2m, &mp.sf);
	mp.parser.vol.interlaced = 1;
	gk_mpeg4_update_format(&ctx, &mp, 640, 480, NULL);
	assert(ctx.dst_fmt.field == V4L2_FIELD_INTERLACED);
	mp.have_anchor = true;
	mp.surface[0].recon_valid = mp.surface[1].recon_valid = true;
	mp.parser.have_non_b_time = 1;
	mp.parser.last_non_b_time = 77;
	mp.frame.vol = mp.parser.vol;
	mp.frame.vop.coding_type = HISTB_MPEG4_P_VOP;
	mp.frame.vop.top_field_first = 1;
	assert(!gk_mpeg4_plan_decode_output(&ctx, &mp, 1, 77) && mp.display.pending);
	mp.frame.vop.coding_type = HISTB_MPEG4_B_VOP;
	mp.frame.vop.top_field_first = 0;
	assert(!gk_mpeg4_plan_decode_output(&ctx, &mp, 2, 55));
	gk_mpeg4_emit(&ctx, &mp);
	assert(capture.field == V4L2_FIELD_INTERLACED_BT);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &mp.sf, &mp.lock, V4L2_DEC_CMD_STOP));
	assert(!histb_mpeg4_plan_drain(&mp.display, &plan) && plan.release_pending);
	gk_mpeg4_queue_output(&ctx, &mp, 1, 77, HISTB_MPEG4_P_VOP);
	gk_mpeg4_emit(&ctx, &mp);
	assert(capture.field == V4L2_FIELD_INTERLACED_TB);
	restart_after_last(&ctx, &mp.sf, &mp.lock);
	assert(mp.have_anchor && mp.latest_slot == 1 && gk_mpeg4_find_slot(&mp) == 2);
	assert(mp.parser.have_non_b_time && mp.parser.last_non_b_time == 77);
}

static void test_vp6_geometry_failure(void)
{
	u8 key[128] = { 0, 0x42, 30, 40, 30, 40 };
	u8 smaller[128] = { 0, 0x42, 15, 20, 15, 20 };
	u8 pred[128] = { 0x80 };
	u8 worker[CV200_VP6_WORKER_SIZE], data[256];
	struct vb2_v4l2_buffer src = {
		.vb2_buf = { .vaddr = key, .bytesused = sizeof(key) },
	};
	struct gk_vdec_vp6 vp6 = {
		.worker.cpu = worker, .previous = -1, .golden = -1, .display_slot = -1,
	};
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;

	start_stream(&ctx, &m2m, &vp6.sf);
	ctx.vp6 = &vp6;
	vp6.sf.cap_uses_display = true;
	ctx.src_fmt.pixelformat = V4L2_PIX_FMT_VP6F;
	ctx.bitstream.cpu = data;
	ctx.bitstream.size = sizeof(data);
	src.vb2_buf.planes[0].length = sizeof(key);
	m2m.src = &src;
	gk_vdec_vp6_device_run(&ctx);
	assert(!m2m.src && vp6.have_model && vp6.previous >= 0 && vp6.golden >= 0);

	/* Stage a smaller keyframe, then fail hardware submission after DRC. */
	src.vb2_buf.vaddr = smaller;
	m2m.src = &src;
	gk_vdec_vp6_device_run(&ctx);
	assert(m2m.stopped && vp6.staged && vp6.previous < 0 && vp6.golden < 0);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &vp6.sf, &vp6.lock, V4L2_DEC_CMD_START));
	vp6_hw_result = -EIO;
	gk_vdec_vp6_device_run(&ctx);
	assert(!m2m.src && g_last_buf_state == VB2_BUF_STATE_ERROR);
	assert(!vp6.have_model && !vp6.staged);
	vp6_hw_result = 0;
	src.vb2_buf.vaddr = pred;
	assert(gk_vp6_stage(&ctx, &vp6, &src) == -EINVAL);
	m2m.src = &src;
	gk_vdec_vp6_device_run(&ctx);
	assert(!m2m.src && g_last_buf_state == VB2_BUF_STATE_ERROR);
	assert(g_src_change_count == 1 && vp6.sf.coded_width == 320);

	src.vb2_buf.vaddr = smaller;
	m2m.src = &src;
	gk_vdec_vp6_device_run(&ctx);
	assert(!m2m.src && vp6.have_model && vp6.golden >= 0);
	src.vb2_buf.vaddr = pred;
	assert(gk_vp6_stage(&ctx, &vp6, &src) == 1);
}

static void test_avs2_alternate(void)
{
	struct gk_vdec_avs2 avs = { 0 };
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct file file = { .ctx = &ctx };
	struct v4l2_format fmt = { .type = 1 };
	const bool top[] = { true, false, false, true, true, true, false, true, false };
	const u32 seq[] = { 0, 0, 1, 1, 2, 3, 3, 4, 5 };
	unsigned int i;

	start_stream(&ctx, &m2m, &avs.sf);
	ctx.avs2 = &avs;
	ctx.src_fmt.pixelformat = V4L2_PIX_FMT_AVS2;
	avs.dpb.sequence.field_coded = true;
	avs2_sequence(&ctx, 640, 480, 8, false);
	assert(!gk_vdec_g_fmt(&file, NULL, &fmt));
	assert(fmt.fmt.pix.field == V4L2_FIELD_ALTERNATE);
	assert(!gk_vdec_try_fmt(&file, NULL, &fmt));
	assert(fmt.fmt.pix.field == V4L2_FIELD_ALTERNATE);
	for (i = 0; i < ARRAY_SIZE(top); i++) {
		if (i == 8)
			gk_avs2_dpb_clear(&avs.dpb);
		avs.output.top_field = top[i];
		avs.output_valid = true;
		m2m.dst_ready = 1;
		gk_avs2_emit(&ctx);
		assert(capture.field == (top[i] ? V4L2_FIELD_TOP : V4L2_FIELD_BOTTOM));
		assert(capture.sequence == seq[i]);
	}
}

static void test_avs2_anchor(enum v4l2_field field)
{
	struct gk_vdec_avs2 avs = { 0 };
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_ctx ctx;
	struct v4l2_pix_format fmt;
	bool progressive = field == V4L2_FIELD_NONE;

	start_stream(&ctx, &m2m, &avs.sf);
	ctx.avs2 = &avs;
	gk_avs2_dpb_init(&avs.dpb);
	avs2_sequence(&ctx, 640, 480, 8, progressive);
	avs.au.sequence = avs.dpb.sequence;
	fmt = ctx.dst_fmt;
	assert(fmt.field == (progressive ? V4L2_FIELD_NONE : V4L2_FIELD_INTERLACED));
	gk_vdec_sf_try_cap_fmt(&ctx, &avs.sf, &fmt);
	assert(fmt.field == ctx.dst_fmt.field);
	avs.au.picture.structure = 1;
	avs.au.picture.progressive = progressive;
	avs.au.picture.top_first = field == V4L2_FIELD_INTERLACED_TB;
	avs.au.picture_present = true;
	avs.au.slice_count = 1;
	avs.au.picture.intra = true;
	avs.au.picture.type = GK_AVS2_I;
	avs.au.picture.rcs.referred = true;
	assert(!gk_avs2_prepare_job(&avs.dpb, &avs.au, 0, 77, &avs.job));
	gk_avs2_complete_job(&avs.dpb, &avs.job, true);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &avs.sf, &avs.lock, V4L2_DEC_CMD_STOP));
	assert(gk_avs2_next_output(&avs.dpb, true, &avs.output) == 1);
	avs.output_valid = true;
	gk_avs2_emit(&ctx);
	assert(capture.field == field);
	restart_after_last(&ctx, &avs.sf, &avs.lock);
	avs.au.picture.intra = false;
	avs.au.picture.type = GK_AVS2_P;
	avs.au.picture.doi = 1;
	avs.au.picture.rcs.count = 1;
	avs.au.picture.rcs.delta[0] = 1;
	assert(!gk_avs2_prepare_job(&avs.dpb, &avs.au, 1, 88, &avs.job));
	assert(avs.job.ref_count == 1 && avs.job.ref[0] == 0);
}

static void test_reset_mask(void)
{
	struct gk_vdec_dev dev = { .failed_resets = GK_WRAP_RESET_SCD };

	mutex_lock(&dev.hw_lock);
	assert(gk_vdec_hw_recover(&dev, GK_WRAP_RESET_SCD) == -EIO);
	assert(dev.clock_gated && dev.pending_reset == GK_WRAP_RESET_SCD);
	assert(gk_vdec_hw_recover(&dev, GK_WRAP_RESET_MDMA) == -EIO);
	assert(dev.pending_reset == GK_WRAP_RESET_SCD);
	dev.failed_resets |= GK_WRAP_RESET_VDH;
	assert(gk_vdec_hw_recover(&dev, GK_WRAP_RESET_BPD) == -EIO);
	assert(dev.pending_reset == (GK_WRAP_RESET_SCD | GK_WRAP_RESET_VDH));
	dev.failed_resets = 0;
	assert(!gk_vdec_hw_recover(&dev, 0) && !dev.pending_reset);
	mutex_unlock(&dev.hw_lock);
}

static void test_mdma_header(void)
{
	/* A 256x256 tiled surface stores low bits after both 8-bit planes. */
	const struct gk_vdec_frame_buf fmt10 = {
		.pitch = 256, .y_bytes = 0x10000, .ten_bit = true,
		.stride_2b = 64, .offset_2b = 0x18000, .y_bytes_2b = 0x4000,
	};
	const struct gk_vdec_frame_buf fmt8 = { .pitch = 256, .y_bytes = 0x10000 };
	__le32 msg[12] = { 0 };

	gk_vdec_mdma_write_hdr(msg, SZ_1M, SZ_2M, &fmt10, 8, 8, 1, 5, 0);
	assert((le32toh(msg[7]) >> 26) == 10);
	assert(le32toh(msg[8]) == fmt10.stride_2b);
	assert(le32toh(msg[9]) == fmt10.offset_2b);
	assert(le32toh(msg[10]) == fmt10.y_bytes_2b);
	assert(le32toh(msg[11]) == fmt10.pitch);

	/* The next 8-bit repair must clear all three low-bit fields. */
	gk_vdec_mdma_write_hdr(msg, SZ_1M, SZ_2M, &fmt8, 8, 8, 1, 5, 0);
	assert((le32toh(msg[7]) >> 26) == 8);
	assert(!msg[8] && !msg[9] && !msg[10]);
	assert(le32toh(msg[11]) == fmt8.pitch);
}

static void test_concealment(void)
{
	struct gk_vdec_dev dev = { 0 };
	struct gk_vdec_ctx ctx = { .vdec = &dev };
	struct gk_vdec_hw_result res = { 0 };
	struct gk_vdec_frame_buf clean = { 0 }, damaged = { 0 };

	ctx.job_repair.cur = &damaged;
	assert(!gk_vdec_mdma_repair(&ctx, &res) && !damaged.decode_error);
	res.needs_repair = true;
	assert(!gk_vdec_mdma_repair(&ctx, &res) && damaged.decode_error);
	gk_vdec_use_ref(&ctx, &clean);
	assert(!ctx.job_ref_error);
	gk_vdec_use_ref(&ctx, &damaged);
	assert(ctx.job_ref_error);
	res.repair_result = -EINVAL;
	assert(!gk_vdec_mdma_repair(&ctx, &res) && dev.jobs_err == 1);
	res.repair_result = -EIO;
	assert(gk_vdec_mdma_repair(&ctx, &res) == -EIO && dev.jobs_err == 2);
}

static void vc1_submit_au(struct gk_vdec_ctx *ctx, u8 *data, u32 size, u64 timestamp)
{
	struct v4l2_m2m_ctx *m2m = ctx->fh.m2m_ctx;
	struct vb2_v4l2_buffer src = {
		.vb2_buf = { .vaddr = data, .bytesused = size, .timestamp = timestamp },
	};

	m2m->src = &src;
	m2m->tail = &src;
	assert(gk_vdec_vc1_job_ready(ctx));
	gk_vdec_vc1_device_run(ctx);
	assert(!m2m->src && !m2m->tail && g_last_buf_state == VB2_BUF_STATE_DONE);
}

static void test_vc1_eos(const char *name)
{
	/* Advanced profile, progressive 640x480, closed entry point. */
	u8 seq_end[] = { 0, 0, 1, 0x0f, 0xd2, 0, 0x13, 0xf0, 0xef, 0x08, 0, 0, 1, 0x0a };
	u8 intra[] = { 0, 0, 1, 0x0e, 0x40, 0, 0, 0, 1, 0x0d, 0xc5, 0, 0x40 };
	u8 pred_end[] = {
		0, 0, 1, 0x0d, 0x15, 0, 0x10,
		0, 0, 1, 0x0b, 0, 0xa0,
		0, 0, 1, 0x0a,
	};
	u8 *eos = pred_end + sizeof(pred_end) - 4;
	u8 data[128], stage[64];
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_vc1 vc = {
		.ref = { -1, -1 }, .pending_disp = -1, .field_slot = -1, .need_intra = true,
		.bpd.dma = 0x10000,
		.stage = { .cpu = stage, .dma = 0x20000, .size = sizeof(stage) },
	};
	bool appended = !strcmp(name, "vc1-eos-appended");
	bool frames = appended || !strcmp(name, "vc1-eos-standalone");
	struct vb2_queue *cap = &m2m.dst_vq;

	start_stream(&ctx, &m2m, &vc.sf);
	ctx.vc1 = &vc;
	ctx.src_seq = 0;
	vc.sf.cap_uses_display = true;
	ctx.bitstream.cpu = data;
	ctx.bitstream.dma = 0x30000;
	ctx.bitstream.size = sizeof(data);
	capture.vb2_buf.vb2_queue = cap;
	if (frames) {
		vc1_submit_au(&ctx, seq_end, sizeof(seq_end) - 4, 0);
		vc1_submit_au(&ctx, intra, sizeof(intra), 11);
		assert(vc.pending_disp >= 0 && !cap->tail);
		vc1_submit_au(&ctx, pred_end, sizeof(pred_end) - (appended ? 0 : 4), 22);
		assert(cap->tail == 1 && cap->done[0] == V4L2_BUF_FLAG_KEYFRAME);
		assert(capture.vb2_buf.timestamp == 11 && vc.pending_disp >= 0);
		if (!appended)
			vc1_submit_au(&ctx, eos, 4, 0);
	} else if (!strcmp(name, "vc1-eos-sequence")) {
		vc1_submit_au(&ctx, seq_end, sizeof(seq_end), 0);
		assert(!vc.sequence_valid && !vc.entry_valid);
	} else {
		vc1_submit_au(&ctx, eos, !strcmp(name, "vc1-eos-zero") ? 0 : 4, 0);
	}

	assert(!m2m.src && gk_vdec_vc1_job_ready(&ctx));
	assert(vc.sf.stop == GK_STOP_DRAINING && m2m.is_draining && !m2m.last_src_buf);
	assert(!m2m.stopped && !g_eos_count && !g_src_change_count);
	assert(gk_vdec_sf_decoder_cmd(&ctx, &vc.sf, &vc.lock, V4L2_DEC_CMD_START) == -EBUSY);
	assert(gk_vdec_sf_decoder_cmd(&ctx, &vc.sf, &vc.lock, V4L2_DEC_CMD_STOP) == -EBUSY);
	gk_vdec_vc1_device_run(&ctx);
	assert(!gk_vdec_vc1_job_ready(&ctx) && !vc.out_count && vc.pending_disp < 0);
	assert(g_trace_len >= 3 && g_trace[g_trace_len - 3] == OP_MARK_STOPPED);
	assert(g_trace[g_trace_len - 2] == OP_BUF_DONE && g_trace[g_trace_len - 1] == OP_EVENT_EOS);
	if (frames) {
		assert(cap->tail == 2 && capture.vb2_buf.timestamp == 22);
		assert(cap->done[1] == (V4L2_BUF_FLAG_PFRAME | V4L2_BUF_FLAG_LAST));
		assert(capture.vb2_buf.bytesused == ctx.dst_fmt.sizeimage);
	} else {
		assert(cap->tail == 1 && !capture.vb2_buf.bytesused);
	}
	restart_after_last(&ctx, &vc.sf, &vc.lock);

	vc1_submit_au(&ctx, seq_end, sizeof(seq_end) - 4, 0);
	vc1_submit_au(&ctx, intra, sizeof(intra), 33);
	assert(vc.pending_disp >= 0 && !m2m.is_draining);
	vc1_submit_au(&ctx, eos, 4, 0);
	assert(gk_vdec_vc1_job_ready(&ctx));
	gk_vdec_vc1_device_run(&ctx);
	assert(g_eos_count == 2 && m2m.stopped && capture.vb2_buf.timestamp == 33);
	assert(capture.flags == (V4L2_BUF_FLAG_KEYFRAME | V4L2_BUF_FLAG_LAST));
}

static void test_vc1_field_pair(bool tff)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct gk_vdec_vc1 vc = { .ref = { -1, -1 }, .pending_disp = -1, .field_slot = -1 };
	struct histb_vc1_parsed_picture pic = {
		.fcm = HISTB_VC1_FIELD_INTERLACED,
		.ptype = HISTB_VC1_PICTURE_I,
		.top_field_first = tff,
	};
	struct vb2_v4l2_buffer src = {
		.vb2_buf.timestamp = 73,
		.timecode.frames = 7,
		.flags = V4L2_BUF_FLAG_TIMECODE | V4L2_BUF_FLAG_TSTAMP_SRC_SOE,
	};
	struct v4l2_pix_format fmt;

	start_stream(&ctx, &m2m, &vc.sf);
	vc.sequence.interlace = 1;
	gk_vc1_set_geometry(&ctx, &vc, 640, 480, 640, 480, NULL);
	fmt = ctx.dst_fmt;
	assert(fmt.field == V4L2_FIELD_INTERLACED);
	gk_vdec_sf_try_cap_fmt(&ctx, &vc.sf, &fmt);
	assert(fmt.field == V4L2_FIELD_INTERLACED);

	/* A drain discards an incomplete field pair before slot reuse. */
	vc.field_txn.state = HISTB_VC1_FIELD_TXN_FIRST_COMPLETE;
	gk_vc1_finish_picture(&ctx, &vc, &pic, 0, &src);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &vc.sf, &vc.lock, V4L2_DEC_CMD_STOP));
	assert(gk_vc1_end_drain(&ctx, &vc, NULL));
	assert(vc.field_slot < 0 && vc.field_txn.state == HISTB_VC1_FIELD_TXN_EMPTY);
	assert(!gk_vdec_sf_decoder_cmd(&ctx, &vc.sf, &vc.lock, V4L2_DEC_CMD_START));

	src.vb2_buf.timestamp = 84;
	gk_vc1_finish_picture(&ctx, &vc, &pic, 0, &src);
	assert(vc.field_slot == 0 && vc.ref[1] < 0 && vc.pending_disp < 0);
	/* Userspace may already have recycled the first OUTPUT. */
	src.vb2_buf.timestamp = 94;
	src.timecode.frames = 9;
	src.flags = 0;
	pic.is_second_field = 1;
	pic.top_field_first = !tff;
	gk_vc1_finish_picture(&ctx, &vc, &pic, vc.field_slot, &src);
	assert(vc.field_slot < 0 && vc.pending_disp == 0 && !vc.out_count);

	pic = (struct histb_vc1_parsed_picture) { .ptype = HISTB_VC1_PICTURE_P };
	gk_vc1_finish_picture(&ctx, &vc, &pic, 1, &src);
	assert(vc.out_count == 1 && vc.pending_disp == 1);
	gk_vc1_emit_one(&ctx, &vc);
	assert(capture.vb2_buf.copied_timestamp && capture.vb2_buf.timestamp == 84);
	assert(capture.timecode.frames == 7 && (capture.flags & V4L2_BUF_FLAG_TIMECODE));
	assert((capture.flags & V4L2_BUF_FLAG_TSTAMP_SRC_MASK) == V4L2_BUF_FLAG_TSTAMP_SRC_SOE);
	assert(capture.field == (tff ? V4L2_FIELD_INTERLACED_TB : V4L2_FIELD_INTERLACED_BT));

	gk_vc1_finish_picture(&ctx, &vc, &pic, 2, &src);
	gk_vc1_emit_one(&ctx, &vc);
	assert(capture.field == V4L2_FIELD_NONE && capture.vb2_buf.timestamp == 94);
	assert(!capture.timecode.frames);
	assert(!(capture.flags & (V4L2_BUF_FLAG_TIMECODE | V4L2_BUF_FLAG_TSTAMP_SRC_MASK)));
}

static void test_h264_boundary(bool flush)
{
	struct gk_vdec_ctx ctx;
	struct v4l2_m2m_ctx m2m;
	struct vb2_v4l2_buffer src = { .flags = V4L2_BUF_FLAG_M2M_HOLD_CAPTURE_BUF };
	struct vb2_buffer next = { .timestamp = 77 };

	init_ctx(&ctx, &m2m, 640, 480, 640, 480, V4L2_PIX_FMT_NV12);
	mutex_lock(&ctx.cap_buf_lock);
	m2m.tail = &src;
	gk_vdec_h264_boundary(&ctx, &next);
	assert(!src.flags && !submissions);
	m2m.tail = NULL;
	m2m.dst_ready = 1;
	ctx.h264_partial = capture.is_held = true;
	ctx.h264_partial_dst = &capture;
	ctx.h264_partial_ts = 77;
	capture.flags = V4L2_BUF_FLAG_ERROR;
	gk_vdec_h264_boundary(&ctx, &next);
	assert(ctx.h264_partial && !submissions);
	next.timestamp++;
	gk_vdec_h264_boundary(&ctx, flush ? NULL : &next);
	assert(!ctx.h264_partial && submissions == 1);
	assert(held.recon_valid && held.decode_gen == 1);
	assert(!capture.flags && capture.vb2_buf.bytesused == ctx.dst_fmt.sizeimage);
	mutex_unlock(&ctx.cap_buf_lock);
}

int main(int argc, char **argv)
{
	if (argc == 1)
		return original_tests();
	if (!strcmp(argv[1], "reset-mask"))
		test_reset_mask();
	else if (!strcmp(argv[1], "streamon-parse-first"))
		test_streamon_parse_first(false);
	else if (!strcmp(argv[1], "streamon-parse-first-prealloc"))
		test_streamon_parse_first(true);
	else if (!strcmp(argv[1], "streamon-latch-first"))
		test_streamon_latch_first(false);
	else if (!strcmp(argv[1], "streamon-latch-first-late-qbuf"))
		test_streamon_latch_first(true);
	else if (!strcmp(argv[1], "mdma-header"))
		test_mdma_header();
	else if (!strcmp(argv[1], "concealment"))
		test_concealment();
	else if (!strncmp(argv[1], "vc1-eos-", 8))
		test_vc1_eos(argv[1]);
	else if (!strncmp(argv[1], "vc1-field-", 10))
		test_vc1_field_pair(!strcmp(argv[1], "vc1-field-tb"));
	else if (!strncmp(argv[1], "h264-", 5))
		test_h264_boundary(!strcmp(argv[1], "h264-flush"));
	else if (!strncmp(argv[1], "vp6-instant-start", 17))
		test_vp6_instant_start(!strcmp(argv[1], "vp6-instant-start-stop"));
	else if (!strcmp(argv[1], "vp6-geometry-failure"))
		test_vp6_geometry_failure();
	else if (!strcmp(argv[1], "hevc-cap-depth") || !strcmp(argv[1], "vp9-cap-depth"))
		test_stateless_depth(!strcmp(argv[1], "hevc-cap-depth"));
	else if (!strcmp(argv[1], "output-zero-bytesused"))
		test_output_zero_bytesused();
	else if (!strcmp(argv[1], "hevc-linear"))
		test_hevc_linear();
	else if (!strcmp(argv[1], "reference-layout"))
		test_reference_layout();
	else if (!strcmp(argv[1], "vp9-linear-refresh"))
		test_vp9_linear_refresh();
	else if (!strcmp(argv[1], "avs-inter-refs"))
		test_avs_inter_refs();
	else if (!strncmp(argv[1], "geometry-", 9))
		test_capture_geometry(argv[1]);
	else if (!strcmp(argv[1], "avs2-alternate"))
		test_avs2_alternate();
	else if (!strcmp(argv[1], "start-drc-tiled"))
		test_start_drc_10bit(V4L2_PIX_FMT_HISTB_TILED_10, 10);
	else if (!strcmp(argv[1], "start-drc-tiled-depth"))
		test_start_drc_10bit(V4L2_PIX_FMT_HISTB_TILED_10, 8);
	else if (!strcmp(argv[1], "start-drc-depth"))
		test_start_drc_10bit(V4L2_PIX_FMT_P010, 8);
	else if (!strncmp(argv[1], "start-drc-", 10))
		test_start_drc(argv[1]);
	else if (!strncmp(argv[1], "seek-drc-", 9))
		test_seek_drc(!strcmp(argv[1], "seek-drc-grow"));
	else if (!strncmp(argv[1], "seek-", 5) || !strcmp(argv[1], "start-unread-last"))
		test_unread_last(argv[1]);
	else if (!strcmp(argv[1], "avs2-enum-fmt"))
		test_avs2_enum_fmt();
	else if (!strcmp(argv[1], "avs2-seek-retained"))
		test_avs2_seek_retained_sequence();
	else if (!strcmp(argv[1], "stop-pending-frames"))
		test_stop_pending_frames();
	else if (!strcmp(argv[1], "stop-noop"))
		test_stop_noop();
	else if (!strcmp(argv[1], "stop-cancel"))
		test_stop_cancel();
	else if (!strcmp(argv[1], "stop-drc"))
		test_stop_drc();
	else if (!strncmp(argv[1], "stop-", 5))
		test_stop_empty(argv[1]);
	else if (!strcmp(argv[1], "mpeg1-zero-eos") || !strcmp(argv[1], "mpeg1-seek-zero-eos"))
		test_mpeg1_zero_eos(!strcmp(argv[1], "mpeg1-seek-zero-eos"));
	else if (!strcmp(argv[1], "mpeg1-anchor"))
		test_mpeg1_anchor();
	else if (!strcmp(argv[1], "mpeg4-anchor"))
		test_mpeg4_anchor();
	else if (!strcmp(argv[1], "avs2-anchor"))
		test_avs2_anchor(V4L2_FIELD_NONE);
	else if (!strcmp(argv[1], "avs2-field-tb"))
		test_avs2_anchor(V4L2_FIELD_INTERLACED_TB);
	else if (!strcmp(argv[1], "avs2-field-bt"))
		test_avs2_anchor(V4L2_FIELD_INTERLACED_BT);
	else
		test_drc(argv[1]);
	return 0;
}
