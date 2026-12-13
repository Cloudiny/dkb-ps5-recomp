# dkb-ps5-recomp — PS5DkbBuilder package metadata and shared constants.
# SPDX-License-Identifier: GPL-3.0-or-later
"""PS5DkbBuilder package for Donkey Kong Bananza PS5 (PPSA99200)."""

from __future__ import annotations

from pathlib import Path

__version__ = "0.4.1"
APP_NAME = "PS5DkbBuilder"
APP_TITLE = "Donkey Kong Bananza PS5"
DISPLAY_TITLE = APP_TITLE
PORT_SLUG = "dkb"
DATA_SLUG = "dkb-ps5"
INI_NAME = "dkb.ini"
ENV_PREFIX = "DKB"
TITLE_ID = "PPSA99200"
GITHUB_REPO = "Cloudiny/dkb-ps5-recomp"
REMOTE_TITLE_ROOT = f"/data/homebrew/{TITLE_ID}"
REMOTE_DATA_ROOT = f"/data/{DATA_SLUG}"
PROJECT_ROOT = Path(__file__).resolve().parent.parent

__all__ = [
    "APP_NAME",
    "APP_TITLE",
    "DATA_SLUG",
    "DISPLAY_TITLE",
    "ENV_PREFIX",
    "GITHUB_REPO",
    "INI_NAME",
    "PORT_SLUG",
    "PROJECT_ROOT",
    "REMOTE_DATA_ROOT",
    "REMOTE_TITLE_ROOT",
    "TITLE_ID",
    "__version__",
]
