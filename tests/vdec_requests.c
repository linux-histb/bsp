// SPDX-License-Identifier: GPL-2.0-only
/* Run parameter lifetime checks without mapping any media buffers. */
#include <assert.h>
#include <errno.h>
#include <linux/videodev2.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef __u8 u8;
typedef __u32 u32;
typedef __u64 u64;
#define check_add_overflow(a, b, c) __builtin_add_overflow(a, b, c)

struct v4l2_ctrl_handler {
	struct {
		u32 id;
		const void *data;
		u32 count;
	} items[7];
};

struct buffer {
	struct {
		u64 timestamp;
	} vb2_buf;
	bool is_held;
};

struct decoder {
	struct v4l2_ctrl_handler *job_ctrls;
	struct v4l2_ctrl_h264_sps h264_sps;
	struct v4l2_ctrl_h264_pps h264_pps;
	struct v4l2_ctrl_h264_decode_params h264_decode;
	struct v4l2_ctrl_hevc_sps hevc_sps;
	bool h264_partial, h264_controls_valid;
	struct buffer *h264_partial_dst;
	u64 h264_partial_ts;
};

static const void *gk_vdec_req_data(struct v4l2_ctrl_handler *hdl, u32 id, u32 *elems)
{
	for (size_t i = 0; i < 7; i++) {
		if (hdl->items[i].id != id)
			continue;
		if (elems)
			*elems = hdl->items[i].count;
		return hdl->items[i].data;
	}
	return NULL;
}

static const void *gk_vdec_find_ctrl_data(struct decoder *ctx, u32 id)
{
	return gk_vdec_req_data(ctx->job_ctrls, id, NULL);
}

#include "hevc-validation.inc"

static int h264_validate(struct v4l2_ctrl_handler *hdl)
{
	const struct v4l2_ctrl_h264_slice_params *slice;
	const struct v4l2_ctrl_h264_pps *pps;

#include "h264-validation.inc"
}

static int h264_run(struct decoder *ctx, struct buffer *src, struct buffer *dst)
{
	const struct v4l2_ctrl_h264_decode_params *decode;
	const struct v4l2_ctrl_h264_sps *sps;
	const struct v4l2_ctrl_h264_pps *pps;
	const struct v4l2_ctrl_h264_scaling_matrix *scaling;
	const struct v4l2_ctrl_h264_slice_params *slice;
	const struct v4l2_ctrl_h264_pred_weights *pred_weights;

#include "h264-params.inc"
	return sps->profile_idc;
}

static int hevc_run(struct decoder *ctx)
{
	const struct v4l2_ctrl_hevc_decode_params *decode;
	const struct v4l2_ctrl_hevc_sps *sps;
	const struct v4l2_ctrl_hevc_pps *pps;
	const struct v4l2_ctrl_hevc_scaling_matrix *scaling;
	const struct v4l2_ctrl_hevc_slice_params *slices;
	u32 num_slices = 0;

#include "hevc-params.inc"
	return sps->pic_width_in_luma_samples;
}

static void h264(void)
{
	struct v4l2_ctrl_h264_decode_params pic = { 0 };
	struct v4l2_ctrl_h264_pps pps = { 0 };
	struct v4l2_ctrl_h264_slice_params slice = { 0 };
	struct v4l2_ctrl_h264_sps next = { .profile_idc = 77 };
	struct v4l2_ctrl_handler request = { .items = {
		{ V4L2_CID_STATELESS_H264_SLICE_PARAMS, &slice, 1 },
		{ V4L2_CID_STATELESS_H264_PPS, &pps, 1 },
		{ V4L2_CID_STATELESS_H264_DECODE_PARAMS, &pic, 1 },
		{ V4L2_CID_STATELESS_H264_SPS, NULL, 0 },
	} };
	struct decoder ctx = { .job_ctrls = &request };
	struct buffer src = { .vb2_buf.timestamp = 17 };
	struct buffer dst = { .is_held = true };

	assert(h264_run(&ctx, &src, &dst) == -EINVAL);
	ctx.h264_controls_valid = true;
	ctx.h264_sps.profile_idc = 100;
	assert(!h264_validate(&request) && h264_run(&ctx, &src, &dst) == 100);
	request.items[3].data = &next;
	assert(h264_run(&ctx, &src, &dst) == 77);
	request.items[3].data = NULL;
	request.items[1].data = NULL;
	request.items[2].data = NULL;
	assert(h264_validate(&request) == -ENOENT);
	slice.first_mb_in_slice = 128;
	assert(!h264_validate(&request));
	assert(h264_run(&ctx, &src, &dst) == -EINVAL);
	ctx.h264_partial = true;
	ctx.h264_partial_dst = &dst;
	ctx.h264_partial_ts = 17;
	assert(h264_run(&ctx, &src, &dst) == 100);
	dst.is_held = false;
	assert(h264_run(&ctx, &src, &dst) == -EINVAL);
	dst.is_held = true;
	src.vb2_buf.timestamp++;
	assert(h264_run(&ctx, &src, &dst) == -EINVAL);
	src.vb2_buf.timestamp--;
	ctx.h264_pps.flags = V4L2_H264_PPS_FLAG_WEIGHTED_PRED;
	slice.slice_type = V4L2_H264_SLICE_TYPE_P;
	assert(h264_run(&ctx, &src, &dst) == -EINVAL);
}

static void hevc(void)
{
	struct v4l2_ctrl_hevc_decode_params pic = { 0 };
	struct v4l2_ctrl_hevc_pps pps = { 0 };
	struct v4l2_ctrl_hevc_scaling_matrix matrix = { 0 };
	struct v4l2_ctrl_hevc_slice_params slice = { 0 };
	struct v4l2_ctrl_hevc_sps next = {
		.chroma_format_idc = 1, .pic_width_in_luma_samples = 1280,
	};
	struct v4l2_ctrl_handler request = { .items = {
		{ V4L2_CID_STATELESS_HEVC_SLICE_PARAMS, &slice, 1 },
		{ V4L2_CID_STATELESS_HEVC_PPS, &pps, 1 },
		{ V4L2_CID_STATELESS_HEVC_DECODE_PARAMS, &pic, 1 },
		{ V4L2_CID_STATELESS_HEVC_SPS, NULL, 0 },
		{ V4L2_CID_STATELESS_HEVC_SCALING_MATRIX, NULL, 0 },
	} };
	struct decoder ctx = { .job_ctrls = &request };

	assert(hevc_run(&ctx) == -EINVAL);
	ctx.hevc_sps.chroma_format_idc = 1;
	ctx.hevc_sps.pic_width_in_luma_samples = 1920;
	assert(!gk_vdec_validate_hevc(&request) && hevc_run(&ctx) == 1920);
	ctx.hevc_sps.flags = V4L2_HEVC_SPS_FLAG_SCALING_LIST_ENABLED;
	assert(hevc_run(&ctx) == -EINVAL);
	request.items[4].data = &matrix;
	assert(hevc_run(&ctx) == 1920);
	request.items[3].data = &next;
	assert(hevc_run(&ctx) == 1280);
	slice.num_entry_point_offsets = 1;
	assert(gk_vdec_validate_hevc(&request) == -ENOENT);
}

int main(void)
{
	h264();
	hevc();
	return 0;
}
