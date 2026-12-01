#!/usr/bin/env python3
# dkb-ps5-recomp — Stage isolated PS5 third-party headers without exposing /usr/include.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage isolated third-party headers under build/ps5-headers/ for PS5 cross-compilation."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = PROJECT_ROOT / "build" / "ps5-headers"
DEFAULT_VMA_URL = (
    "https://raw.githubusercontent.com/GPUOpen-LibrariesAndSDKs/"
    "VulkanMemoryAllocator/v3.3.0/include/vk_mem_alloc.h"
)
SYSTEM_VMA_HEADER = Path("/usr/include/vma/vk_mem_alloc.h")

HOST_SYMLINK_SOURCES: dict[str, Path] = {
    "vulkan": Path("/usr/include/vulkan"),
    "vk_video": Path("/usr/include/vk_video"),
    "opus": Path("/usr/include/opus"),
    "zstd.h": Path("/usr/include/zstd.h"),
    "zstd_errors.h": Path("/usr/include/zstd_errors.h"),
}


def resolve_host_header_source(name: str, default_path: Path) -> Path:
    """Resolve a host header path from DKB_VULKAN_INCLUDE_DIR, /usr/local/include, or /usr/include."""
    candidates: list[Path] = []
    if name in ("vulkan", "vk_video"):
        vk_env = os.environ.get("DKB_VULKAN_INCLUDE_DIR", "").strip()
        if vk_env:
            candidates.append(Path(vk_env).expanduser() / name)
    candidates.append(Path("/usr/local/include") / name)
    candidates.append(default_path)
    for cand in candidates:
        if cand.exists():
            return cand
    return default_path


def resolve_vma_header(vma_header: Path | None = None) -> Path | None:
    """Resolve an existing VMA header path from CLI arg, DKB_VMA_HEADER, or system headers."""
    if vma_header is not None:
        candidate = vma_header.expanduser()
        if not candidate.is_file():
            raise FileNotFoundError(f"VMA header not found at --vma-header: {candidate}")
        return candidate

    env_path = os.environ.get("DKB_VMA_HEADER", "").strip()
    if env_path:
        candidate = Path(env_path).expanduser()
        if not candidate.is_file():
            raise FileNotFoundError(f"VMA header not found at DKB_VMA_HEADER: {candidate}")
        return candidate

    if SYSTEM_VMA_HEADER.is_file():
        return SYSTEM_VMA_HEADER

    return None


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path)


def _download_vma_header(dest: Path, url: str = DEFAULT_VMA_URL) -> None:
    tmp = dest.with_name(dest.name + ".tmp")
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = resp.read()
    if not data:
        raise RuntimeError(f"Downloaded empty VMA header from {url}")
    tmp.write_bytes(data)
    tmp.replace(dest)


def stage_ps5_headers(
    out_dir: Path = DEFAULT_OUT_DIR,
    vma_header: Path | None = None,
    vma_url: str = DEFAULT_VMA_URL,
) -> Path:
    """Stage isolated third-party symlinks and vma/vk_mem_alloc.h under *out_dir*."""
    out_dir.mkdir(parents=True, exist_ok=True)

    allowed_top = set(HOST_SYMLINK_SOURCES) | {"vma"}
    for entry in list(out_dir.iterdir()):
        if entry.name not in allowed_top:
            _remove_path(entry)

    for name, default_src in HOST_SYMLINK_SOURCES.items():
        src = resolve_host_header_source(name, default_src)
        if not src.exists():
            raise FileNotFoundError(f"Required host header path does not exist: {src}")
        dst = out_dir / name
        _remove_path(dst)
        dst.symlink_to(src, target_is_directory=src.is_dir())

    vma_dir = out_dir / "vma"
    if vma_dir.is_symlink() or vma_dir.is_file():
        vma_dir.unlink()
    vma_dir.mkdir(parents=True, exist_ok=True)
    for entry in list(vma_dir.iterdir()):
        if entry.name != "vk_mem_alloc.h":
            _remove_path(entry)

    vma_dst = vma_dir / "vk_mem_alloc.h"
    if vma_dst.is_symlink() or vma_dst.is_dir():
        _remove_path(vma_dst)

    resolved_vma = resolve_vma_header(vma_header)
    if resolved_vma is not None:
        shutil.copy2(resolved_vma, vma_dst)
    else:
        _download_vma_header(vma_dst, url=vma_url)

    return out_dir


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Stage isolated third-party headers into build/ps5-headers/ without exposing /usr/include."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help=f"Output staging directory (default: {DEFAULT_OUT_DIR}).",
    )
    parser.add_argument(
        "--vma-header",
        type=Path,
        default=None,
        help="Optional path to vk_mem_alloc.h (or set DKB_VMA_HEADER).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    staged = stage_ps5_headers(args.out, vma_header=args.vma_header)
    print(f"[ok] Isolated PS5 headers staged at {staged}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
