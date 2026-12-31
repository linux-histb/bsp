// SPDX-License-Identifier: GPL-2.0-only
/* Run TDE node construction and graphics plane selection on host buffers. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#define __user
#include "histb_drm.h"

typedef __u8 u8;
typedef __s16 s16;
typedef __u16 u16;
typedef __u32 u32;
typedef __u64 u64;
#define __iomem
#define BIT(n) (1U << (n))
#define IS_ALIGNED(x, a) (!((x) & ((a) - 1)))
#define lower_32_bits(x) ((u32)(x))
#define le32_to_cpu(x) (x)
#define swab32(x) __builtin_bswap32(x)
#define writel(v, p) (*(u32 *)(p) = (v))

static u32 min(u32 a, u32 b)
{
	return a < b ? a : b;
}

struct gk_tde_dev {
	u32 node[320];
	u32 bounce_dma;
};

static void tde_put(struct gk_tde_dev *dev, u32 offset, u32 value)
{
	assert(offset < sizeof(dev->node));
	dev->node[offset / 4] = value;
}

struct drm_format_info {
	u32 format, num_planes, cpp[4], hsub, vsub;
	bool has_alpha, is_color_indexed;
};

#include "graphics.h"

static void repeat(void)
{
	struct gk_tde_dev tde = { .bounce_dma = 0x100000 };
	struct tde_2d_packet pkt = { .rop = 0x66, .blend1 = 0x52, .blend2 = 0xff42 };
	struct tde_2d_state s = {
		.p = &pkt, .op = TDE2D_OP_PATTERN_FILL, .w = 40, .h = 32,
		.s2_off = 256, .s2_w = 49, .s2_h = 37, .s2_stride = 208,
		.bytes = 256 + 36 * 208 + 49 * 4,
	};
	u32 *node = tde.node;

	assert(sizeof(pkt) == 144);
	assert(!tde_2d_prep_argb(&tde, &s));
	assert(node[0] == 0 && node[0x40 / 4] == 0xc0000000);
	assert(node[0x54 / 4] == (31 << 16 | 39));
	assert(node[0x300 / 4] == 0x82200000);
	--s.bytes;
	assert(tde_2d_prep_argb(&tde, &s) == -EINVAL);
	s.w = 640;
	s.s2_w = 256;
	s.s2_h = 3;
	s.s2_stride = 1040;
	s.s1_stride = 2560;
	s.s1_off = 4096;
	s.bytes = s.s1_off + s.s1_stride * s.h;
	s.op = TDE2D_OP_ALPHA_BLEND;
	assert(tde_2d_prep_argb(&tde, &s) == -EINVAL);
	s.flags = TDE2D_FLAG_PATTERN;
	assert(!tde_2d_prep_argb(&tde, &s));
	assert(node[0] == 0x80000000 && node[0x40 / 4] == 0xc0000000);
	assert(node[0x54 / 4] == (2 << 16 | 255));
	assert(node[0x300 / 4] == 0x82600000);
	assert(node[0x320 / 4] == 0x52 && node[0x328 / 4] == 0xff42);
	s.op = TDE2D_OP_ROP;
	s.flags |= TDE2D_FLAG_ALPHA_ROP;
	assert(!tde_2d_prep_argb(&tde, &s));
	assert(node[0x300 / 4] == 0x82400000 && node[0x30c / 4] == 0x80000066);
	s.s2_w++;
	assert(tde_2d_prep_argb(&tde, &s) == -EINVAL);
	s.s2_w = 0;
	assert(tde_2d_prep_argb(&tde, &s) == -EINVAL);
}

static void fetch(void)
{
	const u64 low = DRM_FORMAT_MOD_HISTB_GK6323_CLUT_LSB;
	const u64 alpha = DRM_FORMAT_MOD_HISTB_GK6323_CLUT_ALPHA;
	const u32 fmt[] = { DRM_FORMAT_C1, DRM_FORMAT_C2, DRM_FORMAT_C4 };
	const s16 m[9] = { 1, 2, 3, -4, 5, -6, 7, 8, 9 };
	u32 regs[0xd200 / 4] = { 0 };

	for (unsigned int i = 0; i < 3; i++) {
		assert(histb_gk6323_gfx_modifier(fmt[i], low));
		assert(!histb_gk6323_gfx_modifier(fmt[i], DRM_FORMAT_MOD_LINEAR));
		assert(histb_vdp_gfx_format(fmt[i], low) == i * 16);
	}
	assert(!histb_gk6323_gfx_modifier(DRM_FORMAT_C8, low));
	assert(!histb_gk6323_gfx_modifier(DRM_FORMAT_C2, alpha));
	assert(histb_gk6323_gfx_modifier(DRM_FORMAT_C8, DRM_FORMAT_MOD_LINEAR));
	assert(histb_vdp_gfx_format(DRM_FORMAT_C8, 0) == 0x30);
	assert(histb_vdp_gfx_format(DRM_FORMAT_C4, alpha) == 0x38);
	assert(histb_vdp_gfx_format(DRM_FORMAT_C8, alpha) == 0x46);
	assert(histb_gk6323_format_info(DRM_FORMAT_C4, alpha)->cpp[0] == 1);
	assert(histb_gk6323_format_info(DRM_FORMAT_C8, alpha)->cpp[0] == 2);
	assert(!histb_gk6323_format_info(DRM_FORMAT_C8, 0));
	assert(histb_vdp_gfx_format(DRM_FORMAT_ABGR8888, 0) == 0xef);
	assert(histb_vdp_gfx_format(DRM_FORMAT_ABGR1555, 0) == 0x49);
	assert(histb_vdp_gfx_format(DRM_FORMAT_BGR888, 0) == 0x50);
	assert(histb_gk6323_swap_rb(DRM_FORMAT_BGR565));
	assert(!histb_gk6323_swap_rb(DRM_FORMAT_ABGR8888));
	assert(histb_gk6323_key_rgb(0x112233, true) == 0x332211);
	gk6323_ghdr_gamut(regs, m, 6, true);
	for (unsigned int i = 0; i < 9; i++)
		assert(regs[0xd104 / 4 + i] == (u16)m[(i / 3) * 3 + 2 - i % 3]);
	assert(regs[0xd128 / 4] == 6 && regs[0xd100 / 4] == 1);
}

int main(void)
{
	repeat();
	fetch();
	return 0;
}
