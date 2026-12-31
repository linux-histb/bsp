# SPDX-License-Identifier: GPL-2.0-only
"""ALSA routing, channel status and bidirectional PCM tests on a synthetic board."""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dataclasses import replace

from audio_contract import check_audio_modules, check_audio_nodes
from board_plan import TOP, current
from sources import host_source

LINUX = host_source("linux")
AIAO = host_source("linux", "sound/soc/hisilicon")


def aiao_source(*, playback: bool) -> str:
    """Compile the driver's PCM and channel-status paths with a host MMIO bus."""
    header = (AIAO / "hi3798cv200-aiao-internal.h").read_text()
    hw = (AIAO / "hi3798cv200-aiao-hw.c").read_text()
    core = (AIAO / "hi3798cv200-aiao-core.c").read_text()
    pcm = (LINUX / "include/sound/pcm.h").read_text()

    def functions(source: str, *names: str) -> str:
        result = []
        for name in names:
            match = re.search(
                rf"^(?:static )?(?:inline )?\w+\s+{name}\([^;]*?\n\{{.*?^}}",
                source,
                re.M | re.S,
            )
            if not match:
                raise ValueError(f"Missing function {name}")
            result.append(match[0])
        return "\n".join(result)

    source = "\n".join(
        [
            MOCK,
            re.sub(r"^#include .*", "", header, flags=re.M),
            functions(
                hw,
                "aiao_update_locked",
                "aiao_update_bits",
                "aiao_fs_code",
                "aiao_orig_fs_code",
                "aiao_wordlen_code",
                "aiao_cs3_value",
                "aiao_build_cs",
                "aiao_program_cs",
                "aiao_start_locked",
                "aiao_disable_stream",
                "aiao_stop_stream",
                "aiao_pause_stream",
            ),
        ]
    )
    if not playback:
        return source

    access = core.index("DEFINE_CLASS(aiao_buffer_access")
    native = (LINUX / "sound/core/pcm_native.c").read_text()
    lib = (LINUX / "sound/core/pcm_lib.c").read_text()

    def declaration(prefix: str) -> str:
        start = native.index(prefix)
        return native[start : native.index("\n};", start) + 3]

    # Run the early component callback, if registered, before device suspend.
    component = core.split("hi3798cv200_aiao_component = {", 1)[1].split("\n};", 1)[0]
    suspend = re.search(r"\.suspend\s*=\s*(\w+)", component)
    component_pm = "#define component_suspend(c) noop()"
    if suspend:
        component_pm = functions(core, suspend[1]) + (
            f"\n#define component_suspend(c) ((void){suspend[1]}(c))"
        )

    return "\n".join(
        [
            source,
            "static int frees;",
            functions(
                pcm,
                "frames_to_bytes",
                "snd_pcm_lib_buffer_bytes",
                "snd_pcm_playback_avail",
                "snd_pcm_playback_hw_avail",
                "snd_pcm_playback_data",
                "snd_pcm_playback_empty",
                "snd_pcm_running",
                "snd_pcm_set_runtime_buffer",
            ),
            core[access : core.index("static int hi3798cv200_aiao_ack", access)],
            functions(
                core,
                "aiao_stream_prepared",
                "aiao_trigger_codecs",
                "aiao_retire_queue",
                "aiao_unprepare_stream",
                "aiao_free_buffer",
                "aiao_release_stream",
                "aiao_claim_stream",
                "aiao_expand_6ch",
                "aiao_pack_frames",
                "hi3798cv200_aiao_hw_free",
                "aiao_reset_ring",
                "aiao_free_running",
                "aiao_read_position",
                "aiao_dma_advanced",
                "aiao_set_wptr",
                "aiao_publish_window",
                "aiao_start",
                "hi3798cv200_aiao_ioctl",
                "aiao_ring_matches",
                "aiao_unpause_work",
                "aiao_undo_linked_pause",
                "hi3798cv200_aiao_trigger",
                "hi3798cv200_aiao_pointer",
                "hi3798cv200_aiao_ack",
                "aiao_pcm_trigger",
            ),
            PCM_NATIVE_MOCK,
            "#pragma GCC diagnostic push",
            '#pragma GCC diagnostic ignored "-Wsign-compare"',
            functions(
                lib,
                "update_silence_vars",
                "snd_pcm_playback_silence",
                "pcm_lib_apply_appl_ptr",
            ),
            "#pragma GCC diagnostic pop",
            declaration("struct action_ops {"),
            "#pragma GCC diagnostic push",
            '#pragma GCC diagnostic ignored "-Wunused-parameter"',
            functions(
                native,
                "snd_pcm_trigger_tstamp",
                "snd_pcm_action_single",
                "snd_pcm_pre_stop",
                "snd_pcm_do_stop",
                "snd_pcm_post_stop",
            ),
            declaration("static const struct action_ops snd_pcm_action_stop ="),
            functions(
                native,
                "snd_pcm_pre_pause",
                "snd_pcm_do_pause",
                "snd_pcm_undo_pause",
                "snd_pcm_post_pause",
            ),
            declaration("static const struct action_ops snd_pcm_action_pause ="),
            functions(
                native,
                "snd_pcm_drain_done",
                "snd_pcm_pre_start",
                "snd_pcm_do_start",
                "snd_pcm_undo_start",
                "snd_pcm_post_start",
                "snd_pcm_pre_drain_init",
                "snd_pcm_do_drain_init",
                "snd_pcm_post_drain_init",
            ),
            declaration("static const struct action_ops snd_pcm_action_start ="),
            declaration("static const struct action_ops snd_pcm_action_drain_init ="),
            functions(
                native,
                "__snd_pcm_buffer_access_lock",
                "snd_pcm_buffer_access_lock",
                "snd_pcm_buffer_access_unlock",
                "snd_pcm_hw_free",
                "snd_pcm_do_reset",
                "snd_pcm_post_reset",
            ),
            PCM_PM_MOCK,
            functions(
                native,
                "snd_pcm_action_group",
                "snd_pcm_start",
                "snd_pcm_pause",
                "snd_pcm_stop",
                "snd_pcm_pre_suspend",
                "snd_pcm_do_suspend",
                "snd_pcm_post_suspend",
            ),
            declaration("static const struct action_ops snd_pcm_action_suspend ="),
            functions(native, "snd_pcm_suspend", "snd_pcm_suspend_all"),
            "#pragma GCC diagnostic pop",
            functions(lib, "snd_pcm_update_state"),
            "#pragma GCC diagnostic push",
            '#pragma GCC diagnostic ignored "-Wsign-compare"',
            functions(lib, "snd_pcm_update_hw_ptr0"),
            "#pragma GCC diagnostic pop",
            functions(
                lib,
                "snd_pcm_period_elapsed_under_stream_lock",
                "snd_pcm_period_elapsed",
            ),
            functions(
                hw,
                "aiao_ack_irq",
                "aiao_silence_played",
                "aiao_handle_empty",
                "aiao_handle_irq",
                "aiao_stop_all",
                "aiao_restore_config",
                "aiao_power_on",
            ),
            component_pm,
            functions(
                core, "hi3798cv200_aiao_suspend_late", "hi3798cv200_aiao_resume_early"
            ),
        ]
    )


MOCK = r"""
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
#include "sound/asoundef.h"

typedef uint8_t u8;
typedef uint32_t u32;
typedef long snd_pcm_sframes_t;
typedef unsigned long snd_pcm_uframes_t;
typedef int spinlock_t, irqreturn_t;
struct rw_semaphore { int unused; };
struct work_struct { bool pending; };
struct device { struct hi3798cv200_aiao *drvdata; };
struct timespec64 { unsigned long ticks; };
struct snd_dma_buffer { u8 *area; u32 addr; size_t bytes; };
struct snd_pcm_runtime {
    struct snd_dma_buffer *dma_buffer_p;
    u8 *dma_area;
    u32 dma_addr;
    size_t dma_bytes, buffer_size, boundary, period_size;
    size_t hw_ptr_base, hw_ptr_wrap, hw_ptr_interrupt;
    size_t hw_ptr_jiffies, hw_ptr_buffer_jiffies;
    size_t silence_size, silence_start, silence_filled, silence_threshold;
    size_t avail_max, start_threshold, stop_threshold, twake;
    unsigned int channels, sample_bits, frame_bits, rate, min_align;
    int state, buffer_accessing, tstamp_mode, delay, fasync;
    int suspended_state;
    unsigned int info;
    bool stop_operating, trigger_tstamp_latched, no_period_wakeup;
    struct timespec64 trigger_tstamp;
    struct { int type_requested; } audio_tstamp_config;
    struct { int actual_type; } audio_tstamp_report;
    struct snd_pcm_substream *trigger_master;
    struct { unsigned int info; } hw;
    struct status { size_t hw_ptr; int suspended_state; } *status;
    struct control { size_t appl_ptr, avail_min; } *control;
};
struct snd_pcm_ops {
    int (*trigger)(struct snd_pcm_substream *, int);
    int (*ack)(struct snd_pcm_substream *);
    snd_pcm_uframes_t (*pointer)(struct snd_pcm_substream *);
    int (*get_time_info)(struct snd_pcm_substream *, ...);
};
struct snd_pcm_substream {
    struct snd_pcm_runtime *runtime;
    const struct snd_pcm_ops *ops;
    int stream, mmap_count;
    bool linked;
    struct snd_pcm *pcm;
    struct snd_pcm_substream *peer;
};
struct snd_pcm { struct snd_pcm_substream *playback; bool nonatomic; };
enum snd_soc_trigger_order { SND_SOC_TRIGGER_ORDER_DEFAULT, SND_SOC_TRIGGER_ORDER_LDC };
struct snd_soc_dai_link { enum snd_soc_trigger_order trigger_stop; };
struct snd_soc_component {
    struct device *dev;
    struct snd_soc_dai_link *driver;
};
struct snd_aes_iec958 { u8 status[24]; };
struct snd_soc_pcm_runtime {
    struct snd_pcm_ops ops;
    struct snd_soc_dai *codec;
    struct snd_soc_component *component;
    struct snd_soc_dai_link *dai_link;
};
struct snd_soc_dai_ops {
    int (*trigger)(struct snd_pcm_substream *, int, struct snd_soc_dai *);
    bool mute_unmute_on_trigger;
};
struct snd_soc_dai_driver {
    struct { unsigned int channels_min; } playback;
    const struct snd_soc_dai_ops *ops;
};
struct snd_soc_dai {
    const struct snd_soc_dai_driver *driver;
    bool streaming, muted;
    unsigned int starts, stops;
    u8 aes0;
};
enum { SNDRV_PCM_STREAM_PLAYBACK, SNDRV_PCM_INFO_DRAIN_TRIGGER, SNDRV_PCM_INFO_BATCH };
#define SNDRV_PCM_INFO_PAUSE BIT(2)
#define SNDRV_PCM_INFO_NO_REWINDS BIT(3)
enum { SNDRV_PCM_TRIGGER_START, SNDRV_PCM_TRIGGER_STOP, SNDRV_PCM_TRIGGER_RESUME,
       SNDRV_PCM_TRIGGER_SUSPEND, SNDRV_PCM_TRIGGER_PAUSE_PUSH,
       SNDRV_PCM_TRIGGER_PAUSE_RELEASE, SNDRV_PCM_TRIGGER_DRAIN,
       SNDRV_PCM_IOCTL1_RESET };
enum { SNDRV_PCM_STATE_OPEN, SNDRV_PCM_STATE_DISCONNECTED, SNDRV_PCM_STATE_SUSPENDED,
       SNDRV_PCM_STATE_XRUN, SNDRV_PCM_STATE_PAUSED,
       SNDRV_PCM_STATE_PREPARED, SNDRV_PCM_STATE_DRAINING, SNDRV_PCM_STATE_RUNNING,
       SNDRV_PCM_STATE_SETUP };

static struct snd_soc_dai hdmi;
static struct snd_soc_pcm_runtime rtd_instance = { .codec = &hdmi };
unsigned long jiffies = 1000;
#define snd_pcm_gettime(r, t) ((t)->ticks = jiffies)
#define SNDRV_PCM_POS_XRUN ((snd_pcm_uframes_t)-1)
#define snd_pcm_stream_linked(s) ((s)->linked)
#define container_of(p, type, field) ((type *)((char *)(p) - offsetof(type, field)))
#define schedule_work(w) ((w)->pending = true)
#define __iomem
#define __rcu
#define ARRAY_SIZE(a) (sizeof(a) / sizeof(*(a)))
#define BIT(n) (1U << (n))
#define GENMASK(h, l) ((~0U >> (31 - (h))) & (~0U << (l)))
#define FIELD_PREP(mask, value) ((value) << __builtin_ctz(mask))
#define min(a, b) ((a) < (b) ? (a) : (b))
#define round_down(x, y) ((x) - (x) % (y))
#define max(a, b) ((a) > (b) ? (a) : (b))
#define guard(kind) noop
#define noop(...) ((void)0)
#define scoped_guard(...) if (1)
#define lockdep_assert_held(...) noop()
#define synchronize_rcu() noop()
#define wake_up(...) noop()
#define dma_wmb() noop()
#define dma_mb() noop()
#define dev_warn_ratelimited(...) noop()
#define dev_err_ratelimited(dev, ...) ((void)sizeof(printf(__VA_ARGS__)))
static unsigned int elapsed_us;
#define udelay(us) (elapsed_us += (us))
#define rcu_assign_pointer(p, v) ((p) = (v))
#define rcu_access_pointer(p) (p)
#define rcu_dereference(p) (p)
#define READ_ONCE(p) (p)
#define WRITE_ONCE(p, v) ((p) = (v))
#define smp_load_acquire(p) (*(p))
#define atomic_inc_unless_negative(p) (*(p) >= 0 && ++*(p) > 0)
#define atomic_dec(p) (--*(p))
#define DEFINE_CLASS(name, type, release, acquire, arg) \
    static type name(arg) { return acquire; } \
    static void name##_put(type *ptr) { type _T = *ptr; release; }
#define CLASS(name, var) \
    struct snd_pcm_runtime *var __attribute__((cleanup(name##_put))) = name
#define __snd_pcm_set_state(r, s) ((r)->state = (s))
#define snd_pcm_lib_ioctl(s, cmd, arg) ((void)(arg), -ENOTTY)
#define snd_dma_free_pages(buffer) (frees++)
#define dev_get_drvdata(dev) ((dev)->drvdata)
#define aiao_stream_for(a, s) ((void)(s), &(a)->streams[2])
#define snd_soc_substream_to_rtd(s) ((void)(s), &rtd_instance)
#define snd_soc_rtd_to_cpu(r, i) ((r)->component)
#define snd_soc_dai_get_drvdata(dai) dev_get_drvdata((dai)->dev)
#define snd_soc_rtd_to_codec(r, i) ((r)->codec)
#define snd_soc_dai_digital_mute(dai, mute, dir) ((dai)->muted = (mute))
#define for_each_rtd_codec_dais(r, i, d) \
    for ((i) = 0, (d) = (r)->codec; (i) < 1; ++(i))
#define for_each_rtd_components(r, i, c) \
    for ((i) = 0, (c) = (r)->component; (i) < 1; ++(i))
#define IS_REACHABLE(option) 1
#define writel(value, p) do { \
    *(u32 *)(p) = (value); \
    if ((p) == irq_clear) { \
        *irq_raw &= ~(value); \
        if (irq_size && (*irq_wptr + irq_size - *irq_rptr) % irq_size < AIAO_DMA_GAP) \
            *irq_raw |= AIAO_INT_RING_LIMIT; \
    } \
} while (0)
#define readl_poll_timeout_atomic(p, v, done, delay, timeout) \
    ((v) = readl(p), (done) ? 0 : -ETIMEDOUT)
static int hdmi_codec_get_iec958(struct snd_soc_dai *codec, struct snd_aes_iec958 *iec)
{
    if (!codec)
        return -ENODEV;
    *iec = (struct snd_aes_iec958){ .status = { codec->aes0 } };
    return 0;
}
static u32 regs[0x7000 / 4];
static u32 *irq_status, *irq_mask, *irq_raw, *irq_clear;
static u32 *irq_rptr, *irq_wptr;
static u32 irq_size;
static u32 readl(const void *p)
{
    /* The top-level EMPTY line drops as soon as the TX source is masked. */
    if (p == irq_status && !(*irq_mask & *irq_raw))
        return 0;
    return *(const u32 *)p;
}
"""


PCM_NATIVE_MOCK = r"""
typedef int snd_pcm_state_t;
#define HZ 1000
#define __force
#define pause_pushed(state) ((bool)(state))
#define PCM_RUNTIME_CHECK(s) (!(s)->runtime)
#define atomic_read(p) (*(p))
#define atomic_dec_unless_positive(p) (*(p) <= 0 && --*(p) < 0)
#define atomic_inc(p) (++*(p))
#define pcm_qos_req_clear(s) noop()
#define snd_pcm_set_state(s, st) __snd_pcm_set_state((s)->runtime, st)
#define SNDRV_PCM_TSTAMP_ENABLE 1
#define SNDRV_PCM_AUDIO_TSTAMP_TYPE_DEFAULT 0
static bool snd_BUG_ON(bool condition)
{
    assert(!condition);
    return condition;
}
#define snd_pcm_stop_xrun(s) assert(0)
#define snd_pcm_debug_name(s, name, size) ((void)(name))
#define printk_ratelimit() false
#define pcm_err(...) noop()
#define trace_hwptr(...) noop()
#define trace_applptr(...) noop()
#define hw_ptr_error(...) noop()
#define xrun_debug(...) false
#define update_audio_tstamp(...) noop()
#define snd_kill_fasync(ptr, ...) (++(ptr))
#define snd_pcm_dma_buffer_sync(s, dir) noop()
static int fill_silence_frames(struct snd_pcm_substream *s, size_t off, size_t n)
{
    struct snd_pcm_runtime *runtime = s->runtime;
    assert(off + n <= runtime->buffer_size);
    memset(runtime->dma_area + frames_to_bytes(runtime, off), 0,
           frames_to_bytes(runtime, n));
    return 0;
}
#define snd_pcm_timer_notify(s, ev) noop()
#define snd_pcm_capture_avail(r) 0
#define snd_pcm_avail(s) snd_pcm_playback_avail((s)->runtime)
#define __snd_pcm_xrun(s) assert(0)
#define snd_pcm_ops_ioctl(s, cmd, arg) \
    hi3798cv200_aiao_ioctl(rtd_instance.component, s, cmd, arg)

/* Inject DRAIN on either side of the HW_FREE state check. */
static int drain(struct snd_pcm_substream *s);
static int free_after_drain(struct snd_pcm_substream *s);
static bool free_accepted;
#define do_hw_free(s) free_after_drain(s)
#define mutex_lock_nested(mutex, depth) do { \
    assert(runtime->buffer_accessing == -1); \
    if (!free_accepted) \
        assert(!drain(runtime->trigger_master)); \
} while (0)
#define mutex_unlock(mutex) noop()

static snd_pcm_uframes_t pcm_pointer(struct snd_pcm_substream *s)
{
    return hi3798cv200_aiao_pointer(rtd_instance.component, s);
}

static int pcm_ack(struct snd_pcm_substream *s)
{
    return hi3798cv200_aiao_ack(rtd_instance.component, s);
}

static int codec_trigger(struct snd_pcm_substream *s, int cmd, struct snd_soc_dai *dai)
{
    assert(s->stream == SNDRV_PCM_STREAM_PLAYBACK);
    if (cmd == SNDRV_PCM_TRIGGER_START)
        dai->starts++;
    if (cmd == SNDRV_PCM_TRIGGER_STOP) {
        assert(dai->muted);
        dai->stops++;
    }
    dai->streaming = cmd == SNDRV_PCM_TRIGGER_PAUSE_RELEASE ||
                     cmd == SNDRV_PCM_TRIGGER_START;
    return 0;
}

static int pcm_trigger(struct snd_pcm_substream *s, int cmd)
{
    if (cmd == SNDRV_PCM_TRIGGER_STOP || cmd == SNDRV_PCM_TRIGGER_PAUSE_PUSH ||
        cmd == SNDRV_PCM_TRIGGER_SUSPEND) {
        hdmi.muted = true;
        codec_trigger(s, cmd, &hdmi);
    }
    int ret = hi3798cv200_aiao_trigger(rtd_instance.component, s, cmd);
    if (!ret && (cmd == SNDRV_PCM_TRIGGER_START ||
                 cmd == SNDRV_PCM_TRIGGER_PAUSE_RELEASE)) {
        codec_trigger(s, cmd, &hdmi);
        hdmi.muted = false;
    }
    return ret;
}
"""


PCM_PM_MOCK = r"""
#undef mutex_lock_nested
#define mutex_lock_nested(...) noop()
#define spin_lock_nested(...) noop()
#define spin_unlock(...) noop()
#define snd_pcm_group_for_each_entry(p, s) for ((p) = (s); (p); (p) = (p)->peer)
#define snd_pcm_action(ops, s, st) ((s)->peer ? \
    snd_pcm_action_group(ops, s, st, true) : snd_pcm_action_single(ops, s, st))
#define ACTION_ARG_IGNORE 0
#define for_each_pcm_substream(p, dir, s) \
    for ((dir) = 0, (s) = (p)->playback; (dir) < 1 && (s); (dir)++)
#define snd_pcm_sync_stop(...) noop()
#define dev_err(...) noop()
#define synchronize_irq(...) noop()
#define clk_set_rate(...) 0
#define clk_get_rate(...) AIAO_EPLL_RATE
#define clk_prepare_enable(...) 0
#define clk_disable_unprepare(...) noop()
#define reset_control_assert(...) 0
#define reset_control_deassert(...) 0
#define readl_poll_timeout readl_poll_timeout_atomic
"""


@unittest.skipUnless(AIAO.is_dir(), "run make prepare for Linux sources")
class Aiao(unittest.TestCase):
    """Exercise production AIAO code with simulated registers."""

    def run_driver(self, main: str, *, playback: bool = False) -> None:
        """Compile a standalone host test with warnings treated as errors."""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "aiao"
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-iquote",
                    LINUX / "include",
                    "-x",
                    "c",
                    "-",
                    "-o",
                    exe,
                ],
                cwd=TOP,
                input=aiao_source(playback=playback) + "\n" + main,
                text=True,
                check=True,
            )
            subprocess.run([exe], check=True)

    def test_iec958_original_rate(self) -> None:
        """Check both CS5 subframes and the carrier in CS4 for IEC 61937 and LPCM."""
        self.run_driver(
            r"""
int main(void)
{
    struct hi3798cv200_aiao aiao = { .base = regs };
    struct aiao_config config = { .spdif = true };
    const struct { u32 rate, bits, raw, cs4, cs5; } cases[] = {
        { 192000, 16, 1, 0x0e0e, 0xd2d2 }, /* E-AC-3 at 48 kHz */
        { 176400, 16, 1, 0x0c0c, 0xf2f2 }, /* E-AC-3 at 44.1 kHz */
        {  96000, 16, 1, 0x0a0a, 0x5252 }, /* DTS */
        {  48000, 16, 1, 0x0202, 0xd2d2 }, /* AC-3 */
        {  32000, 16, 0, 0x0303, 0xc2c2 },
        {  44100, 16, 0, 0x0000, 0xf2f2 },
        {  48000, 16, 0, 0x0202, 0xd2d2 },
        {  88200, 16, 0, 0x0808, 0x7272 },
        {  96000, 16, 0, 0x0a0a, 0x5252 },
        { 176400, 16, 0, 0x0c0c, 0x3232 },
        { 192000, 16, 0, 0x0e0e, 0x1212 },
        { 192000, 24, 0, 0x0e0e, 0x1b1b },
    };
    for (size_t i = 0; i < ARRAY_SIZE(cases); i++) {
        config.rate = cases[i].rate;
        config.sample_bits = cases[i].bits;
        hdmi.aes0 = cases[i].raw ? IEC958_AES0_NONAUDIO : 0;
        aiao_build_cs(&aiao, NULL, &config, config.cs);
        aiao_program_cs(&aiao, &config, config.cs);
        assert(aiao_read(&aiao, AIAO_SPDIFER_BASE + AIAO_SPDIF_CS4) == cases[i].cs4);
        assert(aiao_read(&aiao, AIAO_SPDIFER_BASE + AIAO_SPDIF_CS5) == cases[i].cs5);
    }
}
"""
        )

    def test_pcm_lifecycle(self) -> None:
        """Check RX ownership, dmix, drain, reset, delayed IRQs and linked PCMs."""
        self.run_driver(
            r"""
#define TX(reg) regs[aiao_bank_reg(stream, AIAO_TX_##reg) / 4]
#define TRIGGER(cmd) hi3798cv200_aiao_trigger(&component, &pcm, SNDRV_PCM_TRIGGER_##cmd)
enum scenario {
    DRAIN_HW_FREE, HW_FREE_DRAIN, RESET_DRAIN, RESET_IRQ_DRAIN,
    RESET_REFILL, RESET_IRQ_REFILL,
    SHORT_REFILL, SHORT_LATE, SHORT_LATE_DRAIN, SHORT_EXACT_DRAIN,
    SHORT_LOOP, SHORT_XRUN,
    GAP_DRAIN, DELAYED_DRAIN, DELAYED_XRUN, DELAYED_REFILL,
    DMIX_STOP, DMIX_DRAIN, DMIX_RESET,
    QUEUED_DRAIN, QUEUED_RUNNING_DRAIN, QUEUED_SILENCE,
    LINKED_DRAIN, LINKED_RUNNING, PAUSE_AND_STOP,
    BURST_DRAIN, BURST_LATE, BURST_WRAP, BURST_REFILL, BURST_CANCEL, BURST_APPEND,
};

static int drain(struct snd_pcm_substream *s)
{
    return snd_pcm_action_single(&snd_pcm_action_drain_init, s, 0);
}

static int free_after_drain(struct snd_pcm_substream *s)
{
    assert(free_accepted && s->runtime->state == SNDRV_PCM_STATE_PREPARED);
    assert(!drain(s) && s->runtime->state == SNDRV_PCM_STATE_DRAINING);
    assert(hdmi.starts == 1 && hdmi.streaming && !hdmi.muted);
    return hi3798cv200_aiao_hw_free(rtd_instance.component, s);
}

static void tx_irq(struct hi3798cv200_aiao *aiao, struct aiao_stream *stream, u32 raw)
{
    assert((TX(INT_ENA) & raw) == raw);
    irq_status = &regs[AIAO_INT_STATUS / 4];
    irq_mask = &TX(INT_ENA);
    irq_raw = &TX(INT_RAW);
    irq_clear = &TX(INT_CLR);
    irq_rptr = &TX(BUF_RPTR);
    irq_wptr = &TX(BUF_WPTR);
    irq_size = stream->config.buffer_bytes;
    *irq_status = stream->top_irq;
    *irq_raw = raw;
    assert(aiao_handle_irq(aiao, stream));
    assert(!aiao_handle_irq(aiao, stream));
    *irq_status = 0;
}

static void empty_irq(struct hi3798cv200_aiao *aiao, struct aiao_stream *stream)
{
    assert(TX(BUF_WPTR) == TX(BUF_RPTR));
    tx_irq(aiao, stream, AIAO_INT_RING_LIMIT);
    assert(!(TX(INT_ENA) & AIAO_INT_RING_LIMIT));
}

static void short_tail(struct hi3798cv200_aiao *aiao, struct aiao_stream *stream,
                       enum scenario test)
{
    struct snd_pcm_substream *pcm = stream->owner;
    struct snd_pcm_runtime *runtime = pcm->runtime;
    unsigned int stride = stream->config.frame_bytes;

    TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
    if (test != SHORT_XRUN)
        runtime->stop_threshold = runtime->boundary;
    assert(!snd_pcm_pause(pcm, true));
    assert(runtime->state == SNDRV_PCM_STATE_PAUSED);
    runtime->buffer_accessing = -1;
    assert(!snd_pcm_do_reset(pcm, 0));
    snd_pcm_post_reset(pcm, 0);
    runtime->buffer_accessing = 0;
    runtime->dma_area[0] = 0x5a;
    runtime->control->appl_ptr = 32;
    assert(!hi3798cv200_aiao_ack(rtd_instance.component, pcm));
    assert(!snd_pcm_pause(pcm, false));
    assert(TX(BUF_WPTR) == (test == SHORT_XRUN ? 32 * stride :
           stream->config.buffer_bytes - AIAO_DMA_GAP));
    assert(runtime->state == SNDRV_PCM_STATE_RUNNING);
    assert(runtime->hw_ptr_jiffies == jiffies);
    TX(BUF_RPTR) = 32 * stride;
    tx_irq(aiao, stream, AIAO_INT_RING_LIMIT);
    assert(runtime->status->hw_ptr == 32 && !runtime->hw_ptr_base);
    assert(!runtime->hw_ptr_interrupt && !runtime->fasync);
    if (test == SHORT_XRUN) {
        assert(runtime->state == SNDRV_PCM_STATE_XRUN && !stream->substream);
        assert(!TX(INT_ENA));
        assert(!(TX(DSP_CTRL) & AIAO_TX_ENABLE) && !hdmi.streaming);
        return;
    }
    assert(runtime->state == SNDRV_PCM_STATE_RUNNING && hdmi.streaming);
    assert(TX(BUF_WPTR) == 32 * stride - AIAO_DMA_GAP);
    assert(TX(INT_ENA) & AIAO_INT_RING_LIMIT);
    if (test >= SHORT_LATE && test <= SHORT_EXACT_DRAIN) {
        /* DMA reached or passed the refill before the next period updated hw_ptr. */
        TX(BUF_RPTR) = (test == SHORT_EXACT_DRAIN ? 64 : 80) * stride;
        runtime->dma_area[frames_to_bytes(runtime, 63)] = 0xa5;
        assert(!pcm_lib_apply_appl_ptr(pcm, 64));
        assert(runtime->status->hw_ptr == 32 && runtime->control->appl_ptr == 64);
        assert(TX(BUF_WPTR) == 32 * stride - AIAO_DMA_GAP);
        if (stream->packed.area) {
            assert(stream->packed_appl == 64);
            assert(stream->packed.area[63 * stride] == 0xa5);
        }
        if (test != SHORT_LATE) {
            assert(!drain(pcm));
            assert(runtime->state == SNDRV_PCM_STATE_SETUP && runtime->stop_operating);
            assert(!stream->substream && !runtime->fasync);
            assert(!(TX(DSP_CTRL) & AIAO_TX_ENABLE) && !TX(INT_ENA));
            assert(hdmi.stops == 1 && !hdmi.streaming && hdmi.muted);
            return;
        }
        TX(BUF_RPTR) = 128 * stride;
        tx_irq(aiao, stream, AIAO_TX_INT_PERIOD);
        assert(runtime->status->hw_ptr == 128 && runtime->fasync == 1);
        assert(runtime->state == SNDRV_PCM_STATE_RUNNING && hdmi.streaming);

        /* Catching up exactly must not close the window either. */
        TX(BUF_RPTR) = 160 * stride;
        assert(!pcm_lib_apply_appl_ptr(pcm, 160));
        assert(TX(BUF_WPTR) == 128 * stride - AIAO_DMA_GAP);
        assert(!pcm_lib_apply_appl_ptr(pcm, 192));
        assert(TX(BUF_WPTR) == 128 * stride - AIAO_DMA_GAP);
        assert(!drain(pcm));
        TX(BUF_RPTR) = TX(BUF_WPTR);
        empty_irq(aiao, stream);
        assert(runtime->state == SNDRV_PCM_STATE_SETUP);
        assert(runtime->status->hw_ptr == 192);
        return;
    }
    if (test == SHORT_LOOP) {
        unsigned int size = stream->config.buffer_bytes;

        /* With no refill or automatic silence, play through a full wrap. */
        for (int i = 1; i <= 9; i++) {
            size_t hw_ptr = i * runtime->period_size;
            unsigned int next = hw_ptr * stride % size;

            assert((TX(BUF_WPTR) + size - TX(BUF_RPTR)) % size >=
                   (next + size - TX(BUF_RPTR)) % size);
            TX(BUF_RPTR) = next;
            tx_irq(aiao, stream, AIAO_TX_INT_PERIOD);
            assert(runtime->status->hw_ptr == hw_ptr && runtime->fasync == i);
            assert(runtime->state == SNDRV_PCM_STATE_RUNNING && hdmi.streaming);
            assert(runtime->control->appl_ptr == 32 && !runtime->silence_size);
        }
        assert(runtime->dma_area[0] == 0x5a);
        if (stream->packed.area)
            assert(stream->packed.area[0] == 0x5a);
        assert(!drain(pcm) && runtime->state == SNDRV_PCM_STATE_SETUP);
        return;
    }
    runtime->control->appl_ptr += 128;
    assert(!hi3798cv200_aiao_ack(rtd_instance.component, pcm));
    assert(TX(BUF_WPTR) == 32 * stride - AIAO_DMA_GAP);
    assert(TX(INT_ENA) & AIAO_INT_RING_LIMIT);
    if (runtime->channels == 6)
        assert(stream->packed_appl == 160);
    assert(!drain(pcm));
    TX(BUF_RPTR) = TX(BUF_WPTR);
    tx_irq(aiao, stream, AIAO_TX_INT_PERIOD | AIAO_INT_RING_LIMIT);
    assert(runtime->fasync == 1 && runtime->status->hw_ptr == 160);
    assert(runtime->state == SNDRV_PCM_STATE_SETUP);
}

static void gap_drain(struct hi3798cv200_aiao *aiao, struct aiao_stream *stream)
{
    struct snd_pcm_substream *pcm = stream->owner;
    struct snd_pcm_runtime *runtime = pcm->runtime;
    unsigned int stride = stream->config.frame_bytes;
    unsigned int end = (runtime->buffer_size - 32) * stride;

    /* One full queue straddles the ALSA boundary. The first EMPTY still
     * leaves the final DMA gap to publish. Only the second can stop TX.
     */
    runtime->hw_ptr_base = runtime->boundary - runtime->buffer_size;
    runtime->status->hw_ptr = stream->packed_appl = runtime->boundary - 32;
    runtime->control->appl_ptr = runtime->buffer_size - 32;
    TX(BUF_RPTR) = end;
    TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
    assert(!hi3798cv200_aiao_ack(rtd_instance.component, pcm));
    assert(TX(BUF_WPTR) == end - AIAO_DMA_GAP && !drain(pcm));
    TX(BUF_RPTR) = TX(BUF_WPTR);
    tx_irq(aiao, stream, AIAO_INT_RING_LIMIT);
    assert(runtime->state == SNDRV_PCM_STATE_DRAINING && hdmi.streaming);
    assert(!runtime->hw_ptr_base && runtime->hw_ptr_wrap == runtime->boundary);
    assert(runtime->status->hw_ptr == (end - AIAO_DMA_GAP) / stride);
    assert(TX(BUF_WPTR) == end && (TX(INT_ENA) & AIAO_INT_RING_LIMIT));
    TX(BUF_RPTR) = TX(BUF_WPTR);
    empty_irq(aiao, stream);
    assert(runtime->state == SNDRV_PCM_STATE_SETUP && hdmi.stops == 1);
}

static void delayed_irq(struct hi3798cv200_aiao *aiao, struct aiao_stream *stream,
                        enum scenario test)
{
    struct aiao_stream *other = &aiao->streams[1];
    struct snd_pcm_substream *pcm = stream->owner;
    struct snd_pcm_runtime *runtime = pcm->runtime;
    unsigned int stride = stream->config.frame_bytes;
    unsigned int limit = 64 * stride - AIAO_DMA_GAP;

    runtime->control->appl_ptr = 32;
    assert(!hi3798cv200_aiao_ack(rtd_instance.component, pcm));
    assert(TX(BUF_WPTR) == 32 * stride);
    assert(!snd_pcm_start(pcm));

    /* The second commit sees 16 consumed frames before ALSA sees any. */
    TX(BUF_RPTR) = 16 * stride;
    memset(runtime->dma_area + runtime->dma_bytes / 2, 0x5a, runtime->dma_bytes / 2);
    runtime->control->appl_ptr = 64;
    assert(!hi3798cv200_aiao_ack(rtd_instance.component, pcm));
    assert(!runtime->status->hw_ptr && TX(BUF_WPTR) == limit);
    if (test == DELAYED_DRAIN)
        assert(!drain(pcm));

    /* A 500 us stop on another bank outlasts this 333 us ring. */
    other->channel = 1;
    other->top_irq = BIT(17);
    aiao_write(aiao, aiao_bank_reg(other, AIAO_TX_DSP_CTRL),
               AIAO_TX_ENABLE | AIAO_TX_DISABLE_DONE);
    elapsed_us = 0;
    assert(!aiao_stop_stream(aiao, other));
    assert(elapsed_us * runtime->rate > runtime->buffer_size * 1000000);
    TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
    TX(BUF_RPTR) = TX(BUF_WPTR);
    /* In the refill case EMPTY first becomes visible during PERIOD ACK. */
    tx_irq(aiao, stream, test == DELAYED_REFILL ? AIAO_TX_INT_PERIOD :
           AIAO_TX_INT_PERIOD | AIAO_INT_RING_LIMIT);
    assert(runtime->fasync == 1 && runtime->status->hw_ptr == limit / stride);
    assert(runtime->state == (test == DELAYED_DRAIN ?
           SNDRV_PCM_STATE_DRAINING : SNDRV_PCM_STATE_RUNNING));
    assert(snd_pcm_playback_hw_avail(runtime) == AIAO_DMA_GAP / stride);
    assert(!TX(BUF_WPTR) && (TX(INT_ENA) & AIAO_INT_RING_LIMIT));
    assert((TX(DSP_CTRL) & AIAO_TX_ENABLE) && hdmi.streaming);
    if (runtime->channels == 6) {
        const u8 *last = stream->packed.area + 63 * stride;

        assert(stream->packed_appl == 64);
        assert(!memcmp(last, runtime->dma_area + 63 * 12, 12));
        assert(!memcmp(last + 12, "\0\0\0\0", 4));
    }

    if (test == DELAYED_REFILL) {
        runtime->control->appl_ptr += 32;
        assert(!hi3798cv200_aiao_ack(rtd_instance.component, pcm));
        assert(TX(BUF_WPTR) == 32 * stride && !drain(pcm));
        TX(BUF_RPTR) = TX(BUF_WPTR);
        tx_irq(aiao, stream, AIAO_TX_INT_PERIOD | AIAO_INT_RING_LIMIT);
        assert(runtime->fasync == 2 && runtime->status->hw_ptr == 96);
    } else {
        TX(BUF_RPTR) = TX(BUF_WPTR);
        empty_irq(aiao, stream);
        assert(runtime->fasync == 1 && runtime->status->hw_ptr == 64);
    }
    assert(runtime->hw_ptr_base == 64 && !snd_pcm_playback_hw_avail(runtime));
    assert(runtime->state == (test == DELAYED_XRUN ?
           SNDRV_PCM_STATE_XRUN : SNDRV_PCM_STATE_SETUP));
    assert(!(TX(DSP_CTRL) & AIAO_TX_ENABLE) && hdmi.stops == 1);
}

static void dmix(struct hi3798cv200_aiao *aiao, struct aiao_stream *stream,
                 enum scenario test)
{
    struct snd_pcm_substream *pcm = stream->owner;
    struct snd_pcm_runtime *runtime = pcm->runtime;
    unsigned int stride = stream->config.frame_bytes;
    unsigned int size = stream->config.buffer_bytes;
    unsigned int period = runtime->period_size * stride;
    unsigned int empty = 0;

    runtime->stop_threshold = runtime->silence_size = runtime->boundary;
    TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
    assert(!snd_pcm_start(pcm));
    assert(runtime->state == SNDRV_PCM_STATE_RUNNING && hdmi.streaming);
    assert(TX(BUF_WPTR) == size - AIAO_DMA_GAP);
    assert(runtime->silence_filled == runtime->buffer_size);

    /* Mix directly into the next period without advancing appl_ptr or ACK. */
    for (int i = 1; i <= 4; i++) {
        unsigned int next = i * period % size;
        unsigned int frame = next / stride + 1;
        unsigned int played = (next + size - period) % size / stride + 1;
        u8 *sample = runtime->dma_area + frames_to_bytes(runtime, frame);

        memset(sample, i, runtime->channels * 2);
        if ((TX(BUF_WPTR) + size - TX(BUF_RPTR)) % size < period) {
            TX(BUF_RPTR) = TX(BUF_WPTR);
            tx_irq(aiao, stream, AIAO_INT_RING_LIMIT);
            assert(runtime->fasync == i - 1 && (TX(INT_ENA) & AIAO_INT_RING_LIMIT));
            assert(runtime->silence_start == runtime->status->hw_ptr);
            assert(TX(BUF_WPTR) == (TX(BUF_RPTR) + size - AIAO_DMA_GAP) % size);
            empty++;
        }
        assert((TX(BUF_WPTR) + size - TX(BUF_RPTR)) % size >=
               (next + size - TX(BUF_RPTR)) % size);
        TX(BUF_RPTR) = next;
        tx_irq(aiao, stream, AIAO_TX_INT_PERIOD);
        assert(runtime->fasync == i && !runtime->control->appl_ptr);
        assert(runtime->status->hw_ptr == i * runtime->period_size);
        assert(runtime->silence_start == runtime->status->hw_ptr);
        assert(runtime->state == SNDRV_PCM_STATE_RUNNING && hdmi.streaming);
        assert(TX(BUF_WPTR) != next && (TX(INT_ENA) & AIAO_INT_RING_LIMIT));
        assert((TX(BUF_WPTR) + size - next) % size <= size - AIAO_DMA_GAP);
        assert(!runtime->dma_area[frames_to_bytes(runtime, played)]);
        assert(*sample == i);
        if (stream->packed.area) {
            u8 *slot = stream->packed.area + frame * stride;

            assert(!memcmp(slot, sample, 12) && !memcmp(slot + 12, "\0\0\0\0", 4));
        }
        if (i == 2) {
            assert(!snd_pcm_pause(pcm, true));
            assert(!(TX(DSP_CTRL) & AIAO_TX_ENABLE) && !TX(INT_ENA));
            assert(!snd_pcm_pause(pcm, false));
            assert(TX(BUF_WPTR) == (next + size - AIAO_DMA_GAP) % size);
            assert(TX(DSP_CTRL) & AIAO_TX_ENABLE);
        }
    }
    if (size == period * 2)
        assert(empty);
    if (test == DMIX_RESET) {
        runtime->buffer_accessing = -1;
        assert(!snd_pcm_do_reset(pcm, 0));
        snd_pcm_post_reset(pcm, 0);
        runtime->buffer_accessing = 0;
        assert(TX(BUF_WPTR) == size - AIAO_DMA_GAP);
        TX(BUF_RPTR) = TX(BUF_WPTR);
        tx_irq(aiao, stream, AIAO_TX_INT_PERIOD | AIAO_INT_RING_LIMIT);
        assert(runtime->fasync == 5 && (TX(INT_ENA) & AIAO_INT_RING_LIMIT));
        assert(TX(BUF_WPTR) == size - 2 * AIAO_DMA_GAP);
    }
    if (test == DMIX_STOP)
        assert(!snd_pcm_stop(pcm, SNDRV_PCM_STATE_SETUP));
    else
        assert(!drain(pcm));
    assert(runtime->state == SNDRV_PCM_STATE_SETUP && !stream->substream);
    assert(!(TX(DSP_CTRL) & AIAO_TX_ENABLE) && !TX(INT_ENA) && hdmi.stops == 1);
}

static void queued_dmix(struct hi3798cv200_aiao *aiao, struct aiao_stream *stream,
                        enum scenario test)
{
    struct snd_pcm_substream *pcm = stream->owner;
    struct snd_pcm_runtime *runtime = pcm->runtime;
    unsigned int stride = stream->config.frame_bytes;
    const u8 *ring = stream->packed.area ? stream->packed.area : runtime->dma_area;

    runtime->start_threshold = runtime->buffer_size;
    runtime->stop_threshold = runtime->silence_size = runtime->boundary;
    TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
    memset(runtime->dma_area, 0x5a, runtime->dma_bytes);
    assert(!pcm_lib_apply_appl_ptr(pcm, 32));
    assert(snd_pcm_playback_hw_avail(runtime) < (long)runtime->start_threshold);
    unsigned int window = stream->config.buffer_bytes - AIAO_DMA_GAP;
    assert(runtime->state == SNDRV_PCM_STATE_PREPARED && TX(BUF_WPTR) == 32 * stride);
    if (stream->packed.area) {
        assert(stream->packed_appl == 32);
        assert(!memcmp(ring + 31 * stride, runtime->dma_area + 31 * 12, 12));
        assert(!memcmp(ring + 31 * stride + 12, "\0\0\0\0", 4));
    }

    /* PREPARED drain calls START before the PCM enters DRAINING. */
    if (test == QUEUED_DRAIN) {
        assert(!drain(pcm));
    } else {
        assert(!snd_pcm_start(pcm));
        assert(runtime->state == SNDRV_PCM_STATE_RUNNING);
        assert(TX(BUF_WPTR) == 32 * stride);
        if (test == QUEUED_RUNNING_DRAIN) {
            TX(BUF_RPTR) = 16 * stride;
            assert(pcm->ops->pointer(pcm) == 16 && !drain(pcm));
        }
    }
    assert(hdmi.starts == 1 && hdmi.streaming && (TX(DSP_CTRL) & AIAO_TX_ENABLE));
    assert(ring[31 * stride] == 0x5a);
    if (test == QUEUED_SILENCE) {
        for (unsigned int tail = 1; tail < 8; ++tail) {
            assert(!pcm_lib_apply_appl_ptr(pcm, 32 + tail));
            TX(BUF_RPTR) = 32 * stride;
            assert(pcm->ops->pointer(pcm) == 32 && TX(BUF_WPTR) == window);
        }
        TX(BUF_RPTR) = 128 * stride;
        tx_irq(aiao, stream, AIAO_TX_INT_PERIOD);
        assert(runtime->fasync == 1 && runtime->status->hw_ptr == 128);
        assert(snd_pcm_playback_hw_avail(runtime) == -89);
        assert(pcm->ops->pointer(pcm) == 128);
        assert(TX(BUF_WPTR) == 128 * stride - AIAO_DMA_GAP && !drain(pcm));
    } else {
        assert(runtime->state == SNDRV_PCM_STATE_DRAINING);
        assert(TX(BUF_WPTR) == 32 * stride);
        TX(BUF_RPTR) = TX(BUF_WPTR);
        empty_irq(aiao, stream);
        assert(!runtime->fasync && runtime->status->hw_ptr == 32);
    }
    assert(runtime->state == SNDRV_PCM_STATE_SETUP && !stream->substream);
    assert(!(TX(DSP_CTRL) & AIAO_TX_ENABLE) && !TX(INT_ENA) && hdmi.stops == 1);
}

static void linked_suspend(struct hi3798cv200_aiao *aiao, struct aiao_stream *stream,
                           enum scenario test)
{
    struct snd_pcm_substream *pcm = stream->owner;
    struct snd_pcm_substream peer = {
        .runtime = &(struct snd_pcm_runtime){ .state = SNDRV_PCM_STATE_SETUP },
        .pcm = &(struct snd_pcm){ 0 },
    };
    int state = test == LINKED_DRAIN ?
                SNDRV_PCM_STATE_DRAINING : SNDRV_PCM_STATE_RUNNING;

    pcm->peer = &peer;
    pcm->linked = true;
    if (test == LINKED_DRAIN)
        assert(!snd_pcm_action(&snd_pcm_action_drain_init, pcm, 0));
    assert(snd_pcm_pre_suspend(&peer, 0) == -EBUSY);
    assert(!snd_pcm_suspend_all(pcm->pcm));
    component_suspend(rtd_instance.component);
    assert(hi3798cv200_aiao_suspend_late(aiao->dev) == -EBUSY);
    assert(!hi3798cv200_aiao_resume_early(aiao->dev));
    if (test == LINKED_DRAIN && pcm->runtime->channels == 2)
        assert(snd_pcm_playback_hw_avail(pcm->runtime) == 64000);
    assert(peer.runtime->state == SNDRV_PCM_STATE_SETUP);
    assert(pcm->runtime->state == state);
    assert(aiao->hw_state == AIAO_HW_READY && stream->prepared);
    assert(stream->substream == pcm && (TX(DSP_CTRL) & AIAO_TX_ENABLE));
    assert(TX(INT_ENA) == (AIAO_TX_INT_PERIOD | AIAO_INT_RING_LIMIT));
    assert(regs[AIAO_INT_ENA / 4] == stream->top_irq);
    if (test == LINKED_RUNNING)
        assert(!snd_pcm_action(&snd_pcm_action_drain_init, pcm, 0));
    TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
    TX(BUF_RPTR) = TX(BUF_WPTR);
    empty_irq(aiao, stream);
    assert(pcm->runtime->state == SNDRV_PCM_STATE_SETUP && !hdmi.streaming);

    /* A subsequent idle suspend can now safely remove the clocks. */
    assert(!hi3798cv200_aiao_suspend_late(aiao->dev));
    assert(aiao->hw_state == AIAO_HW_OFF && !stream->prepared);
    regs[AIAO_STATUS / 4] = BIT(0);
    assert(!hi3798cv200_aiao_resume_early(aiao->dev));
    assert(aiao->hw_state == AIAO_HW_READY && !(TX(DSP_CTRL) & AIAO_TX_ENABLE));
}

/* The consumer stops before a short burst, even if WPTR is further ahead. */
static unsigned int run_dma(struct hi3798cv200_aiao *aiao, struct aiao_stream *stream)
{
    struct snd_pcm_runtime *runtime = stream->owner->runtime;
    unsigned int size = stream->config.buffer_bytes;
    unsigned int period = TX(TRANS_SIZE);
    unsigned int irqs = 0;

    while (TX(DSP_CTRL) & AIAO_TX_ENABLE) {
        unsigned int pending = (TX(BUF_WPTR) + size - TX(BUF_RPTR)) % size;
        unsigned int step = min(round_down(pending, AIAO_DMA_GAP), period);
        u32 raw = step == period ? AIAO_TX_INT_PERIOD : 0;

        TX(BUF_RPTR) = (TX(BUF_RPTR) + step) % size;
        if (pending - step < AIAO_DMA_GAP)
            raw |= AIAO_INT_RING_LIMIT;
        if (!(TX(INT_ENA) & raw))
            break;
        jiffies += step / stream->config.frame_bytes * HZ / runtime->rate;
        if (stream->drain_pad && raw == (AIAO_TX_INT_PERIOD | AIAO_INT_RING_LIMIT))
            jiffies += runtime->hw_ptr_buffer_jiffies / 2 + 2;
        assert(++irqs <= runtime->buffer_size / runtime->period_size + 2);
        tx_irq(aiao, stream, raw);
        assert(runtime->state != SNDRV_PCM_STATE_XRUN);
        assert(runtime->status->hw_ptr <= runtime->control->appl_ptr);
    }
    return irqs;
}

static void burst_drain(struct hi3798cv200_aiao *aiao, struct aiao_stream *stream,
                        enum scenario test, unsigned int frames)
{
    struct snd_pcm_substream *pcm = stream->owner;
    struct snd_pcm_runtime *runtime = pcm->runtime;
    unsigned int size = stream->config.buffer_bytes;
    unsigned int stride = stream->config.frame_bytes;
    unsigned int start = test == BURST_WRAP ? runtime->buffer_size - 3 : 0;
    unsigned int end = (start + frames) * stride % size;
    unsigned int pad = (AIAO_DMA_GAP - frames * stride % AIAO_DMA_GAP) % AIAO_DMA_GAP;
    u8 *ring = stream->packed.area ? stream->packed.area : runtime->dma_area;
    u8 expected[65536 * 4];
    unsigned int irqs = 0;

    TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
    aiao_reset_ring(aiao, stream, start);
    runtime->status->hw_ptr = runtime->control->appl_ptr = start;
    memset(ring, 0xcc, size);
    memset(runtime->dma_area, 0x5a, runtime->dma_bytes);
    assert(!pcm_lib_apply_appl_ptr(pcm, start + frames));
    assert(TX(BUF_WPTR) == (start * stride + min(round_down(frames * stride,
           AIAO_DMA_GAP), size - AIAO_DMA_GAP)) % size);
    memcpy(expected, ring, size);
    if (test == BURST_CANCEL || test == BURST_APPEND ||
        (frames == 44100 && test == BURST_DRAIN))
        assert(!snd_pcm_start(pcm));
    if (test == BURST_LATE || test == BURST_REFILL) {
        assert(!snd_pcm_start(pcm));
        irqs = run_dma(aiao, stream);
        assert(runtime->state == SNDRV_PCM_STATE_RUNNING);
        assert(irqs && !(TX(INT_ENA) & AIAO_INT_RING_LIMIT));
        assert(runtime->status->hw_ptr * stride ==
               round_down(frames * stride, AIAO_DMA_GAP));
        assert(pcm->ops->pointer(pcm) == runtime->status->hw_ptr);
        assert(!run_dma(aiao, stream) && !memcmp(expected, ring, size));
        if (test == BURST_REFILL) {
            assert(!pcm_lib_apply_appl_ptr(pcm, 7));
            assert(!TX(BUF_WPTR) && !(TX(INT_ENA) & AIAO_INT_RING_LIMIT));
            assert(!pcm_lib_apply_appl_ptr(pcm, 8));
            assert(TX(BUF_WPTR) == AIAO_DMA_GAP && (TX(INT_ENA) & AIAO_INT_RING_LIMIT));
            assert(!memcmp(expected, ring, size));
            frames = 8;
            pad = 0;
        }
    }
    assert(!drain(pcm) && runtime->state == SNDRV_PCM_STATE_DRAINING);
    assert(TX(INT_ENA) & AIAO_INT_RING_LIMIT);
    if (test == BURST_CANCEL) {
        assert(stream->drain_pad == pad);
        assert(!snd_pcm_stop(pcm, SNDRV_PCM_STATE_SETUP));
        assert(!stream->drain_pad && !TX(INT_ENA));
        return;
    }
    if (test == BURST_APPEND) {
        assert(stream->drain_pad == pad);
        assert(pcm_lib_apply_appl_ptr(pcm, 8) == -EBADFD);
        assert(stream->drain_pad == pad && runtime->control->appl_ptr == frames);
    }
    if (frames * stride > size - AIAO_DMA_GAP)
        assert(!stream->drain_pad && TX(BUF_WPTR) == size - AIAO_DMA_GAP);
    for (unsigned int i = 0; i < pad; ++i)
        expected[(end + i) % size] = 0;
    irqs += run_dma(aiao, stream);
    assert(irqs && irqs <= frames / runtime->period_size + 2);
    if (frames == 44100)
        assert(irqs == (test == BURST_LATE ? 23 : 22));
    assert(runtime->state == SNDRV_PCM_STATE_SETUP && hdmi.stops == 1);
    assert(runtime->status->hw_ptr == start + frames && snd_pcm_playback_empty(pcm));
    assert(runtime->control->appl_ptr == runtime->status->hw_ptr);
    assert(TX(BUF_RPTR) == (stride * (start + frames) + pad) % size);
    assert(!stream->drain_pad && !TX(INT_ENA) && !memcmp(expected, ring, size));
}

static void exercise(unsigned int channels, enum scenario test, unsigned int bits,
                     unsigned int frames)
{
    struct hi3798cv200_aiao aiao = {
        .base = regs, .hw_state = AIAO_HW_READY, .mclk_rate = AIAO_EPLL_RATE,
        .dev = &(struct device){ .drvdata = &aiao },
    };
    struct snd_soc_component component = {
        .dev = aiao.dev, .driver = &(struct snd_soc_dai_link){ 0 },
    };
    struct snd_pcm_runtime runtime = {
        .status = &(struct status){ .hw_ptr = 256 },
        .control = &(struct control){ .appl_ptr = 512 },
        .buffer_size = 1024, .boundary = 8192, .state = SNDRV_PCM_STATE_PREPARED,
        .period_size = 128, .rate = 48000, .min_align = 1, .stop_threshold = 1024,
        .hw = { SNDRV_PCM_INFO_DRAIN_TRIGGER },
        .info = SNDRV_PCM_INFO_PAUSE | SNDRV_PCM_INFO_NO_REWINDS,
        .channels = channels, .sample_bits = bits, .frame_bits = channels * bits,
    };
    struct snd_pcm_substream pcm = {
        .pcm = &(struct snd_pcm){ .playback = &pcm },
        .runtime = &runtime, .ops = &(struct snd_pcm_ops){
            .trigger = aiao_pcm_trigger, .pointer = pcm_pointer, .ack = pcm_ack,
        },
    };
    struct aiao_stream *stream = &aiao.streams[2];
    struct aiao_stream *alias = &aiao.streams[1];
    u8 data[65536 * 4] = { 0 }, packed[1024 * 32] = { 0 };
    unsigned int stride = (channels == 6 ? 8 : 2) * bits / 8;
    bool delayed = test >= DELAYED_DRAIN && test <= DELAYED_REFILL;
    bool mixing = test >= DMIX_STOP && test <= DMIX_RESET;
    bool queued = test >= QUEUED_DRAIN && test <= QUEUED_SILENCE;

    irq_size = 0;
    memset(regs, 0, sizeof(regs));
    frees = 0;
    free_accepted = test == HW_FREE_DRAIN;
    rtd_instance.ops.trigger = pcm_trigger;
    rtd_instance.component = &component;
    rtd_instance.dai_link = &(struct snd_soc_dai_link){ 0 };
    hdmi = (struct snd_soc_dai){ .muted = true };
    hdmi.driver = &(struct snd_soc_dai_driver){
        .playback = { 2 }, .ops = &(struct snd_soc_dai_ops){
            .trigger = codec_trigger, .mute_unmute_on_trigger = true,
        },
    };
    stream->top_irq = BIT(18);
    stream->port = channels == 2 ? AIAO_SPDIF : AIAO_HDMI;
    if (frames == 44100) {
        runtime.rate = 176400;
        runtime.period_size = 2048;
        runtime.buffer_size = runtime.stop_threshold = 65536;
        runtime.boundary = 8 * runtime.buffer_size;
    } else if (delayed || mixing) {
        runtime.rate = 192000;
        runtime.period_size = 32;
        runtime.buffer_size = runtime.stop_threshold = test == DMIX_DRAIN ? 128 : 64;
        runtime.boundary = 8 * runtime.buffer_size;
        runtime.status->hw_ptr = runtime.control->appl_ptr = 0;
    } else if (queued) {
        runtime.buffer_size = 512;
        runtime.boundary = 8 * runtime.buffer_size;
        runtime.status->hw_ptr = runtime.control->appl_ptr = 0;
    } else if (test == LINKED_DRAIN && channels == 2) {
        runtime.buffer_size = runtime.stop_threshold = 65536;
        runtime.period_size = 1024;
        runtime.boundary = 8 * runtime.buffer_size;
        runtime.control->appl_ptr = runtime.status->hw_ptr + 64000;
    }
    runtime.hw_ptr_jiffies = jiffies;
    runtime.hw_ptr_buffer_jiffies = runtime.buffer_size * HZ / runtime.rate;
    stream->pcm = (struct snd_dma_buffer){
        data, 0x1000, runtime.buffer_size * channels * bits / 8,
    };
    if (channels == 6)
        stream->packed = (struct snd_dma_buffer){ packed, 0x5000, sizeof(packed) };
    stream->config = (struct aiao_config){
        .valid = true, .spdif = stream->port == AIAO_SPDIF,
        .buffer_bytes = runtime.buffer_size * stride, .frame_bytes = stride,
        .dma_addr = channels == 6 ? stream->packed.addr : stream->pcm.addr,
    };
    stream->owner = &pcm;
    stream->prepared = true;
    stream->packed_appl = runtime.control->appl_ptr;
    snd_pcm_set_runtime_buffer(&pcm, &stream->pcm);

    TX(BUF_RPTR) = runtime.status->hw_ptr * stride;
    TX(BUF_WPTR) = runtime.control->appl_ptr * stride;
    TX(TRANS_SIZE) = runtime.period_size * stride;
    if (frames) {
        burst_drain(&aiao, stream, test, frames);
        return;
    }
    if (queued) {
        queued_dmix(&aiao, stream, test);
        return;
    }
    if (mixing) {
        dmix(&aiao, stream, test);
        return;
    }
    if (delayed) {
        delayed_irq(&aiao, stream, test);
        return;
    }
    if (test == HW_FREE_DRAIN) {
        TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
        assert(!snd_pcm_hw_free(&pcm));
        assert(runtime.state == SNDRV_PCM_STATE_OPEN && !runtime.buffer_accessing);
        assert(hdmi.stops == 1 && !hdmi.streaming && hdmi.muted);
        assert(!stream->prepared && !stream->substream && !runtime.dma_area);
        assert(!(TX(DSP_CTRL) & AIAO_TX_ENABLE) && frees == (channels == 6 ? 2 : 1));
        return;
    }
    if (test == DRAIN_HW_FREE) {
        runtime.trigger_master = &pcm;
        assert(snd_pcm_hw_free(&pcm) == -EBADFD);
        assert(runtime.state == SNDRV_PCM_STATE_DRAINING && !runtime.buffer_accessing);
        assert(!frees && stream->prepared && stream->substream == &pcm);
        assert(TX(DSP_CTRL) & AIAO_TX_ENABLE);
        assert(TX(INT_ENA) == (AIAO_TX_INT_PERIOD | AIAO_INT_RING_LIMIT));
        assert(regs[AIAO_INT_ENA / 4] == stream->top_irq);
        assert(hdmi.streaming && hdmi.starts == 1);
        TX(BUF_RPTR) = TX(BUF_WPTR);
        TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
        empty_irq(&aiao, stream);
        assert(runtime.status->hw_ptr == 512 && snd_pcm_playback_empty(&pcm));
        assert(runtime.state == SNDRV_PCM_STATE_SETUP && runtime.stop_operating);
        assert(!stream->substream && !(TX(DSP_CTRL) & AIAO_TX_ENABLE));
        assert(hdmi.stops == 1 && !hdmi.streaming && hdmi.muted);
        return;
    }

    runtime.dma_area = NULL;
    assert(TRIGGER(START) < 0);
    runtime.dma_area = data;
    runtime.dma_addr++;
    assert(TRIGGER(START) < 0);
    runtime.dma_addr--;
    runtime.dma_bytes--;
    assert(TRIGGER(START) < 0);
    runtime.dma_bytes++;
    assert(!stream->substream && !TX(DSP_CTRL) && !runtime.buffer_accessing);
    assert(!pcm.ops->trigger(&pcm, SNDRV_PCM_TRIGGER_START));
    runtime.state = SNDRV_PCM_STATE_RUNNING;
    if (test >= SHORT_REFILL && test <= SHORT_XRUN) {
        short_tail(&aiao, stream, test);
        return;
    }
    if (test == GAP_DRAIN) {
        gap_drain(&aiao, stream);
        return;
    }
    if (test == LINKED_DRAIN || test == LINKED_RUNNING) {
        linked_suspend(&aiao, stream, test);
        return;
    }
    if (test != PAUSE_AND_STOP) {
        runtime.hw_ptr_base = 1024;
        runtime.hw_ptr_wrap = runtime.boundary;
        runtime.status->hw_ptr = 1024 + 128;
        runtime.control->appl_ptr = stream->packed_appl = 1024 + 512;
        stream->last_pos = 128 * stride;
        runtime.buffer_accessing = -1;
        assert(hi3798cv200_aiao_pointer(&component, &pcm) == 256);
        assert(snd_pcm_do_reset(&pcm, 0) == -ETIMEDOUT);
        assert(TX(DSP_CTRL) & AIAO_TX_ENABLE);
        assert(TX(BUF_WPTR) == 512 * stride && stream->packed_appl == 1024 + 512);

        TX(BUF_RPTR) = 288 * stride;
        TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
        assert(!snd_pcm_do_reset(&pcm, 0));
        assert(runtime.state == SNDRV_PCM_STATE_RUNNING && stream->substream == &pcm);
        assert(!runtime.hw_ptr_base && !runtime.hw_ptr_wrap);
        assert(runtime.hw_ptr_interrupt == 256 && runtime.hw_ptr_jiffies == jiffies);
        assert(TX(BUF_WPTR) == 288 * stride && TX(BUF_RPTR) == 288 * stride);
        assert(stream->last_pos == 288 * stride && stream->packed_appl == 288);
        assert(TX(DSP_CTRL) & AIAO_TX_ENABLE);
        assert(TX(INT_ENA) == (AIAO_TX_INT_PERIOD | AIAO_INT_RING_LIMIT));
        assert(hi3798cv200_aiao_pointer(&component, &pcm) == 288);
        assert(hi3798cv200_aiao_ack(&component, &pcm) == -EBUSY);
        snd_pcm_post_reset(&pcm, 0);
        runtime.buffer_accessing = 0;
        assert(runtime.status->hw_ptr == 288 && runtime.control->appl_ptr == 288);
        if (test == RESET_IRQ_DRAIN || test == RESET_IRQ_REFILL) {
            empty_irq(&aiao, stream);
            assert(runtime.state == SNDRV_PCM_STATE_RUNNING);
            assert(TX(INT_ENA) == AIAO_TX_INT_PERIOD && hdmi.streaming);
        }
        if (test == RESET_DRAIN || test == RESET_IRQ_DRAIN) {
            assert(!drain(&pcm));
            assert(runtime.state == SNDRV_PCM_STATE_SETUP && runtime.stop_operating);
            assert(!(TX(DSP_CTRL) & AIAO_TX_ENABLE) && !stream->substream);
            assert(!hdmi.streaming && hdmi.muted && hdmi.stops == 1);
            return;
        }
        memset(data, 0x5a, sizeof(data));
        memset(packed, 0xa5, sizeof(packed));
        runtime.control->appl_ptr += 128;
        assert(!hi3798cv200_aiao_ack(&component, &pcm));
        assert(TX(BUF_WPTR) == 416 * stride && (TX(INT_ENA) & AIAO_INT_RING_LIMIT));
        assert(runtime.state == SNDRV_PCM_STATE_RUNNING && hdmi.streaming);
        if (channels == 6) {
            assert(stream->packed_appl == 416);
            assert(packed[288 * stride - 1] == 0xa5 && packed[416 * stride] == 0xa5);
            for (int f = 288; f < 416; ++f) {
                assert(!memcmp(packed + f * stride, data + f * 12, 12));
                assert(!memcmp(packed + f * stride + 12, "\0\0\0\0", 4));
            }
        }
        assert(!drain(&pcm) && runtime.state == SNDRV_PCM_STATE_DRAINING);
        TX(BUF_RPTR) = TX(BUF_WPTR);
        empty_irq(&aiao, stream);
        assert(runtime.state == SNDRV_PCM_STATE_SETUP && hdmi.stops == 1);
        return;
    }

    TX(INT_ENA) = AIAO_TX_INT_PERIOD;
    assert(TRIGGER(PAUSE_PUSH) == -ETIMEDOUT);
    assert(stream->prepared && stream->substream == &pcm && !stream->stop_error);
    assert(TX(DSP_CTRL) & AIAO_TX_ENABLE);
    assert(TX(BUF_RPTR) == 256 * stride && TX(TRANS_SIZE) == 128 * stride);
    assert(TX(INT_ENA) == AIAO_TX_INT_PERIOD && regs[AIAO_INT_ENA / 4] == BIT(18));
    assert(!TRIGGER(PAUSE_RELEASE)); /* ALSA's additional single-stream undo */

    pcm.linked = true;
    hdmi.muted = true;
    assert(!codec_trigger(&pcm, SNDRV_PCM_TRIGGER_PAUSE_PUSH, &hdmi));
    assert(TRIGGER(PAUSE_PUSH) == -ETIMEDOUT);
    assert(hdmi.streaming && !hdmi.muted && !stream->unpause_work.pending);
    assert(stream->substream == &pcm && (TX(DSP_CTRL) & AIAO_TX_ENABLE));

    /* Reversed STOP order runs the codec even after the component fails. */
    component.driver->trigger_stop = SND_SOC_TRIGGER_ORDER_LDC;
    assert(TRIGGER(PAUSE_PUSH) == -ETIMEDOUT);
    assert(!codec_trigger(&pcm, SNDRV_PCM_TRIGGER_PAUSE_PUSH, &hdmi));
    assert(!hdmi.streaming && stream->unpause_work.pending);
    aiao_unpause_work(&stream->unpause_work);
    assert(hdmi.streaming);
    pcm.linked = false;

    TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
    assert(!TRIGGER(PAUSE_PUSH));
    assert(!stream->substream && !TX(INT_ENA) && TX(BUF_RPTR) == 256 * stride);
    runtime.state = SNDRV_PCM_STATE_PAUSED;
    runtime.buffer_accessing = -1;
    assert(!snd_pcm_do_reset(&pcm, 0));
    snd_pcm_post_reset(&pcm, 0);
    runtime.buffer_accessing = 0;
    assert(!runtime.control->appl_ptr && !TX(BUF_RPTR) && !TX(BUF_WPTR));
    assert(!stream->last_pos && !stream->packed_appl);
    runtime.control->appl_ptr += 128;
    assert(!hi3798cv200_aiao_ack(&component, &pcm));
    assert(TX(BUF_WPTR) == 128 * stride && !TRIGGER(PAUSE_RELEASE));
    assert(TX(DSP_CTRL) & AIAO_TX_ENABLE);

    runtime.state = SNDRV_PCM_STATE_RUNNING;
    TX(DSP_CTRL) &= ~AIAO_TX_DISABLE_DONE;
    assert(TRIGGER(STOP) == -ETIMEDOUT);
    runtime.state = SNDRV_PCM_STATE_SETUP;
    assert(!(TX(DSP_CTRL) & AIAO_TX_ENABLE));
    assert(hi3798cv200_aiao_hw_free(&component, &pcm) == -ETIMEDOUT);
    assert(!runtime.dma_area && stream->stop_error && !stream->prepared && !frees);
    stream->owner = NULL; /* close lost the original PCM runtime */
    assert(aiao_claim_stream(&aiao, stream, &pcm) == -ETIMEDOUT);
    assert(!stream->owner && !frees && TRIGGER(START) < 0);
    alias->top_irq = stream->top_irq;
    alias->port = stream->port;
    assert(aiao_claim_stream(&aiao, alias, &pcm) == -ETIMEDOUT);
    assert(!alias->owner && !frees);
    TX(DSP_CTRL) |= AIAO_TX_DISABLE_DONE;
    assert(!aiao_claim_stream(&aiao, alias, &pcm));
    assert(!stream->stop_error && frees == (channels == 6 ? 2 : 1));
}

static void capture_ring(void)
{
    struct hi3798cv200_aiao aiao = {
        .base = regs, .hw_state = AIAO_HW_READY,
        .dev = &(struct device){ .drvdata = &aiao },
    };
    struct snd_soc_component component = { .dev = aiao.dev };
    struct snd_pcm_runtime runtime = {
        .status = &(struct status){ 0 }, .control = &(struct control){ 0 },
        .buffer_size = 1024, .boundary = 8192, .state = SNDRV_PCM_STATE_RUNNING,
        .period_size = 128, .channels = 2, .sample_bits = 16, .frame_bits = 32,
    };
    struct snd_pcm_substream pcm = { .runtime = &runtime };
    struct aiao_stream *stream = &aiao.streams[2];

    stream->port = AIAO_RX0;
    stream->top_irq = BIT(0);
    stream->owner = &pcm;
    stream->config = (struct aiao_config){
        .valid = true, .frame_bytes = 4, .buffer_bytes = 4096,
    };
    stream->prepared = true;
    assert(aiao_clock_reg(stream, 0) == 0x100);
    assert(aiao_position_reg(stream) == 0x1088);
    TX(BUF_WPTR) = 2048;
    TX(BUF_RPTR) = 0;
    regs[0x208c / 4] = 64;
    assert(hi3798cv200_aiao_pointer(&component, &pcm) == 512);
    runtime.control->appl_ptr = 1024 + 129;
    assert(!hi3798cv200_aiao_ack(&component, &pcm));
    assert(TX(BUF_WPTR) == 2048 && TX(BUF_RPTR) == 512);
    assert(regs[0x208c / 4] == 64);
    TX(DSP_CTRL) = AIAO_TX_ENABLE | AIAO_TX_DISABLE_DONE;
    stream->substream = &pcm;
    assert(!aiao_stop_stream(&aiao, stream));
    assert(stream->last_pos == 2048 && !stream->substream);
    assert(TX(BUF_WPTR) == 2048 && TX(BUF_RPTR) == 512);
}

int main(void)
{
    capture_ring();
    for (int test = DRAIN_HW_FREE; test <= PAUSE_AND_STOP; ++test) {
        exercise(2, test, 16, 0);
        exercise(6, test, 16, 0);
    }
    exercise(2, BURST_DRAIN, 16, 44100);
    exercise(2, BURST_LATE, 16, 44100);
    exercise(2, BURST_WRAP, 16, 2);
    exercise(2, BURST_REFILL, 16, 1);
    exercise(2, BURST_CANCEL, 16, 5);
    exercise(2, BURST_APPEND, 16, 5);
    exercise(2, BURST_DRAIN, 16, 127);
    exercise(6, BURST_DRAIN, 16, 127);
    for (int bits = 16; bits <= 32; bits += 16) {
        for (int frames = 1; frames <= 7; ++frames) {
            exercise(2, BURST_DRAIN, bits, frames);
            exercise(6, BURST_DRAIN, bits, frames);
        }
        exercise(2, BURST_DRAIN, bits, 1023);
        exercise(6, BURST_DRAIN, bits, 1023);
    }
}
""",
            playback=True,
        )


TREE = """
/dts-v1/;
/ {
    soc {
        cpu: audio-controller@f8cd0000 {
            hisilicon,tx-channel = <1>;
            hisilicon,spdif-tx-channel = <0>;
            hisilicon,spdif-tx-pad = <0>;
        };
        hdmi: hdmi@f8ce0000 {};
        syscon@f8a20000 {
            dac: audio-codec@110 {
                phandle = <19>;
                compatible = "goke,gk6323v100c-tianlai-codec",
                             "hisilicon,hi3798mv310-tianlai-codec";
                status = "okay";
                reg = <0x110 4 0x114 4 0x160 4 0x164 4>;
            };
        };
    };
    sound {
        simple-audio-card,name = "HiSTB";
        simple-audio-card,dai-link@0 {
            reg = <0>;
            cpu { sound-dai = <&cpu 2>; };
            codec { sound-dai = <&hdmi>; };
        };
        simple-audio-card,dai-link@1 {
            reg = <1>;
            cpu { sound-dai = <&cpu 0>; };
            codec { sound-dai = <&dac>; };
        };
    };
};
"""


class Audio(unittest.TestCase):
    """Check both HiSTB playback paths."""

    def test_device_tree(self) -> None:
        """Reject switched links, the wrong transmitter and truncated DAC ranges."""
        with tempfile.TemporaryDirectory() as tmp:
            dtb = Path(tmp) / "test.dtb"

            def build(text: str) -> None:
                subprocess.run(
                    ["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", dtb],
                    input=text,
                    text=True,
                    check=True,
                )

            board = "HiSTB"
            data = TREE
            build(data)
            check_audio_nodes(dtb, board)
            for source, bad in (
                ("tx-channel = <1>", "tx-channel = <0>"),
                ("&cpu 2", "&cpu 1"),
                ("&dac", "&hdmi"),
                ("0x164 4", ""),
                ("spdif-tx-pad = <0>", "spdif-tx-pad = <1>"),
            ):
                with (
                    self.subTest(var=source),
                    self.assertRaises((ValueError, subprocess.CalledProcessError)),
                ):
                    build(data.replace(source, bad))
                    check_audio_nodes(dtb, board)
            hdmi_only = replace(
                current(), board={**current().board, "audio_links": ["hdmi:2"]}
            )
            hdmi_tree = """
            /dts-v1/;
            / {
                soc {
                    cpu: audio-controller@f8cd0000 {
                        hisilicon,spdif-tx-channel = <0>;
                        hisilicon,spdif-tx-pad = <0>;
                    };
                    hdmi: hdmi@f8ce0000 {};
                };
                sound {
                    simple-audio-card,name = "HDMIOnly";
                    simple-audio-card,dai-link@0 {
                        reg = <0>;
                        cpu { sound-dai = <&cpu 2>; };
                        codec { sound-dai = <&hdmi>; };
                    };
                };
            };
            """
            build(hdmi_tree)
            check_audio_nodes(dtb, "HDMIOnly", hdmi_only)

    def test_modules(self) -> None:
        """Refuse missing drivers, controls or alias rows."""
        files = {
            "modules.alias": b"alias of:N*T*Cgoke,gk6323v100c-aiao hi3798cv200_aiao\n"
            b"alias of:N*T*Cgoke,gk6323v100c-tianlai-codec "
            b"snd_soc_hi3798cv200_tianlai\n",
            "sound/hi3798cv200-aiao.ko": b"DAC Playback Volume",
            "sound/snd-soc-hi3798cv200-tianlai.ko": b"DAC Playback Switch",
        }
        check_audio_modules(files)
        for key in files:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_audio_modules(files | {key: b""})

    def test_aliases(self) -> None:
        """Keep native hardware endpoints distinct from automatic converters."""
        data = (TOP / current().directory / "overlay/etc/asound.conf").read_text()
        flat = " ".join(data.split())
        for n, name in enumerate(("hdmi", "analog")):
            self.assertIn(f"pcm.{name}_hw {{ type hw card 0 device {n} }}", flat)
            key = "!hdmi" if n == 0 else name
            self.assertIn(f'pcm.{key} {{ type plug slave.pcm "{name}_hw" }}', flat)
        self.assertIn('pcm.!default "hdmi"', flat)
        self.assertIn("ctl.!default { type hw card 0 }", flat)
        self.assertIn(
            "alsa-utils", (TOP / "rootfs/packages/base.list").read_text().splitlines()
        )
