// SPDX-License-Identifier: GPL-2.0-only
/* Run the real EL3 standby loader with no hardware access. */
#include <assert.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define U(v) v##U
#define BIT_32(n) (1U << (n))
#define UL(v) v##UL
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define CASSERT(cond, name) _Static_assert(cond, #name)
#define __dead2 __attribute__((noreturn))
#define write_daifset(flags) ((void)0)
#define GK6323_WDT_GATE 0xf8a22178U
#define GK6323_WDT0 0xf8a2c000U
#define ERROR(...) ((void)0)
#define dsbsy() ((void)0)
#define mdelay(ms) ((void)0)
#define wfi() longjmp(park, 1)

static jmp_buf park;
static uint32_t ram[0x10000 / 4];
static uint32_t gen0 = 0x66031013;
static uint32_t gate = 0x90;
static uint32_t nonsec = 0x2a13c812;
static uint32_t watchdog[0x1000 / 4];
static uint32_t timer0[0x20 / 4];
static bool corrupt;

static uint32_t *reg(uintptr_t addr) {
  assert(!(addr & 3));
  if (addr >= 0xf8400000 && addr < 0xf8410000)
    return ram + (addr - 0xf8400000) / 4;
  if (addr >= GK6323_WDT0 && addr < GK6323_WDT0 + 0x1000)
    return watchdog + (addr - GK6323_WDT0) / 4;
  if (addr >= 0xf8002000 && addr < 0xf8002020)
    return timer0 + (addr - 0xf8002000) / 4;
  if (addr == 0xf8000080)
    return &gen0;
  if (addr == 0xf8a90174)
    return &nonsec;
  assert(addr == GK6323_WDT_GATE);
  return &gate;
}

static uint32_t mmio_read_32(uintptr_t addr) {
  if (addr == 0xf8407000 && ram[0xf000 / 4])
    return 0xa5;
  return *reg(addr) ^ (corrupt && addr == 0xf8400004);
}

static void mmio_write_32(uintptr_t addr, uint32_t value) {
  *reg(addr) = value;
}

static void mmio_clrsetbits_32(uintptr_t addr, uint32_t mask, uint32_t val) {
  *reg(addr) = (*reg(addr) & ~mask) | val;
}

void gk6323_gic_cpuif_disable(void) {}

#include "pmoc_ir.c"
#include "pmoc.c"

int main(int argc, char **argv) {
  if (argc == 4) {
    uint64_t key = strtoull(argv[2], NULL, 0);

    gk6323_pmoc_resume();
    assert(ram[0x705c / 4] == 0x49520001 && !ram[0x7060 / 4]);
    ram[0x7060 / 4] = strtoul(argv[1], NULL, 0);
    ram[0x7064 / 4] = key;
    ram[0x7068 / 4] = key >> 32;
    assert(atoi(argv[3]) == 1 ? gk6323_pmoc_prepare_s3() : gk6323_pmoc_prepare_off());
    return fwrite(ram, 1, 0x8000, stdout) == 0x8000 ? 0 : 1;
  }

  assert(load_standby());
  assert(ram[0x7004 / 4] == ARRAY_SIZE(power_keys) &&
         !ram[(0x7008 + 4 * ARRAY_SIZE(power_keys)) / 4]);

  /* Verify 32-bit wake_sec (>255s) preservation, wake_flags, CEC mask, and mailbox clear. */
  ram[0x7040 / 4] = 0x00010203U;
  ram[0x704c / 4] = MCU_WAKE_FLAG_CEC;
  ram[0x7054 / 4] = 0x0102U;
  ram[0x7fec / 4] = 0x8051e001U;
  ram[0x7ff0 / 4] = 0x23dcff00U;
  ram[0x7ff4 / 4] = 0x11223344U;
  ram[0x7ff8 / 4] = 1U;
  ram[0x7ffc / 4] = 42U;
  assert(gk6323_pmoc_prepare_s3());
  assert(ram[0x7000 / 4] == (MCU_FLAG_S3 | MCU_FLAG_TIMER_ACTIVE));
  assert(ram[0x7040 / 4] == 0x00010203U);
  assert(ram[0x704c / 4] == MCU_WAKE_FLAG_CEC);
  assert(ram[0x7054 / 4] == 0x0102U);
  assert(!ram[0x7fec / 4] && !ram[0x7ff0 / 4] && !ram[0x7ff4 / 4] &&
         !ram[0x7ff8 / 4] && !ram[0x7ffc / 4]);

  /* Verify resume disarms Timer0, clears wake_sec, and preserves wakeup mailboxes. */
  ram[0xf000 / 4] = 1;
  timer0[0x008 / 4] = 0xc2U;
  timer0[0x00c / 4] = 0U;
  ram[0x7ff0 / 4] = 0xa857ff00U;
  ram[0x7ff8 / 4] = 1U;
  ram[0x7ffc / 4] = 300U;
  gk6323_pmoc_resume();
  assert(!ram[0xf000 / 4] && !gen0 && !ram[0x7040 / 4]);
  assert(!timer0[0x008 / 4] && timer0[0x00c / 4] == 1U);
  assert(ram[0x704c / 4] == MCU_WAKE_FLAG_CEC && ram[0x7054 / 4] == 0x0102U);
  assert(ram[0x7ff0 / 4] == 0xa857ff00U && ram[0x7ff8 / 4] == 1U &&
         ram[0x7ffc / 4] == 300U);

  /* Verify power-on SRAM garbage in MCU_WAKE_FLAGS / MCU_CEC_MASK is sanitized. */
  ram[0x704c / 4] = 0xdeadbeefU;
  ram[0x7054 / 4] = 0xdeadbeefU;
  assert(gk6323_pmoc_prepare_off());
  assert(ram[0x7000 / 4] == MCU_FLAG_DEEP_OFF && !gen0 && !ram[0xf000 / 4]);
  assert(ram[0x704c / 4] == (GK6323_PMOC_HAS_CEC ? MCU_WAKE_FLAG_CEC : 0U));
  assert(ram[0x7054 / 4] == 0U &&
         !ram[0x7ff0 / 4] && !ram[0x7ff8 / 4] &&
         !ram[0x7ffc / 4]);

  nonsec = 0;
  assert(!gk6323_pmoc_prepare_off());
  nonsec = 0x2a13c812;
  ram[0xf000 / 4] = 1;
  assert(!load_standby());
  assert(!gk6323_pmoc_prepare_off());
  ram[0xf000 / 4] = 0;
  corrupt = true;
  assert(!load_standby());
  corrupt = false;
  gen0 = 0x66031013;
  if (!setjmp(park))
    gk6323_pmoc_cold_standby();
  assert(gate == 0x81 && !gen0 && ram[0xf000 / 4] == 1);
  assert(!watchdog[2] && watchdog[3] == 1);
  assert(ram[0x7004 / 4] == ARRAY_SIZE(power_keys) &&
         !ram[(0x7008 + 4 * ARRAY_SIZE(power_keys)) / 4]);
  return fwrite(ram, 1, 0x8000, stdout) == 0x8000 ? 0 : 1;
}
