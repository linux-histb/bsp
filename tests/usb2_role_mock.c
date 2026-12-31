// SPDX-License-Identifier: GPL-2.0-only
/*
 * Host unit tests for gk6323-usb2-role-sm.h power & automatic role state machines.
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#define BIT(n) (1UL << (n))

#include "gk6323-usb2-role-sm.h"

static void test_role_mode_transitions(void)
{
	enum gk6323_usb2_role_mode m = GK6323_ROLE_MANUAL;

	assert(!gk6323_usb2_role_is_auto(m));
	assert(!gk6323_usb2_role_is_paused(m));

	/* Pause/resume in manual mode must never accidentally enable auto mode. */
	m = gk6323_usb2_role_mode_pause(m);
	assert(m == GK6323_ROLE_MANUAL_PAUSED);
	assert(!gk6323_usb2_role_is_auto(m));
	assert(gk6323_usb2_role_is_paused(m));

	m = gk6323_usb2_role_mode_resume(m);
	assert(m == GK6323_ROLE_MANUAL);
	assert(!gk6323_usb2_role_is_auto(m));
	assert(!gk6323_usb2_role_is_paused(m));

	/* Enabling auto while paused enters AUTO_PAUSED; resume activates it. */
	m = gk6323_usb2_role_mode_pause(m);
	m = gk6323_usb2_role_mode_set_auto(m, true);
	assert(m == GK6323_ROLE_AUTO_PAUSED);
	assert(gk6323_usb2_role_is_auto(m));
	assert(gk6323_usb2_role_is_paused(m));

	m = gk6323_usb2_role_mode_resume(m);
	assert(m == GK6323_ROLE_AUTO_ACTIVE);
	assert(gk6323_usb2_role_is_auto(m));
	assert(!gk6323_usb2_role_is_paused(m));

	/* Pause/resume in auto mode preserves auto mode cleanly. */
	m = gk6323_usb2_role_mode_pause(m);
	assert(m == GK6323_ROLE_AUTO_PAUSED);
	m = gk6323_usb2_role_mode_resume(m);
	assert(m == GK6323_ROLE_AUTO_ACTIVE);

	/* Disabling auto returns to MANUAL. */
	m = gk6323_usb2_role_mode_set_auto(m, false);
	assert(m == GK6323_ROLE_MANUAL);
}

static void test_auto_role_arbitration(void)
{
	enum gk6323_usb2_role_sample s = GK6323_SAMPLE_NONE;
	bool next_dev = false;
	unsigned int delay = 0;

	/* First sample in host mode establishes baseline without flipping yet. */
	s = gk6323_usb2_role_decide(s, false, 0, false, &next_dev, &delay);
	assert(s == GK6323_SAMPLE_HOST);
	assert(!next_dev);
	assert(delay == GK6323_HOST_DWELL_MS);

	/* Second idle sample in host mode toggles to device mode. */
	s = gk6323_usb2_role_decide(s, false, 0, false, &next_dev, &delay);
	assert(s == GK6323_SAMPLE_DEVICE);
	assert(next_dev);
	assert(delay == GK6323_DEVICE_DWELL_MS);

	/* Gadget activity pins device mode. */
	s = gk6323_usb2_role_decide(s, true, BIT(GK6323_ACTIVITY_GADGET), false,
				    &next_dev, &delay);
	assert(s == GK6323_SAMPLE_DEVICE);
	assert(next_dev);
	assert(delay == GK6323_DEVICE_DWELL_MS);

	/* Disconnect overrides gadget activity / dwell and forces host immediately. */
	s = gk6323_usb2_role_decide(s, true, BIT(GK6323_ACTIVITY_GADGET), true,
				    &next_dev, &delay);
	assert(s == GK6323_SAMPLE_HOST);
	assert(!next_dev);
	assert(delay == GK6323_HOST_DWELL_MS);

	/* OHCI or EHCI activity pins host mode. */
	s = gk6323_usb2_role_decide(s, false, BIT(GK6323_ACTIVITY_EHCI), false,
				    &next_dev, &delay);
	assert(s == GK6323_SAMPLE_HOST);
	assert(!next_dev);

	s = gk6323_usb2_role_decide(s, false, BIT(GK6323_ACTIVITY_OHCI), false,
				    &next_dev, &delay);
	assert(s == GK6323_SAMPLE_HOST);
	assert(!next_dev);

	/* Stale opposite-role activity does NOT pin current idle role. */
	s = gk6323_usb2_role_decide(GK6323_SAMPLE_HOST, false,
				    BIT(GK6323_ACTIVITY_GADGET), false,
				    &next_dev, &delay);
	assert(s == GK6323_SAMPLE_DEVICE);
	assert(next_dev);
}

static void test_power_state_predicates(void)
{
	assert(!gk6323_usb2_hw_is_on(GK6323_USB2_PWR_OFF));
	assert(gk6323_usb2_hw_is_on(GK6323_USB2_PWR_ON));
	assert(gk6323_usb2_hw_is_on(GK6323_USB2_PWR_SUSPEND_DEFERRED));
	assert(!gk6323_usb2_hw_is_on(GK6323_USB2_PWR_SUSPENDED_OFF));
	assert(gk6323_usb2_hw_is_on(GK6323_USB2_PWR_RESUMED_EARLY));
}

static void test_wake_selection(void)
{
	unsigned int allowed, ports;

	for (allowed = 0; allowed < 8; allowed++) {
		for (ports = 0; ports < 8; ports++) {
			unsigned int host = allowed & ports;

			assert(gk6323_usb2_wake_mask(allowed, ports, false) == host);
			assert(gk6323_usb2_wake_mask(allowed, ports, true) == (host & 6));
		}
	}
}

int main(void)
{
	test_role_mode_transitions();
	test_auto_role_arbitration();
	test_power_state_predicates();
	test_wake_selection();
	printf("ALL 4 USB2 ROLE/POWER/WAKE TEST GROUPS PASSED\n");
	return 0;
}
