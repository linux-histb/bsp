// SPDX-License-Identifier: GPL-2.0-only
/*
 * Host unit test harness compiling the production histb-vb2-isolated.h
 * header against deterministic VB2/dma_buf/file mocks.
 */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define O_RDWR 2
#define VB2_MEMORY_MMAP 1
#define VB2_MEMORY_DMABUF 4

#define container_of(ptr, type, member) \
	((type *)((char *)(ptr) - offsetof(type, member)))
#define WARN_ON_ONCE(cond) (!!(cond))
#define kzalloc(size, flags) calloc(1, size)
#define kfree(ptr) free(ptr)

struct list_head {
	struct list_head *next, *prev;
};

#define LIST_HEAD(name) struct list_head name = { &(name), &(name) }
#define list_for_each_entry(pos, head, member) \
	for (struct list_head *n = (head)->next; \
	     n != (head) && ((pos) = container_of(n, typeof(*(pos)), member)); n = n->next)
#define list_for_each_entry_safe(pos, tmp, head, member) \
	for (struct list_head *n = (head)->next; \
	     n != (head) && ((pos) = container_of(n, typeof(*(pos)), member)) && \
	     ((tmp) = n->next == (head) ? NULL : container_of(n->next, typeof(*(pos)), member), 1); \
	     n = (tmp) ? &(tmp)->member : (head))

static void list_add_tail(struct list_head *entry, struct list_head *head)
{
	entry->next = head;
	entry->prev = head->prev;
	entry->prev->next = entry;
	head->prev = entry;
}

static void list_del(struct list_head *entry)
{
	entry->prev->next = entry->next;
	entry->next->prev = entry->prev;
}

static inline bool IS_ERR(const void *ptr)
{
	return (uintptr_t)ptr >= (uintptr_t)-4095UL;
}

static inline long PTR_ERR(const void *ptr)
{
	return (long)(intptr_t)ptr;
}

static inline void *ERR_PTR(long error)
{
	return (void *)(intptr_t)error;
}

struct file {
	int f_ref;
	bool released;
	void *priv;
};

struct dma_buf {
	struct file *file;
};

enum dma_data_direction {
	DMA_BIDIRECTIONAL,
	DMA_TO_DEVICE,
};

struct vb2_queue {
	enum dma_data_direction dma_dir;
	void *dev;
	bool error;
};

struct v4l2_m2m_ctx {
	struct vb2_queue src, dst;
};

struct v4l2_fh {
	struct list_head list;
	struct v4l2_m2m_ctx *m2m_ctx;
};

struct video_device {
	struct list_head fh_list;
	bool lock, fh_lock, registered;
};

#define lockdep_assert_held(lock) assert(lock)
#define spin_lock_irqsave(lock, flags) do { (flags) = 0; *(lock) = true; } while (0)
#define spin_unlock_irqrestore(lock, flags) do { assert(!(flags)); *(lock) = false; } while (0)
#define v4l2_m2m_get_src_vq(ctx) (&(ctx)->src)
#define v4l2_m2m_get_dst_vq(ctx) (&(ctx)->dst)

static void video_unregister_device(struct video_device *vdev)
{
	assert(vdev->lock && !vdev->fh_lock && vdev->registered);
	vdev->registered = false;
}

static void vb2_queue_error(struct vb2_queue *q)
{
	struct video_device *vdev = q->dev;

	assert(vdev->lock && vdev->fh_lock && !vdev->registered);
	assert(!q->error);
	q->error = true;
}

struct vb2_plane {
	void *mem_priv;
	struct dma_buf *dbuf;
};

struct vb2_buffer {
	unsigned int memory;
	struct vb2_plane planes[1];
	struct vb2_queue *vb2_queue;
	uintptr_t dma_addr;
};

struct vb2_v4l2_buffer {
	struct vb2_buffer vb2_buf;
};

struct v4l2_m2m_buffer {
	struct vb2_v4l2_buffer vb;
};

static inline struct vb2_v4l2_buffer *to_vb2_v4l2_buffer(struct vb2_buffer *vb)
{
	return container_of(vb, struct vb2_v4l2_buffer, vb2_buf);
}

struct mock_dc_buf {
	unsigned int refcount;
	bool cma_freed;
	struct file file;
	struct dma_buf dbuf;
};

struct vb2_mem_ops {
	struct dma_buf *(*get_dmabuf)(struct vb2_buffer *vb, void *buf_priv,
				      unsigned long flags);
	unsigned int (*num_users)(void *buf_priv);
};

static int g_inject_get_dmabuf_mode; /* 0=ok, 1=ERR_PTR(-ENOMEM), 2=NULL */
static int g_sync_fput_calls;
static int g_async_put_calls;

static void mock_drop_file(struct file *f)
{
	struct mock_dc_buf *dc = f->priv;

	assert(f->f_ref > 0);
	f->f_ref--;
	if (f->f_ref == 0) {
		f->released = true;
		assert(dc->refcount > 0);
		dc->refcount--;
		if (dc->refcount == 0)
			dc->cma_freed = true;
	}
}

static void __fput_sync(struct file *f)
{
	g_sync_fput_calls++;
	mock_drop_file(f);
}

static void get_dma_buf(struct dma_buf *dbuf)
{
	dbuf->file->f_ref++;
}

static void dma_buf_put(struct dma_buf *dbuf)
{
	g_async_put_calls++;
	mock_drop_file(dbuf->file);
}

struct sg_table {
	uintptr_t sgl;
};

struct device {
	unsigned int refs;
};

static struct device importer;

static struct device *get_device(struct device *dev)
{
	dev->refs++;
	return dev;
}

static void put_device(struct device *dev)
{
	assert(dev->refs);
	dev->refs--;
}

struct dma_buf_attachment {
	struct device *dev;
	struct dma_buf *dbuf;
	struct sg_table sgt;
	enum dma_data_direction dir;
	bool mapped;
};

#define sg_dma_address(sgl) (sgl)
#define vb2_dma_contig_plane_dma_addr(vb, plane) ((vb)->dma_addr)

static struct dma_buf_attachment attachment;
static int attach_error, map_error;

static struct dma_buf_attachment *dma_buf_attach(struct dma_buf *dbuf, void *dev)
{
	assert(dev == &importer && !attachment.dbuf);
	if (attach_error)
		return ERR_PTR(attach_error);
	attachment.dev = dev;
	attachment.dbuf = dbuf;
	return &attachment;
}

static struct sg_table *dma_buf_map_attachment_unlocked(struct dma_buf_attachment *a,
							enum dma_data_direction dir)
{
	assert(a == &attachment && a->dbuf && !a->mapped);
	if (map_error)
		return ERR_PTR(map_error);
	a->dir = dir;
	a->mapped = true;
	return &a->sgt;
}

static void dma_buf_unmap_attachment_unlocked(struct dma_buf_attachment *a,
					     struct sg_table *sgt, enum dma_data_direction dir)
{
	assert(a == &attachment && a->mapped && sgt == &a->sgt);
	assert(a->dbuf->file->f_ref > 0 && dir == a->dir);
	a->mapped = false;
}

static void dma_buf_detach(struct dma_buf *dbuf, struct dma_buf_attachment *a)
{
	assert(a == &attachment && !a->mapped && a->dbuf == dbuf);
	assert(dbuf->file->f_ref > 0);
	a->dbuf = NULL;
}

static struct dma_buf *mock_get_dmabuf(struct vb2_buffer *vb, void *buf_priv,
				       unsigned long flags)
{
	struct mock_dc_buf *dc = buf_priv;

	(void)vb;
	assert(flags == O_RDWR);
	if (g_inject_get_dmabuf_mode == 1)
		return ERR_PTR(-ENOMEM);
	if (g_inject_get_dmabuf_mode == 2)
		return NULL;
	dc->refcount++;
	dc->file.f_ref = 1;
	dc->file.released = false;
	dc->file.priv = dc;
	dc->dbuf.file = &dc->file;
	return &dc->dbuf;
}

static unsigned int mock_num_users(void *buf_priv)
{
	struct mock_dc_buf *dc = buf_priv;

	return dc->refcount;
}

static const struct vb2_mem_ops vb2_dma_contig_memops = {
	.get_dmabuf = mock_get_dmabuf,
	.num_users = mock_num_users,
};

#include "histb-vb2-isolated.h"

static void mock_vb2_free_mem(struct mock_dc_buf *dc)
{
	assert(dc->refcount > 0);
	dc->refcount--;
	if (dc->refcount == 0)
		dc->cma_freed = true;
}

static void test_mmap_normal_lifecycle(void)
{
	struct histb_vb2_isolated_buf buf = { 0 };
	struct mock_dc_buf dc = { .refcount = 1 };
	struct vb2_mem_ops ops;

	histb_vb2_isolated_memops_init(&ops);
	buf.m2m.vb.vb2_buf.memory = VB2_MEMORY_MMAP;
	buf.m2m.vb.vb2_buf.planes[0].mem_priv = &dc;
	g_inject_get_dmabuf_mode = 0;
	g_sync_fput_calls = 0;

	/* Before init: refcount=1 -> num_users=1 (unmapped). */
	assert(ops.num_users(&dc) == 1);

	/* After init: internal dbuf bumps refcount to 2, discounted back to 1. */
	assert(histb_vb2_isolated_init(&buf.m2m.vb.vb2_buf) == 0);
	assert(buf.dbuf == &dc.dbuf);
	assert(dc.refcount == 2);
	assert(ops.num_users(&dc) == 1);

	/* Simulated user mmap bumps refcount to 3 -> num_users=2 (MAPPED). */
	dc.refcount++;
	assert(ops.num_users(&dc) == 2);
	dc.refcount--;

	/* Cleanup drops internal ref synchronously before __vb2_free_mem(). */
	histb_vb2_isolated_cleanup(&buf.m2m.vb.vb2_buf);
	assert(g_sync_fput_calls == 1);
	assert(buf.dbuf == NULL);
	assert(dc.file.released);
	assert(dc.refcount == 1 && !dc.cma_freed);
	mock_vb2_free_mem(&dc);
	assert(dc.cma_freed);
}

static void test_hold_and_quarantine_pin_across_cleanup(void)
{
	struct histb_vb2_isolated_buf buf = { 0 };
	struct mock_dc_buf dc = { .refcount = 1 };
	struct dma_buf *active = NULL;

	buf.m2m.vb.vb2_buf.memory = VB2_MEMORY_MMAP;
	buf.m2m.vb.vb2_buf.planes[0].mem_priv = &dc;
	g_inject_get_dmabuf_mode = 0;
	g_async_put_calls = 0;

	assert(histb_vb2_isolated_init(&buf.m2m.vb.vb2_buf) == 0);
	assert(histb_vb2_isolated_hold(&active, &buf.m2m.vb.vb2_buf) == 0);
	assert(active == &dc.dbuf && dc.file.f_ref == 2);

	/* Cleanup + __vb2_free_mem must keep CMA pinned while active holds ref. */
	histb_vb2_isolated_cleanup(&buf.m2m.vb.vb2_buf);
	mock_vb2_free_mem(&dc);
	assert(!dc.cma_freed && dc.refcount == 1 && dc.file.f_ref == 1);

	/* Retiring active slot finally frees CMA. */
	histb_vb2_isolated_retire(&active);
	assert(active == NULL && g_async_put_calls == 1);
	assert(dc.cma_freed && dc.refcount == 0);
}

static void test_dmabuf_and_quarantine_and_errors(void)
{
	struct histb_vb2_isolated_buf buf = { 0 };
	struct vb2_buffer *vb = &buf.m2m.vb.vb2_buf;
	struct vb2_queue q = { .dev = &importer, .dma_dir = DMA_TO_DEVICE };
	struct mock_dc_buf dc = { .refcount = 1 };
	struct file foreign_file = { .f_ref = 1, .priv = &dc };
	struct dma_buf foreign = { .file = &foreign_file };
	struct dma_buf *slot = NULL;
	LIST_HEAD(pins);

	vb->memory = VB2_MEMORY_DMABUF;
	vb->planes[0].dbuf = &foreign;
	vb->vb2_queue = &q;
	vb->dma_addr = 0x2000;
	assert(histb_vb2_isolated_init(vb) == 0);
	assert(buf.dbuf == NULL);

	/* Every failure must leave the caller free to reject the job before DMA. */
	attach_error = -EBUSY;
	assert(histb_vb2_isolated_pin(&pins, vb) == -EBUSY);
	attach_error = 0;
	map_error = -ENOMEM;
	assert(histb_vb2_isolated_pin(&pins, vb) == -ENOMEM);
	map_error = 0;
	attachment.sgt.sgl = 0x3000;
	assert(histb_vb2_isolated_pin(&pins, vb) == -EINVAL);
	assert(!attachment.dbuf && !attachment.mapped && !importer.refs);
	assert(pins.next == &pins && foreign_file.f_ref == 1);

	/* Holding without pre-exported MMAP dbuf fails cleanly. */
	assert(histb_vb2_isolated_hold(&slot, &buf.m2m.vb.vb2_buf) == -EINVAL);
	assert(slot == NULL);

	/* Error propagation from get_dmabuf (ERR_PTR and NULL). */
	buf.m2m.vb.vb2_buf.memory = VB2_MEMORY_MMAP;
	buf.m2m.vb.vb2_buf.planes[0].mem_priv = &dc;
	g_inject_get_dmabuf_mode = 1;
	assert(histb_vb2_isolated_init(&buf.m2m.vb.vb2_buf) == -ENOMEM);
	assert(buf.dbuf == NULL);
	g_inject_get_dmabuf_mode = 2;
	assert(histb_vb2_isolated_init(&buf.m2m.vb.vb2_buf) == -ENOMEM);
	assert(buf.dbuf == NULL);
}

static void test_mixed_quarantine(void)
{
	struct histb_vb2_isolated_buf src = { 0 }, dst = { 0 };
	struct vb2_buffer *import = &dst.m2m.vb.vb2_buf;
	struct vb2_buffer *owned = &src.m2m.vb.vb2_buf;
	struct vb2_queue q = { .dev = &importer, .dma_dir = DMA_BIDIRECTIONAL };
	struct mock_dc_buf dc = { .refcount = 1 }, exporter = { .refcount = 1 };
	struct file file = { .f_ref = 1, .priv = &exporter };
	struct dma_buf foreign = { .file = &file };
	LIST_HEAD(pins);

	g_inject_get_dmabuf_mode = 0;
	owned->memory = VB2_MEMORY_MMAP;
	owned->planes[0].mem_priv = &dc;
	import->memory = VB2_MEMORY_DMABUF;
	import->planes[0].dbuf = &foreign;
	import->vb2_queue = &q;
	import->dma_addr = attachment.sgt.sgl = 0x2000;
	assert(!histb_vb2_isolated_init(owned));
	assert(!histb_vb2_isolated_pin(&pins, owned));
	assert(!histb_vb2_isolated_pin(&pins, import));
	assert(file.f_ref == 2 && dc.file.f_ref == 2);

	/* Simulate VB2 cleanup and close before a later reset confirms idle. */
	histb_vb2_isolated_cleanup(owned);
	mock_vb2_free_mem(&dc);
	histb_vb2_isolated_cleanup(import);
	dma_buf_put(&foreign);
	assert(!dc.cma_freed && file.f_ref == 1 && attachment.mapped && importer.refs == 1);
	assert(attachment.dbuf == &foreign && attachment.dir == DMA_BIDIRECTIONAL);
	histb_vb2_isolated_unpin(&pins);
	assert(!attachment.dbuf && !attachment.mapped && file.released && !importer.refs);
	assert(dc.cma_freed && pins.next == &pins && pins.prev == &pins);
	histb_vb2_isolated_unpin(&pins);
}

static void test_unbind_wakes_queues(void)
{
	struct video_device vdev = { .lock = true, .registered = true };
	struct v4l2_m2m_ctx contexts[2] = { 0 };
	struct v4l2_fh handles[2];

	vdev.fh_list.next = vdev.fh_list.prev = &vdev.fh_list;
	for (int i = 0; i < 2; i++) {
		contexts[i].src.dev = contexts[i].dst.dev = &vdev;
		handles[i].m2m_ctx = &contexts[i];
		list_add_tail(&handles[i].list, &vdev.fh_list);
	}
	histb_vb2_m2m_unregister(&vdev);
	assert(!vdev.registered && !vdev.fh_lock);
	for (int i = 0; i < 2; i++)
		assert(contexts[i].src.error && contexts[i].dst.error);
}

int main(void)
{
	test_mmap_normal_lifecycle();
	test_hold_and_quarantine_pin_across_cleanup();
	test_dmabuf_and_quarantine_and_errors();
	test_mixed_quarantine();
	test_unbind_wakes_queues();
	printf("ALL 5 VB2 ISOLATED TEST GROUPS PASSED\n");
	return 0;
}
