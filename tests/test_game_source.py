# dkb-ps5-recomp — Unit tests for unified folder/file game dump resolver & GUI upgrades.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for builder/game_source.py and the Obsidian & Gold folder/file GUI."""

from __future__ import annotations

import os
import tarfile
import zipfile
from pathlib import Path
from unittest import mock

import pytest

from builder.game_source import (
    EXEFS_REQUIRED,
    ROMFS_SHORT_OK,
    is_supported_game_file,
    locate_extracted_dump,
    resolve_game_source,
    validate_romfs_file_count,
)


def _create_fake_dump(root: Path) -> Path:
    exefs = root / "exefs"
    romfs = root / "romfs"
    exefs.mkdir(parents=True, exist_ok=True)
    romfs.mkdir(parents=True, exist_ok=True)
    for name in EXEFS_REQUIRED:
        (exefs / name).write_bytes(b"FAKE")
    return root


def test_supported_extensions() -> None:
    for ext in (".nup", ".nx", ".xci", ".nsp", ".zip", ".7z", ".tar", ".tar.gz", ".tgz", ".tar.xz"):
        assert is_supported_game_file(Path(f"game{ext}"))
    assert not is_supported_game_file(Path("readme.txt"))
    assert not is_supported_game_file(Path("cover.png"))


def test_resolve_unpacked_folder_direct_and_nested(tmp_path: Path) -> None:
    direct = _create_fake_dump(tmp_path / "direct")
    assert resolve_game_source(direct, work_dir=tmp_path / "work") == direct

    outer = tmp_path / "outer"
    nested = _create_fake_dump(outer / "DonkeyKongBananza")
    assert locate_extracted_dump(outer) == nested
    assert resolve_game_source(outer, work_dir=tmp_path / "work") == nested


def test_resolve_zip_archive_and_reuse_cache(tmp_path: Path) -> None:
    src = _create_fake_dump(tmp_path / "src_dump")
    zip_path = tmp_path / "dkb_dump.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for p in src.rglob("*"):
            if p.is_file():
                zf.write(p, arcname=str(Path("DKB") / p.relative_to(src)))

    logs: list[str] = []
    work = tmp_path / "work"
    resolved = resolve_game_source(zip_path, work_dir=work, log_cb=logs.append)
    assert (resolved / "exefs" / "main").is_file()

    # Second call should reuse cached extraction via stamp
    logs2: list[str] = []
    resolved2 = resolve_game_source(zip_path, work_dir=work, log_cb=logs2.append)
    assert resolved2 == resolved
    assert any("Reusing already-extracted" in line for line in logs2)


def test_resolve_zip_rejects_path_traversal(tmp_path: Path) -> None:
    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", "nope")

    with pytest.raises(ValueError, match="Unsafe zip member path"):
        resolve_game_source(bad_zip, work_dir=tmp_path / "work")


def test_resolve_tar_gz_archive(tmp_path: Path) -> None:
    src = _create_fake_dump(tmp_path / "tar_src")
    tar_path = tmp_path / "dkb_dump.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(src, arcname="DKB")

    resolved = resolve_game_source(tar_path, work_dir=tmp_path / "work")
    assert (resolved / "exefs" / "main.npdm").is_file()


def test_resolve_nup_delegates_to_extract_nup(tmp_path: Path) -> None:
    fake_upstream = tmp_path / "upstream"
    (fake_upstream / "tools").mkdir(parents=True)
    (fake_upstream / "tools" / "extract_nup.py").write_text("# stub\n", encoding="utf-8")

    nup_file = tmp_path / "game.nup"
    nup_file.write_bytes(b"NUP0")
    work = tmp_path / "work"

    def _fake_run(cmd: list[str], check: bool = True) -> None:
        out_idx = cmd.index("--out") + 1
        _create_fake_dump(Path(cmd[out_idx]))

    with mock.patch("builder.game_source.subprocess.run", side_effect=_fake_run) as m_run:
        resolved = resolve_game_source(nup_file, work_dir=work, upstream_root=fake_upstream)
    assert (resolved / "exefs" / "main").is_file()
    assert "extract_nup.py" in m_run.call_args[0][0][1]


def test_resolve_xci_requires_keys_and_delegates(tmp_path: Path) -> None:
    fake_upstream = tmp_path / "upstream"
    (fake_upstream / "tools").mkdir(parents=True)
    (fake_upstream / "tools" / "extract.py").write_text("# stub\n", encoding="utf-8")

    xci_file = tmp_path / "game.xci"
    xci_file.write_bytes(b"XCI0")
    keys_file = tmp_path / "prod.keys"
    keys_file.write_text("# user keys\n", encoding="utf-8")

    with mock.patch("builder.game_source._default_keys_path", return_value=None):
        with pytest.raises(RuntimeError, match="prod.keys"):
            resolve_game_source(xci_file, work_dir=tmp_path / "work", upstream_root=fake_upstream)

    def _fake_run(cmd: list[str], check: bool = True) -> None:
        out_idx = cmd.index("--work") + 1
        _create_fake_dump(Path(cmd[out_idx]) / "extracted" / "v320")

    with mock.patch("builder.game_source.subprocess.run", side_effect=_fake_run) as m_run:
        resolved = resolve_game_source(
            xci_file,
            work_dir=tmp_path / "work",
            upstream_root=fake_upstream,
            keys_path=keys_file,
        )
    assert (resolved / "exefs" / "sdk").is_file()
    assert "--keys" in m_run.call_args[0][0]


def test_gui_obsidian_gold_and_folder_file_controls(monkeypatch: pytest.MonkeyPatch) -> None:
    del monkeypatch
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    import builder.gui as gui_mod

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)
    assert "#0d0b14" in gui_mod.DKB_STYLESHEET
    assert "#ffd43b" in gui_mod.DKB_STYLESHEET
    assert win.btn_browse_folder.text() == "Folder..."
    assert win.btn_browse_file.text() == "Archive..."
    assert not win.out_edit.text().startswith("/tmp/.mount_")

    win.set_language("es")
    assert win.btn_browse_folder.text() == "Carpeta..."
    assert win.btn_browse_file.text() == "Archivo..."
    assert win.btn_lang_es.property("active") == "true"
    win.close()
    app.processEvents()


def test_romfs_one_percent_tolerance_accepts_update_only_warns_small_gap_and_rejects_large_gap(
    tmp_path: Path,
) -> None:
    import hashlib
    import json

    assert ROMFS_SHORT_OK == pytest.approx(0.01)
    expected = {
        "display_version": "3.2.0",
        "romfs_file_count": 77383,
        "romfs_file_count_update_only": 77342,
    }

    warnings: list[str] = []
    assert validate_romfs_file_count(77383, expected, warn_cb=warnings.append) == "ok"
    assert validate_romfs_file_count(77342, expected, warn_cb=warnings.append) == "ok"
    assert warnings == []

    # 132 files short (~0.17%, within 1% tolerance): warn only, do not fail.
    assert validate_romfs_file_count(77210, expected, path_label="dump", warn_cb=warnings.append) == "warn_short"
    assert len(warnings) == 1
    assert "1%" in warnings[0]

    # Extra files (mods/leftovers): warn only, do not fail.
    assert validate_romfs_file_count(77500, expected, path_label="dump", warn_cb=warnings.append) == "warn_extra"
    assert len(warnings) == 2

    # >1% missing (77342 * 0.99 = 76568.58 -> 76568 fails).
    with pytest.raises(ValueError, match="Incomplete RomFS"):
        validate_romfs_file_count(76568, expected, path_label="dump", warn_cb=warnings.append)

    # End-to-end check inside resolve_game_source when upstream expected-*.json matches exefs/main.
    dump = _create_fake_dump(tmp_path / "real_like_dump")
    main_bytes = b"DKB_320_MAIN_FOR_TEST"
    (dump / "exefs" / "main").write_bytes(main_bytes)
    (dump / "romfs" / "only_one.bin").write_bytes(b"1")

    fake_upstream = tmp_path / "upstream"
    (fake_upstream / "tools" / "data").mkdir(parents=True)
    (fake_upstream / "tools" / "data" / "expected-dkb458752.json").write_text(
        json.dumps(
            {
                "display_version": "3.2.0",
                "romfs_file_count": 1000,
                "romfs_file_count_update_only": 1000,
                "exefs_sha256": {"main": hashlib.sha256(main_bytes).hexdigest()},
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Incomplete RomFS"):
        resolve_game_source(dump, work_dir=tmp_path / "work", upstream_root=fake_upstream)
