// SPDX-License-Identifier: GPL-2.0-only
/* Decode the serialized V0 coefficient image as the scaler sees it. */
#include <assert.h>
#include <stdbool.h>
#include <linux/types.h>
#include <string.h>

typedef __u8 u8;
typedef __s16 s16;
typedef __u16 u16;
typedef __u32 u32;
typedef __u64 u64;

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

static u64 div_u64(u64 value, u32 divisor)
{
	return value / divisor;
}

static void put_unaligned_le16(u16 value, u8 *p)
{
	p[0] = value;
	p[1] = value >> 8;
}

static void put_unaligned_le32(u32 value, u8 *p)
{
	put_unaligned_le16(value, p);
	put_unaligned_le16(value >> 16, p + 2);
}

#include "histb-vdp-zme.c"

/* Two six-slot rows occupy 120 bits of each 128-bit record. */
static int tap(const u8 *image, int row, int slot)
{
	const u8 *record = image + 512 + row / 2 * 16;
	int bit = (row % 2 * 6 + slot) * 10;
	const u8 *p = record + bit / 8;
	int field = (p[0] | p[1] << 8) >> (bit % 8);

	return ((field & 1023) ^ 512) - 512;
}

static void check_height(u32 height, bool yuv420)
{
	u8 cv[HISTB_VDP_CV200_ZME_SIZE], gk[sizeof(cv)];
	const s16 *original = cv200_coefficients[histb_zme_ratio(height / 10)].lv6;
	int row, i;

	memset(gk, 0xa5, sizeof(gk));
	histb_vdp_cv200_build_zme(cv, 1920, 1000, 1280, height);
	histb_vdp_gk6323_build_zme(gk, 1920, 1000, 1280, height, yuv420);
	assert(!memcmp(gk, cv, 512));
	if (yuv420)
		assert(!memcmp(gk + 768, cv + 768, 256));

	for (row = 0; row <= 16; row++) {
		int sum = 0, moment = 0;

		assert(!tap(gk, row, 0));
		for (i = 0; i < 6; i++) {
			assert(tap(cv, row, i) == original[6 * row + i]);
			sum += tap(gk, row, i);
			moment += (i - 3) * tap(gk, row, i);
		}
		assert(sum == 512);
		assert(moment == (row - 16) * 16);
	}
	if (height > 1000) {
		assert(tap(gk, 16, 3) == 510);
		assert(tap(gk, 0, 2) == 288);
		assert(tap(gk, 0, 3) == 288);
	}
	for (i = 0; i < 6; i++)
		assert(!tap(gk, 17, i));
	for (i = 512 + 15; i < 768; i += 16)
		assert(!gk[i]);
	for (i = 512 + 144; i < 768; i++)
		assert(!gk[i]);
}

static void check_vskip(void)
{
	/* Equal ratios on narrow and wide planes have different line costs. */
	assert(histb_vdp_gk6323_vskip(1280, 2160, 180, 148500, 2200) == 0);
	assert(histb_vdp_gk6323_vskip(1920, 2160, 180, 148500, 2200) == 1);
	assert(histb_vdp_gk6323_vskip(1920, 2160, 180, 594000, 4400) == 2);
	assert(histb_vdp_gk6323_vskip(3840, 2160, 180, 594000, 4400) == 3);

	/* Enter the next step only above the budget. */
	assert(histb_vdp_gk6323_vskip(3840, 2160, 972, 594000, 4400) == 0);
	assert(histb_vdp_gk6323_vskip(3840, 2160, 970, 594000, 4400) == 1);
	assert(histb_vdp_gk6323_vskip(3840, 2160, 486, 594000, 4400) == 1);
	assert(histb_vdp_gk6323_vskip(3840, 2160, 484, 594000, 4400) == 2);
	assert(histb_vdp_gk6323_vskip(3840, 2158, 242, 594000, 4400) == 3);
}

int main(void)
{
	static const u32 heights[] = { 250, 330, 500, 750, 998, 1000, 1002, 2000 };
	unsigned int i;

	check_vskip();
	for (i = 0; i < ARRAY_SIZE(heights); i++) {
		check_height(heights[i], false);
		check_height(heights[i], true);
	}
	return 0;
}
