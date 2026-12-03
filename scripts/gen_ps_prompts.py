#!/usr/bin/env python3
# dkb-ps5-recomp — Generate PlayStation button prompt RomFS overlays (romfs-patches-ps{,-nintendo}/).
# SPDX-License-Identifier: GPL-3.0-or-later
"""Wrapper around ../dkb-pc-recomp/tools/dkb_ps_prompts.py for PS5 RomFS prompt overlays."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_upstream_root() -> Path:
    env_upstream = os.environ.get("DKB_UPSTREAM_SRC", "").strip()
    if env_upstream:
        return Path(env_upstream).expanduser().resolve()
    vendored = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
    if vendored.is_dir():
        return vendored
    return PROJECT_ROOT.parent / "dkb-pc-recomp"


UPSTREAM_ROOT = _resolve_upstream_root()
UPSTREAM_TOOLS = UPSTREAM_ROOT / "tools"
UPSTREAM_PS_PROMPTS = UPSTREAM_TOOLS / "dkb_ps_prompts.py"

LAYOUT_MAP: dict[str, str] = {
    "western": "xbox",
    "nintendo": "nintendo",
}
LAYOUT_DIR_NAME: dict[str, str] = {
    "western": "romfs-patches-ps",
    "nintendo": "romfs-patches-ps-nintendo",
}
DEFAULT_OUT_DIR = PROJECT_ROOT / "build" / LAYOUT_DIR_NAME["western"]
FONT_ARCHIVE_RE = re.compile(r"^Font(_\w+)?\.Nin_Ounce_NVN2\.bfarc\.zs$")


def default_out_dir_for_layout(layout: str = "western", build_root: Path | None = None) -> Path:
    """Return upstream-compatible RomFS overlay directory for *layout* (romfs.c:500-525)."""
    if layout not in LAYOUT_DIR_NAME:
        raise ValueError(f"Unsupported --layout {layout!r}; expected one of {tuple(LAYOUT_DIR_NAME)}")
    if build_root is not None:
        root = build_root
    elif os.environ.get("DKB_APPIMAGE_ROOT", "").strip():
        root = Path.cwd() / "build"
    else:
        root = PROJECT_ROOT / "build"
    return root / LAYOUT_DIR_NAME[layout]


def resolve_upstream_tool(tools_dir: Path = UPSTREAM_TOOLS) -> Path:
    """Resolve and validate ../dkb-pc-recomp/tools/dkb_ps_prompts.py."""
    tool = (tools_dir / "dkb_ps_prompts.py").resolve()
    if not tool.is_file():
        raise FileNotFoundError(f"Missing upstream PlayStation prompt tool: {tool}")
    return tool


def map_layout(layout: str) -> str:
    """Map PS5 wrapper layout ('western'|'nintendo') to upstream dkb_ps_prompts.py layout."""
    if layout not in LAYOUT_MAP:
        raise ValueError(f"Unsupported --layout {layout!r}; expected one of {tuple(LAYOUT_MAP)}")
    return LAYOUT_MAP[layout]


def _import_upstream_prompts(tools_dir: Path = UPSTREAM_TOOLS):
    resolve_upstream_tool(tools_dir)
    tools_str = str(tools_dir.resolve())
    if tools_str not in sys.path:
        sys.path.insert(0, tools_str)
    prev_dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        import dkb_ps_prompts  # noqa: PLC0415
    finally:
        sys.dont_write_bytecode = prev_dont_write
    return dkb_ps_prompts


def resolve_romfs_source(romfs_dir: Path) -> tuple[str, Path, list[Path]]:
    """Resolve *romfs_dir* as ('indexed'|'loose', root_path, font_archives)."""
    resolved = romfs_dir.resolve()
    if not resolved.is_dir():
        raise FileNotFoundError(f"RomFS directory not found: {resolved}")

    if (resolved / "index.json").is_file():
        index = json.loads((resolved / "index.json").read_text(encoding="utf-8"))
        archives = [
            resolved / row["path"]
            for row in index.get("files", [])
            if FONT_ARCHIVE_RE.fullmatch(Path(row["path"]).name)
            and Path(row["path"]).parent.as_posix() == "Font"
        ]
        if not archives:
            raise FileNotFoundError(
                f"No Font/Font*.Nin_Ounce_NVN2.bfarc.zs entries in {resolved / 'index.json'}"
            )
        return "indexed", resolved, sorted(archives)

    for candidate in (
        resolved,
        resolved / "romfs",
        resolved / "updates" / "458752" / "romfs",
        resolved / "base" / "romfs",
    ):
        font_dir = candidate / "Font"
        if font_dir.is_dir():
            archives = sorted(
                p for p in font_dir.iterdir()
                if p.is_file() and FONT_ARCHIVE_RE.fullmatch(p.name)
            )
            if archives:
                return "loose", candidate, archives

    raise FileNotFoundError(
        f"No index.json or Font/Font*.Nin_Ounce_NVN2.bfarc.zs archives found under {resolved}"
    )


def build_upstream_cmd(
    tool_path: Path,
    romfs_dir: Path,
    out_dir: Path,
    layout: str,
) -> list[str]:
    """Construct the equivalent upstream CLI invocation for logging and dry-run display."""
    upstream_layout = map_layout(layout)
    return [
        sys.executable,
        str(tool_path),
        "--romfs",
        str(romfs_dir),
        "--out",
        str(out_dir),
        "--layout",
        upstream_layout,
    ]


def check_environment(
    romfs_dir: Path | None = None,
    layout: str = "western",
    tools_dir: Path = UPSTREAM_TOOLS,
) -> dict[str, Any]:
    """Verify upstream tool resolution, zstd availability, layout mapping, and optional RomFS."""
    tool_path = resolve_upstream_tool(tools_dir)
    upstream_layout = map_layout(layout)
    mod = _import_upstream_prompts(tools_dir)
    # Probe zstd roundtrip without writing anything to disk.
    sample = b"dkb-ps5-recomp-zstd-check"
    if mod.zstd_decompress(mod.zstd_compress(sample)) != sample:
        raise RuntimeError("zstd round-trip check failed")

    info: dict[str, Any] = {
        "upstream_tool": str(tool_path),
        "layout": layout,
        "upstream_layout": upstream_layout,
        "zstd": "ok",
    }
    if romfs_dir is not None:
        kind, root, archives = resolve_romfs_source(romfs_dir)
        info["romfs_kind"] = kind
        info["romfs_root"] = str(root)
        info["font_archives"] = [p.name for p in archives]
    return info


def _build_loose_index(loose_root: Path, archives: list[Path], staging_dir: Path) -> Path:
    entries: list[dict[str, Any]] = []
    offset = 0
    candidate_paths = list(archives)
    for zsdic in sorted(loose_root.rglob("*zsdic.pack.zs")):
        if zsdic.is_file():
            candidate_paths.append(zsdic)

    for file_path in candidate_paths:
        rel = file_path.relative_to(loose_root).as_posix()
        data = file_path.read_bytes()
        entries.append(
            {
                "path": rel,
                "offset": offset,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
        offset += len(data)

    manifest = {
        "status": "pass",
        "loose": str(loose_root),
        "romfs_size": offset,
        "files": entries,
    }
    (staging_dir / "index.json").write_text(json.dumps(manifest), encoding="utf-8")
    return staging_dir


def generate_ps_prompts(
    romfs_dir: Path,
    out_dir: Path | None = None,
    layout: str = "western",
    *,
    dry_run: bool = False,
    tools_dir: Path = UPSTREAM_TOOLS,
) -> dict[str, Any]:
    """Generate PlayStation prompt overlay into *out_dir* (or report plan on *dry_run*)."""
    tool_path = resolve_upstream_tool(tools_dir)
    upstream_layout = map_layout(layout)
    resolved_out = (out_dir if out_dir is not None else default_out_dir_for_layout(layout)).resolve()
    kind, resolved_root, archives = resolve_romfs_source(romfs_dir)
    cmd = build_upstream_cmd(tool_path, resolved_root, resolved_out, layout)

    summary = {
        "upstream_tool": str(tool_path),
        "romfs_kind": kind,
        "romfs_root": str(resolved_root),
        "out_dir": str(resolved_out),
        "layout": layout,
        "upstream_layout": upstream_layout,
        "font_archives": [p.name for p in archives],
        "upstream_cmd": cmd,
    }
    if dry_run:
        return summary

    mod = _import_upstream_prompts(tools_dir)
    if kind == "indexed":
        mod.generate(resolved_root, resolved_out, upstream_layout)
    else:
        with tempfile.TemporaryDirectory(prefix="dkb_ps_prompts_") as tmp:
            staged = _build_loose_index(resolved_root, archives, Path(tmp))
            mod.generate(staged, resolved_out, upstream_layout)
    return summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate PlayStation button prompt RomFS overlays (romfs-patches-ps/ or romfs-patches-ps-nintendo/)."
    )
    parser.add_argument(
        "--romfs-dir",
        type=Path,
        default=None,
        help="Path to RomFS directory (indexed or loose) or game dump root.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output overlay directory (default: build/romfs-patches-ps for western, build/romfs-patches-ps-nintendo for nintendo).",
    )
    parser.add_argument(
        "--layout",
        choices=tuple(LAYOUT_MAP),
        default="western",
        help="Face button layout: western (Cross=A/South -> romfs-patches-ps) or nintendo (Circle=A/East -> romfs-patches-ps-nintendo). Default: western.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify ../dkb-pc-recomp/tools/dkb_ps_prompts.py resolution, zstd, and optional --romfs-dir.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate inputs and print generation plan without writing output files.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.check:
            info = check_environment(romfs_dir=args.romfs_dir, layout=args.layout)
            print(
                f"[ok] gen_ps_prompts check passed: tool={info['upstream_tool']} "
                f"layout={info['layout']}->{info['upstream_layout']} zstd={info['zstd']}"
            )
            return 0

        if args.romfs_dir is None:
            print("ERROR: --romfs-dir is required unless --check is specified", file=sys.stderr)
            return 2

        out_dir = args.out_dir if args.out_dir is not None else default_out_dir_for_layout(args.layout)
        result = generate_ps_prompts(
            romfs_dir=args.romfs_dir,
            out_dir=out_dir,
            layout=args.layout,
            dry_run=args.dry_run,
        )
        if args.dry_run:
            print(
                f"[dry-run] tool={result['upstream_tool']} "
                f"layout={result['layout']}->{result['upstream_layout']} "
                f"romfs={result['romfs_root']} ({result['romfs_kind']}, {len(result['font_archives'])} archives) "
                f"out={result['out_dir']}"
            )
        else:
            print(
                f"[ok] generated PlayStation prompts ({result['layout']}->{result['upstream_layout']}, "
                f"{len(result['font_archives'])} archives) -> {result['out_dir']}"
            )
        return 0
    except (FileNotFoundError, ValueError, RuntimeError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
