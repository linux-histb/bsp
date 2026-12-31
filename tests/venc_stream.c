// SPDX-License-Identifier: GPL-2.0-only
/* Simulate one V500 list completion, using the observed slot lengths. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <string.h>
#include <linux/videodev2.h>

typedef __u8 u8;
typedef __u32 u32;

#define __iomem
#define DIV_ROUND_UP(n, d) div_round_up(n, d)
#define BIT(n) (1U << (n))
#define GENMASK(h, l) ((~0U >> (31 - (h))) & (~0U << (l)))
#define BUILD_BUG_ON(x) static_assert(!(x), #x)
#define readl(p) (*(const u32 *)(p))

static u32 div_round_up(u32 n, u32 d)
{
	return (n + d - 1) / d;
}

static u32 min(u32 a, u32 b)
{
	return a < b ? a : b;
}

#include "refresh.h"

struct histb_venc_v500_job {
	unsigned int slots, slot_size, slice_index;
};

struct histb_venc_dev {
	void *regs;
};

struct histb_venc_ctx {
	struct histb_venc_dev *venc;
	struct histb_venc_v500_job v500_job;
	struct histb_v500_refresh refresh;
	struct {
		struct v4l2_pix_format pix;
	} dst;
	struct v4l2_rect crop;
	unsigned int slice_mode, slice_max_mb, capture_slices, split_rows;
	bool slice_output;
};

struct vb2_buffer {
	struct v4l2_plane planes[VIDEO_MAX_PLANES];
};

struct vb2_v4l2_buffer {
	struct vb2_buffer vb2_buf;
};

static void vb2_set_plane_payload(struct vb2_buffer *vb, unsigned int plane, u32 len)
{
	vb->planes[plane].bytesused = len;
}

static int histb_venc_v500_headers(struct histb_venc_ctx *ctx, u8 *headers, size_t *size)
{
	if (!ctx->v500_job.slice_index) {
		*size = 32;
		memset(headers, 0x55, *size);
	}
	return 0;
}

#include "histb-venc.h"
#include "stream.h"

static void limits(struct histb_venc_ctx *ctx)
{
	ctx->dst.pix.pixelformat = V4L2_PIX_FMT_HEVC;
	ctx->slice_output = true;
	assert(histb_venc_v500_setup_picture(ctx) == -EINVAL);
	ctx->slice_mode = V4L2_MPEG_VIDEO_MULTI_SLICE_MODE_MAX_MB;
	ctx->slice_max_mb = 39;
	assert(histb_venc_v500_setup_picture(ctx) == -ERANGE);
	ctx->slice_max_mb = 200;
	assert(histb_venc_v500_setup_picture(ctx) == -ERANGE);
	ctx->slice_max_mb = 920;
	assert(histb_venc_v500_setup_picture(ctx) == -EINVAL);
	ctx->slice_max_mb = 480;
	assert(!histb_venc_v500_setup_picture(ctx));
	assert(ctx->split_rows == 12 && ctx->capture_slices == 2);
	ctx->slice_max_mb = 320;
	assert(!histb_venc_v500_setup_picture(ctx));
	assert(ctx->split_rows == 8 && ctx->capture_slices == 3);
	ctx->dst.pix.pixelformat = V4L2_PIX_FMT_H264;
	ctx->slice_max_mb = 960;
	assert(!histb_venc_v500_setup_picture(ctx));
	assert(ctx->split_rows == 12 && ctx->capture_slices == 4);
}

static void refresh(void)
{
	struct histb_venc_ctx ctx = { .crop = { .width = 640, .height = 384 } };
	struct histb_v500_refresh *r = &ctx.refresh;
	u32 image[0x94] = { [0x90] = 7, [0x93] = 11 };
	u32 poc, next = 0;

	ctx.dst.pix.pixelformat = V4L2_PIX_FMT_HEVC;
	assert(!histb_venc_v500_setup_picture(&ctx) && r->units == 240);
	histb_v500_set_refresh(image, r, 1);
	assert(!image[0x91] && !image[0x92]);
	r->mb = 173;
	assert(histb_venc_v500_setup_picture(&ctx) == -EINVAL);
	r->period = 241;
	assert(histb_venc_v500_setup_picture(&ctx) == -ERANGE);
	r->period = 7;
	assert(!histb_venc_v500_setup_picture(&ctx));
	histb_v500_set_refresh(image, r, 0);
	assert(!image[0x91] && !image[0x92]);
	for (poc = 1; poc <= 7; poc++) {
		histb_v500_set_refresh(image, r, poc);
		assert(image[0x91] == next);
		assert(image[0x92] == 34 || image[0x92] == 35);
		next += image[0x92];
	}
	assert(next == 240);
	histb_v500_set_refresh(image, r, 8);
	assert(!image[0x91] && image[0x92] == 34);

	ctx.dst.pix.pixelformat = V4L2_PIX_FMT_H264;
	r->period = 0;
	r->mb = 961;
	assert(histb_venc_v500_setup_picture(&ctx) == -ERANGE);
	r->mb = 173;
	assert(!histb_venc_v500_setup_picture(&ctx) && r->units == 960);
	histb_v500_set_refresh(image, r, 6);
	assert(image[0x91] == 865 && image[0x92] == 95);
	histb_v500_set_refresh(image, r, 6);
	assert(image[0x91] == 865 && image[0x92] == 95);
	histb_v500_set_refresh(image, r, 7);
	assert(!image[0x91] && image[0x92] == 173);
	assert(image[0x90] == 7 && image[0x93] == 11);
}

static void regions(struct histb_venc_ctx *ctx)
{
	struct histb_venc_roi_region v[HISTB_VENC_ROI_COUNT] = {};
	const int delta[] = { -12, 9, -7, 5, 12, -9, 7, -5 };
	u32 image[0x54] = { [0x3f] = 7, [0x53] = 11 };
	unsigned int i;

	histb_v500_set_roi(image, v);
	assert(!image[0x40]);
	v[7] = (struct histb_venc_roi_region){ 24, 4, 12, 14, -10 };
	assert(!histb_venc_validate_roi(ctx, v));
	histb_v500_set_roi(image, v);
	assert(image[0x40] == 0x01000080 && image[0x42] == 0x76000000);
	assert(image[0x4a] == 0x000e000c && image[0x52] == 0x00040018);
	memset(&image[0x40], 0, 19 * sizeof(u32));
	for (i = 0; i < HISTB_VENC_ROI_COUNT; i++)
		v[i] = (struct histb_venc_roi_region){
			1 + i % 4 * 10, 1 + i / 4 * 12, 7, 9, delta[i],
		};
	assert(!histb_venc_validate_roi(ctx, v));
	histb_v500_set_roi(image, v);
	assert(image[0x3f] == 7 && image[0x53] == 11);
	assert(image[0x40] == 0x010000ff);
	assert(image[0x41] == 0x05790974 && image[0x42] == 0x7b07770c);
	for (i = 0; i < HISTB_VENC_ROI_COUNT; i++) {
		assert(image[0x43 + i] == 0x00090007);
		assert(image[0x4b + i] == (v[i].x | v[i].y << 16));
	}
	v[7].qp_delta = -31;
	assert(histb_venc_validate_roi(ctx, v) == -ERANGE);
	v[7] = v[0];
	assert(histb_venc_validate_roi(ctx, v) == -EINVAL);
	v[7].x = 79;
	assert(histb_venc_validate_roi(ctx, v) == -ERANGE);
}

int main(void)
{
	static u32 regs[0x3900 / 4];
	static u8 out[4 * 16384 + 256];
	struct histb_venc_dev dev = { .regs = regs };
	struct histb_venc_ctx ctx = {
		.crop = { .width = 1280, .height = 720 }, .venc = &dev,
		.v500_job = { .slots = 4, .slot_size = 16384 },
	};
	const u32 lengths[] = { 0x30c0, 0x2b80, 0x2ec0, 0x2140 };
	const u32 padding[] = { 11, 11, 30, 40 };
	struct vb2_v4l2_buffer dst = { 0 };
	struct v4l2_plane *plane = dst.vb2_buf.planes;
	unsigned int i, offset = 32;

	refresh();
	regions(&ctx);
	limits(&ctx);
	for (i = 0; i < 4; i++) {
		ctx.v500_job.slice_index = i;
		plane->data_offset = 0;
		regs[(0x3844 + i * 8) / 4] = lengths[i];
		regs[(0x3848 + i * 8) / 4] = padding[i] | (i == 3 ? BIT(31) : 0);
		memset(out + 256, i + 1, lengths[i]);
		assert(!histb_venc_collect_v500(&ctx, &dst, out));
		assert(plane->data_offset == (i ? 256 : 224));
		assert(plane->bytesused == 256 + lengths[i] - padding[i]);
		assert(out[256] == i + 1 && out[plane->bytesused - 1] == i + 1);
	}
	regs[0x3860 / 4] = 40;
	assert(histb_venc_collect_v500(&ctx, &dst, out) == -EIO);
	regs[0x3860 / 4] |= BIT(31);
	ctx.slice_output = false;
	ctx.v500_job.slice_index = 0;
	assert(!histb_venc_v500_setup_picture(&ctx) && !ctx.capture_slices);
	plane->data_offset = 0;
	for (i = 0; i < 4; i++)
		memset(out + 256 + i * 16384, i + 1, lengths[i]);
	assert(!histb_venc_collect_v500(&ctx, &dst, out));
	assert(plane->bytesused == 44036 && !plane->data_offset && out[0] == 0x55);
	for (i = 0; i < 4; i++) {
		assert(out[offset] == i + 1);
		offset += lengths[i] - padding[i];
		assert(out[offset - 1] == i + 1);
	}
	regs[0x3844 / 4] = 0;
	assert(histb_venc_collect_v500(&ctx, &dst, out) == -EIO);
	regs[0x3844 / 4] = 16385;
	assert(histb_venc_collect_v500(&ctx, &dst, out) == -EIO);
	return 0;
}
