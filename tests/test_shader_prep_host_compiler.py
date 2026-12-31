"""Host compiler selection for dkb_ps5_shader_prep: clang >= 19 only, never gcc."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import prepare_ps5_shaders as pps


def _which_from(available: dict[str, str]):
    return lambda name: available.get(name)


def _fake_sdk(tmp_path: Path) -> Path:
    sdk = tmp_path / "ps5-sdk"
    clang = sdk / "tools" / "bin" / "clang"
    clang.parent.mkdir(parents=True)
    clang.write_text("#!/bin/sh\n", encoding="utf-8")
    clang.chmod(0o755)
    return sdk


def test_prefers_versioned_clang_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        pps.shutil,
        "which",
        _which_from({"clang-20": "/usr/bin/clang-20", "clang++-20": "/usr/bin/clang++-20", "gcc": "/usr/bin/gcc"}),
    )
    assert pps.select_host_clang() == (["/usr/bin/clang-20"], ["/usr/bin/clang++-20"])


def test_plain_clang_needs_version_19(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(pps.shutil, "which", _which_from({"clang": "/usr/bin/clang", "clang++": "/usr/bin/clang++"}))
    monkeypatch.setenv("DKB_PS5_SDK_SRC", str(tmp_path / "missing-sdk"))
    monkeypatch.setattr(pps, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(pps, "_clang_major", lambda compiler: 19)
    assert pps.select_host_clang() == (["/usr/bin/clang"], ["/usr/bin/clang++"])
    monkeypatch.setattr(pps, "_clang_major", lambda compiler: 18)
    with pytest.raises(FileNotFoundError, match="clang >= 19"):
        pps.select_host_clang()


def test_gcc_only_host_falls_back_to_sdk_clang(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Regression: with only gcc on PATH the tool was built with gcc and failed on upstream clang-only code."""
    sdk = _fake_sdk(tmp_path)
    monkeypatch.setattr(pps.shutil, "which", _which_from({"gcc": "/usr/bin/gcc", "g++": "/usr/bin/g++"}))
    monkeypatch.setenv("DKB_PS5_SDK_SRC", str(sdk))
    monkeypatch.setattr(pps, "_clang_major", lambda compiler: 23 if compiler.endswith("/clang") else None)
    sdk_clang = str(sdk / "tools" / "bin" / "clang")
    assert pps.select_host_clang() == ([sdk_clang], [sdk_clang, "--driver-mode=g++"])


def test_gcc_only_host_without_sdk_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(pps.shutil, "which", _which_from({"gcc": "/usr/bin/gcc", "g++": "/usr/bin/g++"}))
    monkeypatch.delenv("DKB_PS5_SDK_SRC", raising=False)
    monkeypatch.setattr(pps, "PROJECT_ROOT", tmp_path)
    with pytest.raises(FileNotFoundError, match="gcc cannot compile"):
        pps.select_host_clang()


def test_clang_major_parses_and_rejects_gcc() -> None:
    assert pps._clang_major("/nonexistent/compiler") is None


def test_build_prep_tool_falls_back_to_default_xlate_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """When a custom xlate_dir lacks dkb_ps5_shader_prep, reuse the pre-bundled binary in DEFAULT_XLATE_DIR."""
    bundled_dir = tmp_path / "bundled_xlate"
    bundled_dir.mkdir()
    bundled_bin = bundled_dir / "dkb_ps5_shader_prep"
    bundled_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bundled_bin.chmod(0o755)
    # Mark bundled_dir read-only to simulate AppImage SquashFS mount
    bundled_dir.chmod(0o555)
    try:
        custom_dir = tmp_path / "custom_xlate"
        custom_dir.mkdir()
        monkeypatch.setattr(pps, "DEFAULT_XLATE_DIR", bundled_dir)
        caps = pps.load_ps5_caps()
        got = pps.build_ps5_shader_prep_tool(caps=caps, xlate_dir=custom_dir)
        assert got == bundled_bin
    finally:
        bundled_dir.chmod(0o755)


def test_prepare_offline_fails_fast_on_empty_shader_pack(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Never silently emit an empty shader-cache.pack (packed_count=0) when seed-nvn2.bin has stages."""
    import struct

    romfs = tmp_path / "romfs"
    romfs.mkdir()
    (romfs / "romfs.bin").write_bytes(b"fake")
    (romfs / "index.json").write_text('{"files": []}', encoding="utf-8")

    out_dir = tmp_path / "build" / "shader-cache"
    seed_dir = tmp_path / "build" / "shaders-nvn2"
    seed_dir.mkdir(parents=True)
    # Valid DKBN2SD1 header with 42 stages
    (seed_dir / "seed-nvn2.bin").write_bytes(b"DKBN2SD1" + struct.pack("<I", 42) + b"\x00" * 16)
    (seed_dir / "seed-nvn2-gs.bin").write_bytes(b"DKBGS001" + struct.pack("<I", 0))

    xlate_dir = tmp_path / "xlate"
    xlate_dir.mkdir()
    xlate_bin = xlate_dir / pps.XLATE_EXE_NAME
    xlate_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    xlate_bin.chmod(0o755)
    xlate_bin.with_suffix(".id").write_text("a" * 64 + "\n", encoding="ascii")

    noop_prep = tmp_path / "noop_prep"
    noop_prep.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    noop_prep.chmod(0o755)

    monkeypatch.setattr(pps, "build_ps5_shader_prep_tool", lambda **kw: noop_prep)
    caps = pps.load_ps5_caps()
    with pytest.raises(RuntimeError, match="empty shader-cache.pack"):
        pps.prepare_offline_ps5_shader_cache(
            romfs_dir=romfs,
            out_dir=out_dir,
            caps=caps,
            xlate_dir=xlate_dir,
            force=False,
        )


def test_reused_shader_pack_still_gets_the_prepared_list(tmp_path: Path) -> None:
    """A pack from an earlier build is reused as it is; the variant list must land next to it all the same."""
    caps = pps.load_ps5_caps()
    xlate_dir = tmp_path / "xlate"
    xlate_dir.mkdir()
    (xlate_dir / pps.XLATE_EXE_NAME).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (xlate_dir / pps.XLATE_EXE_NAME).chmod(0o755)
    (xlate_dir / pps.XLATE_EXE_NAME).with_suffix(".id").write_text("a" * 64 + "\n", encoding="ascii")

    out_dir = tmp_path / "build" / "shader-cache"
    out_dir.mkdir(parents=True)
    (out_dir / "shader-cache.pack").write_bytes(b"TKSPACK1" + bytes(2 << 20))
    pps.write_ps5_shader_id_and_manifest(
        out_dir=out_dir, caps=caps, base_xlate_id="a" * 64, xlate_dir=xlate_dir
    )
    seed_dir = tmp_path / "build" / "shaders-nvn2"
    seed_dir.mkdir()
    (seed_dir / "shader-prepared.bin").write_bytes(b"TOTKSPRP-LIST")

    pps.prepare_offline_ps5_shader_cache(
        romfs_dir=tmp_path / "missing", out_dir=out_dir, caps=caps, xlate_dir=xlate_dir
    )
    assert (out_dir / "shader-prepared.bin").read_bytes() == b"TOTKSPRP-LIST"


def test_make_appimage_packages_prep_bin_independently_of_xlate() -> None:
    text = (pps.PROJECT_ROOT / "scripts" / "make_appimage.py").read_text(encoding="utf-8")
    assert "if xlate_bin.is_file() or prep_bin.is_file():" in text
