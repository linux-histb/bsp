// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>

typedef uint32_t u32, dma_addr_t;
typedef int netdev_tx_t;

#define BIT(n) (1U << (n))
#define GENMASK(h, l) ((~0U << (l)) & (~0U >> (31 - (h))))
#define CIRC_SPACE(h, t, n) (((t) - (h) - 1) & ((n) - 1))
#define unlikely(x) (x)
#include "queue.h"

enum { NETDEV_TX_OK, NETDEV_TX_BUSY, ETH_FCS_LEN = 4 };

struct sk_buff {
	u32 len;
	bool freed;
};

struct hisi_femac_priv {
	struct net_device *ndev;
	struct hisi_femac_queue txq;
	struct soc { bool gk6323; } *soc;
	u32 port_base, tx_fifo_used_cnt;
};

struct net_device {
	struct hisi_femac_priv priv;
	struct { unsigned int tx_packets, tx_bytes, tx_fifo_errors, tx_dropped; } stats;
	bool stopped, locked, per_packet;
};

static unsigned int fifo;
static bool fail_dma;

#define netdev_priv(d) (&(d)->priv)
#define netdev_err(...) abort()
#define netif_queue_stopped(d) ((d)->stopped)
#define netif_stop_queue(d) ((d)->stopped = true)
#define netif_wake_queue(d) (assert((d)->locked), (d)->stopped = false)
#define netif_tx_lock(d) ((d)->locked = true)
#define netif_tx_unlock(d) ((d)->locked = false)
#define hisi_femac_irq_enable(p, mask) ((p)->ndev->per_packet = (mask) == IRQ_INT_TX_PER_PACKET)
#define dma_map_single(...) (!fail_dma)
#define dma_mapping_error(d, addr) (!(addr))
#define hisi_femac_tx_dma_unmap(p, skb, pos) assert((p)->txq.dma_phys[pos])
#define dev_kfree_skb_any(skb) (assert(!(skb)->freed), (skb)->freed = true)
#define netdev_sent_queue(d, len) assert((len) == 60)
#define netdev_completed_queue(d, count, bytes) assert((bytes) == (count) * 60)

static u32 readl(u32 reg)
{
	if (reg == EQFRM_LEN)
		return BIT(16);
	assert(reg == ADDRQ_STAT);
	return fifo | (fifo < HW_TX_FIFO_DEPTH ? BIT_TX_READY : 0);
}

static void writel(u32 val, u32 reg)
{
	if (reg == EQFRM_LEN) {
		assert((val & GENMASK(10, 0)) == 64);
		assert(++fifo <= HW_TX_FIFO_DEPTH);
	}
}

#include "tx.h"

static void exercise(struct soc *soc)
{
	struct sk_buff *ring[TXQ_NUM], packets[TXQ_NUM] = { 0 };
	dma_addr_t addr[TXQ_NUM];
	struct net_device dev = { 0 };
	struct hisi_femac_priv *priv = &dev.priv;
	struct sk_buff retry = { .len = 60 };
	unsigned int i;

	priv->ndev = &dev;
	priv->soc = soc;
	priv->txq = (struct hisi_femac_queue){ ring, addr, TXQ_NUM, 0, 0 };

	/* Eight completed packets can remain mapped while the FIFO fills. */
	for (i = 0; i < HW_TX_FIFO_DEPTH + 8; i++) {
		packets[i].len = 60;
		assert(!dev.stopped);
		assert(hisi_femac_net_xmit(&packets[i], &dev) == NETDEV_TX_OK);
		if (i < 8)
			fifo--;
	}
	assert(dev.stopped && dev.per_packet == !soc);
	assert(hisi_femac_net_xmit(&retry, &dev) == NETDEV_TX_BUSY);
	assert(!retry.freed && !dev.stats.tx_dropped && !dev.stats.tx_fifo_errors);
	hisi_femac_xmit_reclaim(&dev);
	assert(dev.stopped && priv->tx_fifo_used_cnt == HW_TX_FIFO_DEPTH);
	fifo = 0;
	hisi_femac_xmit_reclaim(&dev);
	assert(!dev.stopped && !priv->tx_fifo_used_cnt);

	/* A fast drain without reclaim fills the ring across its wrap. */
	for (i = 0; i < TXQ_NUM - 1; i++) {
		packets[i] = (struct sk_buff){ .len = 60 };
		assert(!dev.stopped);
		assert(hisi_femac_net_xmit(&packets[i], &dev) == NETDEV_TX_OK);
		fifo--;
	}
	assert(dev.stopped);
	hisi_femac_xmit_reclaim(&dev);
	assert(!dev.stopped && priv->txq.head == priv->txq.tail);
	fail_dma = true;
	assert(hisi_femac_net_xmit(&retry, &dev) == NETDEV_TX_OK);
	assert(retry.freed && dev.stats.tx_dropped == 1 && !dev.stats.tx_fifo_errors);
	fail_dma = false;
}

int main(void)
{
	exercise(NULL);
	exercise(&(struct soc){ 0 });
	exercise(&(struct soc){ .gk6323 = true });
	return 0;
}
