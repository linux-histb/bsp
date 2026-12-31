// SPDX-License-Identifier: GPL-2.0-only
/* Check writeback filter loading, signed coefficients and limited-range endpoints. */
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "histb-vdp-pq-wbc.h"

static void store_reg(void *ctx, u32 off, u32 val)
{
	((u32 *)ctx)[off / 4] = val;
}

static u32 load_reg(void *ctx, u32 off)
{
	return ((u32 *)ctx)[off / 4];
}

static void check_filters(void)
{
	const struct histb_vdp_mmio_ops ops = { .write = store_reg, .read = load_reg };
	s16 taps[GK6323_VDP_WBC_COEF_SIZE / sizeof(s16)];
	const s16 *v = taps + GK6323_VDP_WBC_VCOEF_OFF / sizeof(s16);
	u32 regs[65536 / 4] = { 0 };

	memset(taps, 0xa5, sizeof(taps));
	histb_vdp_wbc_build_coefs(taps);
	for (int phase = 0; phase < 17; phase++) {
		int w = phase ? phase * 2 : 1;

		for (int t = 0; t < 8; t++) {
			int i = phase * 8 + t;

			assert(taps[i] == (t == 2 ? 64 - w : t == 3 ? w : 0));
			assert(v[i] == (t == 2 ? 64 - w : t == 1 ? w : 0));
		}
	}
	assert(!memcmp(taps, taps + 17 * 8, 272));
	assert(!memcmp(v, v + 17 * 8, 272));

	histb_vdp_wbc_load_coefs(&ops, regs, 0x01000000);
	assert(load_reg(regs, GK6323_VDP_WBC_HZME_COEFAD) == 0x01000000);
	assert(load_reg(regs, GK6323_VDP_WBC_VZME_COEFAD) == 0x01000400);
	assert(load_reg(regs, GK6323_VDP_PARA_UP_VHD) == ((1U << 11) | (1U << 12)));
	assert(!load_reg(regs, GK6323_VDP_WBC_CTRL));
	assert(!load_reg(regs, GK6323_VDP_WBC_UPD));
}

static void check_stride(void)
{
	struct histb_vdp_wbc_cfg cfg = {
		.src_h = 1080, .dst_h = 480,
		.y_dma = 0x01000010, .c_dma = 0x02000010,
	};

	for (int fmt = HISTB_VDP_WBC_NV12; fmt <= HISTB_VDP_WBC_NV61; fmt++) {
		cfg.fmt = fmt;
		for (u32 w = 64; w <= 1280; w += 2) {
			u32 pitch = (w + 31) / 32 * 32;

			cfg.src_w = w;
			cfg.dst_w = w;
			cfg.y_stride = pitch;
			cfg.c_stride = pitch + 16;
			assert(histb_vdp_wbc_validate(&cfg));
			cfg.y_stride -= 16;
			assert(!histb_vdp_wbc_validate(&cfg));
			cfg.y_stride = pitch + 16;
			cfg.c_stride = pitch;
			assert(histb_vdp_wbc_validate(&cfg));
			cfg.c_stride -= 16;
			assert(!histb_vdp_wbc_validate(&cfg));
		}
	}
}

static void coefficients(int c[9], bool bt601, enum histb_vdp_wbc_fmt fmt)
{
	u32 regs[65536 / 4] = { 0 };
	const struct histb_vdp_mmio_ops ops = { .write = store_reg, .read = load_reg };
	struct histb_vdp_wbc_cfg cfg = {
		.src_w = 720, .dst_w = 720, .src_h = 480, .dst_h = 480,
		.y_dma = 0x01000000, .c_dma = 0x02000000,
		.y_stride = 736, .c_stride = 736, .fmt = fmt, .bt601 = bt601,
	};
	assert(histb_vdp_wbc_validate(&cfg));
	histb_vdp_wbc_program(&ops, regs, &cfg);
	assert(!load_reg(regs, GK6323_VDP_PARA_UP_VHD));
	assert(load_reg(regs, GK6323_VDP_WBC_HZME_HSP) == 0x01100000);
	assert(load_reg(regs, GK6323_VDP_WBC_UPD) == 1);
	assert(load_reg(regs, GK6323_VDP_WBC_CSC_IDC) == GK6323_VDP_WBC_CSC_EN);
	assert(load_reg(regs, GK6323_VDP_WBC_CSC_ODC) == (128U << 18 | 128U << 9 | 16U));
	for (int i = 0; i < 9; i++) {
		u32 reg = load_reg(regs, GK6323_VDP_WBC_CSC_P0 + 4 * (i / 2));
		int raw = (reg >> (16 * (i % 2))) & 0x7fff;
		int coeff = raw >= 0x4000 ? raw - 0x8000 : raw;

		if (fmt)
			assert(c[i] == coeff);
		else
			c[i] = coeff;
	}
	assert(c[0] + c[1] + c[2] == 879);
	assert(c[3] + c[4] + c[5] == 0);
	assert(c[6] + c[7] + c[8] == 0);

	cfg.src_w = 1440;
	assert(histb_vdp_wbc_validate(&cfg));
	histb_vdp_wbc_program(&ops, regs, &cfg);
	assert(load_reg(regs, GK6323_VDP_WBC_HZME_HSP) == 0xc6200000);
}

static void check(bool bt601)
{
	int c[9] = {};
	int lo[3] = { 255, 255, 255 }, hi[3] = { 0 };
	double kr = bt601 ? 0.299 : 0.2126;
	double kb = bt601 ? 0.114 : 0.0722;
	double kg = 1.0 - kr - kb;

	for (int fmt = HISTB_VDP_WBC_NV12; fmt <= HISTB_VDP_WBC_NV61; fmt++)
		coefficients(c, bt601, fmt);
	/* A linear map attains its extrema at the eight RGB cube vertices. */
	for (int i = 0; i < 8; i++) {
		int r = (i & 1) ? 255 : 0;
		int g = (i & 2) ? 255 : 0;
		int b = (i & 4) ? 255 : 0;
		double y = r * kr + g * kg + b * kb;
		int ref[] = {
			(int)(16.5 + y * 219 / 255),
			(int)(128.5 + (b - y) / (1 - kb) * 112 / 255),
			(int)(128.5 + (r - y) / (1 - kr) * 112 / 255),
		};

		for (int k = 0; k < 3; k++) {
			const int *a = c + k * 3;
			int offset = k == 0 ? 16 : 128;
			int val = (offset * 1024 + r * a[0] + g * a[1] + b * a[2] + 512) / 1024;
			int delta = abs(val - ref[k]);

			assert(delta <= 1);
			if (val < lo[k])
				lo[k] = val;
			if (val > hi[k])
				hi[k] = val;
		}
	}
	for (int k = 0; k < 3; k++) {
		assert(lo[k] == 16);
		assert(hi[k] == (k == 0 ? 235 : 240));
	}
}

static void check_graphics(void)
{
	static const int bt601[] = { 264, 516, 100, -152, -298, 450, 450, -377, -73 };
	struct histb_vdp_csc_words out;
	struct histb_vdp_pq_cfg pq;

	histb_vdp_pq_cfg_default(&pq);
	assert(!histb_vdp_pq_gfx_csc(&pq, false, &out));
	assert(histb_vdp_pq_gfx_csc(&pq, true, &out));
	for (int i = 0; i < 9; i++)
		assert(out.coef[i] == bt601[i] * 8);
	assert(out.odc[0] == 64 && out.odc[1] == 512 && out.odc[2] == 512);

	pq.brightness = 75;
	assert(histb_vdp_pq_gfx_csc(&pq, false, &out));
	for (int i = 0; i < 3; i++)
		assert(!out.idc[i] && out.odc[i] == 128);
	pq.brightness = 50;
	pq.saturation = 0;
	for (int hue = 0; hue <= 100; hue += 50) {
		pq.hue = hue;
		assert(histb_vdp_pq_gfx_csc(&pq, false, &out));
		for (int i = 0; i < 9; i += 3) {
			assert(out.coef[i] == 871 && out.coef[i + 1] == 2929);
			assert(out.coef[i + 2] == 296);
		}
		assert(histb_vdp_pq_gfx_csc(&pq, true, &out));
		for (int i = 3; i < 9; i++)
			assert(!out.coef[i]);
	}
	pq.contrast = 25;
	pq.saturation = 50;
	pq.hue = 50;
	assert(histb_vdp_pq_gfx_csc(&pq, false, &out));
	for (int i = 0; i < 9; i++)
		assert(abs(out.coef[i] - (i % 4 ? 0 : 2048)) <= 2);
}

int main(void)
{
	check_graphics();
	check_filters();
	check_stride();
	check(false);
	check(true);
	return 0;
}
