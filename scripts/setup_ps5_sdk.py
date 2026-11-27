#!/usr/bin/env python3
"""Stage and verify a local precompiled PS5 SDK under third_party/ps5-sdk/."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEST = PROJECT_ROOT / "third_party" / "ps5-sdk"

REQUIRED_SDK_FILES: tuple[str, ...] = (
    "tools/bin/clang",
    "tools/bin/ld.lld",
    "tools/bin/llvm-nm",
    "tools/bin/ps5-native-tool",
    "kit/kit.json",
    "kit/lib/libvulkan_radeon.ps5.a",
    "kit/lib/stubs/libSceAgc.so",
    "kit/lib/stubs/libSceAgcDriver.so",
    "kit/link/exported.txt",
    "kit/link/native/ps5-pie.ld",
    "kit/link/native/app-symbols.map",
    "kit/link/radv-platform-local.map",
    "kit/title/sce_module/libc.prx",
    "kit/sdk/target/lib/libps5platform.a",
    "kit/obj/app_crt.o",
)

_TOOL_PROBES: tuple[tuple[str, tuple[str, ...], tuple[int, ...]], ...] = (
    ("clang", ("--version",), (0,)),
    ("ld.lld", ("--version",), (0,)),
    ("llvm-nm", ("--version",), (0,)),
    ("ps5-native-tool", ("--help",), (0, 2)),
)


def resolve_sdk_source(sdk_src: Path | None, dest: Path = DEFAULT_DEST) -> Path:
    """Resolve the PS5 SDK source directory from CLI arg, DKB_PS5_SDK_SRC, or *dest*."""
    if sdk_src is not None:
        return sdk_src.expanduser()

    env_src = os.environ.get("DKB_PS5_SDK_SRC", "").strip()
    if env_src:
        return Path(env_src).expanduser()

    if (dest / "kit" / "kit.json").is_file():
        return dest

    raise ValueError(
        "PS5 SDK source not specified. Pass --sdk-src or set DKB_PS5_SDK_SRC."
    )


def verify_ps5_sdk(sdk_root: Path) -> dict[str, str]:
    """Validate required SDK files, kit.json metadata, and executable toolchain binaries."""
    if not sdk_root.exists():
        raise FileNotFoundError(f"PS5 SDK root does not exist: {sdk_root}")

    for rel in REQUIRED_SDK_FILES:
        candidate = sdk_root / rel
        if not candidate.exists():
            raise FileNotFoundError(f"Missing required PS5 SDK file: {candidate}")

    kit_json_path = sdk_root / "kit" / "kit.json"
    try:
        kit_data = json.loads(kit_json_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid kit.json at {kit_json_path}: {exc}") from exc

    if not isinstance(kit_data, dict) or "target_flags" not in kit_data or "link" not in kit_data:
        raise ValueError(f"kit.json at {kit_json_path} must contain 'target_flags' and 'link'")

    tool_outputs: dict[str, str] = {}
    for tool_name, args, allowed_rcs in _TOOL_PROBES:
        tool_path = sdk_root / "tools" / "bin" / tool_name
        proc = subprocess.run(
            [str(tool_path), *args],
            capture_output=True,
            text=True,
            check=False,
        )
        output = "\n".join(part.strip() for part in (proc.stdout, proc.stderr) if part.strip())
        if proc.returncode not in allowed_rcs or not output:
            raise RuntimeError(
                f"PS5 SDK tool {tool_name} failed (rc={proc.returncode}): {output or '<no output>'}"
            )
        tool_outputs[tool_name] = output

    return tool_outputs


def _remove_dest(dest: Path) -> None:
    if dest.is_symlink() or dest.is_file():
        dest.unlink(missing_ok=True)
    elif dest.is_dir():
        shutil.rmtree(dest)


def _stage_and_verify(
    src: Path,
    dest: Path = DEFAULT_DEST,
    mode: str = "symlink",
    force: bool = False,
) -> tuple[Path, dict[str, str]]:
    """Stage the PS5 SDK at *dest* via symlink or copy and return *(dest, tool_outputs)*."""
    if mode not in ("symlink", "copy"):
        raise ValueError(f"Unsupported staging mode: {mode!r} (expected 'symlink' or 'copy')")

    if not src.is_dir():
        raise FileNotFoundError(f"PS5 SDK source directory not found: {src}")

    src_info = verify_ps5_sdk(src)

    already_exists = dest.exists() or dest.is_symlink()
    if already_exists:
        if force:
            _remove_dest(dest)
        elif src.resolve() == dest.resolve() and not dest.is_symlink():
            return dest, src_info
        elif mode == "symlink" and dest.is_symlink() and dest.resolve() == src.resolve():
            return dest, src_info
        elif mode == "copy" and not dest.is_symlink() and (dest / "kit" / "kit.json").is_file():
            return dest, verify_ps5_sdk(dest)
        else:
            raise FileExistsError(
                f"PS5 SDK destination already exists at {dest}; pass --force to replace"
            )

    dest.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        if mode == "symlink":
            dest.symlink_to(src.resolve(), target_is_directory=True)
            created = True
            info = verify_ps5_sdk(dest)
        else:
            shutil.copytree(src, dest, symlinks=True)
            created = True
            info = verify_ps5_sdk(dest)
    except Exception:
        if created:
            _remove_dest(dest)
        raise

    return dest, info


def stage_ps5_sdk(
    src: Path,
    dest: Path = DEFAULT_DEST,
    mode: str = "symlink",
    force: bool = False,
) -> Path:
    """Stage the PS5 SDK at *dest* via symlink or copy, then verify its contents."""
    staged, _ = _stage_and_verify(src, dest=dest, mode=mode, force=force)
    return staged


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Stage and verify a local precompiled PS5 SDK under third_party/ps5-sdk/."
    )
    parser.add_argument(
        "--sdk-src",
        type=Path,
        default=None,
        help="Path to the local precompiled PS5 SDK root (or set DKB_PS5_SDK_SRC).",
    )
    parser.add_argument(
        "--dest",
        type=Path,
        default=DEFAULT_DEST,
        help=f"Destination directory inside the repo (default: {DEFAULT_DEST}).",
    )
    parser.add_argument(
        "--copy",
        action="store_true",
        help="Copy the SDK tree into --dest instead of creating a symlink.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace an existing staged SDK at --dest.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    src = resolve_sdk_source(args.sdk_src, args.dest)
    mode = "copy" if args.copy else "symlink"
    staged, info = _stage_and_verify(src, dest=args.dest, mode=mode, force=args.force)

    for tool_name, output in info.items():
        lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
        summary = lines[1] if len(lines) > 1 and lines[0].rstrip(":") == "usage" else lines[0]
        print(f"  {tool_name}: {summary}")
    print(f"[ok] PS5 SDK ready at {staged}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
