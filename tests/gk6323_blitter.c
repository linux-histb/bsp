// SPDX-License-Identifier: GPL-2.0-only
/* Host-side checks of the real queue negotiation and descriptor words. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "histb-tde.h"

typedef __u8 u8;
typedef __u16 u16;
typedef __u32 u32;
typedef __u64 u64;

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define U32_MAX UINT32_MAX
#define BIT(n) (1U << (n))
#define GENMASK(hi, lo) ((~0U << (lo)) & (~0U >> (31 - (hi))))
#define ALIGN(n, a) align_up(n, a)
#define round_down(n, a) ((n) & ~((a) - 1U))
#define DIV_ROUND_UP(n, d) div_round_up(n, d)
#define le32_to_cpu(n) (n)
#define cpu_to_le32(n) (n)
#define div_u64(n, d) ((n) / (d))
#define clamp(a, l, h) min(max(a, l), h)

static u32 align_up(u32 n, u32 a)
{
	return (n + a - 1) & ~(a - 1);
}

static u32 div_round_up(u32 n, u32 d)
{
	return (n + d - 1) / d;
}

static u32 min(u32 a, u32 b)
{
	return a < b ? a : b;
}

static u32 max(u32 a, u32 b)
{
	return a > b ? a : b;
}

struct gk_tde_ctx {
	struct v4l2_pix_format output, capture;
};

struct file {
	struct gk_tde_ctx *private_data;
};

#define file_to_v4l2_fh(f) ((f)->private_data)
#define tde_ctx(fh) (fh)
static bool gk_tde_diag_hwc;

struct gk_tde_dev {
	u32 node[320];
	u32 coeff_dma;
};

static void tde_put(struct gk_tde_dev *dev, u32 reg, u32 val)
{
	assert(reg < sizeof(dev->node));
	dev->node[reg / 4] = val;
}

static u32 roundup_pow_of_two(u32 n)
{
	u32 value = 1;

	while (value < n)
		value *= 2;
	return value;
}

static void strscpy(u8 *dst, const char *src, size_t size)
{
	assert(strlen(src) < size);
	memcpy(dst, src, strlen(src) + 1);
}

#include "blitter.h"

static struct v4l2_pix_format negotiate(struct file *file, u32 type, u32 fourcc, u32 w, u32 h)
{
	struct v4l2_format f = { .type = type };

	f.fmt.pix.pixelformat = fourcc;
	f.fmt.pix.width = w;
	f.fmt.pix.height = h;
	/* v4l_s_fmt passes NULL for the second callback argument. */
	assert(!tde_try_fmt(file, NULL, &f));
	assert(f.fmt.pix.pixelformat == fourcc);
	return f.fmt.pix;
}

static void formats(void)
{
	struct gk_tde_ctx ctx;
	struct file file = { .private_data = &ctx };
	u32 input = V4L2_BUF_TYPE_VIDEO_OUTPUT, capture = V4L2_BUF_TYPE_VIDEO_CAPTURE;

	ctx.output = negotiate(&file, input, V4L2_PIX_FMT_ABGR32, 632, 480);
	for (unsigned int i = 0; i < ARRAY_SIZE(tde_formats); i++) {
		const struct gk_tde_format *fmt = &tde_formats[i];

		ctx.capture = negotiate(&file, capture, fmt->fourcc, 632, 480);
		assert(ctx.capture.bytesperline == ALIGN(632U * fmt->cpp, 16));
		assert(ctx.capture.sizeimage == ctx.capture.bytesperline * 480);
		assert(tde_direct_fits(&ctx));
	}
	for (unsigned int i = 0; i < ARRAY_SIZE(tde_yuv_formats); i++) {
		const struct gk_tde_yuv_format *fmt = &tde_yuv_formats[i];
		u32 size = 8192 * 128 * fmt->cpp;

		ctx.output = negotiate(&file, input, fmt->fourcc, 8192, 128);
		if (fmt->hsub)
			size += 8192 * 128 * 2 / fmt->hsub / fmt->vsub;
		assert(ctx.output.sizeimage == size);
		assert(ctx.output.quantization == V4L2_QUANTIZATION_FULL_RANGE);
		ctx.capture = negotiate(&file, capture, V4L2_PIX_FMT_RGB565, 8192, 128);
		assert(ctx.capture.sizeimage == 8192 * 128 * 2);
		assert(tde_direct_fits(&ctx));
		ctx.capture.width = 4096;
		assert(!tde_direct_fits(&ctx));
	}
	ctx.output = negotiate(&file, input, V4L2_PIX_FMT_NV12, 4096, 1023);
	assert(ctx.output.height == 1024);
	ctx.capture = negotiate(&file, capture, V4L2_PIX_FMT_VUYA32, 256, 64);
	assert(!tde_direct_fits(&ctx));
	ctx.capture.pixelformat = V4L2_PIX_FMT_ABGR32;
	assert(tde_direct_fits(&ctx));
}

static void enumerate(bool diag, u32 type, unsigned int count)
{
	struct gk_tde_ctx ctx = { 0 };
	struct file file = { .private_data = &ctx };
	struct v4l2_fmtdesc desc = { .type = type };
	u32 formats[28];

	gk_tde_diag_hwc = diag;
	ctx.output.pixelformat = V4L2_PIX_FMT_ABGR32;
	assert(count <= ARRAY_SIZE(formats));
	for (desc.index = 0; desc.index < count; desc.index++) {
		assert(!tde_enum_fmt(&file, NULL, &desc));
		for (unsigned int j = 0; j < desc.index; j++)
			assert(formats[j] != desc.pixelformat);
		formats[desc.index] = desc.pixelformat;
		negotiate(&file, type, desc.pixelformat, 256, 64);
	}
	assert(tde_enum_fmt(&file, NULL, &desc) == -EINVAL);
	if (type == V4L2_BUF_TYPE_VIDEO_OUTPUT) {
		assert(formats[0] == V4L2_PIX_FMT_ABGR32);
		assert(formats[1] == V4L2_PIX_FMT_RGB565);
		assert(formats[diag ? 5 : 2] == V4L2_PIX_FMT_GREY);
		if (diag) {
			struct v4l2_pix_format img;

			assert(formats[4] == TDE_PIX_FMT_TDE2D);
			img = negotiate(&file, type, TDE_PIX_FMT_HWC_STACK, 320, 1080 * 7);
			assert(img.bytesperline == 1280 && img.sizeimage == 1280 * 1080 * 7);
		}
	}
	gk_tde_diag_hwc = false;
}

static void padded(void)
{
	struct gk_tde_ctx ctx;
	struct file file = { .private_data = &ctx };
	struct v4l2_format f = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT };
	struct v4l2_pix_format *p = &f.fmt.pix;
	static const struct {
		u32 fourcc, width, rows;
	} layouts[] = {
		{ V4L2_PIX_FMT_GREY, 641, 480 },
		{ V4L2_PIX_FMT_NV21, 642, 720 },
		{ V4L2_PIX_FMT_NV61, 642, 960 },
		{ V4L2_PIX_FMT_NV42, 642, 1440 },
		{ V4L2_PIX_FMT_HISTB_422V, 642, 960 },
	};

	for (unsigned int i = 0; i < ARRAY_SIZE(layouts); i++) {
		p->pixelformat = layouts[i].fourcc;
		p->width = layouts[i].width;
		p->height = 480;
		p->bytesperline = 704;
		assert(!tde_try_fmt(&file, NULL, &f));
		assert(p->width == layouts[i].width && p->height == 480);
		assert(p->bytesperline == 704 && p->sizeimage == 704 * layouts[i].rows);
		ctx.output = *p;
		ctx.capture = negotiate(&file, V4L2_BUF_TYPE_VIDEO_CAPTURE,
					V4L2_PIX_FMT_ABGR32, p->width, p->height);
		assert(ctx.capture.width == p->width && tde_direct_fits(&ctx));
	}
	p->pixelformat = V4L2_PIX_FMT_NV42;
	p->bytesperline = U32_MAX;
	assert(!tde_try_fmt(&file, NULL, &f));
	assert(p->bytesperline == 32752 && p->sizeimage == 32752 * 1440);
	p->pixelformat = V4L2_PIX_FMT_UYVY;
	p->width = 641;
	p->bytesperline = 640;
	assert(!tde_try_fmt(&file, NULL, &f));
	assert(p->width == 642 && p->bytesperline == 1296);
}

static void geometry(void)
{
	for (u32 extent = 16; extent <= 8192; extent++) {
		u32 pos = 0;

		while (pos < extent) {
			struct tde_span span = tde_span(pos, extent);

			assert(span.start + span.skip == pos);
			assert(span.size <= 4096 && span.start + span.size <= extent);
			assert(span.valid && pos + span.valid <= extent);
			assert(span.skip + span.valid <= span.size);
			assert(span.start % 16 == 0);
			pos += span.valid;
		}
		assert(pos == extent);
	}
	assert(!tde_scale_fits(4096, 16, 16, 16, 16384, 0));
	assert(!tde_scale_fits(4096, 1024, 32, 16, 16384, 0));
	assert(!tde_scale_fits(2048, 2048, 32, 16, 2048, 4096));
	assert(tde_scale_fits(4080, 16, 16, 16, 16320, 0));
	for (u32 src = 1; src <= 4096; src++) {
		for (u32 dst = 16; dst <= 256; dst++) {
			u32 step;

			if (src > 255 * dst)
				continue;
			step = tde_sample_step(src, dst);
			assert(step && step <= 16 && !(step & (step - 1)));
			assert(DIV_ROUND_UP(src, step) < 16 * dst);
		}
	}
}

static void scaling(void)
{
	struct gk_tde_dev tde = { .coeff_dma = 0x10000 };
	u32 *n = tde.node;

	for (u32 mask = 0; mask < 4; mask++) {
		n[0x4c / 4] = 2048;
		tde_resize(&tde, 512, 256, 16, 16, mask, false);
		assert(n[0x2a8 / 4] == 0x31 && n[0x4c / 4] == 4096);
		assert(n[0x29c / 4] == 0x007f007f);
		assert(n[0x280 / 4] == (0xc0800000 | mask << 25));
		assert(n[0x28c / 4] == (0xc0780000 | mask << 23));
		assert(n[0x290 / 4] == 0x8000);
	}
	n[0x40 / 4] = 0x33;
	n[0x4c / 4] = 1024;
	n[0x50 / 4] = 1056;
	tde_resize(&tde, 1024, 512, 64, 32, 0, false);
	assert(n[0x4c / 4] == 2048 && n[0x50 / 4] == 2112);
	assert(n[0x28c / 4] == 0xc1c80000);
	assert(png_palette_mask(V4L2_PIX_FMT_RGB565) == 0xfff8fcf8);
	assert(png_palette_mask(V4L2_PIX_FMT_ARGB444) == 0xfff0f0f0);
	assert(png_palette_mask(V4L2_PIX_FMT_ARGB555) == 0xfff8f8f8);
	assert(png_palette_mask(V4L2_PIX_FMT_BGRA32) == ~0U);
}

int main(void)
{
	formats();
	enumerate(false, V4L2_BUF_TYPE_VIDEO_OUTPUT, 25);
	enumerate(true, V4L2_BUF_TYPE_VIDEO_OUTPUT, 28);
	enumerate(false, V4L2_BUF_TYPE_VIDEO_CAPTURE, 14);
	enumerate(true, V4L2_BUF_TYPE_VIDEO_CAPTURE, 19);
	padded();
	geometry();
	scaling();
	return 0;
}
