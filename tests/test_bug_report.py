# dkb-ps5-recomp — Unit tests for builder/bug_report.py (universal PS5 log extractor & GitHub Issue helper).
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import ftplib
import urllib.parse
import zipfile
from pathlib import Path

from builder import DATA_SLUG, GITHUB_REPO, INI_NAME, TITLE_ID
from builder.bug_report import (
    MAX_GITHUB_BODY_CHARS,
    build_github_issue_url,
    create_bug_report_bundle,
    resolve_github_repo,
    sanitize_text,
)


class _FakeReadOnlyFTP:
    """Simulated read-only PS5 FTP server that fails if any write/delete command is attempted."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.writes: list[str] = []

    def connect(self, host: str, port: int, timeout: float = 15.0) -> str:
        return "220 ready"

    def login(self) -> str:
        return "230 ok"

    def set_pasv(self, val: bool) -> None:
        pass

    def quit(self) -> str:
        return "221 bye"

    def close(self) -> None:
        pass

    def retrlines(self, cmd: str, cb) -> str:
        assert cmd.startswith("LIST ")
        folder = cmd[5:].rstrip("/")
        prefix = folder + "/"
        found = False
        for path, data in sorted(self.files.items()):
            if path.startswith(prefix):
                rest = path[len(prefix) :]
                if "/" not in rest:
                    found = True
                    cb(f"-rw-r--r-- 1 0 0 {len(data)} Dec 12 12:00 {rest}")
        if not found:
            raise ftplib.error_perm("550 Not found")
        return "226 ok"

    def retrbinary(self, cmd: str, cb, blocksize: int = 8192) -> str:
        assert cmd.startswith("RETR ")
        path = cmd[5:]
        if path not in self.files:
            raise ftplib.error_perm("550 Not found")
        cb(self.files[path])
        return "226 ok"

    def storbinary(self, cmd: str, fp, blocksize: int = 8192) -> str:
        self.writes.append(cmd)
        raise AssertionError(f"Bug report MUST be 100% read-only on PS5, got: {cmd}")

    def delete(self, path: str) -> str:
        self.writes.append(f"DELE {path}")
        raise AssertionError(f"Bug report MUST NOT delete on PS5, got: {path}")


def test_sanitize_text_redacts_lan_ips_and_usernames() -> None:
    raw = (
        "Connected to 10.0.0.195:2121 and 192.168.1.50 (172.20.10.2)\n"
        "Loaded /home/saul/Games/dkb/eboot.bin\n"
        r"Windows path C:\Users\Alice\Desktop\dump and /mnt/c/Users/Bob/out"
    )
    clean = sanitize_text(raw)
    assert "10.0.0.195" not in clean
    assert "192.168.1.50" not in clean
    assert "172.20.10.2" not in clean
    assert "/home/saul/" not in clean
    assert r"C:\Users\Alice" not in clean
    assert "/mnt/c/Users/Bob" not in clean
    assert "<LAN_IP>" in clean
    assert "/home/<USER>/" in clean
    assert r"C:\Users\<USER>" in clean
    assert "/mnt/c/Users/<USER>" in clean


def test_create_bug_report_bundle_pulls_ps5_logs_and_builds_github_url(tmp_path: Path) -> None:
    assert resolve_github_repo() == "Cloudiny/dkb-ps5-recomp"
    assert GITHUB_REPO == "Cloudiny/dkb-ps5-recomp"

    fake_files = {
        f"/mnt/ext1/{DATA_SLUG}/logs/ps5_crash.log": b"FATAL SIGNAL 11 at 10.0.0.195 /home/saul/eboot\n",
        f"/mnt/ext1/{DATA_SLUG}/logs/dkb_ps5.log": b"[1.0 I] boot ok\n[2.0 W] shader missing abc123\n",
        f"/data/{DATA_SLUG}/logs/dkb.log": b"early constructor OK (wroot=/data/dkb-ps5)\n",
        f"/data/{DATA_SLUG}/{INI_NAME}": b"[system]\nlanguage = auto\n",
        f"/data/{DATA_SLUG}/saves/user_1/save.dat": b"SECRET_SAVE_DATA",
        f"/data/{DATA_SLUG}/game/romfs/romfs.bin": b"SECRET_ROMFS_DATA",
    }
    fake_ftp = _FakeReadOnlyFTP(fake_files)

    shot = tmp_path / "render_bug.png"
    shot.write_bytes(b"\x89PNG\r\n\x1a\nFAKEPNG")

    res = create_bug_report_bundle(
        title="Black texture in Layer 1",
        description="Happened on 10.0.0.195 after loading /home/saul/out",
        out_dir=tmp_path / "reports",
        images=[shot],
        ps5_host="10.0.0.195",
        storage_root="/mnt/ext1",
        builder_log_text="[build] built at /home/saul/Games/out\n",
        config_summary={"Resolution": "2560x1440 @ 60Hz", "Package": f"{TITLE_ID}.ffpkg"},
        ftp_factory=lambda: fake_ftp,
    )

    assert res.ps5_connected is True
    assert not fake_ftp.writes
    assert res.zip_path.is_file()
    assert res.attached_images == ["render_bug.png"]
    assert len(res.collected_logs) == 4
    assert all("saves" not in k and "romfs" not in k and "game" not in k for k in res.collected_logs)

    # Verify .zip contents are sanitized and exclude saves/game/romfs
    with zipfile.ZipFile(res.zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "environment.txt" in names
        assert "builder_console.log" in names
        assert "screenshots/render_bug.png" in names
        assert "ps5_logs/mnt_ext1/ps5_crash.log" in names
        assert "ps5_logs/mnt_ext1/dkb_ps5.log" in names
        assert f"ps5_logs/data/{INI_NAME}" in names
        assert not any("save.dat" in n or "romfs.bin" in n for n in names)
        crash_txt = zf.read("ps5_logs/mnt_ext1/ps5_crash.log").decode("utf-8")
        assert "10.0.0.195" not in crash_txt
        assert "/home/saul/" not in crash_txt
        assert "<LAN_IP>" in crash_txt

    # Verify GitHub pre-filled URL targets Cloudiny/dkb-ps5-recomp
    assert res.issue_url.startswith("https://github.com/Cloudiny/dkb-ps5-recomp/issues/new?")
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(res.issue_url).query)
    assert TITLE_ID in qs["title"][0]
    assert "Black texture in Layer 1" in qs["title"][0]
    assert qs["labels"][0] == "bug"
    body = qs["body"][0]
    assert "FATAL SIGNAL 11" in body
    assert "10.0.0.195" not in body
    assert res.zip_path.name in body


def test_bug_report_offline_and_url_truncation(tmp_path: Path) -> None:
    res = create_bug_report_bundle(
        title="Offline build issue",
        description="Build failed locally",
        out_dir=tmp_path,
        ps5_host=None,
        builder_log_text="[err] clang not found\n",
    )
    assert res.ps5_connected is False
    assert res.zip_path.is_file()

    huge_url = build_github_issue_url(title="Huge", body="x" * (MAX_GITHUB_BODY_CHARS + 3000))
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(huge_url).query)
    assert len(qs["body"][0]) <= MAX_GITHUB_BODY_CHARS + 64
    assert "truncated" in qs["body"][0]
