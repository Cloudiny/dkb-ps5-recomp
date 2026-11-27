from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from setup_ps5_sdk import main, resolve_sdk_source, stage_ps5_sdk, verify_ps5_sdk


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _make_mock_sdk(root: Path, clang_version: str = "23.1.5") -> Path:
    tools = root / "tools" / "bin"
    _write_executable(
        tools / "clang",
        f'#!/usr/bin/env sh\necho "clang version {clang_version} (mock)"\n',
    )
    _write_executable(
        tools / "ld.lld",
        f'#!/usr/bin/env sh\necho "LLD {clang_version} (compatible with GNU linkers)"\n',
    )
    _write_executable(
        tools / "llvm-nm",
        '#!/usr/bin/env sh\necho "llvm-nm, compatible with GNU nm"\necho "LLVM (http://llvm.org/):"\necho "  LLVM version '
        + clang_version
        + '"\n',
    )
    _write_executable(
        tools / "ps5-native-tool",
        '#!/usr/bin/env sh\necho "usage: ps5-native-tool <command> [options]" >&2\nexit 2\n',
    )

    kit = root / "kit"
    kit.mkdir(parents=True, exist_ok=True)
    (kit / "kit.json").write_text(
        json.dumps(
            {
                "format": 1,
                "target_flags": ["-target", "x86_64-sie-ps5"],
                "link": {
                    "script": ["-T", "{kit}/link/native/ps5-pie.ld"],
                    "flags": [],
                    "inputs": [],
                },
            }
        ),
        encoding="utf-8",
    )

    mock_files = (
        "lib/libvulkan_radeon.ps5.a",
        "lib/stubs/libSceAgc.so",
        "lib/stubs/libSceAgcDriver.so",
        "link/exported.txt",
        "link/native/ps5-pie.ld",
        "link/native/app-symbols.map",
        "link/radv-platform-local.map",
        "title/sce_module/libc.prx",
        "title/sce_sys/param.json",
        "sdk/target/lib/libps5platform.a",
        "obj/app_crt.o",
    )
    for rel in mock_files:
        fpath = kit / rel
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_bytes(b"MOCK")

    return root


def test_stage_symlink_and_verify_from_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _make_mock_sdk(tmp_path / "src-sdk")
    dest = tmp_path / "staged" / "ps5-sdk"
    monkeypatch.setenv("DKB_PS5_SDK_SRC", str(src))

    assert resolve_sdk_source(None, dest) == src

    staged = stage_ps5_sdk(src, dest=dest, mode="symlink")
    assert staged == dest
    assert dest.is_symlink()
    assert dest.resolve() == src.resolve()

    info = verify_ps5_sdk(dest)
    assert "23.1.5" in info["clang"]
    assert "LLD" in info["ld.lld"]
    assert "LLVM" in info["llvm-nm"]
    assert info["ps5-native-tool"]


def test_stage_copy_and_detect_missing_radeon_archive(tmp_path: Path) -> None:
    src = _make_mock_sdk(tmp_path / "src-sdk")
    dest = tmp_path / "staged" / "ps5-sdk"

    staged = stage_ps5_sdk(src, dest=dest, mode="copy")
    assert staged == dest
    assert not dest.is_symlink()
    assert dest.is_dir()

    (dest / "kit" / "lib" / "libvulkan_radeon.ps5.a").unlink()

    with pytest.raises(FileNotFoundError, match=r"libvulkan_radeon\.ps5\.a"):
        verify_ps5_sdk(dest)


def test_resolve_fails_without_source_when_dest_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DKB_PS5_SDK_SRC", raising=False)
    dest = tmp_path / "absent-sdk"

    with pytest.raises(ValueError, match="DKB_PS5_SDK_SRC"):
        resolve_sdk_source(None, dest)


def test_invalid_src_fails_without_creating_dest(tmp_path: Path) -> None:
    src = _make_mock_sdk(tmp_path / "broken-sdk")
    (src / "kit" / "lib" / "libvulkan_radeon.ps5.a").unlink()
    dest = tmp_path / "staged" / "ps5-sdk"

    with pytest.raises(FileNotFoundError, match=r"libvulkan_radeon\.ps5\.a"):
        stage_ps5_sdk(src, dest=dest, mode="symlink")
    assert not dest.exists() and not dest.is_symlink()

    with pytest.raises(FileNotFoundError, match=r"libvulkan_radeon\.ps5\.a"):
        stage_ps5_sdk(src, dest=dest, mode="copy")
    assert not dest.exists() and not dest.is_symlink()


def test_force_replaces_existing_symlink_and_directory(tmp_path: Path) -> None:
    src1 = _make_mock_sdk(tmp_path / "src1", clang_version="23.1.5")
    src2 = _make_mock_sdk(tmp_path / "src2", clang_version="23.1.6")
    dest = tmp_path / "staged" / "ps5-sdk"

    stage_ps5_sdk(src1, dest=dest, mode="symlink")
    assert dest.is_symlink()

    stage_ps5_sdk(src2, dest=dest, mode="copy", force=True)
    assert not dest.is_symlink() and dest.is_dir()
    assert "23.1.6" in verify_ps5_sdk(dest)["clang"]

    stage_ps5_sdk(src1, dest=dest, mode="symlink", force=True)
    assert dest.is_symlink() and dest.resolve() == src1.resolve()
    assert "23.1.5" in verify_ps5_sdk(dest)["clang"]


def test_conflict_and_mode_mismatch_require_force(tmp_path: Path) -> None:
    src1 = _make_mock_sdk(tmp_path / "src1")
    src2 = _make_mock_sdk(tmp_path / "src2")
    dest = tmp_path / "staged" / "ps5-sdk"

    stage_ps5_sdk(src1, dest=dest, mode="symlink")
    assert stage_ps5_sdk(src1, dest=dest, mode="symlink") == dest

    with pytest.raises(FileExistsError, match="--force"):
        stage_ps5_sdk(src1, dest=dest, mode="copy")
    with pytest.raises(FileExistsError, match="--force"):
        stage_ps5_sdk(src2, dest=dest, mode="symlink")

    stage_ps5_sdk(src1, dest=dest, mode="copy", force=True)
    assert stage_ps5_sdk(src1, dest=dest, mode="copy") == dest

    with pytest.raises(FileExistsError, match="--force"):
        stage_ps5_sdk(src1, dest=dest, mode="symlink")


def test_resolve_sdk_source_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli_src = _make_mock_sdk(tmp_path / "cli-sdk")
    env_src = _make_mock_sdk(tmp_path / "env-sdk")
    dest = tmp_path / "staged" / "ps5-sdk"

    monkeypatch.setenv("DKB_PS5_SDK_SRC", str(env_src))
    assert resolve_sdk_source(cli_src, dest) == cli_src

    monkeypatch.delenv("DKB_PS5_SDK_SRC", raising=False)
    stage_ps5_sdk(env_src, dest=dest, mode="copy")
    assert resolve_sdk_source(None, dest) == dest


def test_main_cli_stages_and_prints_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = _make_mock_sdk(tmp_path / "cli-src")
    dest = tmp_path / "cli-dest" / "ps5-sdk"

    rc = main(["--sdk-src", str(src), "--dest", str(dest)])
    assert rc == 0
    assert dest.is_symlink() and dest.resolve() == src.resolve()

    out = capsys.readouterr().out
    assert "clang:" in out
    assert f"[ok] PS5 SDK ready at {dest}" in out
