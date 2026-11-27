from __future__ import annotations

import ftplib
import io
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from deploy_ftp import (  # noqa: E402
    ALLOWED_REMOTE_PREFIXES,
    PLANNED_REMOTE_DIRS,
    DkbFtpDeployer,
    assert_safe_remote,
    deploy_phase0_smoke,
    main,
)


class _FakeFTP:
    """In-memory ftplib.FTP test double recording commands and uploaded files."""

    def __init__(self) -> None:
        self.commands: list[tuple[object, ...]] = []
        self.uploads: list[tuple[str, bytes]] = []
        self.dirs: set[str] = {"/", "/data", "/data/homebrew"}
        self.files: dict[str, bytes] = {}
        self.pasv: bool | None = None
        self.closed = False

    def connect(self, host: str, port: int = 21, timeout: float = 30.0) -> str:
        self.commands.append(("connect", host, port, timeout))
        return "220 Fake PS5 ftpsrv ready"

    def login(self, user: str = "", passwd: str = "") -> str:
        self.commands.append(("login", user, passwd))
        return "230 User logged in"

    def set_pasv(self, val: bool) -> None:
        self.pasv = val
        self.commands.append(("set_pasv", val))

    def mkd(self, dirname: str) -> str:
        self.commands.append(("mkd", dirname))
        if dirname in self.dirs:
            raise ftplib.error_perm(f"550 {dirname}: File exists")
        parent = dirname.rsplit("/", 1)[0] or "/"
        if parent not in self.dirs:
            raise ftplib.error_perm(f"550 {parent}: No such file or directory")
        self.dirs.add(dirname)
        return f'257 "{dirname}" created'

    def cwd(self, dirname: str) -> str:
        self.commands.append(("cwd", dirname))
        if dirname not in self.dirs:
            raise ftplib.error_perm(f"550 {dirname}: No such directory")
        return f"250 CWD command successful: {dirname}"

    def delete(self, filename: str) -> str:
        self.commands.append(("delete", filename))
        if filename not in self.files:
            raise ftplib.error_perm(f"550 {filename}: No such file")
        del self.files[filename]
        return "250 DELE command successful"

    def sendcmd(self, cmd: str) -> str:
        self.commands.append(("sendcmd", cmd))
        return "200 Command okay"

    def storbinary(
        self,
        cmd: str,
        fp: io.BufferedReader | io.BytesIO,
        blocksize: int = 8192,
    ) -> str:
        self.commands.append(("storbinary", cmd, blocksize))
        assert cmd.startswith("STOR "), f"Expected STOR command, got: {cmd!r}"
        remote_path = cmd[5:]
        data = fp.read()
        self.files[remote_path] = data
        self.uploads.append((remote_path, data))
        return "226 Transfer complete"

    def quit(self) -> str:
        self.commands.append(("quit",))
        self.closed = True
        return "221 Goodbye"

    def close(self) -> None:
        self.commands.append(("close",))
        self.closed = True


def _stage_mock_title(root: Path, include_icon: bool = True) -> Path:
    title_dir = root / "PPSA99200"
    (title_dir / "sce_module").mkdir(parents=True, exist_ok=True)
    (title_dir / "sce_sys").mkdir(parents=True, exist_ok=True)
    (title_dir / "eboot.bin").write_bytes(b"FSELF_EBOOT")
    (title_dir / "sce_module" / "libc.prx").write_bytes(b"FSELF_LIBC")
    if include_icon:
        (title_dir / "sce_sys" / "icon0.png").write_bytes(b"\x89PNG\r\n\x1a\nICON")
    (title_dir / "sce_sys" / "param.json").write_text('{"titleId": "PPSA99200"}', encoding="utf-8")
    return title_dir


def test_assert_safe_remote_allows_only_dkb_prefixes() -> None:
    assert ALLOWED_REMOTE_PREFIXES == ("/data/homebrew/PPSA99200", "/data/dkb-ps5")
    assert assert_safe_remote("/data/homebrew/PPSA99200/eboot.bin") == "/data/homebrew/PPSA99200/eboot.bin"
    assert assert_safe_remote("/data/dkb-ps5/logs/dkb.log") == "/data/dkb-ps5/logs/dkb.log"
    assert assert_safe_remote("/data/homebrew/PPSA99200") == "/data/homebrew/PPSA99200"
    assert assert_safe_remote("/data/dkb-ps5") == "/data/dkb-ps5"
    assert (
        assert_safe_remote("/data/homebrew/PPSA99200//sce_sys/param.json/")
        == "/data/homebrew/PPSA99200/sce_sys/param.json"
    )


@pytest.mark.parametrize(
    "bad_path",
    [
        "/data/homebrew/PPSA99200/../other/eboot.bin",
        "/data/homebrew/PPSA99200/../../etc/passwd",
        "/data/homebrew/PPSA99200_evil/eboot.bin",
        "/data/homebrew/PPSA00001/eboot.bin",
        "/system/priv/something",
        "relative/path/eboot.bin",
        "/data/homebrew/PPSA99200/./eboot.bin",
        "/data/homebrew",
        "/data",
        "/",
        "",
        "/data/dkb-ps5\\evil",
        "/data/dkb-ps5/bad\nline",
        "/data/dkb-ps5/bad\rline",
        "/data/dkb-ps5/bad\x00nul",
        "/data/dkb-ps5_evil/file",
    ],
)
def test_assert_safe_remote_rejects_traversal_and_unauthorized_paths(bad_path: str) -> None:
    with pytest.raises(ValueError):
        assert_safe_remote(bad_path)


def test_deploy_uploads_param_json_last(tmp_path: Path) -> None:
    title_dir = _stage_mock_title(tmp_path, include_icon=True)
    fake = _FakeFTP()

    uploaded = deploy_phase0_smoke(
        host="192.168.1.50",
        port=2121,
        title_dir=title_dir,
        dry_run=False,
        ftp_factory=lambda: fake,
    )

    expected_order = [
        "/data/homebrew/PPSA99200/eboot.bin",
        "/data/homebrew/PPSA99200/sce_module/libc.prx",
        "/data/homebrew/PPSA99200/sce_sys/icon0.png",
        "/data/homebrew/PPSA99200/sce_sys/param.json",
    ]
    assert uploaded == expected_order
    assert uploaded[-1] == "/data/homebrew/PPSA99200/sce_sys/param.json"
    assert [remote for remote, _ in fake.uploads] == expected_order
    assert fake.pasv is True
    assert fake.closed is True

    mkd_targets = [cmd[1] for cmd in fake.commands if cmd[0] == "mkd"]
    assert "/data" not in mkd_targets
    assert "/data/homebrew" not in mkd_targets
    assert set(mkd_targets) == {
        "/data/dkb-ps5",
        "/data/dkb-ps5/logs",
        "/data/dkb-ps5/mesa-cache",
        "/data/homebrew/PPSA99200",
        "/data/homebrew/PPSA99200/sce_module",
        "/data/homebrew/PPSA99200/sce_sys",
    }
    stor_blocksizes = [cmd[2] for cmd in fake.commands if cmd[0] == "storbinary"]
    assert stor_blocksizes == [512 * 1024] * 4


def test_deploy_dry_run_and_missing_artifacts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    title_dir = _stage_mock_title(tmp_path, include_icon=True)

    def _forbid_network() -> _FakeFTP:
        raise AssertionError("FTP factory must not be called during dry-run")

    planned = deploy_phase0_smoke(
        host="",
        port=2121,
        title_dir=title_dir,
        dry_run=True,
        ftp_factory=_forbid_network,
    )
    assert planned == [
        "/data/homebrew/PPSA99200/eboot.bin",
        "/data/homebrew/PPSA99200/sce_module/libc.prx",
        "/data/homebrew/PPSA99200/sce_sys/icon0.png",
        "/data/homebrew/PPSA99200/sce_sys/param.json",
    ]
    assert planned[-1] == "/data/homebrew/PPSA99200/sce_sys/param.json"

    rc = main(["--dry-run", "--title-dir", str(title_dir)])
    assert rc == 0
    stdout = capsys.readouterr().out
    assert "/data/homebrew/PPSA99200/sce_sys/param.json" in stdout

    # Missing required artifact must raise FileNotFoundError even in dry-run.
    (title_dir / "sce_sys" / "param.json").unlink()
    with pytest.raises(FileNotFoundError):
        deploy_phase0_smoke(
            host="",
            port=2121,
            title_dir=title_dir,
            dry_run=True,
            ftp_factory=_forbid_network,
        )


def test_deploy_redeploy_over_existing_dirs_and_files(tmp_path: Path) -> None:
    title_dir = _stage_mock_title(tmp_path, include_icon=True)
    fake = _FakeFTP()

    # Pre-populate all directories and existing files to simulate a re-deploy.
    for d in PLANNED_REMOTE_DIRS:
        fake.dirs.add(d)
    fake.files["/data/homebrew/PPSA99200/eboot.bin"] = b"OLD_EBOOT"
    fake.files["/data/homebrew/PPSA99200/sce_sys/param.json"] = b"OLD_PARAM"

    uploaded = deploy_phase0_smoke(
        host="192.168.1.50",
        port=2121,
        title_dir=title_dir,
        dry_run=False,
        ftp_factory=lambda: fake,
    )
    assert len(uploaded) == 4
    assert fake.files["/data/homebrew/PPSA99200/eboot.bin"] == b"FSELF_EBOOT"
    assert fake.files["/data/homebrew/PPSA99200/sce_sys/param.json"] == b'{"titleId": "PPSA99200"}'

    # mkd raised error_perm for existing dirs and fell back to cwd.
    cwd_targets = [cmd[1] for cmd in fake.commands if cmd[0] == "cwd"]
    for d in PLANNED_REMOTE_DIRS:
        assert d in cwd_targets

    # delete_quiet deleted existing files prior to STOR.
    delete_targets = [cmd[1] for cmd in fake.commands if cmd[0] == "delete"]
    assert "/data/homebrew/PPSA99200/eboot.bin" in delete_targets
    assert "/data/homebrew/PPSA99200/sce_sys/param.json" in delete_targets


def test_delete_quiet_tolerates_226_reply_and_reraises_other_replies() -> None:
    class _QuirkyDeleteFTP(_FakeFTP):
        def __init__(self, reply_msg: str) -> None:
            super().__init__()
            self._reply_msg = reply_msg

        def delete(self, filename: str) -> str:
            self.commands.append(("delete", filename))
            raise ftplib.error_reply(self._reply_msg)

    fake_226 = _QuirkyDeleteFTP("226 File deleted")
    with DkbFtpDeployer("192.168.1.50", ftp_factory=lambda: fake_226) as deployer:
        deployer.delete_quiet("/data/homebrew/PPSA99200/eboot.bin")

    fake_500 = _QuirkyDeleteFTP("500 Syntax error")
    with DkbFtpDeployer("192.168.1.50", ftp_factory=lambda: fake_500) as deployer:
        with pytest.raises(ftplib.error_reply, match="500 Syntax error"):
            deployer.delete_quiet("/data/homebrew/PPSA99200/eboot.bin")


def test_deploy_chmod_777_on_every_created_directory(tmp_path: Path) -> None:
    title_dir = _stage_mock_title(tmp_path, include_icon=True)
    fake = _FakeFTP()

    deploy_phase0_smoke(
        host="192.168.1.50",
        port=2121,
        title_dir=title_dir,
        dry_run=False,
        ftp_factory=lambda: fake,
    )

    sendcmds = [cmd[1] for cmd in fake.commands if cmd[0] == "sendcmd"]
    for remote_dir in PLANNED_REMOTE_DIRS:
        assert f"SITE CHMOD 777 {remote_dir}" in sendcmds


def test_deploy_without_icon_uploads_three_files_param_last(tmp_path: Path) -> None:
    title_dir = _stage_mock_title(tmp_path, include_icon=False)
    fake = _FakeFTP()

    uploaded = deploy_phase0_smoke(
        host="192.168.1.50",
        port=2121,
        title_dir=title_dir,
        dry_run=False,
        ftp_factory=lambda: fake,
    )

    assert uploaded == [
        "/data/homebrew/PPSA99200/eboot.bin",
        "/data/homebrew/PPSA99200/sce_module/libc.prx",
        "/data/homebrew/PPSA99200/sce_sys/param.json",
    ]
    assert uploaded[-1] == "/data/homebrew/PPSA99200/sce_sys/param.json"
    assert len(fake.uploads) == 3


def test_connect_closes_ftp_when_login_raises() -> None:
    class _FailingLoginFTP(_FakeFTP):
        def login(self, user: str = "", passwd: str = "") -> str:
            raise ftplib.error_perm("530 Login incorrect")

    fake = _FailingLoginFTP()
    deployer = DkbFtpDeployer("192.168.1.50", ftp_factory=lambda: fake)
    with pytest.raises(ftplib.error_perm, match="530 Login incorrect"):
        deployer.connect()
    assert fake.closed is True
    assert deployer._ftp is None


def test_main_without_host_or_env_returns_exit_code_2(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("PS5_HOST", raising=False)
    rc = main([])
    assert rc == 2
    assert "ERROR" in capsys.readouterr().err
