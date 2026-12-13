# dkb-ps5-recomp — Unit tests for builder/save_manager.py (per-user save import/export).
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from builder import DATA_SLUG, INI_NAME
from builder import save_manager as sm


class _FakeFTP:
    """In-memory passive FTP stub matching PS5 ftpsrv LIST/RETR/STOR/MKD semantics."""

    def __init__(self, initial_files: dict[str, bytes] | None = None) -> None:
        self.files: dict[str, bytes] = dict(initial_files or {})
        self.dirs: set[str] = set()
        for p in self.files:
            parts = p.strip("/").split("/")[:-1]
            cur = ""
            for part in parts:
                cur = f"{cur}/{part}"
                self.dirs.add(cur)

    def connect(self, host: str, port: int = 2121, timeout: float = 10.0) -> None:
        pass

    def login(self) -> None:
        pass

    def set_pasv(self, val: bool) -> None:
        pass

    def quit(self) -> None:
        pass

    def mkd(self, path: str) -> None:
        self.dirs.add(path.rstrip("/"))

    def retrlines(self, cmd: str, cb) -> None:
        assert cmd.startswith("LIST ")
        d = cmd[5:].rstrip("/")
        prefix = d + "/"
        seen: dict[str, tuple[bool, int]] = {}
        for p, data in self.files.items():
            if not p.startswith(prefix):
                continue
            rest = p[len(prefix) :]
            if "/" in rest:
                seen[rest.split("/", 1)[0]] = (True, 4096)
            else:
                seen[rest] = (False, len(data))
        for sub in self.dirs:
            if sub.startswith(prefix):
                rest = sub[len(prefix) :]
                if rest and "/" not in rest:
                    seen.setdefault(rest, (True, 4096))
        for name, (is_dir, sz) in sorted(seen.items()):
            mode = "drwxrwxrwx" if is_dir else "-rw-rw-rw-"
            cb(f"{mode} 1 0 0 {sz} Dec 11 00:00 {name}")

    def retrbinary(self, cmd: str, cb) -> None:
        assert cmd.startswith("RETR ")
        p = cmd[5:]
        cb(self.files[p])

    def storbinary(self, cmd: str, fp: io.BytesIO) -> None:
        assert cmd.startswith("STOR ")
        p = cmd[5:]
        self.files[p] = fp.read()


def test_assert_safe_save_remote_allows_saves_and_blocks_outside() -> None:
    ok = sm.assert_safe_save_remote(f"/data/{DATA_SLUG}/saves/user_10000001/slot0.sav")
    assert ok == f"/data/{DATA_SLUG}/saves/user_10000001/slot0.sav"

    with pytest.raises(PermissionError):
        sm.assert_safe_save_remote(f"/data/{DATA_SLUG}/saves/../{INI_NAME}")
    with pytest.raises(PermissionError):
        sm.assert_safe_save_remote("/user/home/10000001/savedata")
    with pytest.raises(PermissionError):
        sm.assert_safe_save_remote("/data/other-game/saves/user_1")


def test_list_export_and_import_with_mandatory_backup(monkeypatch, tmp_path: Path) -> None:
    remote_root = f"/data/{DATA_SLUG}/saves"
    fake = _FakeFTP(
        {
            f"{remote_root}/user_10000001/save00.sav": b"OLD_SAVE_DATA",
            f"{remote_root}/user_10000001/sub/meta.bin": b"META",
        }
    )
    monkeypatch.setattr(sm, "_ftp_connect", lambda host, port=2121, timeout=15.0: fake)

    profiles = sm.list_remote_save_profiles("10.0.0.195", 2121)
    assert len(profiles) == 1
    assert profiles[0].name == "user_10000001"
    assert profiles[0].file_count == 2
    assert profiles[0].total_bytes == len(b"OLD_SAVE_DATA") + len(b"META")

    # Export to .zip
    exported_zip = tmp_path / "exported.zip"
    exp = sm.export_saves_from_ps5("10.0.0.195", 2121, exported_zip, profile="user_10000001")
    assert exp["files"] == 2
    with zipfile.ZipFile(exported_zip) as zf:
        assert zf.read("save00.sav") == b"OLD_SAVE_DATA"
        assert zf.read("sub/meta.bin") == b"META"

    # Import new save folder -> must create automatic pre-import backup!
    new_save_dir = tmp_path / "new_jksv_save"
    new_save_dir.mkdir()
    (new_save_dir / "save00.sav").write_bytes(b"NEW_SWITCH_SAVE_80H")
    bk_zip = tmp_path / "auto_backup.zip"
    imp = sm.import_saves_to_ps5(
        "10.0.0.195",
        2121,
        new_save_dir,
        profile="user_10000001",
        backup_zip=bk_zip,
    )
    assert imp["files"] == 1
    assert imp["backup_zip"] == str(bk_zip)
    assert bk_zip.is_file()
    with zipfile.ZipFile(bk_zip) as zf:
        assert zf.read("save00.sav") == b"OLD_SAVE_DATA"
    assert fake.files[f"{remote_root}/user_10000001/save00.sav"] == b"NEW_SWITCH_SAVE_80H"
