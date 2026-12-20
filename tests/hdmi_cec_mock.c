// SPDX-License-Identifier: GPL-2.0-only
/* Host-only MMIO model. The test inserts the actual bridge functions. */
#include <assert.h>
#include <errno.h>
#include <linux/cec.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int irqreturn_t;

#define BIT(n) (1U << (n))
#define GENMASK(h, l) ((~0U >> (31 - (h))) & (~0U << (l)))
#define FIELD_PREP(m, v) (((v) << __builtin_ctz(m)) & (m))
#define FIELD_GET(m, v) (((v) & (m)) >> __builtin_ctz(m))
#define IRQ_NONE 0
#define IRQ_HANDLED 1
#define HZ 1000
#define CEC_FREE_TIME_TO_USEC(n) ((n) * 2400)
#define __iomem
#define guard(t) (void)
#define mutex_lock(p) assert(++locked == 1)
#define mutex_unlock(p) assert(--locked == 0)
#define cec_get_drvdata(a) ((a)->hdmi)
#define cancel_delayed_work(w) ((w)->armed = false)
#define schedule_delayed_work(w, d) ((w)->armed = true)
#define mod_delayed_work(q, w, d) ((w)->armed = true)
#define time_before(a, b) ((long)((a) - (b)) < 0)
#define to_delayed_work(w) ((struct delayed_work *)(w))
#define container_of(p, t, m) ((t *)((u8 *)(p) - offsetof(t, m)))
#define usleep_range(a, b) (pulse = (a))

struct work_struct { int dummy; };
struct delayed_work { struct work_struct work; bool armed; };
struct cec_adapter { struct mv310_hdmi *hdmi; };
struct mv310_hdmi {
	void *core;
	struct cec_adapter *cec;
	struct delayed_work hpd_work, cec_timeout;
	unsigned long deadline;
	u16 capture;
	int lock;
	bool powered, cec_enabled, transmitting, removing, hpd_enabled;
};

static u32 regs[0x5000 / 4], tx_start, poll_start, flushes;
static u32 status[5], data[5][4], depth, head, clears, pulse;
static unsigned long jiffies;
static unsigned int results, received;
static int locked;
static u8 result;
static struct cec_msg rx[4];
#define REG(off) regs[(off) / 4]

static u32 readl(void *addr)
{
	size_t off = (u8 *)addr - (u8 *)regs;

	assert(off % 4 == 0 && off < sizeof(regs));
	if (off == 0x480c)
		return depth ? status[head] | (depth > 3 ? 3 : depth) << 4 : 0;
	if (off >= 0x4838 && off <= 0x4844)
		return data[head][(off - 0x4838) / 4];
	return REG(off);
}

static void writel(u32 val, void *addr)
{
	size_t off = (u8 *)addr - (u8 *)regs;

	assert(off == 0x4030 || off == 0x4034 || off == 0x4808 ||
	       (off >= 0x481c && off <= 0x4834));
	assert(off % 4 == 0);
	if (off == 0x4034) {
		REG(off) &= ~val;
		return;
	}
	if (off == 0x4808) {
		if (val & BIT(30)) {
			clears++;
			head = depth = 0;
		}
		if (val & BIT(29)) {
			assert(depth);
			head++;
			depth--;
		}
		if (val & BIT(19))
			tx_start++;
		if (val & BIT(14))
			flushes++;
		val &= ~(BIT(30) | BIT(29));
	}
	if (off == 0x4820 && (val & BIT(4)))
		poll_start++;
	REG(off) = val;
}

static u32 get_unaligned_le32(const u8 *p)
{
	return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24;
}

static void put_unaligned_le32(u32 v, u8 *p)
{
	for (int i = 0; i < 4; i++)
		p[i] = v >> (8 * i);
}

static void cec_transmit_attempt_done(struct cec_adapter *a, u8 code)
{
	assert(!locked && !a->hdmi->transmitting);
	results++;
	result = code;
}

static void cec_received_msg(struct cec_adapter *a, struct cec_msg *msg)
{
	assert(!locked && received < 4);
	rx[received++] = *msg;
}

#include "bridge.inc"

int main(void)
{
	struct mv310_hdmi h = { .core = regs, .powered = true, .hpd_enabled = true };
	struct cec_adapter a = { &h };
	struct cec_msg m = { .len = 1, .msg = { 0x44 } };
	struct work_struct *timeout = &h.cec_timeout.work;

	h.cec = &a;
	REG(0x4030) = BIT(0);
	REG(0x4808) = BIT(16) | BIT(10);
	assert(!mv310_cec_enable(&a, true));
	assert(REG(0x4030) == (BIT(0) | BIT(12)));
	assert(REG(0x4808) == (BIT(16) | BIT(10)));
	assert(!h.cec_timeout.armed && mv310_irq(147, &h) == IRQ_NONE);
	assert(!mv310_cec_log_addr(&a, 4));
	assert(!mv310_cec_log_addr(&a, 8));
	assert(REG(0x4824) == 0x110);
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!REG(0x4824));
	assert(!mv310_cec_transmit(&a, 4, 5, &m));
	assert(h.cec_timeout.armed && poll_start == 1 && !tx_start);
	assert(pulse == 100);
	assert(REG(0x481c) == 4 && REG(0x4820) == 4);
	assert(mv310_cec_transmit(&a, 4, 5, &m) == -EBUSY);
	REG(0x4034) = BIT(6) | BIT(0) | BIT(1);
	assert(mv310_irq(147, &h) == IRQ_HANDLED);
	assert(results == 1 && result == CEC_TX_STATUS_NACK && flushes == 2);
	assert(h.hpd_work.armed && !h.cec_timeout.armed && REG(0x4034) == 2);
	assert(REG(0x4030) == (BIT(0) | BIT(12)));
	assert(!mv310_cec_log_addr(&a, 4));
	for (int i = 1; i < 16; i++)
		m.msg[i] = i;
	m.msg[0] = 0x4f;
	m.len = 16;
	assert(!mv310_cec_transmit(&a, 1, 3, &m));
	assert(tx_start == 1 && REG(0x4820) == 15);
	assert(pulse == 10);
	assert(REG(0x4828) == 0x04030201 && REG(0x4834) == 0x000f0e0d);
	assert((REG(0x4808) >> 22 & 15) == 14);
	assert(!(REG(0x4808) & (BIT(19) | GENMASK(28, 26))));
	depth = 3;
	status[0] = 0x0401;
	data[0][0] = 0x0144;
	status[1] = 0x0480;
	status[2] = 0x0f0e;
	memcpy(data[2], &REG(0x4828), sizeof(data[2]));
	REG(0x4034) = BIT(11) | BIT(12);
	assert(mv310_irq(147, &h) == IRQ_HANDLED);
	assert(received == 2 && head == 3 && !depth);
	assert(rx[0].len == 3 && !memcmp(rx[0].msg, "\x04\x44\x01", 3));
	assert(rx[1].len == 16 && rx[1].msg[0] == 15);
	assert(!memcmp(&rx[1].msg[1], m.msg + 1, 15));
	assert(results == 2 && result == CEC_TX_STATUS_OK);
	assert(mv310_irq(88, &h) == IRQ_NONE);
	m.len = 2;
	m.msg[0] = 0xf0;
	m.msg[1] = CEC_MSG_IMAGE_VIEW_ON;
	assert(!mv310_cec_transmit(&a, 4, 7, &m));
	assert(REG(0x4828) == 4 && REG(0x481c) == 15);
	mv310_cec_timeout(timeout);
	assert(results == 2 && h.transmitting);
	jiffies += HZ;
	mv310_cec_timeout(timeout);
	assert(results == 3 && result == CEC_TX_STATUS_ERROR);
	REG(0x4034) = BIT(11);
	assert(mv310_irq(147, &h) == IRQ_NONE && results == 3);
	assert(!mv310_cec_transmit(&a, 3, 3, &m));
	assert(!REG(0x4034));
	REG(0x4034) = BIT(11);
	jiffies += HZ;
	mv310_cec_timeout(timeout);
	assert(results == 4 && result == CEC_TX_STATUS_OK);
	head = 0;
	depth = 4;
	status[0] = status[1] = status[2] = 15;
	REG(0x4034) = BIT(12);
	assert(mv310_irq(147, &h) == IRQ_HANDLED);
	assert(!depth && clears == 2 && received == 2);
	m.len = 17;
	assert(mv310_cec_transmit(&a, 1, 3, &m) == -EINVAL);
	assert(!mv310_cec_enable(&a, false));
	assert(!h.cec_timeout.armed && REG(0x4030) == BIT(0));
	assert((REG(0x4808) & (BIT(18) | BIT(9))) == (BIT(18) | BIT(9)));
	h.powered = false;
	assert(mv310_irq(147, &h) == IRQ_NONE);
	return 0;
}
