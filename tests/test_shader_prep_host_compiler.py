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
