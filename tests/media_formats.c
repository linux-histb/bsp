// SPDX-License-Identifier: GPL-2.0-only
/* Small host stand-ins for the kernel objects accessed by the layout helpers. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "histb-jpgd.h"
#include "histb_drm.h"

typedef __u8 u8;
typedef __u16 u16;
typedef __u32 u32;
typedef __u64 u64;
#define U32_MAX UINT32_MAX
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define BIT(n) (1U << (n))
#define GENMASK(hi, lo) ((~0U << (lo)) & (~0U >> (31 - (hi))))
#define IS_ALIGNED(n, a) (!((n) & ((a) - 1)))
#define ALIGN(n, a) align_up(n, a)
#define lower_32_bits(v) ((u32)(v))
#define min_t(t, a, b) ((t)smaller(a, b))
#define check_add_overflow(a, b, c) __builtin_add_overflow(a, b, c)
#define READ_ONCE(v) (v)
#define writel(v, p) (*(u32 *)(p) = (v))
#define DRM_MODE_FB_MODIFIERS 2
#define DRM_MODE_FB_INTERLACED 1
#define DRM_FORMAT_YUV420_10BIT 10
#define drm_fb_dma_get_gem_obj(fb, index) ((index) ? NULL : (fb)->obj)
#define to_histb_vdp_shadow_object(obj) ((obj)->shadow)

struct drm_gem_dma_object {
	struct {
		u64 size;
		struct { struct { u64 size; } *dmabuf; } *import_attach;
		bool shadow;
	} base;
	u64 dma_addr;
	bool direct;
};

struct drm_framebuffer {
	const struct { u32 format, num_planes; } *format;
	struct drm_gem_dma_object *obj;
	u64 modifier;
	u32 flags, width, height, offsets[1], pitches[1];
};

struct histb_jpgd_dev {
	void *regs, *stream;
	size_t stream_size;
	u32 stream_dma;
};

struct histb_jpgd_ctx {
	struct histb_jpgd_dev *jpgd;
	unsigned long subscribed, job_events;
	struct histb_jpgd_event report;
	struct { u32 sequence; struct v4l2_pix_format pix; } dst;
};

struct histb_jpgd_image {
	u32 width, height, sampling;
};

static u32 align_up(u32 value, u32 alignment)
{
	return (value + alignment - 1) & ~(alignment - 1);
}

static u64 smaller(u64 a, u64 b)
{
	return a < b ? a : b;
}

static u16 get_unaligned_le16(const u8 *p)
{
	return p[0] | (u16)p[1] << 8;
}

static bool histb_gk6323_direct_import(struct drm_gem_dma_object *obj, size_t size)
{
	return obj->direct && size <= obj->base.size;
}

struct histb_venc_backend {
	bool gk6323, packed_yuv, hevc;
};

struct histb_venc_ctx {
	int fh;
	struct { const struct histb_venc_backend *backend; } *venc;
};

struct file {
	struct histb_venc_ctx *ctx;
};

#define file_to_v4l2_fh(file) (&(file)->ctx->fh)
#define container_of(ptr, type, member) ((type *)((u8 *)(ptr) - offsetof(type, member)))

struct histb_vdp {
	const struct { u32 g1_layer_offset, max_width, max_height; } *soc;
};

struct drm_fb_helper {
	struct histb_vdp *dev;
	u32 max_upscale;
};

struct drm_fb_helper_surface_size {
	u32 fb_width, fb_height, surface_width, surface_height;
};

#define to_histb_vdp(dev) (dev)
#define DIV_ROUND_UP(n, d) ceil_div(n, d)
#define clamp_t(t, x, lo, hi) ((t)bound(x, lo, hi))

static u32 ceil_div(u32 n, u32 d)
{
	return (n + d - 1) / d;
}

static u32 bound(u32 x, u32 lo, u32 hi)
{
	return x < lo ? lo : smaller(x, hi);
}

static int drm_fbdev_dma_driver_fbdev_probe(struct drm_fb_helper *helper,
					    struct drm_fb_helper_surface_size *size)
{
	assert(helper->dev && size->fb_width <= size->surface_width);
	assert(size->fb_height <= size->surface_height);
	return 0;
}

struct drm_display_mode {
	u32 hdisplay, vdisplay, clock, htotal;
};

static u64 div_u64(u64 n, u32 d)
{
	return n / d;
}

#include "formats.h"

static void fbdev(void)
{
	struct histb_vdp vdp = {};
	typeof(*vdp.soc) soc = { 1, HISTB_VDP_MAX_WIDTH, HISTB_VDP_MAX_HEIGHT };
	struct drm_fb_helper helper = { .dev = &vdp };
	const u32 modes[][2] = { { 720, 576 }, { 720, 480 }, { 1920, 1080 }, { 3840, 2160 } };
	unsigned int i;

	vdp.soc = &soc;
	for (i = 0; i < ARRAY_SIZE(modes); i++) {
		u32 w = modes[i][0], h = modes[i][1];
		struct drm_fb_helper_surface_size s = { w, h, w, h };

		assert(!histb_vdp_fbdev_probe(&helper, &s));
		assert(s.fb_width == smaller(w, 1920) && s.fb_height == smaller(h, 1080));
		assert(helper.max_upscale == 4);
		assert(s.surface_width * helper.max_upscale >= soc.max_width);
		assert(s.surface_height * helper.max_upscale >= soc.max_height);
		assert(s.surface_width <= 1920 && s.surface_height <= 1080);
		if (w == 720)
			assert(s.surface_width == 1024 && s.surface_height == (h == 576 ? h : 540));
	}
}

static void layout(void)
{
	struct drm_gem_dma_object obj = { .dma_addr = 0x28000000, .direct = true };
	typeof(*obj.base.import_attach->dmabuf) buffer = { 0 };
	typeof(*obj.base.import_attach) attach = { &buffer };
	struct drm_framebuffer fb = {
		.obj = &obj, .flags = DRM_MODE_FB_MODIFIERS,
		.modifier = DRM_FORMAT_MOD_HISTB_GK6323_10BIT,
		.width = 1920, .height = 1080, .pitches = { 2304 },
	};
	typeof(*fb.format) fmt = { DRM_FORMAT_YUV420_10BIT, 1 };
	struct histb_vdp_tile_layout tile;
	u32 y = 2304 * 1088;

	fb.format = &fmt;
	assert(gk_vdec_vdh_pitch(3840) == 3840);
	assert(gk_vdec_vdh_pitch(320) == 768);
	obj.base.size = y * 15 / 8;
	assert(!histb_vdp_tile_layout(&fb, &tile));
	assert(tile.low_pitch == 576 && tile.address[0] == obj.dma_addr);
	assert(tile.address[1] == tile.address[0] + y);
	assert(tile.address[2] == tile.address[0] + y * 3 / 2);
	assert(tile.address[3] == tile.address[0] + y * 7 / 4);
	obj.base.import_attach = &attach;
	buffer.size = obj.base.size - 1;
	assert(histb_vdp_tile_layout(&fb, &tile) == -EINVAL);
	buffer.size++;
	obj.direct = false;
	assert(histb_vdp_tile_layout(&fb, &tile) == -EINVAL);
	obj.direct = true;
	obj.dma_addr = GK6323_PHYS_DMA_LIMIT - obj.base.size;
	assert(!histb_vdp_tile_layout(&fb, &tile));
	obj.dma_addr += 64;
	assert(histb_vdp_tile_layout(&fb, &tile) == -EINVAL);
	fb.modifier = DRM_FORMAT_MOD_HISTB_VDH_10BIT;
	assert(histb_vdp_tile_layout(&fb, &tile) == -EINVAL);
	fb.pitches[0] = 2048;
	assert(!histb_vdp_tile_layout(&fb, &tile) && tile.low_pitch == 512);
}

static void jpeg(void)
{
	u32 mmio[128] = { 0 };
	u8 stream[4096];
	struct histb_jpgd_dev dev = { mmio, stream, sizeof(stream), 0x30000000 };
	struct histb_jpgd_ctx ctx = {
		.jpgd = &dev, .subscribed = GK6323_JPGD_LINES | GK6323_JPGD_LUMA,
		.dst = { .sequence = 17, .pix.pixelformat = V4L2_PIX_FMT_NV21 },
	};
	struct histb_jpgd_image img = { 641, 479, 0x221111 };

	static_assert(sizeof(ctx.report) == 32, "event ABI");
	memset(stream, 0x5a, sizeof(stream));
	gk6323_jpgd_reports(&ctx, &img, 0, 3);
	assert(ctx.report.width == 656 && ctx.report.height == 480);
	assert(ctx.report.sequence == 17 && ctx.report.index == 3);
	assert(mmio[0x118 / 4] == BIT(31) && mmio[0x138 / 4] == 8);
	assert(mmio[0x13c / 4] == dev.stream_dma + 3968);
	assert(stream[3967] == 0x5a && stream[3968] == 0 && stream[4000] == 0x5a);
	gk6323_jpgd_reports(&ctx, &img, 1, 2);
	assert(ctx.report.width == 328 && ctx.report.height == 240);
	assert(ctx.job_events == GK6323_JPGD_LUMA);
	img.sampling = 0x211111;
	gk6323_jpgd_reports(&ctx, &img, 0, 2);
	assert(ctx.job_events == GK6323_JPGD_LUMA);
	ctx.subscribed = 0;
	gk6323_jpgd_reports(&ctx, &img, 0, 2);
	assert(!ctx.job_events);
}

static void vbi(void)
{
	struct v4l2_sliced_vbi_format fmt = { .service_set = 0xffff };
	struct v4l2_sliced_vbi_data data[3] = {
		{ .id = V4L2_SLICED_TELETEXT_B, .line = 7 },
		{ .id = V4L2_SLICED_WSS_625, .line = 23, .data = { 8, 0xe2 } },
		{ .id = V4L2_SLICED_TELETEXT_B, .line = 22, .field = 1 },
	};
	struct gk6323_vbi_frame frame = { 0 };
	u8 bank[2 * TTX_STEP + 1] = { 0 };

	gk6323_vbi_format(&fmt, true);
	assert(fmt.io_size == 33 * sizeof(*data));
	for (unsigned int i = 0; i < 42; ++i)
		data[0].data[i] = i + 1;
	memcpy(data[2].data, data[0].data, 42);
	assert(!gk6323_vbi_pack(&fmt, data, 3, &frame, bank));
	assert(frame.wss == 0x6208 && frame.ttx_count == 2);
	assert(frame.ttx_lines == (BIT(16) | BIT(15)));
	for (unsigned int i = 0; i < sizeof(bank); ++i) {
		unsigned int pos = i % 176, src = pos / 16 * 4 + pos % 16;
		unsigned int want = i < 352 && pos % 16 < 4 && src < 42 ? src + 1 : 0;

		assert(bank[i] == want);
	}
	fmt.service_set = 0xffff;
	gk6323_vbi_format(&fmt, false);
	assert(fmt.io_size == 2 * sizeof(*data));
	assert(gk6323_vbi_pack(&fmt, data, 1, &frame, bank) == -EINVAL);
	for (unsigned int i = 0; i < 2; ++i) {
		data[i].line = 21;
		data[i].id = V4L2_SLICED_CAPTION_525;
	}
	assert(gk6323_vbi_pack(&fmt, data, 2, &frame, bank) == -EINVAL);
	data[1].field = 1;
	frame = (struct gk6323_vbi_frame) { 0 };
	assert(!gk6323_vbi_pack(&fmt, data, 2, &frame, bank));
	assert(frame.cc_lines == 0x30551c && frame.cc_data == 0x0201e208);
}

static void venc(void)
{
	static const u32 fmts[] = {
		V4L2_PIX_FMT_NV12M, V4L2_PIX_FMT_NV21M,
		V4L2_PIX_FMT_YUYV, V4L2_PIX_FMT_UYVY, V4L2_PIX_FMT_YVYU,
		V4L2_PIX_FMT_NV12, V4L2_PIX_FMT_NV21, V4L2_PIX_FMT_YUV420,
		V4L2_PIX_FMT_YVU420, V4L2_PIX_FMT_VYUY,
	};
	struct histb_venc_backend backend = {};
	struct histb_venc_ctx ctx;
	typeof(*ctx.venc) dev = { .backend = &backend };
	struct file file = { .ctx = &ctx };

	ctx.venc = &dev;
	for (unsigned int mode = 0; mode < 3; ++mode) {
		struct v4l2_fmtdesc f = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE };
		unsigned int count = mode == 2 ? 10 : mode == 1 ? 7 : 4;

		backend.gk6323 = mode == 2;
		backend.packed_yuv = mode != 0;
		for (; f.index < count; ++f.index) {
			unsigned int i = !mode && f.index >= 2 ? f.index + 3 : f.index;

			assert(!histb_venc_enum_fmt(&file, NULL, &f));
			assert(f.pixelformat == fmts[i]);
		}
		assert(histb_venc_enum_fmt(&file, NULL, &f) == -EINVAL);
		assert(!histb_venc_raw_supported(&backend, V4L2_PIX_FMT_RGB24));
	}

	assert(histb_vpss_is_packed(V4L2_PIX_FMT_VYUY));
	assert(histb_vpss_packed_order(V4L2_PIX_FMT_VYUY) == 1);
	assert(histb_vpss_packed_order(V4L2_PIX_FMT_UYVY) == 0);
	assert(histb_venc_yuv_package(V4L2_PIX_FMT_YUYV) == 0xd8);
	assert(histb_venc_yuv_package(V4L2_PIX_FMT_UYVY) == 0x8d);
	assert(histb_venc_yuv_package(V4L2_PIX_FMT_YVYU) == 0x78);
	assert(histb_venc_yuv_package(V4L2_PIX_FMT_VYUY) == 0x2d);
}

static void video_scaling(void)
{
	const struct drm_display_mode uhd = { 3840, 2160, 594000, 4400 };
	const struct drm_display_mode dci = { 4096, 2160, 594000, 4400 };
	const struct drm_display_mode hd = { 1920, 1080, 148500, 2200 };
	static const struct {
		u32 sw, sh, dw, dh, w, h;
	} cases[] = {
		{ 1920, 1080, 3840, 2160, 1920, 1080 },
		{ 1280, 720, 3840, 2160, 1920, 1080 },
		{ 720, 576, 3840, 2160, 1920, 1080 },
		{ 720, 480, 3840, 2160, 1920, 1080 },
		{ 480, 270, 3840, 2160, 1920, 1080 },
		{ 960, 540, 1920, 1080, 960, 540 },
		{ 1280, 720, 2560, 1440, 1280, 720 },
		{ 1280, 720, 2560, 1080, 2560, 1080 },
		{ 1280, 720, 1920, 1440, 1920, 1440 },
		{ 1280, 720, 2562, 1442, 1281, 721 },
		{ 3840, 2160, 3840, 2160, 3840, 2160 },
	};
	struct histb_gk6323_zme_plan p;

	for (unsigned int i = 0; i < ARRAY_SIZE(cases); i++) {
		assert(!histb_gk6323_v0_zme_plan(&uhd, cases[i].sw, cases[i].sh,
						 cases[i].dw, cases[i].dh, &p));
		assert(p.z1_out_w == cases[i].w && p.z1_out_h == cases[i].h);
		assert(p.zme2_h == (p.z1_out_w != cases[i].dw));
		assert(p.zme2_v == (p.z1_out_h != cases[i].dh));
		assert(!p.hpzme && !p.vskip);
	}
	assert(histb_gk6323_v0_zme_plan(&hd, 320, 240, 1920, 1080, &p) == -EINVAL);
	assert(histb_gk6323_v0_zme_plan(&uhd, 720, 1152, 3840, 2160, &p) == -EINVAL);
	assert(histb_gk6323_v0_zme_plan(&uhd, 478, 270, 3840, 2160, &p) == -EINVAL);
	assert(!histb_gk6323_v0_zme_plan(&hd, 960, 540, 1920, 1080, &p));
	assert(p.z1_out_w == 1920 && p.z1_out_h == 1080 && !p.zme2_h && !p.zme2_v);
	assert(!histb_gk6323_v0_zme_plan(&dci, 1920, 1080, 4096, 2160, &p));
	assert(p.z1_out_w == 1920 && p.z1_out_h == 1080);
	assert(!histb_gk6323_v0_zme_plan(&dci, 2048, 1080, 4096, 2160, &p));
	assert(p.z1_out_w == 2048 && p.z1_out_h == 1080);
	assert(!histb_gk6323_v0_zme_plan(&dci, 1920, 1080, 3840, 2160, &p));
	assert(p.z1_out_w == 1920 && p.z1_out_h == 1080);
	assert(!histb_gk6323_v0_zme_plan(&dci, 1280, 720, 2560, 1440, &p));
	assert(p.z1_out_w == 1920 && p.z1_out_h == 1080);
	assert(!histb_gk6323_v0_zme_plan(&uhd, 3840, 2160, 240, 180, &p));
	assert(p.hpzme && p.zme2_h && p.vskip == 3 && !p.zme2_v);
}

int main(void)
{
	video_scaling();
	fbdev();
	venc();
	layout();
	jpeg();
	vbi();
	return 0;
}
