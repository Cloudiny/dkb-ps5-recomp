# dkb-ps5-recomp — PS5DkbBuilder package metadata and shared constants.
# SPDX-License-Identifier: GPL-3.0-or-later
"""PS5DkbBuilder package for Donkey Kong Bananza PS5 (PPSA99200)."""

from __future__ import annotations

from pathlib import Path

__version__ = "0.2.1"
TITLE_ID = "PPSA99200"
REMOTE_TITLE_ROOT = f"/data/homebrew/{TITLE_ID}"
REMOTE_DATA_ROOT = "/data/dkb-ps5"
PROJECT_ROOT = Path(__file__).resolve().parent.parent

__all__ = [
    "PROJECT_ROOT",
    "REMOTE_DATA_ROOT",
    "REMOTE_TITLE_ROOT",
    "TITLE_ID",
    "__version__",
]
