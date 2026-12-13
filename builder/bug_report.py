# dkb-ps5-recomp — Universal PS5 Log Extractor & Pre-Filled GitHub Issue Helper.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only PS5 FTP log collection, PII/LAN sanitization, .zip diagnostic bundling, and pre-filled GitHub Issues."""

from __future__ import annotations

import ftplib
import io
import os
import platform
import re
import shutil
import subprocess
import urllib.parse
import webbrowser
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from builder import (
    APP_NAME,
    DATA_SLUG,
    DISPLAY_TITLE,
    GITHUB_REPO,
    INI_NAME,
    PORT_SLUG,
    TITLE_ID,
    __version__,
)
from builder.ftp_deploy import DkbFullFtpDeployer, normalize_storage_root

MAX_LOG_BYTES_PER_FILE = 16 * 1024 * 1024  # 16 MiB safety cap per log file
MAX_GITHUB_BODY_CHARS = 5200  # Keep full issue URL safely under browser/GitHub ~8 KiB limit
ALLOWED_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"})

_LAN_IP_RE = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})\b"
)
_UNIX_HOME_RE = re.compile(r"(/(?:home|Users)/)[^/\s\"']+")
_WIN_HOME_RE = re.compile(r"([A-Za-z]:\\Users\\|/mnt/[a-zA-Z]/Users/)[^\\/\s\"']+")


@dataclass
class BugReportResult:
    zip_path: Path
    issue_url: str
    issue_title: str
    issue_body: str
    collected_logs: list[str] = field(default_factory=list)
    attached_images: list[str] = field(default_factory=list)
    ps5_connected: bool = False


def sanitize_text(text: str) -> str:
    """Redact local LAN IPs and OS usernames from diagnostic logs before sharing."""
    out = _LAN_IP_RE.sub("<LAN_IP>", text)
    out = _UNIX_HOME_RE.sub(r"\1<USER>", out)
    out = _WIN_HOME_RE.sub(r"\1<USER>", out)
    return out


def is_wsl2() -> bool:
    """Return True when running inside Windows Subsystem for Linux."""
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
    except OSError:
        return False


def resolve_github_repo(github_repo: str | None = None) -> str:
    """Resolve owner/repo slug for GitHub Issues URL."""
    raw = (github_repo if github_repo is not None else GITHUB_REPO).strip()
    raw = raw.removeprefix("https://github.com/").removeprefix("http://github.com/").strip("/")
    if raw.endswith(".git"):
        raw = raw[:-4]
    if "/" not in raw:
        return f"Cloudiny/{PORT_SLUG}-ps5-recomp"
    return raw


def _parse_ftp_list_names(lines: list[str]) -> list[str]:
    names: list[str] = []
    for ln in lines:
        if ln.startswith("d"):
            continue
        parts = ln.split(None, 8)
        if len(parts) >= 9:
            name = parts[8].strip()
            if name not in (".", ".."):
                names.append(name)
    return names


def fetch_ps5_logs(
    host: str,
    port: int = 2121,
    *,
    storage_root: str = "/mnt/ext1",
    ftp_factory: Callable[[], Any] | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> dict[str, bytes]:
    """Read-only FTP fetch of PS5 runtime logs and active INI from both <storage> and /data."""
    log = progress_cb or (lambda _m: None)
    clean_host = host.strip()
    if not clean_host:
        return {}

    norm_storage = normalize_storage_root(storage_root)
    candidate_roots: list[str] = [norm_storage]
    if "/data" not in candidate_roots:
        candidate_roots.append("/data")

    collected: dict[str, bytes] = {}
    with DkbFullFtpDeployer(host=clean_host, port=port, ftp_factory=ftp_factory) as deployer:
        ftp = deployer._require_ftp()
        for root in candidate_roots:
            tag = root.strip("/").replace("/", "_") or "root"
            data_dir = f"{root}/{DATA_SLUG}"
            logs_dir = f"{data_dir}/logs"

            # 1. Fetch *.log / *.txt files in logs/ (strictly read-only, never touches saves/game/romfs)
            listing: list[str] = []
            try:
                ftp.retrlines(f"LIST {logs_dir}", listing.append)
            except ftplib.all_errors:
                listing = []

            for fname in _parse_ftp_list_names(listing):
                low = fname.lower()
                if not (low.endswith(".log") or low.endswith(".log.prev") or low.endswith(".txt")):
                    continue
                remote = f"{logs_dir}/{fname}"
                buf = io.BytesIO()
                try:
                    def _append(chunk: bytes, _buf: io.BytesIO = buf) -> None:
                        if _buf.tell() < MAX_LOG_BYTES_PER_FILE:
                            _buf.write(chunk[: max(0, MAX_LOG_BYTES_PER_FILE - _buf.tell())])

                    ftp.retrbinary(f"RETR {remote}", _append)
                    raw = buf.getvalue()
                    if raw:
                        key = f"{tag}/{fname}"
                        collected[key] = raw
                        log(f"[bugreport] Pulled {remote} ({len(raw):,} B)")
                except ftplib.all_errors:
                    continue

            # 2. Fetch active port INI (e.g. dkb.ini)
            ini_remote = f"{data_dir}/{INI_NAME}"
            buf_ini = io.BytesIO()
            try:
                ftp.retrbinary(f"RETR {ini_remote}", buf_ini.write)
                if buf_ini.getvalue():
                    collected[f"{tag}/{INI_NAME}"] = buf_ini.getvalue()
                    log(f"[bugreport] Pulled {ini_remote} ({len(buf_ini.getvalue()):,} B)")
            except ftplib.all_errors:
                pass

    return collected


def _extract_log_excerpt(logs: dict[str, bytes]) -> str:
    """Extract compact, sanitized crash + boot error excerpt suitable for GitHub Issue body."""
    sections: list[str] = []

    # Priority 1: ps5_crash.log (if non-empty)
    for k, raw in sorted(logs.items()):
        if k.endswith("ps5_crash.log"):
            txt = sanitize_text(raw.decode("utf-8", errors="replace").strip())
            if txt:
                sections.append(f"### Crash Log (`{k}`)\n```text\n{txt[:1200]}\n```")
                break

    # Priority 2: main boot/runtime log tail + warnings/errors
    boot_key = next(
        (
            k
            for k in sorted(logs.keys())
            if k.endswith(f"/{PORT_SLUG}_ps5.log")
            or k.endswith(f"/{PORT_SLUG}.log")
            or k.endswith("_boot.log")
            or k.endswith("/app.log")
            or k.endswith("/ps5.log")
        ),
        None,
    )
    if boot_key is not None:
        lines = sanitize_text(logs[boot_key].decode("utf-8", errors="replace")).splitlines()
        err_lines = [
            ln for ln in lines
            if any(tok in ln for tok in ("FATAL", "ERROR", " W ", " E ", "crash", "SIG", "missing", "failed"))
        ][-12:]
        tail_lines = lines[-18:]
        merged: list[str] = []
        seen: set[str] = set()
        for ln in err_lines + tail_lines:
            if ln not in seen:
                seen.add(ln)
                merged.append(ln)
        snippet = "\n".join(merged[-24:])
        if snippet:
            sections.append(f"### Log Excerpt (`{boot_key}`)\n```text\n{snippet[:2000]}\n```")

    return "\n\n".join(sections)


def build_github_issue_url(
    *,
    title: str,
    body: str,
    github_repo: str | None = None,
    labels: tuple[str, ...] = ("bug",),
) -> str:
    """Build a pre-filled GitHub New Issue URL (Option A — zero tokens/auth required)."""
    repo = resolve_github_repo(github_repo)
    clipped_body = body
    if len(clipped_body) > MAX_GITHUB_BODY_CHARS:
        clipped_body = clipped_body[: MAX_GITHUB_BODY_CHARS - 80] + "\n\n_(truncated — see attached diagnostic .zip)_"
    params = {
        "title": title.strip() or f"[{TITLE_ID}] Bug Report",
        "body": clipped_body,
    }
    if labels:
        params["labels"] = ",".join(labels)
    return f"https://github.com/{repo}/issues/new?{urllib.parse.urlencode(params)}"


def create_bug_report_bundle(
    *,
    title: str,
    description: str,
    out_dir: Path,
    images: list[Path] | None = None,
    ps5_host: str | None = None,
    ps5_port: int = 2121,
    storage_root: str = "/mnt/ext1",
    builder_log_text: str = "",
    config_summary: dict[str, str] | None = None,
    github_repo: str | None = None,
    ftp_factory: Callable[[], Any] | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> BugReportResult:
    """Collect PS5 logs (read-only), sanitize, pack diagnostic .zip, and build pre-filled GitHub Issue URL."""
    log = progress_cb or (lambda _m: None)
    out_dir = Path(out_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    ps5_logs: dict[str, bytes] = {}
    ps5_ok = False
    if ps5_host and ps5_host.strip():
        try:
            ps5_logs = fetch_ps5_logs(
                ps5_host.strip(),
                ps5_port,
                storage_root=storage_root,
                ftp_factory=ftp_factory,
                progress_cb=progress_cb,
            )
            ps5_ok = True
        except Exception as exc:  # noqa: BLE001
            log(f"[bugreport] PS5 FTP log fetch skipped ({exc}); bundling local diagnostics only.")

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    zip_path = out_dir / f"bugreport_{TITLE_ID}_{ts}.zip"

    host_os = f"Windows (WSL2: {os.environ.get('WSL_DISTRO_NAME', 'Linux')})" if is_wsl2() else f"{platform.system()} {platform.release()}"
    env_rows: list[tuple[str, str]] = [
        ("Port", f"{DISPLAY_TITLE} (`{TITLE_ID}`)"),
        ("Builder", f"{APP_NAME} `v{__version__}`"),
        ("Host OS", host_os),
        ("PS5 Storage", normalize_storage_root(storage_root)),
        ("PS5 Logs Pulled", f"{len(ps5_logs)} file(s)" if ps5_ok else "Offline / not connected"),
    ]
    if config_summary:
        for k, v in config_summary.items():
            env_rows.append((str(k), sanitize_text(str(v))))

    env_txt = "\n".join(f"{k}: {v}" for k, v in env_rows) + "\n"
    attached_imgs: list[str] = []

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("environment.txt", env_txt)
        if description.strip():
            zf.writestr("user_description.txt", sanitize_text(description.strip()) + "\n")
        if builder_log_text.strip():
            zf.writestr("builder_console.log", sanitize_text(builder_log_text))
        for rel_name, raw in sorted(ps5_logs.items()):
            sanitized = sanitize_text(raw.decode("utf-8", errors="replace"))
            zf.writestr(f"ps5_logs/{rel_name}", sanitized.encode("utf-8"))
        for img in images or []:
            img_p = Path(img).expanduser()
            if img_p.is_file() and img_p.suffix.lower() in ALLOWED_IMAGE_EXTS:
                arc_name = f"screenshots/{img_p.name}"
                zf.write(img_p, arcname=arc_name)
                attached_imgs.append(img_p.name)

    env_table = "\n".join(f"| **{k}** | {v} |" for k, v in env_rows)
    clean_desc = sanitize_text(description.strip()) or "_No description provided._"
    excerpt = _extract_log_excerpt(ps5_logs)

    attach_note = f"`{zip_path.name}`"
    if attached_imgs:
        attach_note += f" + screenshots ({', '.join(attached_imgs)})"

    body_parts = [
        "## Description / Steps to Reproduce",
        clean_desc,
        "",
        "## Environment",
        "| Field | Value |",
        "|---|---|",
        env_table,
    ]
    if excerpt:
        body_parts.extend(["", excerpt])
    body_parts.extend(
        [
            "",
            "## Diagnostic Bundle & Screenshots",
            f"> Drag and drop {attach_note} here before clicking **Submit new issue**.",
        ]
    )
    issue_body = "\n".join(body_parts).strip() + "\n"
    issue_title = title.strip() or f"[{TITLE_ID}] Bug report"
    if TITLE_ID not in issue_title:
        issue_title = f"[{TITLE_ID}] {issue_title}"

    issue_url = build_github_issue_url(title=issue_title, body=issue_body, github_repo=github_repo)
    log(f"[bugreport] Created diagnostic bundle -> {zip_path} ({zip_path.stat().st_size:,} B)")
    return BugReportResult(
        zip_path=zip_path,
        issue_url=issue_url,
        issue_title=issue_title,
        issue_body=issue_body,
        collected_logs=sorted(ps5_logs.keys()),
        attached_images=attached_imgs,
        ps5_connected=ps5_ok,
    )


def open_url_in_browser(url: str) -> bool:
    """Open URL in host browser (supports both native Linux and Windows browser from WSL2)."""
    if is_wsl2():
        for cmd in (
            ["powershell.exe", "-NoProfile", "-Command", f"Start-Process '{url}'"],
            ["cmd.exe", "/c", "start", "", url],
        ):
            if shutil.which(cmd[0]):
                try:
                    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:
                    continue
    try:
        if webbrowser.open(url):
            return True
    except Exception:  # noqa: BLE001
        pass
    if shutil.which("xdg-open"):
        try:
            subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            pass
    return False


def open_folder_in_file_manager(folder: Path) -> bool:
    """Open folder in OS file manager so user can drag-and-drop the diagnostic .zip + screenshots."""
    target = Path(folder).expanduser().resolve()
    if is_wsl2() and shutil.which("explorer.exe"):
        try:
            win_path = subprocess.check_output(["wslpath", "-w", str(target)], text=True).strip()
            subprocess.Popen(["explorer.exe", win_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:  # noqa: BLE001
            pass
    if shutil.which("xdg-open"):
        try:
            subprocess.Popen(["xdg-open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            pass
    return False
