# dkb-ps5-recomp — Phase 4 tests for PS5DkbBuilder Linux AppImage packager.
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import hashlib
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"

for _p in (PROJECT_ROOT, SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from test_naming_hygiene import (  # noqa: E402
    FORBIDDEN_DIRS,
    FORBIDDEN_EXTENSIONS,
    FORBIDDEN_KEY_FILENAMES,
    LEGACY_PATTERN,
)


def _read_png_dimensions(png_path: Path) -> tuple[int, int]:
    data = png_path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{png_path.name} missing PNG magic header"
    ihdr_len, ihdr_tag = struct.unpack(">I4s", data[8:16])
    assert ihdr_tag == b"IHDR" and ihdr_len == 13
    return struct.unpack(">II", data[16:24])


def _is_forbidden_artifact_path(rel_posix: str) -> bool:
    parts = [p.lower() for p in Path(rel_posix).parts]
    if any(d in parts[:-1] for d in FORBIDDEN_DIRS):
        return True
    if any(p in FORBIDDEN_DIRS for p in parts):
        return True
    name_lower = Path(rel_posix).name.lower()
    if name_lower in FORBIDDEN_KEY_FILENAMES:
        return True
    if name_lower in {"eboot.bin", "romfs-index.bin", "aoc-index.bin"}:
        return True
    if any(name_lower.endswith(ext) for ext in (*FORBIDDEN_EXTENSIONS, ".bfarc.zs")):
        return True
    return False


def test_stage_appdir_hygiene_and_desktop(tmp_path: Path) -> None:
    import make_appimage

    appdir = make_appimage.stage_appdir(tmp_path / "AppDir", bundle_sdk=False)
    assert appdir.is_dir()

    apprun = appdir / "AppRun"
    assert apprun.is_file()
    assert os.access(apprun, os.X_OK), "AppRun must be executable"
    apprun_text = apprun.read_text(encoding="utf-8")
    assert "DKB_APPIMAGE_ROOT" in apprun_text
    assert "builder.cli" in apprun_text
    assert "builder.gui" in apprun_text

    desktop = appdir / "PS5DkbBuilder.desktop"
    assert desktop.is_file()
    desktop_text = desktop.read_text(encoding="utf-8")
    assert "[Desktop Entry]" in desktop_text
    assert "Name=PS5DkbBuilder" in desktop_text
    assert "Icon=PS5DkbBuilder" in desktop_text
    assert "Exec=AppRun" in desktop_text

    icon = appdir / "PS5DkbBuilder.png"
    assert icon.is_file()
    assert _read_png_dimensions(icon) == (512, 512)

    share_root = appdir / "usr" / "share" / "dkb-ps5-recomp"
    for expected in (
        share_root / "builder" / "__init__.py",
        share_root / "builder" / "cli.py",
        share_root / "builder" / "gui.py",
        share_root / "builder" / "artwork.py",
        share_root / "builder" / "ftp_deploy.py",
        share_root / "scripts" / "build_dkb_ps5.py",
        share_root / "scripts" / "prepare_ps5_shaders.py",
        share_root / "ps5" / "dkb_platform_ps5.c",
        share_root / "docs" / "ps5_vk_caps.json",
        share_root / "LICENSE",
        share_root / "README.md",
    ):
        assert expected.is_file(), f"Missing staged file in AppDir: {expected}"

    assert not (share_root / "third_party" / "ps5-sdk").exists()

    for root, dirs, files in os.walk(appdir):
        assert "__pycache__" not in dirs, f"__pycache__ leaked into AppDir: {root}"
        for fname in files:
            assert not fname.endswith(".pyc"), f".pyc leaked into AppDir: {fname}"
            fpath = Path(root) / fname
            rel = fpath.relative_to(appdir).as_posix()
            assert not _is_forbidden_artifact_path(rel), f"Forbidden game/key artifact in AppDir: {rel}"
            try:
                text = fpath.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            match = LEGACY_PATTERN.search(text)
            assert match is None, f"Legacy token '{match.group(0)}' found in staged AppDir file {rel}"


def test_assert_appdir_clean_rejects_forbidden_artifacts(tmp_path: Path) -> None:
    import make_appimage

    appdir = make_appimage.stage_appdir(tmp_path / "AppDir", bundle_sdk=False)
    for rel in (
        "usr/share/dkb-ps5-recomp/prod.keys",
        "usr/share/dkb-ps5-recomp/romfs/test.bin",
        "usr/share/dkb-ps5-recomp/Font.Nin_Ounce_NVN2.bfarc.zs",
        "usr/share/dkb-ps5-recomp/eboot.bin",
    ):
        bad = appdir / rel
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_bytes(b"BAD")
        with pytest.raises(RuntimeError):
            make_appimage.assert_appdir_clean(appdir)
        bad.unlink()
        if bad.parent.name == "romfs":
            bad.parent.rmdir()


def test_apprun_cli_check_and_layout(tmp_path: Path) -> None:
    import make_appimage

    appdir = make_appimage.stage_appdir(tmp_path / "AppDir", bundle_sdk=False)
    apprun = appdir / "AppRun"

    res_check = subprocess.run(
        [str(apprun), "--check"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_check.returncode == 0, (
        f"AppRun --check failed (rc={res_check.returncode}):\n"
        f"stdout:\n{res_check.stdout}\nstderr:\n{res_check.stderr}"
    )
    assert "PPSA99200" in res_check.stdout
    assert "ps5_vk_caps.json" in res_check.stdout

    res_layout = subprocess.run(
        [str(apprun), "--show-layout"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_layout.returncode == 0, res_layout.stderr
    assert "PPSA99200" in res_layout.stdout
    assert "/data/dkb-ps5/" in res_layout.stdout


def test_built_appimage_self_check_and_squashfs_hygiene() -> None:
    import make_appimage

    appimage = PROJECT_ROOT / "out" / make_appimage.DEFAULT_APPIMAGE_NAME
    if not appimage.is_file():
        pytest.skip(f"AppImage not built yet at {appimage}")

    sha_file = Path(f"{appimage}.sha256")
    assert sha_file.is_file(), f"Missing SHA-256 sidecar: {sha_file}"
    expected_sha = sha_file.read_text(encoding="utf-8").strip().split()[0]
    assert re.fullmatch(r"[0-9a-f]{64}", expected_sha), f"Invalid sha256 sidecar: {expected_sha!r}"
    actual_sha = hashlib.sha256(appimage.read_bytes()).hexdigest()
    assert actual_sha == expected_sha, f"SHA-256 mismatch: {actual_sha} != {expected_sha}"

    entries = make_appimage.list_appimage_squashfs(appimage)
    assert entries, "unsquashfs -l returned empty listing"
    for entry in entries:
        assert not _is_forbidden_artifact_path(entry), f"Forbidden file inside AppImage SquashFS: {entry}"

    res_layout = subprocess.run(
        [str(appimage), "--appimage-extract-and-run", "--show-layout"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_layout.returncode == 0, (
        f"AppImage --show-layout failed (rc={res_layout.returncode}):\n"
        f"stdout:\n{res_layout.stdout}\nstderr:\n{res_layout.stderr}"
    )
    assert "PPSA99200" in res_layout.stdout
    assert "/data/dkb-ps5/" in res_layout.stdout

    res_check = subprocess.run(
        [str(appimage), "--appimage-extract-and-run", "--check"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_check.returncode == 0, (
        f"AppImage --check failed (rc={res_check.returncode}):\n"
        f"stdout:\n{res_check.stdout}\nstderr:\n{res_check.stderr}"
    )
    assert "PPSA99200" in res_check.stdout
    assert "ps5_vk_caps.json" in res_check.stdout
