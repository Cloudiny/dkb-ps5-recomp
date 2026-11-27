#!/usr/bin/env python3
"""Safe PS5 FTP deployer for the Phase 0 PPSA99200 smoke bundle."""

from __future__ import annotations

import argparse
import ftplib
import os
import posixpath
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TITLE_DIR = PROJECT_ROOT / "out" / "PPSA99200"
TITLE_ID = "PPSA99200"
REMOTE_TITLE_ROOT = f"/data/homebrew/{TITLE_ID}"
REMOTE_DATA_ROOT = "/data/dkb-ps5"

ALLOWED_REMOTE_PREFIXES: tuple[str, ...] = (
    "/data/homebrew/PPSA99200",
    "/data/dkb-ps5",
)

PLANNED_REMOTE_DIRS: tuple[str, ...] = (
    "/data/dkb-ps5",
    "/data/dkb-ps5/logs",
    "/data/dkb-ps5/mesa-cache",
    "/data/homebrew/PPSA99200",
    "/data/homebrew/PPSA99200/sce_module",
    "/data/homebrew/PPSA99200/sce_sys",
)


def assert_safe_remote(remote_path: str) -> str:
    """Validate and normalize *remote_path*, restricting it to DKB PS5 prefixes."""
    if not isinstance(remote_path, str) or not remote_path:
        raise ValueError(f"Unsafe empty remote path: {remote_path!r}")
    if "\\" in remote_path:
        raise ValueError(f"Backslashes are not allowed in remote path: {remote_path!r}")
    if "\x00" in remote_path or any(ord(ch) < 32 or ord(ch) == 127 for ch in remote_path):
        raise ValueError(f"Control characters are not allowed in remote path: {remote_path!r}")
    if not remote_path.startswith("/"):
        raise ValueError(f"Remote path must be absolute: {remote_path!r}")

    segments = remote_path.split("/")
    if any(seg in (".", "..") for seg in segments):
        raise ValueError(f"Dot traversal segments are not allowed in remote path: {remote_path!r}")

    norm = posixpath.normpath(remote_path)
    if not any(norm == prefix or norm.startswith(prefix + "/") for prefix in ALLOWED_REMOTE_PREFIXES):
        raise ValueError(
            f"Remote path {norm!r} is outside allowed prefixes {ALLOWED_REMOTE_PREFIXES}"
        )
    return norm


def _matching_prefix(norm_path: str) -> str:
    for prefix in ALLOWED_REMOTE_PREFIXES:
        if norm_path == prefix or norm_path.startswith(prefix + "/"):
            return prefix
    raise ValueError(f"Remote path {norm_path!r} does not match allowed prefixes")


class DkbFtpDeployer:
    """Passive FTP client strictly confined to DKB PS5 directories."""

    def __init__(
        self,
        host: str,
        port: int = 2121,
        timeout: float = 30.0,
        ftp_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._ftp_factory: Callable[[], Any] = ftp_factory or ftplib.FTP
        self._ftp: Any | None = None

    def connect(self) -> None:
        if self._ftp is not None:
            return
        ftp = self._ftp_factory()
        ftp.connect(self.host, self.port, timeout=self.timeout)
        try:
            ftp.login()
            ftp.set_pasv(True)
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass
            raise
        self._ftp = ftp

    def __enter__(self) -> DkbFtpDeployer:
        self.connect()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def _require_ftp(self) -> Any:
        if self._ftp is None:
            raise RuntimeError("FTP connection is not open")
        return self._ftp

    def mkdir_p(self, remote_dir: str) -> None:
        """Create *remote_dir* starting from its allowed prefix without touching parent dirs."""
        norm = assert_safe_remote(remote_dir)
        prefix = _matching_prefix(norm)
        ftp = self._require_ftp()

        targets = [prefix]
        rel = norm[len(prefix) :].strip("/")
        if rel:
            cur = prefix
            for part in rel.split("/"):
                cur = f"{cur}/{part}"
                targets.append(cur)

        for target in targets:
            safe_target = assert_safe_remote(target)
            try:
                ftp.mkd(safe_target)
            except ftplib.error_perm as mkd_exc:
                try:
                    ftp.cwd(safe_target)
                except ftplib.error_perm:
                    raise mkd_exc

    def delete_quiet(self, remote_path: str) -> None:
        safe = assert_safe_remote(remote_path)
        ftp = self._require_ftp()
        try:
            ftp.delete(safe)
        except ftplib.error_perm:
            pass
        except ftplib.error_reply as exc:
            if not str(exc).startswith("226"):
                raise

    def chmod_777(self, remote_path: str) -> None:
        safe = assert_safe_remote(remote_path)
        ftp = self._require_ftp()
        try:
            ftp.sendcmd(f"SITE CHMOD 777 {safe}")
        except ftplib.error_perm:
            pass

    def upload_file(
        self,
        local_path: Path,
        remote_path: str,
        blocksize: int = 512 * 1024,
    ) -> str:
        safe = assert_safe_remote(remote_path)
        if not local_path.is_file():
            raise FileNotFoundError(f"Missing local artifact: {local_path}")
        ftp = self._require_ftp()

        self.delete_quiet(safe)
        with local_path.open("rb") as fp:
            ftp.storbinary(f"STOR {safe}", fp, blocksize=blocksize)
        self.chmod_777(safe)
        return safe

    def close(self) -> None:
        if self._ftp is None:
            return
        ftp = self._ftp
        self._ftp = None
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass


def _build_upload_plan(title_dir: Path) -> list[tuple[Path, str]]:
    eboot = title_dir / "eboot.bin"
    libc_prx = title_dir / "sce_module" / "libc.prx"
    param_json = title_dir / "sce_sys" / "param.json"
    icon0 = title_dir / "sce_sys" / "icon0.png"

    for required in (eboot, libc_prx, param_json):
        if not required.is_file():
            raise FileNotFoundError(f"Missing required deployment artifact: {required}")

    plan: list[tuple[Path, str]] = [
        (eboot, assert_safe_remote(f"{REMOTE_TITLE_ROOT}/eboot.bin")),
        (libc_prx, assert_safe_remote(f"{REMOTE_TITLE_ROOT}/sce_module/libc.prx")),
    ]
    if icon0.is_file():
        plan.append((icon0, assert_safe_remote(f"{REMOTE_TITLE_ROOT}/sce_sys/icon0.png")))

    # param.json MUST be uploaded last so the PS5 launcher only sees a complete title bundle.
    plan.append((param_json, assert_safe_remote(f"{REMOTE_TITLE_ROOT}/sce_sys/param.json")))
    return plan


def deploy_phase0_smoke(
    host: str,
    port: int = 2121,
    title_dir: Path = DEFAULT_TITLE_DIR,
    dry_run: bool = False,
    ftp_factory: Callable[[], Any] | None = None,
) -> list[str]:
    """Deploy the Phase 0 smoke title bundle to PS5 over FTP (or plan in dry-run mode)."""
    title_dir = Path(title_dir)
    upload_plan = _build_upload_plan(title_dir)
    safe_dirs = [assert_safe_remote(d) for d in PLANNED_REMOTE_DIRS]

    if dry_run:
        return [remote for _, remote in upload_plan]

    if not host or not host.strip():
        raise ValueError("PS5 host is required when dry_run is False")

    uploaded: list[str] = []
    with DkbFtpDeployer(host=host.strip(), port=port, ftp_factory=ftp_factory) as deployer:
        for remote_dir in safe_dirs:
            deployer.mkdir_p(remote_dir)
            deployer.chmod_777(remote_dir)
        for local_path, remote_path in upload_plan:
            uploaded.append(deployer.upload_file(local_path, remote_path))
    return uploaded


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Safely deploy Phase 0 PPSA99200 smoke bundle to PS5 over FTP.",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("PS5_HOST", ""),
        help="PS5 IP/hostname running ftpsrv (defaults to PS5_HOST env var).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=2121,
        help="PS5 ftpsrv port (default: 2121).",
    )
    parser.add_argument(
        "--title-dir",
        type=Path,
        default=DEFAULT_TITLE_DIR,
        help=f"Local PPSA99200 staging directory (default: {DEFAULT_TITLE_DIR}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate artifacts and print planned remote paths without connecting.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not args.dry_run and not args.host.strip():
        print("ERROR: --host or PS5_HOST is required unless --dry-run is specified.", file=sys.stderr)
        return 2

    paths = deploy_phase0_smoke(
        host=args.host,
        port=args.port,
        title_dir=args.title_dir,
        dry_run=args.dry_run,
    )

    mode = "dry-run" if args.dry_run else "uploaded"
    for remote_dir in PLANNED_REMOTE_DIRS:
        print(f"[{mode}] mkdir {remote_dir}")
    for remote_path in paths:
        print(f"[{mode}] {remote_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
