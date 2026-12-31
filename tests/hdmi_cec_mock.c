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
#define mutex_lock(p) assert(++*(p) == 1)
#define mutex_unlock(p) assert(--*(p) == 0)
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
struct cec_adapter {
	struct mv310_hdmi *hdmi;
	int lock;
	u16 phys_addr;
	bool is_configured;
	bool is_configuring;
	struct {
		u8 num_log_addrs;
		u16 log_addr_mask;
		u8 log_addr[CEC_MAX_LOG_ADDRS];
		u8 log_addr_type[CEC_MAX_LOG_ADDRS];
	} log_addrs;
};
struct mv310_hdmi {
	void *core;
	struct cec_adapter *cec;
	struct delayed_work hpd_work, cec_timeout;
	unsigned long deadline;
	u16 capture, wake_capture;
	int lock;
	u32 hpd_seq;
	bool powered, cec_enabled, cec_wake_configured, cec_wake_synced, suspending;
	bool transmitting, removing, hpd_enabled, hpd_irq_seen, gk6323;
};

static u16 pmoc_cec_path;
static void gk6323_pmoc_set_cec_phys_addr(u16 addr)
{
	pmoc_cec_path = addr;
}

static u16 pmoc_cec_mask;
static unsigned int pmoc_cec_calls;
static void gk6323_pmoc_set_cec_addr_mask(u16 mask)
{
	pmoc_cec_mask = mask;
	pmoc_cec_calls++;
}

static u32 regs[0x5000 / 4], tx_start, poll_start, flushes;
static u32 status[5], data[5][4], depth, head, clears, pulse;
static unsigned long jiffies;
static unsigned int results, received;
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
	assert(!a->hdmi->lock && !a->hdmi->transmitting);
	results++;
	result = code;
}

static void cec_received_msg(struct cec_adapter *a, struct cec_msg *msg)
{
	assert(!a->hdmi->lock && received < 4);
	rx[received++] = *msg;
}

#include "bridge.inc"

int main(void)
{
	struct mv310_hdmi h = {
		.core = regs,
		.powered = true,
		.hpd_enabled = true,
		.gk6323 = true,
	};
	struct cec_adapter a = { .hdmi = &h, .phys_addr = 0x1000 };
	struct cec_msg m = { .len = 1, .msg = { 0x44 } };
	struct work_struct *timeout = &h.cec_timeout.work;

	h.cec = &a;
	/* Only an active playback route can opt in to Set Stream Path. */
	a.log_addrs.log_addr_type[0] = CEC_LOG_ADDR_TYPE_PLAYBACK;
	mv310_cec_prepare_suspend(&h);
	assert(pmoc_cec_path == 0);
	a.is_configured = true;
	mv310_cec_prepare_suspend(&h);
	assert(pmoc_cec_path == 0x1000);
	a.phys_addr = CEC_PHYS_ADDR_INVALID;
	mv310_cec_prepare_suspend(&h);
	assert(pmoc_cec_path == 0);
	a.phys_addr = 0x2130;
	mv310_cec_prepare_suspend(&h);
	assert(pmoc_cec_path == 0x2130);
	a.log_addrs.log_addr_type[0] = CEC_LOG_ADDR_TYPE_UNREGISTERED;
	mv310_cec_prepare_suspend(&h);
	assert(pmoc_cec_path == 0);
	a.is_configured = false;
	a.phys_addr = 0x1000;
	a.log_addrs.log_addr_type[0] = 0;
	REG(0x4030) = BIT(0);
	REG(0x4808) = BIT(16) | BIT(10);
	/* Idle HPD drop / PA change before any LA claim must preserve board default wake. */
	a.phys_addr = CEC_PHYS_ADDR_INVALID;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	a.phys_addr = 0x1000;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(pmoc_cec_calls == 0);
	/* Unconfigured probe unwind / removing must preserve board default wake. */
	h.removing = true;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	h.removing = false;
	assert(pmoc_cec_calls == 0);
	/* Monitor-only open/close without claiming an LA must preserve board default wake. */
	assert(!mv310_cec_enable(&a, true));
	assert(pmoc_cec_calls == 0);
	assert(!mv310_cec_enable(&a, false));
	assert(pmoc_cec_calls == 0);
	/* Fresh-boot HPD drop mid-LA-poll (sync + async ceccfg unwind) preserves default wake. */
	assert(!mv310_cec_enable(&a, true));
	a.log_addrs.num_log_addrs = 1;
	a.log_addrs.log_addr_type[0] = CEC_LOG_ADDR_TYPE_PLAYBACK;
	a.phys_addr = CEC_PHYS_ADDR_INVALID;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(pmoc_cec_calls == 0 && !h.cec_wake_configured && !h.cec_wake_synced);
	/* Mid-poll suspend quiesce with valid PA preserves default wake and rejects new TX. */
	a.phys_addr = 0x1000;
	h.suspending = true;
	assert(mv310_cec_transmit(&a, 4, 5, &m) == -EHOSTDOWN);
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(pmoc_cec_calls == 0 && !h.cec_wake_configured && !h.cec_wake_synced);
	h.suspending = false;
	/* Fresh-boot O_NONBLOCK UNREGISTERED or ALLOW_UNREG_FALLBACK reconcile suppresses default LA 4. */
	a.log_addrs.log_addr_type[0] = CEC_LOG_ADDR_TYPE_UNREGISTERED;
	mv310_cec_reconcile_wake(&h);
	assert(!pmoc_cec_mask && pmoc_cec_calls == 1 && !h.cec_wake_configured && h.cec_wake_synced);
	/* Reset to fresh unsynced state to verify ALLOW_UNREG_FALLBACK reconcile suppresses default LA 4. */
	a.is_configured = true;
	a.log_addrs.log_addr_mask = BIT(CEC_LOG_ADDR_UNREGISTERED);
	h.cec_wake_synced = false;
	a.log_addrs.log_addr_type[0] = CEC_LOG_ADDR_TYPE_PLAYBACK;
	mv310_cec_reconcile_wake(&h);
	assert(!pmoc_cec_mask && pmoc_cec_calls == 2 && !h.cec_wake_configured && h.cec_wake_synced);
	/* Sysfs override after ALLOW_UNREG_FALLBACK reconcile is preserved on subsequent reconcile. */
	mv310_cec_reconcile_wake(&h);
	assert(pmoc_cec_calls == 2);
	/* Fresh-boot LA poll exhaustion while connected suppresses default LA 4 fallback. */
	a.is_configured = false;
	a.log_addrs.log_addr_mask = 0;
	a.log_addrs.log_addr[0] = CEC_LOG_ADDR_INVALID;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!pmoc_cec_mask && pmoc_cec_calls == 3 && !h.cec_wake_configured);
	/* PLAYBACK | ALLOW_UNREG_FALLBACK falling back to LA 15 suppresses synchronously inside adap->lock. */
	a.is_configured = false;
	a.log_addrs.log_addr[0] = CEC_LOG_ADDR_UNREGISTERED;
	a.log_addrs.log_addr_mask = BIT(CEC_LOG_ADDR_UNREGISTERED);
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!pmoc_cec_mask && pmoc_cec_calls == 4 && !h.cec_wake_configured);
	/* Explicit sysfs cec_wake=1 override after UNREG/LA-15 survives HPD drop and S5 shutdown. */
	a.is_configured = true;
	a.phys_addr = CEC_PHYS_ADDR_INVALID;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(pmoc_cec_calls == 4);
	h.suspending = true;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	h.suspending = false;
	assert(pmoc_cec_calls == 4);
	/* Fresh UNREGISTERED selection while HPD already dropped STILL suppresses prior sysfs override. */
	a.is_configured = false;
	a.is_configuring = false;
	a.log_addrs.log_addr_type[0] = CEC_LOG_ADDR_TYPE_UNREGISTERED;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!pmoc_cec_mask && pmoc_cec_calls == 5 && !h.cec_wake_configured);
	a.phys_addr = 0x1000;
	a.log_addrs.log_addr_type[0] = CEC_LOG_ADDR_TYPE_PLAYBACK;
	a.log_addrs.log_addr[0] = CEC_LOG_ADDR_INVALID;
	a.is_configured = true;
	assert(!a.lock && !h.lock);
	assert(REG(0x4030) == (BIT(0) | BIT(12)));
	assert(REG(0x4808) == (BIT(16) | BIT(10)));
	assert(!h.cec_timeout.armed && mv310_irq(147, &h) == IRQ_NONE);
	a.log_addrs.num_log_addrs = 2;
	assert(!mv310_cec_log_addr(&a, 4));
	assert(!mv310_cec_log_addr(&a, 8));
	assert(REG(0x4824) == 0x110 && pmoc_cec_mask == 0x110 && pmoc_cec_calls == 7);
	/* HPD-drop invalidation (sync + async ceccfg unwind) and suspend preserve S3 wake mask. */
	h.suspending = true;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	h.suspending = false;
	a.phys_addr = CEC_PHYS_ADDR_INVALID;
	a.is_configured = false;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!REG(0x4824) && pmoc_cec_mask == 0x110 && pmoc_cec_calls == 7);
	/* HPD-dropped clear while monitor_all keeps adapter enabled clears wake mask synchronously. */
	a.log_addrs.num_log_addrs = 0;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!pmoc_cec_mask && pmoc_cec_calls == 8 && !h.cec_wake_configured);
	/* Re-claim LA 4, drop HPD, then select UNREGISTERED while HPD dropped -> clears synchronously. */
	a.phys_addr = 0x1000;
	a.log_addrs.num_log_addrs = 1;
	a.log_addrs.log_addr_type[0] = CEC_LOG_ADDR_TYPE_PLAYBACK;
	assert(!mv310_cec_log_addr(&a, 4));
	assert(pmoc_cec_mask == 0x010 && pmoc_cec_calls == 9);
	a.phys_addr = CEC_PHYS_ADDR_INVALID;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(pmoc_cec_mask == 0x010 && pmoc_cec_calls == 9);
	a.log_addrs.log_addr_type[0] = CEC_LOG_ADDR_TYPE_UNREGISTERED;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!pmoc_cec_mask && pmoc_cec_calls == 10 && !h.cec_wake_configured);
	/* Re-claim LA 4, drop HPD, then verify S3/S5 reconcile clears stale cleared or UNREGISTERED state. */
	a.phys_addr = 0x1000;
	a.log_addrs.log_addr_type[0] = CEC_LOG_ADDR_TYPE_PLAYBACK;
	assert(!mv310_cec_log_addr(&a, 4));
	assert(pmoc_cec_mask == 0x010 && pmoc_cec_calls == 11);
	a.phys_addr = CEC_PHYS_ADDR_INVALID;
	a.log_addrs.num_log_addrs = 0;
	mv310_cec_reconcile_wake(&h);
	assert(!pmoc_cec_mask && pmoc_cec_calls == 12 && !h.cec_wake_configured && !a.lock && !h.lock);
	/* Sysfs override after suppression must not be re-suppressed by reconcile. */
	mv310_cec_reconcile_wake(&h);
	assert(pmoc_cec_calls == 12);
	/* Explicit disable while HPD-dropped still suppresses standby CEC wake. */
	a.phys_addr = 0x1000;
	a.log_addrs.num_log_addrs = 1;
	assert(!mv310_cec_log_addr(&a, 4));
	assert(pmoc_cec_mask == 0x010 && pmoc_cec_calls == 13);
	a.phys_addr = CEC_PHYS_ADDR_INVALID;
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	a.log_addrs.num_log_addrs = 0;
	a.is_configured = false;
	assert(!mv310_cec_enable(&a, false));
	assert(!pmoc_cec_mask && pmoc_cec_calls == 14 && !h.cec_wake_configured);
	/* Subsequent monitor-only enable/disable does not re-suppress sysfs re-enable. */
	assert(!mv310_cec_enable(&a, true));
	assert(!mv310_cec_enable(&a, false));
	assert(pmoc_cec_calls == 14);
	assert(!mv310_cec_enable(&a, true));
	a.phys_addr = 0x1000;
	a.log_addrs.num_log_addrs = 1;
	assert(!mv310_cec_log_addr(&a, 4));
	assert(pmoc_cec_mask == 0x010 && pmoc_cec_calls == 15);
	/* Clear while connected (phys_addr valid) clears wake mask immediately. */
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!REG(0x4824) && !pmoc_cec_mask && pmoc_cec_calls == 16 && !h.cec_wake_configured);
	/* Connected re-negotiation to LA 15 after LA 4 clears stale standby mask. */
	assert(!mv310_cec_log_addr(&a, 4));
	assert(pmoc_cec_mask == 0x010 && pmoc_cec_calls == 17);
	a.log_addrs.log_addr[0] = CEC_LOG_ADDR_UNREGISTERED;
	a.log_addrs.log_addr_mask = BIT(CEC_LOG_ADDR_UNREGISTERED);
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!pmoc_cec_mask && pmoc_cec_calls == 18 && !h.cec_wake_configured);
	a.log_addrs.log_addr[0] = CEC_LOG_ADDR_INVALID;
	assert(!mv310_cec_log_addr(&a, 4));
	assert(pmoc_cec_mask == 0x010 && pmoc_cec_calls == 19);
	assert(!mv310_cec_log_addr(&a, CEC_LOG_ADDR_INVALID));
	assert(!REG(0x4824) && !pmoc_cec_mask && pmoc_cec_calls == 20);
	assert(flushes == 7 && clears == 7);
	assert(!mv310_cec_transmit(&a, 4, 5, &m));
	assert(h.cec_timeout.armed && poll_start == 1 && !tx_start);
	assert(pulse == 100);
	assert(REG(0x481c) == 4 && REG(0x4820) == 4);
	assert(mv310_cec_transmit(&a, 4, 5, &m) == -EBUSY);
	REG(0x4034) = BIT(6) | BIT(0) | BIT(1);
	assert(mv310_irq(147, &h) == IRQ_HANDLED);
	assert(results == 1 && result == CEC_TX_STATUS_NACK && flushes == 8);
	assert(h.hpd_work.armed && !h.cec_timeout.armed && REG(0x4034) == 2);
	assert(REG(0x4030) == (BIT(0) | BIT(12)));
	assert(!mv310_cec_log_addr(&a, 4));
	assert(pmoc_cec_mask == 0x010 && pmoc_cec_calls == 21);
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
	assert(!depth && clears == 8 && received == 2);
	m.len = 17;
	assert(mv310_cec_transmit(&a, 1, 3, &m) == -EINVAL);
	assert(!mv310_cec_enable(&a, false));
	assert(!pmoc_cec_mask && pmoc_cec_calls == 22 && !h.cec_wake_configured);
	assert(!h.cec_timeout.armed && REG(0x4030) == BIT(0));
	assert((REG(0x4808) & (BIT(18) | BIT(9))) == (BIT(18) | BIT(9)));
	h.powered = false;
	assert(mv310_irq(147, &h) == IRQ_NONE);
	return 0;
}
