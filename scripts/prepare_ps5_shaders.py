#!/usr/bin/env python3
# dkb-ps5-recomp — Lock offline shader cache identity and TKSPACK1 packing to verified PS5 Vulkan caps.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline PS5 shader cache preparation, xlate_id verification, and TKSPACK1 packing wrapper."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
UPSTREAM_ROOT = PROJECT_ROOT.parent / "dkb-pc-recomp"
UPSTREAM_TOOLS = UPSTREAM_ROOT / "tools"
DEFAULT_CAPS_PATH = PROJECT_ROOT / "docs" / "ps5_vk_caps.json"

if str(UPSTREAM_TOOLS) not in sys.path:
    sys.path.insert(0, str(UPSTREAM_TOOLS))

HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _is_power_of_two(value: int) -> bool:
    return value > 0 and (value & (value - 1)) == 0


def load_ps5_caps(caps_path: Path = DEFAULT_CAPS_PATH) -> dict[str, Any]:
    """Load and validate docs/ps5_vk_caps.json."""
    if not caps_path.is_file():
        raise FileNotFoundError(f"Missing PS5 Vulkan caps JSON: {caps_path}")
    data = json.loads(caps_path.read_text(encoding="utf-8"))
    vk_caps = data.get("vk_caps")
    if not isinstance(vk_caps, dict):
        raise ValueError(f"Missing 'vk_caps' object in {caps_path}")

    for key in ("float64", "sbuf_align", "subgroup", "gather_bits"):
        if key not in vk_caps:
            raise ValueError(f"Missing vk_caps.{key} in {caps_path}")

    f64 = int(vk_caps["float64"])
    if f64 not in (0, 1):
        raise ValueError(f"vk_caps.float64 must be 0 or 1, got {f64}")

    sbuf_align = int(vk_caps["sbuf_align"])
    if sbuf_align != 0 and not _is_power_of_two(sbuf_align):
        raise ValueError(f"vk_caps.sbuf_align must be 0 or a power of two, got {sbuf_align}")

    subgroup = vk_caps["subgroup"]
    if not isinstance(subgroup, list) or len(subgroup) != 4:
        raise ValueError(f"vk_caps.subgroup must be [vs, fs, cs, gs], got {subgroup!r}")
    for stage_name, sg in zip(("vs", "fs", "cs", "gs"), subgroup):
        if not isinstance(sg, int) or not _is_power_of_two(sg):
            raise ValueError(f"vk_caps.subgroup[{stage_name}] must be a power of two, got {sg!r}")

    gather_bits = int(vk_caps["gather_bits"])
    if gather_bits < 0:
        raise ValueError(f"vk_caps.gather_bits must be >= 0, got {gather_bits}")

    return data


def base_xlate_identity(*, defined_float_minmax: bool = False) -> str:
    """Compute the upstream dkb_xlate.id SHA-256 hex digest via dkb-pc-recomp/tools/build_xlate.py."""
    import build_xlate  # noqa: PLC0415

    return build_xlate.identity(defined_float_minmax=defined_float_minmax)


def compute_ps5_xlate_id(
    caps: dict[str, Any],
    base_xlate_id: str | None = None,
    *,
    defined_float_minmax: bool = False,
) -> str:
    """Compute the effective 64-char SHA-256 shader cache identity matching runtime/gfx_shader.c.

    Mirrors runtime/gfx_shader.c:353-380 (`gfx_shader_set_host` + `gfx_shader_set_geometry_host`):
      1. Start from the 32-byte base translator identity (`dkb_xlate.id` / `DKB_XLATE_ID`).
      2. Mix `TKHO f64=<int> sbuf=<u32> sg=<vs>,<fs>,<cs>[ gather=<u32>]` unless all values
         match the runtime defaults (float64=1, sbuf_align=0, sg=[32,32,32], gather_bits=0).
      3. Mix `TKHG` + little-endian uint32 geometry subgroup size unless gs == 32.
    """
    vk_caps = caps["vk_caps"] if "vk_caps" in caps else caps
    float64 = int(vk_caps["float64"])
    sbuf_align = int(vk_caps["sbuf_align"])
    vs_sg, fs_sg, cs_sg, gs_sg = (int(x) for x in vk_caps["subgroup"])
    gather_bits = int(vk_caps["gather_bits"])

    if not _is_power_of_two(gs_sg):
        raise ValueError(f"Invalid geometry subgroup size: {gs_sg}")

    raw_base = base_xlate_id.strip() if base_xlate_id is not None else base_xlate_identity(
        defined_float_minmax=defined_float_minmax
    )
    if HEX64_RE.fullmatch(raw_base):
        cur = bytes.fromhex(raw_base)
    else:
        cur = hashlib.sha256(raw_base.encode("utf-8")).digest()

    is_default_host = (
        bool(float64)
        and sbuf_align == 0
        and vs_sg == 32
        and fs_sg == 32
        and cs_sg == 32
        and gather_bits == 0
    )
    if not is_default_host:
        tag = f"TKHO f64={float64} sbuf={sbuf_align} sg={vs_sg},{fs_sg},{cs_sg}"
        if gather_bits:
            tag += f" gather={gather_bits}"
        cur = hashlib.sha256(cur + tag.encode("ascii")).digest()

    if gs_sg != 32:
        cur = hashlib.sha256(cur + b"TKHG" + struct.pack("<I", gs_sg)).digest()

    return cur.hex()


def ps5_host_caps_env(caps: dict[str, Any]) -> dict[str, str]:
    """Return environment overrides aligning dkb-pc-recomp offline shader preparation to PS5 caps."""
    vk_caps = caps["vk_caps"] if "vk_caps" in caps else caps
    float64 = int(vk_caps["float64"])
    sbuf_align = int(vk_caps["sbuf_align"])
    vs_sg, fs_sg, cs_sg, _gs_sg = (int(x) for x in vk_caps["subgroup"])
    gather_bits = int(vk_caps["gather_bits"])

    env: dict[str, str] = {
        "DKB_VK_NO_FLOAT64": "0" if float64 else "1",
        "DKB_VK_SSBO_ALIGN": str(sbuf_align),
        "DKB_VK_SUBGROUP_PIN": "1" if (fs_sg == 32 or cs_sg == 32) else "0",
        "DKB_VK_SUBGROUP": str(min(vs_sg, fs_sg, cs_sg)),
        "DKB_GATHER_BIAS": str(gather_bits),
        "DKB_GPL": "0",
        "DKB_FEEDBACK": "restart",
    }
    return env


def detect_dotnet() -> dict[str, Any]:
    """Detect whether the .NET SDK is available on PATH (required for tools/build_xlate.py)."""
    dotnet = shutil.which("dotnet")
    if not dotnet:
        return {"available": False, "path": None, "sdks": []}
    res = subprocess.run([dotnet, "--list-sdks"], capture_output=True, text=True, check=False)
    sdks = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    return {"available": res.returncode == 0 and bool(sdks), "path": dotnet, "sdks": sdks}


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def pack_ps5_shader_cache(
    cache_dir: Path,
    out_dir: Path | None = None,
    keep: bool = False,
    caps: dict[str, Any] | None = None,
    base_xlate_id: str | None = None,
    *,
    defined_float_minmax: bool = False,
) -> dict[str, Any]:
    """Fold loose shader cache files into TKSPACK1 shader-cache.pack and emit dkb_xlate.id."""
    import pack_shader_cache  # noqa: PLC0415

    resolved_cache = cache_dir.resolve()
    if not resolved_cache.is_dir():
        raise FileNotFoundError(f"Shader cache directory does not exist: {resolved_cache}")

    resolved_caps = caps if caps is not None else load_ps5_caps(DEFAULT_CAPS_PATH)
    base_id = (
        base_xlate_id.strip().lower()
        if base_xlate_id is not None
        else base_xlate_identity(defined_float_minmax=defined_float_minmax)
    )
    effective_id = compute_ps5_xlate_id(
        resolved_caps,
        base_xlate_id=base_id,
        defined_float_minmax=defined_float_minmax,
    )

    packed_count, folded_new, skipped_count, pack_size = pack_shader_cache.pack(
        resolved_cache,
        keep=keep,
    )
    src_pack = resolved_cache / pack_shader_cache.PACK
    target_dir = out_dir.resolve() if out_dir is not None else resolved_cache
    target_dir.mkdir(parents=True, exist_ok=True)

    dst_pack = target_dir / pack_shader_cache.PACK
    if src_pack.is_file() and dst_pack != src_pack:
        shutil.copy2(src_pack, dst_pack)

    id_path = target_dir / "dkb_xlate.id"
    id_path.write_text(base_id + "\n", encoding="ascii")

    pack_sha = _file_sha256(dst_pack) if dst_pack.is_file() else ""
    manifest = {
        "title_id": str(resolved_caps.get("title_id", "PPSA99200")),
        "vk_caps": resolved_caps["vk_caps"],
        "base_xlate_id": base_id,
        "effective_ps5_xlate_id": effective_id,
        "pack_file": str(dst_pack),
        "packed_count": packed_count,
        "folded_new": folded_new,
        "skipped_count": skipped_count,
        "pack_size_bytes": pack_size,
        "pack_sha256": pack_sha,
    }
    (target_dir / "ps5_shader_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def run_build_xlate(out_dir: Path | None = None, *, defined_float_minmax: bool = False) -> int:
    """Invoke upstream dkb-pc-recomp/tools/build_xlate.py to build host dkb_xlate."""
    dotnet_info = detect_dotnet()
    if not dotnet_info["available"]:
        print("ERROR: dotnet SDK not found on PATH; cannot run tools/build_xlate.py", file=sys.stderr)
        return 1
    cmd = [sys.executable, str(UPSTREAM_TOOLS / "build_xlate.py")]
    if defined_float_minmax:
        cmd.append("--defined-float-minmax")
    if out_dir is not None:
        cmd.extend(["--out", str(out_dir.resolve())])
    res = subprocess.run(cmd, cwd=UPSTREAM_ROOT, check=False)
    return res.returncode


def run_prepare_shaders(
    build_dir: Path,
    caps: dict[str, Any],
    romfs: Path | None = None,
    exefs: Path | None = None,
    no_run: bool = False,
) -> int:
    """Invoke upstream dkb-pc-recomp/tools/prepare_shaders.py with PS5 caps environment."""
    env = dict(os.environ)
    env.update(ps5_host_caps_env(caps))
    cmd = [sys.executable, str(UPSTREAM_TOOLS / "prepare_shaders.py"), str(build_dir.resolve())]
    if romfs is not None:
        cmd.extend(["--romfs", str(romfs.resolve())])
    if exefs is not None:
        cmd.extend(["--exefs", str(exefs.resolve())])
    if no_run:
        cmd.append("--no-run")
    res = subprocess.run(cmd, cwd=UPSTREAM_ROOT, env=env, check=False)
    return res.returncode


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Lock offline shader cache identity and TKSPACK1 packing to verified PS5 Vulkan caps."
    )
    parser.add_argument(
        "--caps",
        type=Path,
        default=DEFAULT_CAPS_PATH,
        help=f"Path to PS5 Vulkan capabilities JSON (default: {DEFAULT_CAPS_PATH}).",
    )
    parser.add_argument(
        "--check-caps",
        action="store_true",
        help="Validate docs/ps5_vk_caps.json, print base & effective PS5 xlate_id, and check dotnet.",
    )
    parser.add_argument(
        "--build-xlate",
        action="store_true",
        help="Build host dkb_xlate via dkb-pc-recomp/tools/build_xlate.py.",
    )
    parser.add_argument(
        "--prepare-dir",
        type=Path,
        default=None,
        help="Run dkb-pc-recomp/tools/prepare_shaders.py for this PC build directory with PS5 caps env.",
    )
    parser.add_argument(
        "--romfs",
        type=Path,
        default=None,
        help="Optional RomFS directory passed through to prepare_shaders.py.",
    )
    parser.add_argument(
        "--exefs",
        type=Path,
        default=None,
        help="Optional ExeFS directory passed through to prepare_shaders.py.",
    )
    parser.add_argument(
        "--no-run",
        action="store_true",
        help="Pass --no-run to prepare_shaders.py (emit seed files only).",
    )
    parser.add_argument(
        "--pack-dir",
        type=Path,
        default=None,
        help="Pack a loose shader-cache directory into TKSPACK1 shader-cache.pack + dkb_xlate.id.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory for --build-xlate or --pack-dir.",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="Keep loose files when packing with --pack-dir.",
    )
    parser.add_argument(
        "--defined-float-minmax",
        action="store_true",
        help="Use upstream --defined-float-minmax patch set when computing identity / building xlate.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    caps = load_ps5_caps(args.caps)
    did_action = False

    if args.check_caps or (not args.build_xlate and args.prepare_dir is None and args.pack_dir is None):
        did_action = True
        base_id = base_xlate_identity(defined_float_minmax=args.defined_float_minmax)
        effective_id = compute_ps5_xlate_id(
            caps,
            base_xlate_id=base_id,
            defined_float_minmax=args.defined_float_minmax,
        )
        summary = {
            "caps_path": str(args.caps),
            "title_id": caps.get("title_id", "PPSA99200"),
            "gpu": caps.get("gpu", "PlayStation 5 GPU (RADV NAVI21)"),
            "vk_caps": caps["vk_caps"],
            "base_xlate_id": base_id,
            "effective_ps5_xlate_id": effective_id,
            "host_env": ps5_host_caps_env(caps),
            "dotnet": detect_dotnet(),
        }
        print(json.dumps(summary, indent=2))

    if args.build_xlate:
        did_action = True
        rc = run_build_xlate(args.out_dir, defined_float_minmax=args.defined_float_minmax)
        if rc != 0:
            return rc

    if args.prepare_dir is not None:
        did_action = True
        rc = run_prepare_shaders(
            args.prepare_dir,
            caps=caps,
            romfs=args.romfs,
            exefs=args.exefs,
            no_run=args.no_run,
        )
        if rc != 0:
            return rc

    if args.pack_dir is not None:
        did_action = True
        manifest = pack_ps5_shader_cache(
            cache_dir=args.pack_dir,
            out_dir=args.out_dir,
            keep=args.keep,
            caps=caps,
            defined_float_minmax=args.defined_float_minmax,
        )
        print(json.dumps(manifest, indent=2))

    return 0 if did_action else 1


if __name__ == "__main__":
    raise SystemExit(main())
