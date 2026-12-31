// SPDX-License-Identifier: GPL-2.0-only
/* Keep the last fetched IP descriptor live until the following fetch. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <string.h>

typedef unsigned int u32, __le32, dma_addr_t;
typedef unsigned char u8;
#define __user
#define __iomem
#define SZ_4K 4096
#define ERESTARTSYS 512
#define cpu_to_le32(x) (x)
#define dma_wmb() ((void)0)
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define min_t(t, a, b) ((t)minimum(a, b))
static size_t minimum(size_t a, size_t b)
{
	return a < b ? a : b;
}

static u32 rounddown(u32 n, u32 d)
{
	return (n / d) * d;
}

#define CIRC_SPACE(h, t, n) (((t) - (h) - 1) & ((n) - 1))
#include "port.h"

struct dmx_demux { void *priv, *frontend; };
struct dvb_demux { void *priv; };
struct histb_dmx { void *regs; };
struct histb_dmx_input {
	struct histb_dmx *dmx;
	struct histb_dmx_ram *ram;
	bool running, queue_faulted;
	int hw_frontend, lock;
};

#define mutex_lock_interruptible(lock) ((void)(lock), 0)
#define mutex_unlock(lock) ((void)(lock))
#define histb_dmx_hw_ready(d) ((d) != NULL)
#define histb_dmx_hw_error(d) ((d) ? -EIO : -ENODEV)
#define copy_from_user(dst, src, len) (memcpy(dst, src, len), 0)

static struct histb_ip_desc desc[IP_RING_SIZE];
static u8 bytes[IP_RING_SIZE * IP_BLOCK_SIZE];
static struct histb_dmx_ram port = { .ring = desc, .data.cpu = bytes };
static u8 stream[1024 * HISTB_TS_PACKET_SIZE];
static unsigned int consumer, limit, count, head;
static bool stall;
static char regs[IP_ADD + 4];

static void fetch(void)
{
	struct histb_ip_desc *old = &desc[(head + IP_RING_SIZE - 1) % IP_RING_SIZE];

	assert(consumer < limit);
	if (consumer) {
		assert(old->length == old->capacity);
		assert(old->length && old->length % HISTB_TS_PACKET_SIZE == 0);
		assert(count + old->length <= sizeof(stream));
		assert(!memcmp(stream + count, bytes + old->address, old->length));
		count += old->length;
	}
	head = (head + 1) % IP_RING_SIZE;
	consumer++;
}

static void writel(u32 n, void *reg)
{
	assert(n == 1 && reg == regs + IP_ADD);
	limit++;
}

/* The upper half contains the producer index. */
#define readl_poll_timeout(reg, ptr, ready, step, timeout) ({ \
	int result = 0; \
	assert((reg) == regs + IP_READ && (timeout) > (step)); \
	for (;;) { \
		(ptr) = head | (port.write << 16); \
		if (ready) \
			break; \
		if (stall) { \
			result = -ETIMEDOUT; \
			break; \
		} \
		fetch(); \
	} \
	result; \
})
#include "push.h"

static void reset_port(void)
{
	consumer = 0;
	limit = 0;
	count = 0;
	head = 0;
	port.write = 0;
}

int main(void)
{
	struct histb_dmx dev = { .regs = regs };
	struct histb_dmx_input input = { .dmx = &dev, .ram = &port };
	struct dvb_demux dvb = { .priv = &input };
	struct dmx_demux dmx = { .priv = &dvb, .frontend = &input.hw_frontend };
	const char *src = (const char *)stream;
	int n;
	const unsigned int chunks[] = { 1, 188, 1316, 4096, sizeof(stream) };

	for (unsigned int i = 0; i < sizeof(stream); i++)
		stream[i] = (i ^ (i >> 8) ^ (i >> 16)) & 255;
	assert(histb_dmx_ram_write(&dmx, src, 188) == -EBUSY);
	input.running = true;
	for (unsigned int i = 0; i < ARRAY_SIZE(chunks); i++) {
		unsigned int n;

		reset_port();
		for (unsigned int j = 0; j < sizeof(stream); j += n) {
			n = min_t(unsigned int, chunks[i], sizeof(stream) - j);
			assert(histb_dmx_ram_write(&dmx, src + j, n) == (int)n);
		}
		limit++;
		while (consumer < limit)
			fetch();
		assert(count == sizeof(stream) && !port.fill);
	}
	reset_port();
	stall = true;
	n = histb_dmx_ram_write(&dmx, src, sizeof(stream));

	assert(n > 0 && n < (int)sizeof(stream));
	assert(histb_dmx_ram_write(&dmx, src + n, 188) == -ETIMEDOUT);
	return 0;
}
