// SPDX-License-Identifier: GPL-2.0-only
/* Track whole rows with one byte per destination row. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>

typedef unsigned char u8;
typedef unsigned int u32;

#define DMA_FROM_DEVICE 2
#define SZ_512K (512U * 1024)
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define DIV_ROUND_UP(a, b) div_up(a, b)
#define min_t(type, a, b) smaller((type)(a), (type)(b))
#define container_of(p, type, member) ((type *)((u8 *)(p) - offsetof(type, member)))
#define to_drm_shadow_plane_state(p) container_of(p, struct drm_shadow_plane_state, base)

#define CONFIG_VIDEO_GK6323_TDE 1
#define IS_ENABLED(CONFIG_OPTION) (CONFIG_OPTION)
#define IS_ERR(ptr) (!(ptr))
#define to_histb_vdp(drm) (drm)
#define drm_gem_fb_get_obj(fb, i) ((fb)->obj[i])
#define drm_gem_is_imported(gem) ((gem)->imported)
#define symbol_get(fn) (&(fn))
#define symbol_put(fn) ((void)(fn))

struct drm_gem_object {
	bool imported;
};

struct dma_buf {
	bool held;
};

struct drm_device {
	void *dev;
	struct { u32 g1_layer_offset; } *soc;
};

struct drm_framebuffer {
	struct drm_device *dev;
	struct drm_gem_object *obj[2];
	u32 width, height, pitches[2], offsets[2];
};

struct drm_plane_state {
	struct drm_framebuffer *fb;
};

struct drm_shadow_plane_state {
	struct drm_plane_state base;
	struct { u8 *vaddr; } data[2];
};

struct histb_vdp_p010_fb {
	struct drm_framebuffer base;
	u8 *packed;
	u32 size, pitch, bank;
};

struct work_struct {
	void (*run)(struct work_struct *work);
};

enum path {
	CPU_ONLY,
	TDE_COPY,
	TDE_FALLBACK,
};

static enum path route;
static struct drm_device drm = { .dev = &drm };
static struct drm_gem_object gem, other;
static struct dma_buf exported;
static u32 readbacks;
static u8 source[7680 * 3240 + 64], staging[7680 * 3240], banks[2 * 3240];
static struct histb_vdp_p010_fb packed = { .packed = banks, .pitch = 1 };
static struct drm_shadow_plane_state shadow = { .base.fb = &packed.base };

static u32 cpus, old, queued, destroyed, barriers, expected;
static int access_error, active;

#define num_online_cpus() cpus
#define histb_vdp_check_source(fb) 0
#define system_dfl_wq 1
#define INIT_WORK_ONSTACK(w, fn) ((w)->run = (fn))
#define queue_work(q, w) (assert((q) == system_dfl_wq && (w)->run), queued++)
#define destroy_work_on_stack(w) ((w)->run = NULL, destroyed++)

static u32 div_up(u32 a, u32 b)
{
	return (a + b - 1) / b;
}

static u32 smaller(u32 a, u32 b)
{
	return a < b ? a : b;
}

static void flush_work(struct work_struct *work)
{
	work->run(work);
}

static void dma_wmb(void)
{
	assert(packed.bank == old);
	barriers++;
}

static int drm_gem_fb_begin_cpu_access(struct drm_framebuffer *fb, int dir)
{
	assert(!active && fb == &packed.base && dir == DMA_FROM_DEVICE);
	active = !access_error;
	return access_error;
}

static void drm_gem_fb_end_cpu_access(struct drm_framebuffer *fb, int dir)
{
	assert(active && fb == &packed.base && dir == DMA_FROM_DEVICE);
	assert(packed.bank == old && barriers == expected);
	assert(queued == expected - 1 && destroyed == queued);
	active = 0;
}

static struct dma_buf *drm_gem_prime_export(struct drm_gem_object *obj, int flags)
{
	assert(active && route != CPU_ONLY && obj == &gem && flags == O_RDONLY);
	assert(!exported.held);
	exported.held = true;
	return &exported;
}

static void dma_buf_put(struct dma_buf *buf)
{
	assert(buf == &exported && buf->held);
	buf->held = false;
}

static int gk_tde_readback(void *consumer, struct dma_buf *src, u32 offset, u32 pitch, u32 rows,
			   void (*consume)(void *context, const u8 *data), void *context)
{
	assert(consumer == drm.dev && src == &exported && src->held);
	assert(offset == 64 && pitch == packed.base.pitches[0] && rows == packed.size);
	assert(context == &shadow.base && active && packed.bank == old);
	readbacks++;
	if (route == TDE_FALLBACK)
		return -EBUSY;

	consume(context, staging);
	/* The mapping expires when the callback returns. */
	assert(barriers == expected && destroyed == queued && packed.bank == old);
	return 0;
}

static void histb_vdp_cv200_p010_to_nv15(u8 *dst, u32 pitch, const u8 *src,
					 u32 stride, u32 width, u32 rows)
{
	struct drm_framebuffer *fb = &packed.base;
	size_t row = dst - (banks + (old ^ 1) * packed.size);
	u32 chroma = row >= fb->height;
	u32 first = chroma ? row - fb->height : row;

	assert(active && packed.bank == old && width == fb->width && pitch == 1);
	assert(row < packed.size && rows && first + rows <= (fb->height >> chroma));
	assert(stride == fb->pitches[chroma]);
	if (route == TDE_COPY)
		assert(exported.held && src == staging + row * stride);
	else
		assert(src == shadow.data[chroma].vaddr + first * stride);
	while (rows--) {
		assert(!*dst);
		*dst++ = 1;
	}
}

#include "bands.inc"

static void check_banks(u8 previous, u8 next)
{
	for (u32 i = 0; i < packed.size; i++) {
		assert(banks[old * packed.size + i] == previous);
		assert(banks[(old ^ 1) * packed.size + i] == next);
	}
}

static void check_frame(enum path path, u32 count)
{
	struct drm_framebuffer *fb = &packed.base;

	shadow.data[0].vaddr = source + fb->offsets[0];
	shadow.data[1].vaddr = source + fb->offsets[1];
	packed.size = fb->height * 3 / 2;
	packed.bank = 0;
	route = path;
	expected = count;
	memset(banks, 0, sizeof(banks));

	for (u32 pass = 0; pass < 2; pass++) {
		old = packed.bank;
		queued = 0;
		destroyed = 0;
		barriers = 0;
		readbacks = 0;
		access_error = -EIO;
		assert(histb_vdp_copy_p010(&shadow.base) == -EIO);
		assert(packed.bank == old && !queued && !barriers && !active);
		check_banks(pass, 0);

		access_error = 0;
		assert(!histb_vdp_copy_p010(&shadow.base));
		assert(packed.bank == (old ^ 1) && !active && barriers == count + 1);
		assert(!exported.held && readbacks == (path != CPU_ONLY));
		check_banks(pass, 1);
	}
}

static void setup(u32 width, u32 height)
{
	packed.base = (struct drm_framebuffer) {
		.dev = &drm,
		.obj = { &gem, &gem },
		.width = width,
		.height = height,
		.pitches = { width * 2, width * 2 },
		.offsets = { 64, 64 + height * width * 2 },
	};
}

int main(void)
{
	typeof(*drm.soc) soc = { .g1_layer_offset = 1 };

	drm.soc = &soc;
	for (cpus = 1; cpus <= 4; cpus++) {
		setup(128, 6);
		check_frame(CPU_ONLY, 1);
		setup(1920, 1080);
		check_frame(CPU_ONLY, cpus);
		setup(1920, 1082);
		check_frame(TDE_COPY, cpus);
		check_frame(TDE_FALLBACK, cpus);
		setup(3840, 2160);
		check_frame(TDE_COPY, cpus);
	}

	cpus = 4;
	setup(1920, 1082);
	/* Contiguous planes can share a padded stride. Break each precondition separately. */
	packed.base.pitches[0] += 32;
	packed.base.pitches[1] += 32;
	packed.base.offsets[1] += 32 * packed.base.height;
	check_frame(TDE_COPY, cpus);
	soc.g1_layer_offset = 0;
	check_frame(CPU_ONLY, cpus);
	soc.g1_layer_offset = 1;
	gem.imported = true;
	check_frame(CPU_ONLY, cpus);
	gem.imported = false;
	packed.base.obj[1] = &other;
	check_frame(CPU_ONLY, cpus);
	packed.base.obj[1] = &gem;
	packed.base.pitches[1] += 32;
	check_frame(CPU_ONLY, cpus);
	packed.base.pitches[1] -= 32;
	packed.base.offsets[1] += 32;
	check_frame(CPU_ONLY, cpus);
	return 0;
}
