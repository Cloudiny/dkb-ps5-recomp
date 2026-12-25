# dkb-ps5-recomp — Phase 4 tests for PS5DkbBuilder Linux AppImage packager.
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import hashlib
import json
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
    assert "PYTHONDONTWRITEBYTECODE=1" in apprun_text
    assert "builder.cli" in apprun_text
    assert "builder.gui" not in apprun_text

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
        share_root / "builder" / "artwork.py",
        share_root / "builder" / "ftp_deploy.py",
        share_root / "scripts" / "build_dkb_ps5.py",
        share_root / "scripts" / "prepare_ps5_shaders.py",
        share_root / "ps5" / "dkb_platform_ps5.c",
        share_root / "port_config.json",
        share_root / "docs" / "ps5_vk_caps.json",
        share_root / "LICENSE",
        share_root / "README.md",
    ):
        assert expected.is_file(), f"Missing staged file in AppDir: {expected}"

    assert not (share_root / "builder" / "gui.py").exists(), "Headless AppDir must omit builder/gui.py"
    cfg = json.loads((share_root / "port_config.json").read_text(encoding="utf-8"))
    assert cfg["has_gui"] is False
    assert cfg["headless"] is True
    assert cfg["supports_framegen"] is False
    assert cfg["default_res"] == "3840x2160"
    assert cfg["default_upscaler"] == "fsr3"
    assert cfg["default_render_res"] == "2560x1440"
    assert cfg["default_fps_cap"] == 60
    assert cfg["default_framegen"] == "off"
    assert cfg["default_fps_hud"] is True
    assert cfg["default_hud_pos"] == "top_center"
    assert cfg["title_id"] == "PPSA99200"
    assert cfg["source_platform"] == "SW2"

    assert not (share_root / "third_party" / "ps5-sdk").exists()

    for root, dirs, files in os.walk(appdir):
        assert "__pycache__" not in dirs, f"__pycache__ leaked into AppDir: {root}"
        for fname in files:
            assert not fname.endswith(".pyc"), f".pyc leaked into AppDir: {fname}"
            fpath = Path(root) / fname
            rel = fpath.relative_to(appdir).as_posix()
            assert not _is_forbidden_artifact_path(rel), f"Forbidden game/key artifact in AppDir: {rel}"
            if rel.startswith("usr/share/dkb-ps5-recomp/third_party/dkb-pc-recomp/"):
                continue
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

    res_gui_help = subprocess.run(
        [str(apprun), "--gui", "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_gui_help.returncode == 0, res_gui_help.stderr
    assert "GUI" in res_gui_help.stdout or "--lang" in res_gui_help.stdout

    # AppDir must remain 100% free of __pycache__ / .pyc after running AppRun.
    make_appimage.assert_appdir_clean(appdir)


def test_appdir_and_squashfs_reject_bytecode_and_missing_bundle_sdk(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import make_appimage

    appdir = make_appimage.stage_appdir(tmp_path / "AppDir", bundle_sdk=False)

    for rel in (
        "usr/share/dkb-ps5-recomp/builder/__pycache__/cli.cpython-314.pyc",
        "usr/share/dkb-ps5-recomp/builder/stale.pyo",
    ):
        bad = appdir / rel
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_bytes(b"PYC")
        with pytest.raises(RuntimeError):
            make_appimage.assert_appdir_clean(appdir)
        bad.unlink()
        if bad.parent.name == "__pycache__":
            bad.parent.rmdir()

    for bad_entry in (
        "usr/share/dkb-ps5-recomp/builder/__pycache__",
        "usr/share/dkb-ps5-recomp/builder/cli.pyc",
        "usr/share/dkb-ps5-recomp/builder/cli.pyo",
    ):
        monkeypatch.setattr(make_appimage, "list_appimage_squashfs", lambda _p, e=bad_entry: [e])
        with pytest.raises(RuntimeError, match="SquashFS hygiene violation"):
            make_appimage._assert_squashfs_clean(tmp_path / "dummy.AppImage")

    fake_root = tmp_path / "fake_root"
    for d in ("builder", "scripts", "ps5", "docs"):
        (fake_root / d).mkdir(parents=True)
    (fake_root / "docs" / "ps5_vk_caps.json").write_text("{}", encoding="utf-8")
    (fake_root / "LICENSE").write_text("GPL-3.0-or-later\n", encoding="utf-8")
    (fake_root / "README.md").write_text("README\n", encoding="utf-8")
    monkeypatch.setattr(make_appimage, "PROJECT_ROOT", fake_root)
    with pytest.raises(FileNotFoundError, match="third_party/ps5-sdk"):
        make_appimage.stage_appdir(tmp_path / "AppDirMissingSdk", bundle_sdk=True)


def test_builder_cli_appimage_mode_purity_cwd_anchoring_and_env_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from builder import cli as builder_cli

    # format_check_report must be pure and rely on info["headers_bundled"], not HEADERS_DIR.exists().
    monkeypatch.setattr(builder_cli, "HEADERS_DIR", tmp_path / "nonexistent-headers")
    info_bundled_missing = {
        "appimage_mode": True,
        "sdk_dir": "/missing/sdk",
        "sdk_ok": False,
        "headers_bundled": True,
        "headers_ok": False,
        "upstream_root": "/missing/upstream",
        "upstream_ok": False,
        "caps_ok": True,
        "caps_summary": "RADV NAVI21",
        "runtime_ok": False,
        "runtime_size": 0,
        "xlate_ok": False,
        "xlate_size": 0,
        "eboot_ok": False,
        "eboot_size": 0,
        "dotnet_ok": False,
        "dotnet_version": "",
        "pyqt6_ok": False,
    }
    _, rc_bad = builder_cli.format_check_report(info_bundled_missing, lang="en")
    assert rc_bad == 1

    info_not_bundled = dict(info_bundled_missing, headers_bundled=False)
    _, rc_ok = builder_cli.format_check_report(info_not_bundled, lang="en")
    assert rc_ok == 0

    # AppImage mode anchors default --title-dir, --prompts-dir, --shaders-dir to Path.cwd().
    monkeypatch.setenv("DKB_APPIMAGE_ROOT", str(tmp_path / "readonly-share"))
    monkeypatch.chdir(tmp_path)
    assert builder_cli.default_title_dir() == tmp_path / "out" / "PPSA99200-vulkan"
    assert builder_cli.default_cli_prompts_dir("western") == tmp_path / "build" / "romfs-patches-ps"
    assert builder_cli.default_cli_prompts_dir("nintendo") == tmp_path / "build" / "romfs-patches-ps-nintendo"
    assert builder_cli.default_shaders_dir() == tmp_path / "build" / "shader-cache"

    # Launching the AppImage while inside an `out/` directory must never produce .../out/out/PPSA99200-vulkan.
    out_cwd = tmp_path / "out"
    out_cwd.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(out_cwd)
    assert builder_cli.default_title_dir() == tmp_path / "out" / "PPSA99200-vulkan"

    # $APPIMAGE ancestor lookup finds third_party/ps5-sdk and sibling dkb-pc-recomp from out/ or $HOME.
    fake_ws = tmp_path / "ws"
    fake_repo = fake_ws / "dkb-ps5-recomp"
    fake_sdk = fake_repo / "third_party" / "ps5-sdk"
    for rel in ("kit/kit.json", "tools/bin/clang", "tools/bin/ld.lld", "tools/bin/ps5-native-tool"):
        p = fake_sdk / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")
    fake_up = fake_ws / "dkb-pc-recomp"
    (fake_up / "runtime").mkdir(parents=True, exist_ok=True)
    (fake_up / "tools").mkdir(parents=True, exist_ok=True)
    (fake_up / "tools" / "dkb_ps_prompts.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    fake_img = fake_repo / "out" / "PS5DkbBuilder.AppImage"
    fake_img.parent.mkdir(parents=True, exist_ok=True)
    fake_img.write_text("img", encoding="utf-8")

    monkeypatch.setattr(builder_cli, "SDK_DIR", tmp_path / "missing-sdk")
    monkeypatch.setattr(builder_cli, "VENDORED_UPSTREAM_ROOT", tmp_path / "missing-vendored")
    monkeypatch.setattr(builder_cli, "UPSTREAM_ROOT", tmp_path / "missing-upstream")
    monkeypatch.delenv("DKB_PS5_SDK_SRC", raising=False)
    monkeypatch.delenv("DKB_UPSTREAM_SRC", raising=False)
    monkeypatch.setenv("APPIMAGE", str(fake_img))
    assert builder_cli.resolve_sdk_dir() == fake_sdk
    assert builder_cli.resolve_upstream_root() == fake_up
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.chdir(tmp_path)

    # --dry-run in AppImage mode reads staged artifacts from Path.cwd().
    cwd_title = tmp_path / "out" / "PPSA99200-vulkan"
    (cwd_title / "sce_module").mkdir(parents=True)
    (cwd_title / "sce_sys").mkdir(parents=True)
    (cwd_title / "eboot.bin").write_bytes(b"EBOOT")
    (cwd_title / "sce_module" / "libc.prx").write_bytes(b"LIBC")
    (cwd_title / "sce_sys" / "param.json").write_text('{"titleId":"PPSA99200"}', encoding="utf-8")
    (tmp_path / "build" / "romfs-patches-ps" / "Font").mkdir(parents=True)
    (tmp_path / "build" / "romfs-patches-ps" / "manifest.tsv").write_text("hdr\n", encoding="utf-8")
    (tmp_path / "build" / "shader-cache").mkdir(parents=True)
    (tmp_path / "build" / "shader-cache" / "dkb_xlate.id").write_text("a" * 64 + "\n", encoding="utf-8")

    rc_dry = builder_cli.main(["--dry-run", "--include-shaders", "--include-prompts"])
    assert rc_dry == 0
    dry_out = capsys.readouterr().out
    assert "dry_run=True" in dry_out

    # --build in AppImage mode without valid SDK / upstream prints clear localized guidance.
    monkeypatch.setattr(builder_cli, "SDK_DIR", tmp_path / "missing-sdk")
    monkeypatch.setattr(builder_cli, "VENDORED_UPSTREAM_ROOT", tmp_path / "missing-vendored")
    monkeypatch.setattr(builder_cli, "UPSTREAM_ROOT", tmp_path / "missing-upstream")
    monkeypatch.delenv("DKB_PS5_SDK_SRC", raising=False)
    monkeypatch.delenv("DKB_UPSTREAM_SRC", raising=False)
    game_dir = tmp_path / "game"
    game_dir.mkdir()
    rc_build_es = builder_cli.main(["--lang", "es", "--build", "--game-dir", str(game_dir)])
    assert rc_build_es == 2
    err_es = capsys.readouterr().err
    assert "DKB_PS5_SDK_SRC" in err_es
    assert "DKB_UPSTREAM_SRC" in err_es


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


def test_wsl_entry_forwards_eboot_only_and_skips_heavy_stages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from builder import cli, ffpkg, game_source, wsl_entry

    title_dir = tmp_path / "out" / "PPSA99200"
    game_dir = tmp_path / "dump"
    game_dir.mkdir(parents=True)
    sdk_dir = tmp_path / "sdk"
    sdk_dir.mkdir()
    marker = tmp_path / "marker"
    marker.write_text(wsl_entry.MARKER + "\n", encoding="ascii")
    calls: dict[str, object] = {}

    monkeypatch.delenv("DKB_PS5_SDK_SRC", raising=False)
    monkeypatch.delenv("DKB_WORK_ROOT", raising=False)
    monkeypatch.delenv("PORT_WORK_ROOT", raising=False)
    monkeypatch.setattr(wsl_entry.platform, "release", lambda: "5.15.153.1-microsoft-standard-WSL2")
    monkeypatch.setattr(wsl_entry.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(wsl_entry, "convert", lambda _flag, p: str(p))
    monkeypatch.setattr(wsl_entry, "IMAGE_MARKER_PATH", marker)
    monkeypatch.setattr(wsl_entry.shutil, "which", lambda _name: "/usr/bin/true")
    monkeypatch.setattr(wsl_entry.subprocess, "check_output", lambda *_a, **_kw: "Microsoft.NETCore.App 8.0.0\n")
    monkeypatch.setattr(wsl_entry, "installed_sdk", lambda: sdk_dir)
    monkeypatch.setattr(wsl_entry, "verify_ps5_sdk", lambda _sdk: None)
    monkeypatch.setattr(game_source, "resolve_game_source", lambda raw, **_kw: Path(raw))

    def _fake_run_build_pipeline(**kwargs):
        calls["build_kwargs"] = kwargs
        eboot = title_dir / "eboot.bin"
        eboot.parent.mkdir(parents=True, exist_ok=True)
        eboot.write_bytes(b"ELF")
        return eboot

    monkeypatch.setattr(cli, "run_build_pipeline", _fake_run_build_pipeline)
    monkeypatch.setattr(
        ffpkg,
        "build_ffpkg",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("build_ffpkg must not run with eboot_only=True")),
    )

    out = wsl_entry.dispatch(
        "build",
        {
            "title_dir": str(title_dir),
            "game_dir": str(game_dir),
            "eboot_only": True,
            "include_shaders": True,
            "include_prompts": True,
            "pack_ffpkg": True,
        },
    )
    assert out.endswith("eboot.bin")
    bw = calls["build_kwargs"]
    assert bw["eboot_only"] is True
    assert bw["include_shaders"] is False
    assert bw["include_prompts"] is False


def test_ftp_size_quiet_treats_zero_as_missing() -> None:
    from builder.ftp_deploy import _ftp_size_quiet

    class _FakeFtpZero:
        def size(self, _path: str) -> int:
            return 0

    class _FakeFtpReal:
        def size(self, _path: str) -> int:
            return 12345

    assert _ftp_size_quiet(_FakeFtpZero(), "/mnt/ext1/homebrew/PPSA99200.ffpkg") is None
    assert _ftp_size_quiet(_FakeFtpReal(), "/mnt/ext1/homebrew/PPSA99200/eboot.bin") == 12345
