// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <errno.h>

#include "histb-venc-avbr-policy.h"
#include "histb-venc-rc.h"

static u32 counter(void *data, u32 reg)
{
	const u32 *counts = data;

	return counts[(reg - 0x3ac4) / 4];
}

static void test_counters(void)
{
	/* The 720p sample contains 1298 Intra NxN, 2266 Intra16x16 and 36 IPCM. */
	u32 counts[] = { 3668, 3668, 520952, 0, 0, 0, 0, 0, 9064, 1524 };
	struct histb_venc_rc_v500_readback raw = { .picture_bits = 5947904 };
	struct histb_venc_rc_feedback feedback;

	raw.intra_units =
		histb_venc_v500_intra_units(false, true, counter, counts);
	assert(raw.intra_units == 3564);
	assert(!histb_venc_rc_feedback_from_v500(&feedback, &raw, 3600, 3600,
						 14));
	assert(feedback.intra16_mbs == 3564);
	counts[2] = 521212;
	assert(histb_venc_v500_intra_units(false, true, counter, counts) ==
	       3564);
	assert(histb_venc_v500_intra_units(false, false, counter, counts) ==
	       131601);
	assert(histb_venc_v500_intra_units(true, true, counter, counts) ==
	       3183);
	raw.intra_units = 3601;
	assert(histb_venc_rc_feedback_from_v500(&feedback, &raw, 3600, 3600,
						14) == -ERANGE);
}

static void test_thresholds(void)
{
	struct histb_venc_rc_decision d = {
		.intra = true,
		.target_bits = 100000,
		.start_qp = 30,
		.min_qp = 10,
		.max_qp = 51,
	};

	assert(histb_venc_cbr_retry_qp(&d, 150000, false, 1, 0) == 30);
	assert(histb_venc_cbr_retry_qp(&d, 150001, false, 1, 0) == 32);
	d.intra = false;
	assert(histb_venc_cbr_retry_qp(&d, 200000, false, 4, 0) == 30);
	assert(histb_venc_cbr_retry_qp(&d, 200001, false, 4, 0) == 33);
	assert(histb_venc_cbr_retry_qp(&d, 200001, false, 4, 1) == 30);
	assert(histb_venc_cbr_retry_qp(&d, 0, true, 4, 0) == 37);
	d.max_qp = 31;
	assert(histb_venc_cbr_retry_qp(&d, 0, true, 4, 0) == 31);
	d.max_qp = 30;
	assert(histb_venc_cbr_retry_qp(&d, 0, true, 1, 0) == 30);
}

static void test_transaction(void)
{
	struct histb_venc_rc_config cfg = {
		.width = 1280,
		.height = 720,
		.bitrate = 35000000,
		.fps_num = 25,
		.fps_den = 1,
		.gop_size = 25,
		.min_qp = 5,
		.max_qp = 51,
	};
	struct histb_venc_rc_feedback feedback = { .picture_bits = 6183712 };
	struct histb_venc_rc_decision d;
	struct histb_venc_rc rc;

	assert(!histb_venc_rc_init(&rc, &cfg));
	assert(!histb_venc_rc_prepare(&rc, true, &d));
	assert(d.start_qp == 7 && d.target_bits == 6034480);
	d.start_qp = histb_venc_cbr_retry_qp(&d, 0, true, 1, 0);
	assert(d.start_qp == 13 && rc.pending && !rc.committed_frames);
	feedback.mean_qp = d.start_qp;
	assert(!histb_venc_rc_commit(&rc, &d, &feedback));
	assert(rc.committed_frames == 1 && rc.previous_qp == 13);
	assert(histb_venc_rc_commit(&rc, &d, &feedback) == -EINVAL);
	assert(!histb_venc_rc_prepare(&rc, false, &d));
	assert(!d.intra && d.start_qp == 17);
}

int main(void)
{
	test_counters();
	test_thresholds();
	test_transaction();
	return 0;
}
