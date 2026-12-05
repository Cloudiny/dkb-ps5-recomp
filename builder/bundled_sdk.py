# dkb-ps5-recomp — Bundled Linux PS5 SDK resolver & verified cache installer.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve or extract the open-source Linux PS5 SDK (`ps5-kit-v1`) for AppImage and WSL2."""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

from builder import PROJECT_ROOT

ARCHIVE = "ps5-kit-v1.tar.zst"
DIGEST = "57f1c2a98b915eae28435387452bb91979a6b14847ffc9cc42a94903a4596081"
DEFAULT_SDK_URL = (
    f"https://github.com/Cloudiny/dkb-ps5-recomp/releases/download/ps5-kit-v1/{ARCHIVE}"
)


def default_sdk_url() -> str:
    """Return the dkb-ps5-recomp `ps5-kit-v1` release download URL (or env override)."""
    for env_key in ("DKB_PS5_KIT_URL", "DKB_PS5_SDK_URL", "PS5_SDK_URL"):
        env_url = os.environ.get(env_key, "").strip()
        if env_url:
            return env_url
    return DEFAULT_SDK_URL


def _looks_like_sdk(path: Path) -> bool:
    return (path / "kit" / "kit.json").is_file() and (path / "tools" / "bin" / "clang").is_file()


def resolve_bundled_sdk(*, project_root: Path | None = None) -> Path | None:
    """Resolve an extracted `ps5-sdk` directory from env, AppImage, or Windows bundle dirs."""
    candidates: list[Path] = []
    env_src = os.environ.get("DKB_PS5_SDK_SRC", "").strip()
    if env_src:
        candidates.append(Path(env_src).expanduser())

    app_root = os.environ.get("DKB_APPIMAGE_ROOT", "").strip()
    if app_root:
        app_base = Path(app_root).expanduser()
        candidates.extend([app_base / "third_party" / "ps5-sdk", app_base / "ps5-sdk"])

    kit_dir = os.environ.get("PS5_KIT_DIR", "").strip()
    if kit_dir:
        candidates.append(Path(kit_dir).expanduser())

    base = project_root if project_root is not None else PROJECT_ROOT
    candidates.extend(
        [
            base / "third_party" / "ps5-sdk",
            base / "ps5-sdk",
            base.parent / "third_party" / "ps5-sdk",
            base.parent / "ps5-sdk",
        ]
    )

    for cand in candidates:
        if _looks_like_sdk(cand):
            return cand
    return None


def installed_sdk(*, project_root: Path | None = None) -> Path | None:
    """Return a bundled `ps5-sdk/` directory or extract/cache `ps5-kit-v1.tar.zst`."""
    bundled = resolve_bundled_sdk(project_root=project_root)
    if bundled is not None:
        return bundled

    base = project_root if project_root is not None else PROJECT_ROOT
    archive: Path | None = None
    for cand in (base / ARCHIVE, base.parent / ARCHIVE):
        if cand.is_file():
            archive = cand
            break
    if archive is None:
        return None

    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "dkb-builder"
    destination = cache / DIGEST
    if destination.is_dir():
        return destination
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        stage = Path(temp) / "sdk"
        stage.mkdir()
        with archive.open("rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
            if digest.hexdigest() != DIGEST:
                raise ValueError(
                    "Bundled SDK checksum failed. Extract a fresh copy of the Windows ZIP."
                )
            stream.seek(0)
            proc = subprocess.run(
                ["tar", "-x", "--zstd", "-f", "-", "-C", str(stage)],
                stdin=stream,
                stderr=subprocess.PIPE,
                text=True,
                shell=False,
            )
            if proc.returncode:
                raise RuntimeError(
                    "Unable to extract the bundled SDK. Check disk space and install zstd in WSL. "
                    f"{proc.stderr.strip()}"
                )
        try:
            stage.rename(destination)
        except OSError:
            if not destination.is_dir():
                raise
    return destination
