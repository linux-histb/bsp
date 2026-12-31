// SPDX-License-Identifier: GPL-2.0-only
/* Run the VPSS field scheduler and IFMD model with synthetic writeback. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <linux/videodev2.h>

typedef __u64 dma_addr_t;
typedef __u64 u64;
typedef __u32 u32;
typedef __u16 u16;
typedef __u8 u8;
typedef __s32 s32;
typedef __s8 s8;

#define S32_MIN INT32_MIN
#define S32_MAX INT32_MAX
#define U32_MAX UINT32_MAX
#define U8_MAX UINT8_MAX
#define HISTB_VPSS_H
#include "types.h"
#include "histb-vpss-ifmd-alternating.h"
#include "histb-vpss-ifmd-shadow.h"

#define GFP_KERNEL 0
#define kzalloc(size, flags) ((void)(flags), calloc(1, size))
#define lockdep_assert_held(p) ((void)(p))
#define swap(a, b) swap_surfaces(&(a), &(b))

static void swap_surfaces(struct histb_vpss_dei_surface *a, struct histb_vpss_dei_surface *b)
{
	struct histb_vpss_dei_surface tmp = *a;

	*a = *b;
	*b = tmp;
}

struct histb_vpss {
	int lock;
};

struct histb_vpss_mcdi {
	struct histb_ifmd_shadow *ifmd_shadow;
	struct histb_ifmd_shadow_result ifmd_result;
};

struct vb2_buffer {
	u32 id;
};

struct histb_vpss_ctx {
	struct v4l2_pix_format src_fmt;
	enum histb_vpss_dei_mode dei_mode;
	struct histb_vpss_dei_surface dei_prev, dei_older, dei_scratch;
	u32 src_sequence;
	u8 dei_history;
};

static bool histb_vpss_copy_vb2_src(void *dst, size_t size, struct vb2_buffer *src)
{
	if (!src)
		return false;
	memcpy(dst, &src->id, size);
	return true;
}

static enum histb_vpss_mcdi_pass passes[3], fail;
static unsigned int count;

static int histb_vpss_m2m_dei_submit(struct histb_vpss_ctx *ctx,
				     const struct histb_vpss_field fields[4],
				     dma_addr_t output, enum histb_vpss_mcdi_pass pass)
{
	bool scratch = output == ctx->dei_scratch.dma;
	bool tff = ctx->src_fmt.field == V4L2_FIELD_INTERLACED_TB;
	u32 cur = *(u32 *)fields[1].addr;

	assert(count < 3);
	passes[count++] = pass;
	assert(scratch == (pass == HISTB_VPSS_MCDI_REPLAY || pass == HISTB_VPSS_MCDI_HISTORY));
	assert(cur == ctx->src_sequence - scratch);
	assert(*(u32 *)fields[3].addr == ctx->src_sequence);
	assert(fields[1].bottom == (pass == HISTB_VPSS_MCDI_HISTORY ? tff : !tff));
	if (pass == HISTB_VPSS_MCDI_REPLAY)
		assert(*(u32 *)fields[0].addr == cur - 1);
	return pass == fail ? -EIO : 0;
}

#include "functions.h"

static void run_frame(struct histb_vpss_ctx *ctx, bool copy, int status)
{
	struct vb2_buffer src = { ctx->src_sequence };

	count = 0;
	assert(histb_vpss_m2m_deinterlace(ctx, copy ? &src : NULL, (dma_addr_t)&src.id, 1)
	       == status);
	ctx->src_sequence++;
}

static void schedule(u32 field)
{
	u32 a, b;
	struct histb_vpss_ctx ctx = {
		.src_fmt.field = field,
		.dei_mode = HISTB_VPSS_DEI_ALTERNATE,
		.dei_prev = { &a, (dma_addr_t)&a, sizeof(a) },
		.dei_older = { &b, (dma_addr_t)&b, sizeof(b) },
	};

	fail = HISTB_VPSS_MCDI_DIRECT;
	run_frame(&ctx, true, 0);
	assert(count == 1 && passes[0] == HISTB_VPSS_MCDI_PRIME);
	run_frame(&ctx, true, 0);
	assert(count == 2 && passes[0] == HISTB_VPSS_MCDI_HISTORY);
	assert(passes[1] == HISTB_VPSS_MCDI_CAPTURE);
	run_frame(&ctx, false, 0);
	assert(count == 3 && passes[0] == HISTB_VPSS_MCDI_REPLAY);
	assert(passes[1] == HISTB_VPSS_MCDI_HISTORY && passes[2] == HISTB_VPSS_MCDI_CAPTURE);
	run_frame(&ctx, true, 0);
	assert(count == 1 && passes[0] == HISTB_VPSS_MCDI_PRIME);
	fail = HISTB_VPSS_MCDI_HISTORY;
	run_frame(&ctx, true, 0);
	assert(count == 2 && passes[1] == HISTB_VPSS_MCDI_PRIME);
	fail = HISTB_VPSS_MCDI_CAPTURE;
	run_frame(&ctx, true, -EIO);
	assert(!ctx.dei_history);
}

static void cadence(bool tff, u32 film)
{
	struct histb_vpss_dei_frame frame = {
		.width = 720, .height = 240, .top_field_first = tff,
	};
	struct histb_ifmd_shadow shadow = {};
	struct histb_vpss_mcdi mcdi = { .ifmd_shadow = &shadow };
	struct histb_ifmd_shadow_result *res = &mcdi.ifmd_result;
	struct histb_vpss vpss;
	struct histb_vpss_field slots[6], history[3];
	struct histb_ifmd_sample before = {}, after = {};

	for (unsigned int i = 1; i < 96; i++) {
		const struct histb_vpss_field *f = slots + (i & 1 ? 1 : 2);
		struct histb_ifmd_shadow saved;
		u32 ctrl;

		histb_vpss_dei_window(slots, 1, 2, 3, i / 2 + (i & 1), tff);
		if (i > 1)
			assert(histb_vpss_alternate_overlap(history, f));
		frame.bottom_field = f[1].bottom;
		if (i & 1) {
			assert(histb_vpss_ifmd_prepare(&vpss, &mcdi, &frame, f, true, false,
						       HISTB_VPSS_MCDI_HISTORY));
		} else {
			assert(!histb_vpss_ifmd_prepare(&vpss, &mcdi, &frame, f, true, false,
							HISTB_VPSS_MCDI_CAPTURE));
			saved = shadow;
			ctrl = res->candidate;
			histb_vpss_dei_window(slots, 2, 3, 4, i / 2 + 1, tff);
			f = slots;
			assert(histb_vpss_alternate_overlap(history, f));
			assert(histb_vpss_ifmd_prepare(&vpss, &mcdi, &frame, f, true, false,
						       HISTB_VPSS_MCDI_REPLAY));
			assert(!memcmp(&shadow, &saved, sizeof(saved)) && res->candidate == ctrl);
		}
		/* Every fifth field repeats in 3:2. In 2:2 only the next pair moves. */
		after.cadence[2] = film == 22 ? 12000 : 0;
		after.cadence[31] = film == 32 && i % 5 == 0 ? 1 : 1000;
		histb_ifmd_shadow_commit(&shadow, &before, &after, f[1].timestamp,
					 frame.bottom_field, tff, res);
		memcpy(history, f + 1, sizeof(history));
	}
	assert(res->decision[6] == film);
	if (film == 22)
		assert((res->candidate & 0x10ff00) == 0x102000);
}

int main(void)
{
	assert(histb_vpss_gk6323_scale_valid(3840, 2160, 2048, 1080, false, false));
	assert(!histb_vpss_gk6323_scale_valid(1920, 1080, 2052, 1080, false, false));
	assert(!histb_vpss_gk6323_scale_valid(3840, 2160, 3840, 1080, false, false));
	assert(histb_vpss_gk6323_scale_valid(3840, 2160, 3840, 2160, false, false));
	assert(!histb_vpss_gk6323_scale_valid(3840, 2160, 3840, 2160, true, false));
	assert(!histb_vpss_gk6323_scale_valid(3840, 2160, 3840, 2160, false, true));
	assert(!histb_vpss_gk6323_scale_valid(1024, 512, 64, 64, false, false));
	schedule(V4L2_FIELD_INTERLACED_TB);
	schedule(V4L2_FIELD_INTERLACED_BT);
	cadence(true, 22);
	cadence(false, 22);
	cadence(true, 32);
	cadence(false, 32);
	return 0;
}
