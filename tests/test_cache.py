# SPDX-License-Identifier: GPL-2.0-only
"""Test opt-in, opt-out and automatic compiler cache selection."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compile_board import compiler_prefix


class CompilerCache(unittest.TestCase):
    """Keep offline builds portable across development and clean-room hosts."""

    def test_auto(self) -> None:
        """Autodetection must not require the cache executable."""
        with patch.dict(os.environ, {}, clear=True):
            for present in (True, False):
                with patch("compile_board.shutil.which", return_value=present):
                    self.assertEqual(compiler_prefix(), "ccache " if present else "")

    def test_disabled(self) -> None:
        """Explicit uncached builds must bypass discovery."""
        with (
            patch.dict(os.environ, USE_CCACHE="0"),
            patch("compile_board.shutil.which") as find,
        ):
            self.assertEqual(compiler_prefix(), "")
            find.assert_not_called()

    def test_required(self) -> None:
        """A required cache may not fall back silently."""
        with patch.dict(os.environ, USE_CCACHE="1"):
            with patch("compile_board.shutil.which", return_value=None):
                self.assertRaises(FileNotFoundError, compiler_prefix)
            with patch("compile_board.shutil.which", return_value="/usr/bin/ccache"):
                self.assertEqual(compiler_prefix(), "ccache ")

    def test_invalid(self) -> None:
        """Reject misspelled values."""
        with patch.dict(os.environ, USE_CCACHE="yes"):
            self.assertRaises(ValueError, compiler_prefix)
