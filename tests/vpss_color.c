// SPDX-License-Identifier: GPL-2.0-only
/* Run the driver against a zeroed VPSS node and emit its color parameters. */
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <linux/videodev2.h>

typedef __u8 u8;
typedef __u16 u16;
typedef __u32 u32;

#define BIT(n) (1U << (n))
#define ARRAY_SIZE(t) (sizeof(t) / sizeof(*(t)))
#define lower_32_bits(v) ((u32)(v))
#define V4L2_XFER_FUNC_ARIB_STD_B67 8
#define v4l2_ctrl_g_ctrl(ctrl) (*(ctrl))
#define _HISTB_VPSS_INTERNAL_H

struct histb_vpss {
	u32 node_dma;
	u32 node[0x2684 / 4];
};

struct histb_vpss_ctx {
	struct v4l2_pix_format src_fmt;
	bool *slf;
};

static void histb_vpss_node_write(struct histb_vpss *v, u32 addr, u32 value)
{
	assert(addr % 4 == 0 && addr < sizeof(v->node));
	v->node[addr / 4] = value;
}

#include "color.h"
#include "histb-vpss-gk6323-lchdr.c"

#define PQ V4L2_XFER_FUNC_SMPTE2084
#define HLG V4L2_XFER_FUNC_ARIB_STD_B67
#define SDR V4L2_XFER_FUNC_709
#define SLF V4L2_XFER_FUNC_DEFAULT
#define UHD V4L2_COLORSPACE_BT2020
#define HD V4L2_COLORSPACE_REC709

static const struct route {
	u32 src, dst, from, to;
} routes[HISTB_VPSS_LCHDR_COUNT] = {
	[HISTB_VPSS_LCHDR_HDR10_TO_SDR] = { PQ, SDR, UHD, HD },
	[HISTB_VPSS_LCHDR_HDR10_TO_HLG] = { PQ, HLG, UHD, UHD },
	[HISTB_VPSS_LCHDR_HLG_TO_SDR] = { HLG, SDR, UHD, HD },
	[HISTB_VPSS_LCHDR_HLG_TO_HDR10] = { HLG, PQ, UHD, UHD },
	[HISTB_VPSS_LCHDR_SDR_TO_HDR10] = { SDR, PQ, HD, UHD },
	[HISTB_VPSS_LCHDR_SDR_TO_HLG] = { SDR, HLG, HD, UHD },
	[HISTB_VPSS_LCHDR_SLF_TO_SDR] = { SLF, SDR, UHD, HD },
	[HISTB_VPSS_LCHDR_SLF_TO_HDR10] = { SLF, PQ, UHD, UHD },
	[HISTB_VPSS_LCHDR_BT709_TO_BT2020] = { SDR, SDR, HD, UHD },
	[HISTB_VPSS_LCHDR_BT2020_TO_BT709] = { SDR, SDR, UHD, HD },
};

static void check(unsigned int mode, bool full)
{
	const struct route *r = &routes[mode];
	struct histb_vpss v = { .node_dma = 0x10000 };
	bool slf = r->src == SLF;
	struct histb_vpss_ctx ctx = {
		.slf = &slf,
		.src_fmt = {
			.xfer_func = r->src, .colorspace = r->from,
			.field = V4L2_FIELD_NONE,
			.quantization = full ? V4L2_QUANTIZATION_FULL_RANGE :
					       V4L2_QUANTIZATION_LIM_RANGE,
		},
	};
	struct v4l2_pix_format dst = { .xfer_func = r->dst, .colorspace = r->to };
	u32 input;

	assert(!histb_vpss_gk6323_lchdr_mode(&ctx, &dst));
	dst.flags = V4L2_PIX_FMT_FLAG_SET_CSC;
	assert(histb_vpss_gk6323_lchdr_mode(&ctx, &dst) == mode);
	histb_vpss_m2m_capture_colorimetry(&ctx, &dst);
	assert(dst.xfer_func == r->dst && dst.colorspace == r->to);
	assert(dst.quantization == ctx.src_fmt.quantization);
	assert(dst.ycbcr_enc == (r->to == UHD ? V4L2_YCBCR_ENC_BT2020 : V4L2_YCBCR_ENC_709));

	input = histb_vpss_gk6323_configure_lchdr(&v, mode, full);
	assert(v.node[0x44 / 4] == v.node_dma + 0x2400);
	assert(fwrite(&input, sizeof(input), 1, stdout) == 1);
	assert(fwrite(&v.node[0x2400 / 4], 4, 161, stdout) == 161);

	if (slf) {
		slf = false;
		assert(!histb_vpss_gk6323_lchdr_mode(&ctx, &dst));
		slf = true;
		dst.xfer_func = HLG;
		assert(!histb_vpss_gk6323_lchdr_mode(&ctx, &dst));
	}
	ctx.src_fmt.field = V4L2_FIELD_INTERLACED_TB;
	histb_vpss_m2m_capture_colorimetry(&ctx, &dst);
	assert(dst.xfer_func == r->src && dst.colorspace == r->from);
}

int main(void)
{
	for (unsigned int i = 1; i < ARRAY_SIZE(routes); i++) {
		check(i, false);
		check(i, true);
	}
	return 0;
}
