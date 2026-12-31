// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>

#define upstat_t unsigned int
enum { REG_FR, REG_CR };

struct uart_port {
	upstat_t status;
	struct { unsigned int dsr, cts, dcd; } icount;
};

struct uart_amba_port {
	struct uart_port port;
	const struct vendor_data { unsigned int fr_dsr, fr_cts, fr_ri; } *vendor;
	unsigned int old_status, reg[2];
	bool cts_override;
};

#define BIT(x) (1U << (x))
#define __force
#define container_of(p, type, field) ((type *)((char *)(p) - offsetof(type, field)))
#define pl011_read(uap, regid) ((uap)->reg[regid])
#define pl011_write(value, uap, regid) ((uap)->reg[regid] = (value))
#define uart_handle_dcd_change(p, active) (assert(active), (p)->icount.dcd++)
#define uart_handle_cts_change(p, ...) ((p)->icount.cts++)
#define wake_up_interruptible(...) ((void)0)
#include "flow.h"

static void exercise(bool override)
{
	const struct vendor_data arm = { UART01x_FR_DSR, UART01x_FR_CTS, UART011_FR_RI };
	struct uart_amba_port uap = { .vendor = &arm, .cts_override = override };
	struct uart_port *port = &uap.port;
	unsigned int modem = TIOCM_DSR | TIOCM_CAR | TIOCM_RNG;
	unsigned int base = UART01x_CR_UARTEN | UART011_CR_TXE | UART011_CR_RXE;
	unsigned int tx = override ? 0 : UART011_CR_CTSEN;
	unsigned int rx = UART011_CR_RTS | UART011_CR_RTSEN;

	/* A previous boot stage may have left CTSEN set. */
	port->status = UPSTAT_CTS_ENABLE;
	assert(pl011_flow_control(&uap, base, true) == (base | tx));
	uap.reg[REG_CR] = base | UART011_CR_CTSEN | UART011_CR_RTS;
	uap.reg[REG_CR] = pl011_flow_control(&uap, uap.reg[REG_CR], true);
	assert(uap.reg[REG_CR] == (base | tx | rx));
	assert(!!(port->status & UPSTAT_AUTOCTS) == !override);
	assert(port->status & UPSTAT_AUTORTS);

	/* serial_core checks get_mctrl at setup and CTS edges while running. */
	assert(uart_softcts_mode(port) == override);
	assert(pl011_get_mctrl(port) == (override ? TIOCM_CTS : 0));
	uap.old_status = pl011_read_modem_flags(&uap) & UART01x_FR_MODEM_ANY;
	uap.reg[REG_FR] = UART01x_FR_MODEM_ANY | UART011_FR_RI;
	pl011_modem_status(&uap);
	assert(pl011_get_mctrl(port) == (modem | TIOCM_CTS));
	uap.reg[REG_FR] &= ~UART01x_FR_CTS;
	pl011_modem_status(&uap);
	assert(pl011_get_mctrl(port) == (modem | (override ? TIOCM_CTS : 0)));
	assert(port->icount.cts == (override ? 0U : 2U));
	assert(port->icount.dsr == 1 && port->icount.dcd == 1);

	pl011_set_mctrl(port, 0);
	assert(uap.reg[REG_CR] == (base | tx));
	pl011_set_mctrl(port, TIOCM_RTS);
	assert(uap.reg[REG_CR] == (base | tx | rx));
	uap.reg[REG_CR] = pl011_flow_control(&uap, uap.reg[REG_CR], false);
	assert(uap.reg[REG_CR] == (base | UART011_CR_RTS));
	assert(!(port->status & (UPSTAT_AUTOCTS | UPSTAT_AUTORTS)));
}

int main(void)
{
	exercise(false);
	exercise(true);
	return 0;
}
