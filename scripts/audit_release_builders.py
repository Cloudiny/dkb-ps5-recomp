#!/usr/bin/env python3
# dkb-ps5-recomp — Zero-Drift packaged builder parity verifier.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Audit packaged Linux AppImage and Windows x64 ZIP against the live Git repo."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

DEFAULT_SHARE_SUBPATH = "dkb-ps5-recomp"
DEFAULT_ZIP_PREFIX = "PS5DkbBuilder/project/"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _audit_tree(repo_root: Path, staged_root: Path, rel_paths: list[str], label: str) -> list[str]:
    errors: list[str] = []
    for rel in rel_paths:
        src = repo_root / rel
        dst = staged_root / rel
        if not src.is_file():
            continue
        if not dst.is_file():
            errors.append(f"[{label}] MISSING staged file: {rel}")
            continue
        if _sha256(src.read_bytes()) != _sha256(dst.read_bytes()):
            errors.append(f"[{label}] DRIFT mismatch vs repo HEAD: {rel}")
    stale = list(staged_root.rglob("eboot.bin"))
    for s in stale:
        errors.append(f"[{label}] Forbidden prebuilt binary inside package: {s.relative_to(staged_root)}")
    return errors


def _audit_zip(repo_root: Path, zip_path: Path, rel_paths: list[str], prefix: str) -> list[str]:
    errors: list[str] = []
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        for rel in rel_paths:
            src = repo_root / rel
            if not src.is_file():
                continue
            zname = f"{prefix}{rel}"
            if zname not in names:
                errors.append(f"[win-zip] MISSING staged file: {zname}")
                continue
            if _sha256(src.read_bytes()) != _sha256(zf.read(zname)):
                errors.append(f"[win-zip] DRIFT mismatch vs repo HEAD: {zname}")
        for n in names:
            if n.endswith("/eboot.bin") or n == "eboot.bin":
                errors.append(f"[win-zip] Forbidden prebuilt binary inside ZIP: {n}")
    return errors


def _detect_appimage_staged_dir(share_dir: Path, explicit_subpath: str | None) -> tuple[Path, str | None]:
    if explicit_subpath:
        return share_dir / explicit_subpath, None
    default_dir = share_dir / DEFAULT_SHARE_SUBPATH
    if default_dir.is_dir():
        return default_dir, None
    cands = [
        d
        for d in sorted(share_dir.iterdir())
        if d.is_dir() and ((d / "builder" / "__init__.py").is_file() or (d / "port_config.json").is_file())
    ]
    if cands:
        return cands[0], None
    return share_dir, f"[appimage] Could not locate usr/share/{DEFAULT_SHARE_SUBPATH} or builder/__init__.py"


def _detect_zip_prefix(zip_path: Path, explicit_prefix: str | None) -> str:
    if explicit_prefix is not None:
        return explicit_prefix
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        if any(n.startswith(DEFAULT_ZIP_PREFIX) for n in names):
            return DEFAULT_ZIP_PREFIX
        for marker in ("builder/__init__.py", "port_config.json"):
            cands = [n[: -len(marker)] for n in names if n.endswith(f"/{marker}")]
            if cands:
                return cands[0]
    return DEFAULT_ZIP_PREFIX


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify Zero-Drift source parity in packaged PS5DkbBuilder releases.")
    ap.add_argument("--repo", type=Path, default=Path.cwd())
    ap.add_argument("--appimage", type=Path, default=None)
    ap.add_argument("--win-zip", type=Path, default=None)
    ap.add_argument(
        "--share-subpath",
        default=None,
        help=f"Subdir under AppImage squashfs-root/usr/share/ (default: {DEFAULT_SHARE_SUBPATH})",
    )
    ap.add_argument(
        "--zip-prefix",
        default=None,
        help=f"Prefix inside Windows ZIP (default: {DEFAULT_ZIP_PREFIX})",
    )
    args = ap.parse_args(argv)

    repo = args.repo.resolve()
    rel_paths = [
        p.relative_to(repo).as_posix()
        for pat in ("builder/*.py", "scripts/*.py", "ps5/*.c", "ps5/*.cpp", "ps5/*.h", "ps5/*.txt", "port_config.json")
        for p in sorted(repo.glob(pat))
        if p.is_file()
    ]
    cfg_path = repo / "port_config.json"
    if cfg_path.is_file():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        if cfg.get("has_gui") is False or cfg.get("headless") is True:
            rel_paths = [p for p in rel_paths if p != "builder/gui.py"]
    errors: list[str] = []

    if args.appimage:
        with tempfile.TemporaryDirectory(prefix="audit_appimage_") as td:
            subprocess.run(
                [str(args.appimage.resolve()), "--appimage-extract"],
                cwd=td,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            share_dir = Path(td) / "squashfs-root" / "usr" / "share"
            staged, err = _detect_appimage_staged_dir(share_dir, args.share_subpath)
            if err:
                errors.append(err)
            errors.extend(_audit_tree(repo, staged, rel_paths, "appimage"))

    if args.win_zip:
        prefix = _detect_zip_prefix(args.win_zip, args.zip_prefix)
        errors.extend(_audit_zip(repo, args.win_zip, rel_paths, prefix))

    if errors:
        print("ZERO-DRIFT AUDIT FAILED:", file=sys.stderr)
        for e in errors:
            print("  -", e, file=sys.stderr)
        return 1
    print(f"[OK] Zero-Drift audit passed ({len(rel_paths)} files verified across packaged builders).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
