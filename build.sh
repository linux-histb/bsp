#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail

entry=$(realpath -- "${BASH_SOURCE[0]}")
exec "$(dirname "$entry")/scripts/build" "$@"
