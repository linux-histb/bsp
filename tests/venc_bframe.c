// SPDX-License-Identifier: GPL-2.0-only
/* Exercise the GK6323 HEVC predictor and the actual slice writer on the host. */
#include <assert.h>
#include <string.h>
#include "histb-venc-v500-syntax.h"
#include "order.h"

#define __iomem
#define BIT(n) (1U << (n))
#define GENMASK(h, l) ((~0U >> (31 - (h))) & (~0U << (l)))
#define readl(p) (*(const u32 *)(p))
#define writel(v, p) (*(u32 *)(p) = (v))
#define lower_32_bits(v) ((u32)(v))
#define DMA_BIDIRECTIONAL 0

struct device {
	unsigned int transfers;
};

struct histb_v500_memory {
	void *tiles;
	u32 tile_dma, luma_size;
};

struct histb_venc_dev {
	struct device *dev;
	void *regs;
};

struct histb_venc_ctx {
	struct histb_venc_dev *venc;
	struct histb_v500_memory v500_memory;
	enum histb_venc_order order;
	u32 v500_poc, gop_size, anchors;
	u8 b_merge_sizes;
	bool curr_intra, b_frames;
	struct {
		u32 units;
	} refresh;
};

enum { LUMA = 65536, FRAME = LUMA * 3 / 2, DMA = 0x100000 };

static void dma_sync_single_for_cpu(struct device *dev, u32 dma, size_t size, int dir)
{
	assert(dma == DMA && size == 3 * FRAME && dir == DMA_BIDIRECTIONAL);
	assert(!dev->transfers++);
}

static void dma_sync_single_for_device(struct device *dev, u32 dma, size_t size, int dir)
{
	assert(dma == DMA && size == 3 * FRAME && dir == DMA_BIDIRECTIONAL);
	assert(dev->transfers++ == 1);
}

#include "predict.h"

static void prediction(void)
{
	static u64 tiles[3 * FRAME / 8];
	static u32 regs[0x3c00 / 4];
	struct device dev = {};
	struct histb_venc_dev venc = { .dev = &dev, .regs = regs };
	struct histb_venc_ctx ctx = {
		.venc = &venc, .v500_memory = { tiles, DMA, LUMA },
		.gop_size = 5, .curr_intra = true, .v500_poc = 1,
		.refresh.units = 64,
	};
	u32 image[0x126] = { [7] = 0x7717, [0x125] = 0x2010200 };
	u8 *p = (u8 *)tiles;
	unsigned int i;

	histb_venc_finish_order(&ctx, true);
	assert(ctx.order == HISTB_VENC_WAIT_PAIR && ctx.anchors == 1);
	assert(ctx.b_merge_sizes == 7);
	ctx.curr_intra = false;
	ctx.order = HISTB_VENC_AHEAD;
	ctx.v500_poc++;
	histb_venc_finish_order(&ctx, true);
	assert(histb_venc_is_b(&ctx) && ctx.anchors == 2);
	for (i = 0; i < FRAME; i++) {
		p[i] = i;
		p[FRAME + i] = i >> 8;
	}
	histb_venc_prepare_b(&ctx);
	assert(dev.transfers == 2);
	for (i = 0; i < FRAME; i++)
		assert(p[2 * FRAME + i] == (p[i] + p[FRAME + i] + 1) / 2);

	regs[7] = 0x340204d2;
	histb_venc_program_b(&ctx, image);
	assert(regs[7] == 0x340008d2 && image[0x125] == 0x10200);
	assert(image[0x26] == DMA + 2 * FRAME && image[0x27] == DMA + 2 * FRAME + LUMA);
	assert(image[7] == 0x7017 && !image[0x92]);
	assert(!histb_venc_explicit_motion(regs));
	regs[0x3b10 / 4] = 224;
	assert(histb_venc_explicit_motion(regs));
	ctx.order = HISTB_VENC_B_INTRA;
	histb_venc_program_b(&ctx, image);
	assert(!image[0x91] && image[0x92] == 64);
	ctx.v500_poc++;
	histb_venc_finish_order(&ctx, true);
	assert(ctx.order == HISTB_VENC_WAIT_PAIR && ctx.anchors == 2);
	assert(ctx.b_merge_sizes == 4);
	ctx.order = HISTB_VENC_B;
	ctx.v500_poc = 5;
	histb_venc_finish_order(&ctx, true);
	assert(ctx.order == HISTB_VENC_IN_ORDER && ctx.anchors == 2);
	ctx.order = HISTB_VENC_AHEAD;
	histb_venc_finish_order(&ctx, false);
	assert(ctx.order == HISTB_VENC_IN_ORDER);
}

static void refresh_order(void)
{
	struct histb_venc_ctx ctx = {
		.b_frames = true, .curr_intra = true, .gop_size = 31, .v500_poc = 1,
	};
	u32 i;

	assert(!histb_venc_refresh_index(&ctx));
	histb_venc_finish_order(&ctx, true);
	ctx.curr_intra = false;
	for (i = 1; i <= 4; i++) {
		ctx.order = HISTB_VENC_AHEAD;
		assert(histb_venc_refresh_index(&ctx) == i);
		ctx.v500_poc++;
		histb_venc_finish_order(&ctx, true);
		assert(!histb_venc_refresh_index(&ctx));
		if (i == 1) {
			ctx.order = HISTB_VENC_B_INTRA;
			assert(!histb_venc_refresh_index(&ctx));
		}
		ctx.v500_poc++;
		histb_venc_finish_order(&ctx, true);
	}
	ctx.order = HISTB_VENC_IN_ORDER;
	assert(histb_venc_refresh_index(&ctx) == 5);
	ctx.curr_intra = true;
	assert(!histb_venc_refresh_index(&ctx));
	histb_venc_finish_order(&ctx, true);
	ctx.curr_intra = false;
	assert(histb_venc_refresh_index(&ctx) == 1);
	ctx.b_frames = false;
	assert(histb_venc_refresh_index(&ctx) == ctx.v500_poc);
}

static void syntax(void)
{
	struct histb_venc_v500_picture pic = {
		.width = 640, .height = 384, .poc = 2, .rps = HISTB_V500_ANCHOR,
		.reorder = true, .qp = 26,
	};
	struct histb_venc_v500_slice sl;
	u8 headers[HISTB_VENC_V500_HEVC_PS_MAX_BYTES];
	size_t size;

	assert(!histb_venc_v500_hevc_parameter_sets(640, 384, 3000000, false, headers,
						    sizeof(headers), &size));
	assert(size == 73);
	assert(!histb_venc_v500_hevc_parameter_sets(640, 384, 3000000, true, headers,
						    sizeof(headers), &size));
	assert(size == 77);
	/* Register words reconstructed from the board's POC 2 and POC 1 slices. */
	assert(!histb_venc_v500_hevc_slice(&pic, &sl));
	assert(sl.slc_hdr_bits[1] == 39 && sl.cabac[0] == 0x400055e2 && sl.cabac[1] == 0x37);
	pic.poc = 1;
	pic.rps = HISTB_V500_BOTH;
	assert(!histb_venc_v500_hevc_slice(&pic, &sl));
	assert(sl.slc_hdr_bits[1] == 39 && sl.cabac[0] == 0x8000e7c2 && sl.cabac[1] == 0x37);
}

int main(void)
{
	prediction();
	refresh_order();
	syntax();
	return 0;
}
