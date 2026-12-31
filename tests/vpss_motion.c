// SPDX-License-Identifier: GPL-2.0-only
/* Exercise the progressive motion channels in the actual VPSS node builder. */
#include <assert.h>
#include <stdbool.h>
#include <linux/types.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

typedef __u8 u8;
typedef __u32 u32;
typedef __u64 dma_addr_t;
typedef __u64 u64;
#define dma_rmb() ((void)0)
#define le64_to_cpu(v) (v)

static u32 min(u32 a, u32 b)
{
	return a < b ? a : b;
}

static int sign_extend32(u32 value, unsigned int bit)
{
	return (int)(value << (31 - bit)) >> (31 - bit);
}

#define BIT(n) (1U << (n))
#define ALIGN(x, a) round_up_to(x, a)
#define lower_32_bits(v) ((u32)(v))

static u32 round_up_to(u32 x, u32 alignment)
{
	return (x + alignment - 1) & ~(alignment - 1);
}

struct histb_vpss {
	u32 node[0x6000 / 4];
};

static void histb_vpss_node_slot_write(struct histb_vpss *dev, unsigned int slot,
				       u32 addr, u32 val)
{
	assert(slot == 0 && addr < sizeof(dev->node) && !(addr & 3));
	dev->node[addr / 4] = val;
}

static void histb_vpss_gk6323_load_dei_pq(struct histb_vpss *dev, unsigned int slot)
{
	histb_vpss_node_slot_write(dev, slot, 0x40, 0x1000);
}

#include "motion.h"

static void check(u32 w, u32 h, u32 cols, u32 rows, u32 pitch)
{
	struct histb_vpss_nr nr = { .aux_size = histb_vpss_gk6323_mcnr_size(w, h) };
	struct histb_vpss dev = { 0 };
	u32 base = 0x200000, horizontal = rows * pitch;
	u32 vertical = horizontal + rows * cols * 256;
	u32 size = vertical + rows * cols * 64;
	u32 prev = base + 2 * size, older = base + size;

	assert(nr.aux_size == 3 * size);
	for (nr.next = 0; nr.next < 6; nr.next++) {
		u32 to = base + (nr.next % 3) * size;
		const u32 *n = dev.node;

		gk6323_mcnr_configure(&dev, &nr, base, w, h);
		assert(n[0x40 / 4] == 0x1000);
		assert(n[0x53c0 / 4] == (BIT(31) | BIT(27)));
		assert(n[0x53e0 / 4] == (BIT(31) | BIT(27)));
		assert(n[0x53cc / 4] == prev && n[0x53ec / 4] == older);
		assert(n[0x5968 / 4] == to && n[0x596c / 4] == pitch);
		assert(n[0x5970 / 4] == ((rows - 1) << 16 | (cols - 1)));
		assert(n[0x540c / 4] == older + horizontal);
		assert(n[0x542c / 4] == older + vertical);
		assert(n[0x5988 / 4] == to + horizontal);
		assert(n[0x59a8 / 4] == to + vertical);
		assert(n[0x598c / 4] == cols * 256 && n[0x59ac / 4] == cols * 64);
		assert(n[0x5990 / 4] == ((rows - 1) << 16 | (cols * 128 - 1)));
		assert(n[0x59b0 / 4] == ((rows - 1) << 16 | (cols * 16 - 1)));
		older = prev;
		prev = to;
	}
}

static void motion_feedback(void)
{
	struct histb_vpss_nr nr = {
		.frame_size = 128 * 144, .mad_size = 128 * 96,
		.aux_size = histb_vpss_gk6323_mcnr_size(128, 96),
	};
	size_t vectors = 2 * (nr.frame_size + nr.mad_size);
	size_t slot = nr.aux_size / 3;

	nr.cpu = malloc(vectors + nr.aux_size);
	assert(nr.cpu);
	for (nr.next = 0; nr.next < 6; nr.next++) {
		u8 *prev = nr.cpu + vectors + ((nr.next + 2) % 3) * slot;
		unsigned int i;

		memset(nr.cpu, 0xff, vectors + nr.aux_size);
		for (i = 0; i < 12; i++) {
			__le64 *r = (__le64 *)(prev + i * 64);

			r[0] = 36;
			r[1] = (512 - 36) | (6ULL << 37);
		}
		assert(gk6323_mcnr_gain(&nr, 128, 96) == 16);
		for (i = 0; i < 12; i++) {
			__le64 *r = (__le64 *)(prev + i * 64);

			r[0] = i & 1 ? 512 - 64 : 120ULL << 37;
			assert(gk6323_mcnr_gain(&nr, 128, 96) == 17 + i);
		}
		for (i = 0; i < 12; i++) {
			__le64 *r = (__le64 *)(prev + i * 64);

			r[1] = 7ULL << 37;
		}
		assert(gk6323_mcnr_gain(&nr, 128, 96) == 28);
	}
	free(nr.cpu);
}

int main(void)
{
	motion_feedback();
	assert(!histb_vpss_gk6323_mcnr_size(124, 96));
	assert(!histb_vpss_gk6323_mcnr_size(724, 576));
	assert(!histb_vpss_gk6323_mcnr_size(720, 578));
	check(128, 96, 2, 12, 64);
	check(348, 242, 5, 30, 64);
	check(512, 290, 8, 36, 64);
	check(640, 480, 10, 60, 128);
	check(720, 576, 11, 72, 128);
	return 0;
}
