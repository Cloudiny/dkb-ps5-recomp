# dkb-ps5-recomp — Standard PS5 Save Game Manager (Import / Export over FTP).
# SPDX-License-Identifier: GPL-3.0-or-later
"""Safe per-user PS5 save game discovery, export (.zip/folder), and backup-protected import over FTP."""

from __future__ import annotations

import ftplib
import io
import posixpath
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from builder import DATA_SLUG
from builder.ftp_deploy import SUPPORTED_STORAGE_ROOTS, normalize_storage_root

_ALLOWED_SAVE_ROOTS: tuple[str, ...] = tuple(
    f"{root}/{DATA_SLUG}/saves" for root in SUPPORTED_STORAGE_ROOTS
)


@dataclass(frozen=True)
class SaveProfileInfo:
    """One detected PS5 save profile directory under ``<storage>/<DATA_SLUG>/saves``."""

    name: str
    remote_dir: str
    file_count: int
    total_bytes: int

    def label(self) -> str:
        kb = self.total_bytes / 1024.0
        size_str = f"{kb / 1024.0:.2f} MiB" if kb >= 1024.0 else f"{kb:.1f} KiB"
        return f"{self.name} ({self.file_count} files, {size_str})"


def assert_safe_save_remote(remote_path: str) -> str:
    """Ensure *remote_path* is strictly inside ``<storage>/<DATA_SLUG>/saves``."""
    raw = str(remote_path).replace("\\", "/")
    if ".." in raw.split("/"):
        raise PermissionError(f"Refusing path traversal in save path: {remote_path!r}")
    norm = posixpath.normpath(raw)
    for root in _ALLOWED_SAVE_ROOTS:
        if norm == root or norm.startswith(root + "/"):
            return norm
    raise PermissionError(
        f"Refusing save access outside <storage>/{DATA_SLUG}/saves: {remote_path!r}"
    )


def _ftp_connect(host: str, port: int = 2121, timeout: float = 20.0) -> ftplib.FTP:
    ftp = ftplib.FTP()
    ftp.connect(host, int(port), timeout=timeout)
    ftp.login()
    ftp.set_pasv(True)
    return ftp


def _ftp_list_entries(ftp: ftplib.FTP, remote_dir: str) -> list[tuple[str, bool, int]]:
    """Return ``[(name, is_dir, size_bytes), ...]`` for *remote_dir*."""
    lines: list[str] = []
    try:
        ftp.retrlines(f"LIST {remote_dir}", lines.append)
    except ftplib.error_perm:
        return []
    entries: list[tuple[str, bool, int]] = []
    for line in lines:
        parts = line.split(None, 8)
        if len(parts) < 9:
            continue
        name = parts[8].strip()
        if not name or name in (".", ".."):
            continue
        is_dir = line.startswith("d")
        try:
            size = int(parts[4])
        except ValueError:
            size = 0
        entries.append((name, is_dir, size))
    return entries


def _ftp_walk_files(ftp: ftplib.FTP, remote_dir: str, rel_prefix: str = "") -> list[tuple[str, str, int]]:
    """Recursively return ``[(rel_posix_path, full_remote_path, size_bytes), ...]``."""
    out: list[tuple[str, str, int]] = []
    for name, is_dir, size in _ftp_list_entries(ftp, remote_dir):
        full = f"{remote_dir}/{name}"
        rel = f"{rel_prefix}/{name}" if rel_prefix else name
        if is_dir:
            out.extend(_ftp_walk_files(ftp, full, rel))
        else:
            out.append((rel, full, size))
    return out


def _ftp_mkdir_p(ftp: ftplib.FTP, remote_dir: str) -> None:
    safe = assert_safe_save_remote(remote_dir)
    parts = [p for p in safe.split("/") if p]
    cur = ""
    for p in parts:
        cur = f"{cur}/{p}"
        try:
            ftp.mkd(cur)
        except ftplib.error_perm:
            pass


def list_remote_save_profiles(
    host: str,
    port: int = 2121,
    *,
    storage_root: str = "/data",
    timeout: float = 15.0,
) -> list[SaveProfileInfo]:
    """List detected per-user PS5 save profiles under ``<storage>/<DATA_SLUG>/saves``."""
    root = assert_safe_save_remote(f"{normalize_storage_root(storage_root)}/{DATA_SLUG}/saves")
    ftp = _ftp_connect(host, port, timeout=timeout)
    try:
        top = _ftp_list_entries(ftp, root)
        profiles: list[SaveProfileInfo] = []
        loose_files = 0
        loose_bytes = 0
        for name, is_dir, size in top:
            if is_dir:
                pdir = assert_safe_save_remote(f"{root}/{name}")
                files = _ftp_walk_files(ftp, pdir)
                profiles.append(
                    SaveProfileInfo(
                        name=name,
                        remote_dir=pdir,
                        file_count=len(files),
                        total_bytes=sum(sz for _, _, sz in files),
                    )
                )
            else:
                loose_files += 1
                loose_bytes += size
        if loose_files > 0:
            profiles.append(
                SaveProfileInfo(
                    name="(root)",
                    remote_dir=root,
                    file_count=loose_files,
                    total_bytes=loose_bytes,
                )
            )
        profiles.sort(key=lambda p: (p.name == "(root)", p.name))
        return profiles
    finally:
        try:
            ftp.quit()
        except Exception:
            pass


def export_saves_from_ps5(
    host: str,
    port: int,
    out_path: Path,
    *,
    profile: str | None = None,
    storage_root: str = "/data",
    progress_cb: Callable[[str], None] | None = None,
    timeout: float = 30.0,
) -> dict[str, object]:
    """Export PS5 save files (100% read-only on PS5) to a local ``.zip`` archive or folder."""
    log = progress_cb or (lambda _m: None)
    saves_root = assert_safe_save_remote(f"{normalize_storage_root(storage_root)}/{DATA_SLUG}/saves")
    if profile and profile != "(root)":
        remote_dir = assert_safe_save_remote(f"{saves_root}/{profile}")
    else:
        remote_dir = saves_root

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ftp = _ftp_connect(host, port, timeout=timeout)
    try:
        files = _ftp_walk_files(ftp, remote_dir)
        if not files:
            raise FileNotFoundError(f"No save files found on PS5 at {remote_dir}")
        total_bytes = 0
        if out_path.suffix.lower() == ".zip":
            tmp_zip = out_path.with_suffix(".zip.tmp")
            with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for rel, full, _ in files:
                    buf = io.BytesIO()
                    ftp.retrbinary(f"RETR {full}", buf.write)
                    data = buf.getvalue()
                    zf.writestr(rel, data)
                    total_bytes += len(data)
            tmp_zip.replace(out_path)
        else:
            out_path.mkdir(parents=True, exist_ok=True)
            for rel, full, _ in files:
                dst = out_path / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                buf = io.BytesIO()
                ftp.retrbinary(f"RETR {full}", buf.write)
                data = buf.getvalue()
                dst.write_bytes(data)
                total_bytes += len(data)
        log(f"[saves] Exported {len(files)} files ({total_bytes / 1024.0:.1f} KiB) from {remote_dir} -> {out_path}")
        return {
            "profile": profile or "(root)",
            "remote_dir": remote_dir,
            "out_path": str(out_path),
            "files": len(files),
            "bytes": total_bytes,
        }
    finally:
        try:
            ftp.quit()
        except Exception:
            pass


def _collect_local_save_files(src_path: Path, tmp_dir: Path) -> list[tuple[str, Path]]:
    """Return ``[(rel_posix_path, local_file_path), ...]`` from a local folder or ``.zip`` archive."""
    src_path = Path(src_path)
    if src_path.is_file() and src_path.suffix.lower() == ".zip":
        extract_root = tmp_dir / "zip_extract"
        extract_root.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(src_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = posixpath.normpath(info.filename.replace("\\", "/")).lstrip("/")
                if not rel or rel == "." or rel.startswith("../") or "/../" in rel:
                    raise ValueError(f"Unsafe path in save archive: {info.filename!r}")
                dst = extract_root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_f:
                    dst.write_bytes(src_f.read())
        src_path = extract_root

    if not src_path.is_dir():
        raise FileNotFoundError(f"Save source must be a folder or .zip archive: {src_path}")

    items: list[tuple[str, Path]] = []
    for p in sorted(src_path.rglob("*")):
        if p.is_file():
            rel = p.relative_to(src_path).as_posix()
            items.append((rel, p))
    if not items:
        raise ValueError(f"No save files found inside {src_path}")
    return items


def import_saves_to_ps5(
    host: str,
    port: int,
    src_path: Path,
    *,
    profile: str = "default",
    storage_root: str = "/data",
    backup_zip: Path | None = None,
    progress_cb: Callable[[str], None] | None = None,
    timeout: float = 30.0,
) -> dict[str, object]:
    """Import local Switch/PC/PS5 saves (folder or ``.zip``) into PS5 with mandatory pre-import backup."""
    log = progress_cb or (lambda _m: None)
    saves_root = assert_safe_save_remote(f"{normalize_storage_root(storage_root)}/{DATA_SLUG}/saves")
    if profile and profile != "(root)":
        remote_dir = assert_safe_save_remote(f"{saves_root}/{profile}")
    else:
        remote_dir = saves_root

    src_path = Path(src_path)
    with tempfile.TemporaryDirectory(prefix="ps5-save-import-") as tmp:
        items = _collect_local_save_files(src_path, Path(tmp))

        # Mandatory pre-import backup of any existing remote save files
        created_backup: str | None = None
        ftp = _ftp_connect(host, port, timeout=timeout)
        try:
            existing = _ftp_walk_files(ftp, remote_dir)
            if existing:
                ts = time.strftime("%Y%m%d-%H%M%S")
                safe_prof = (profile or "root").replace("(", "").replace(")", "")
                bk_path = (
                    Path(backup_zip)
                    if backup_zip is not None
                    else (src_path.parent / f"{DATA_SLUG}-{safe_prof}-backup-{ts}.zip")
                )
                bk_path.parent.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(bk_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    for rel, full, _ in existing:
                        buf = io.BytesIO()
                        ftp.retrbinary(f"RETR {full}", buf.write)
                        zf.writestr(rel, buf.getvalue())
                created_backup = str(bk_path)
                log(f"[saves] Backed up {len(existing)} existing PS5 save files -> {bk_path}")

            _ftp_mkdir_p(ftp, remote_dir)
            total_bytes = 0
            for rel, local_file in items:
                target = assert_safe_save_remote(f"{remote_dir}/{rel}")
                parent_dir = posixpath.dirname(target)
                if parent_dir != remote_dir:
                    _ftp_mkdir_p(ftp, parent_dir)
                data = local_file.read_bytes()
                ftp.storbinary(f"STOR {target}", io.BytesIO(data))
                total_bytes += len(data)
            log(f"[saves] Imported {len(items)} files ({total_bytes / 1024.0:.1f} KiB) -> {remote_dir}")
            return {
                "profile": profile or "(root)",
                "remote_dir": remote_dir,
                "files": len(items),
                "bytes": total_bytes,
                "backup_zip": created_backup,
            }
        finally:
            try:
                ftp.quit()
            except Exception:
                pass
