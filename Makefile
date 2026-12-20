# SPDX-License-Identifier: GPL-2.0-only
entry := $(dir $(realpath $(lastword $(MAKEFILE_LIST))))
BOARD ?= $(shell python3 -c 'import json; print(json.load(open("$(entry)sources.lock"))["default_board"])')
export BOARD
.DEFAULT_GOAL := all
targets := all uboot diagnostic verify-diagnostic release dev prepare check verify clean package plan snapshot
.PHONY: $(targets)
$(targets):
	@"$(entry)scripts/build" --board "$$BOARD" "$@"
