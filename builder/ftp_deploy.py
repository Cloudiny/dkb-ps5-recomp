# dkb-ps5-recomp — Full, save-safe, incremental PS5 FTP deployer for PPSA99200.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Safe incremental FTP deployer for the full Donkey Kong Bananza PS5 bundle."""

from __future__ import annotations

import ftplib
import posixpath
import re
import tempfile
import uuid
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from builder import DATA_SLUG, INI_NAME, PROJECT_ROOT, REMOTE_DATA_ROOT, REMOTE_TITLE_ROOT, TITLE_ID

DEFAULT_TITLE_DIR = PROJECT_ROOT / "out" / f"{TITLE_ID}-vulkan"
PROMPTS_DIR_NAMES: dict[str, str] = {
    "western": "romfs-patches-ps",
    "nintendo": "romfs-patches-ps-nintendo",
}
DEFAULT_PROMPTS_DIR = PROJECT_ROOT / "build" / PROMPTS_DIR_NAMES["western"]
DEFAULT_PROMPTS_NINTENDO_DIR = PROJECT_ROOT / "build" / PROMPTS_DIR_NAMES["nintendo"]
DEFAULT_SHADER_CACHE_DIR = PROJECT_ROOT / "build" / "shader-cache"

SUPPORTED_STORAGE_ROOTS: tuple[str, ...] = (
    "/data",
    "/mnt/ext1",
    "/mnt/ext0",
    "/mnt/usb0",
)

STORAGE_LABELS: dict[str, tuple[str, str]] = {
    "/data": ("SSD Interno (/data)", "Internal SSD (/data)"),
    "/mnt/ext1": (
        "SSD M.2 NVMe (/mnt/ext1) — sobrevive formateo PS5",
        "M.2 NVMe SSD (/mnt/ext1) — survives PS5 format",
    ),
    "/mnt/ext0": (
        "Almacenamiento USB Extendido (/mnt/ext0)",
        "Extended USB Storage (/mnt/ext0)",
    ),
    "/mnt/usb0": ("Unidad USB (/mnt/usb0)", "USB Drive (/mnt/usb0)"),
}

ALWAYS_UPLOAD_NAMES: frozenset[str] = frozenset(
    {
        "dkb_xlate.id",
        "dkb.ini",
        "dkb_data_root.txt",
        "param.json",
        "manifest.tsv",
        "eboot.bin",
        "pic0.dds",
        "pic1.dds",
        "icon0.png",
        "shader-cache.pack",
    }
)
STAGED_UPLOAD_NAMES: frozenset[str] = frozenset(
    {
        "romfs.bin",
        "shader-cache.pack",
    }
)
SIZE_SKIP_MIN_BYTES = 65536  # 64 KiB


def _is_staged_upload(remote_path: str) -> bool:
    base = posixpath.basename(remote_path)
    return base in STAGED_UPLOAD_NAMES or base.endswith(".ffpkg")


def normalize_storage_root(storage_root: str | None) -> str:
    """Normalize and validate a PS5 storage root (`/data`, `/mnt/ext1`, `/mnt/ext0`, `/mnt/usb0`)."""
    norm = "/" + (storage_root or "/data").strip().strip("/")
    if norm not in SUPPORTED_STORAGE_ROOTS:
        raise ValueError(
            f"Unsupported PS5 storage root: {storage_root!r}. "
            f"Choose one of: {', '.join(SUPPORTED_STORAGE_ROOTS)}"
        )
    return norm


def storage_paths(storage_root: str | None = "/data") -> tuple[str, str]:
    """Return ``(remote_title_dir, remote_data_dir)`` for the chosen PS5 storage root."""
    root = normalize_storage_root(storage_root)
    return f"{root}/homebrew/{TITLE_ID}", f"{root}/dkb-ps5"


def planned_dirs_for_storage(storage_root: str | None = "/data") -> tuple[str, ...]:
    """Return all target PS5 directories to create/ensure for *storage_root*."""
    title_root, data_root = storage_paths(storage_root)
    return (
        data_root,
        f"{data_root}/logs",
        f"{data_root}/mesa-cache",
        f"{data_root}/shader-cache",
        f"{data_root}/romfs-patches-ps",
        f"{data_root}/romfs-patches-ps-nintendo",
        f"{data_root}/mods",
        f"{data_root}/game",
        f"{data_root}/game/exefs",
        f"{data_root}/game/romfs",
        f"{data_root}/aoc-0",
        f"{data_root}/saves",
        title_root,
        f"{title_root}/sce_module",
        f"{title_root}/sce_sys",
    )


APPMETA_TITLE_ROOT = f"/user/appmeta/{TITLE_ID}"

ALLOWED_REMOTE_PREFIXES: tuple[str, ...] = (
    *(
        prefix
        for root in SUPPORTED_STORAGE_ROOTS
        for prefix in storage_paths(root)
    ),
    APPMETA_TITLE_ROOT,
)
ALLOWED_FFPKG_PATHS: tuple[str, ...] = tuple(
    f"{root}/homebrew/{TITLE_ID}.ffpkg" for root in SUPPORTED_STORAGE_ROOTS
)
_FFPKG_PART_RE = re.compile(
    r"^(?:" + "|".join(re.escape(p) for p in ALLOWED_FFPKG_PATHS) + r")\.[0-9a-f]{32}\.part$"
)

PROTECTED_SAVE_PREFIX = f"{REMOTE_DATA_ROOT}/saves"
PROTECTED_SAVE_PREFIXES: tuple[str, ...] = tuple(
    f"{storage_paths(root)[1]}/saves" for root in SUPPORTED_STORAGE_ROOTS
)

PLANNED_REMOTE_DIRS: tuple[str, ...] = planned_dirs_for_storage("/data")


def discover_ps5_storages(
    host: str,
    port: int = 2121,
    timeout: float = 6.0,
    ftp_factory: Callable[[], Any] | None = None,
) -> list[tuple[str, str, str]]:
    """Probe the PS5 over passive FTP and return available ``(root, label_es, label_en)`` drives."""
    ftp = ftp_factory() if ftp_factory is not None else ftplib.FTP()
    ftp.connect(host.strip(), port, timeout=timeout)
    ftp.login()
    ftp.set_pasv(True)
    found: list[tuple[str, str, str]] = [("/data", *STORAGE_LABELS["/data"])]
    try:
        for root in ("/mnt/ext1", "/mnt/ext0", "/mnt/usb0"):
            lines: list[str] = []
            try:
                ftp.retrlines(f"LIST {root}", lines.append)
            except Exception:
                continue
            entries = [
                cols[8].strip()
                for line in lines
                for cols in (line.split(None, 8),)
                if len(cols) >= 9 and cols[8].strip() not in (".", "..")
            ]
            if entries:
                found.append((root, *STORAGE_LABELS[root]))
    finally:
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass
    return found


def prompts_dir_name_for_layout(layout: str = "western") -> str:
    """Map layout ('western'|'nintendo') to upstream romfs.c:500-525 overlay folder name."""
    if layout not in PROMPTS_DIR_NAMES:
        raise ValueError(f"Unsupported prompts layout {layout!r}; expected one of {tuple(PROMPTS_DIR_NAMES)}")
    return PROMPTS_DIR_NAMES[layout]


def default_prompts_dir(layout: str = "western") -> Path:
    """Return local build overlay directory for *layout*."""
    return PROJECT_ROOT / "build" / prompts_dir_name_for_layout(layout)


def should_skip_by_size(
    remote_path: str,
    local_size: int,
    remote_size: int | None,
    *,
    force: bool = False,
) -> bool:
    """Return True if *remote_path* may be skipped by matching FTP SIZE.

    Small files (<= 64 KiB) and mutable/rebuilt artifacts in ALWAYS_UPLOAD_NAMES
    (e.g. ``eboot.bin``, ``pic0.dds``, ``pic1.dds``, ``icon0.png``, ``shader-cache.pack``,
    ``dkb_xlate.id``, ``dkb.ini``, ``param.json``, ``manifest.tsv``) are always uploaded
    so same-size updates are never skipped.
    """
    if force or remote_size is None:
        return False
    if local_size <= SIZE_SKIP_MIN_BYTES:
        return False
    if posixpath.basename(remote_path) in ALWAYS_UPLOAD_NAMES:
        return False
    return remote_size == local_size


class ProtectedSavePathError(PermissionError, ValueError):
    """Raised when an operation attempts to write or delete inside /data/dkb-ps5/saves/."""


SaveProtectionError = ProtectedSavePathError


@dataclass
class DeployResult:
    """Summary returned by :func:`deploy_full_title`."""

    uploaded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    dirs: list[str] = field(default_factory=list)
    dry_run: bool = False


@dataclass(frozen=True)
class InstalledTitleInfo:
    """Detected installation state of *TITLE_ID* on a connected PS5 over passive FTP."""

    title_id: str
    storage_root: str
    title_root: str
    data_root: str
    has_eboot: bool
    has_param_json: bool
    has_appmeta: bool
    has_ffpkg: bool
    eboot_size: int | None = None


def _ftp_size_quiet(ftp: Any, path: str) -> int | None:
    try:
        sz = ftp.size(path)
        if sz is None:
            return None
        val = int(sz)
        return val if val > 0 else None
    except Exception:  # noqa: BLE001
        return None


def detect_installed_title(
    host: str,
    port: int = 2121,
    *,
    title_id: str = TITLE_ID,
    storage_roots: tuple[str, ...] | list[str] | None = None,
    timeout: float = 6.0,
    ftp_factory: Callable[[], Any] | None = None,
) -> InstalledTitleInfo | None:
    """Auto-detect whether *title_id* is already installed on the PS5 over passive FTP.

    Probes ``/mnt/ext1``, ``/data``, ``/mnt/ext0``, and ``/mnt/usb0`` for an existing
    loose bundle (``<root>/homebrew/<TITLE_ID>/eboot.bin`` or ``sce_sys/param.json``)
    or ``.ffpkg`` image, plus ``/user/appmeta/<TITLE_ID>/param.json``.
    """
    roots = tuple(storage_roots) if storage_roots is not None else ("/mnt/ext1", "/data", "/mnt/ext0", "/mnt/usb0")
    ftp = ftp_factory() if ftp_factory is not None else ftplib.FTP()
    ftp.connect(host.strip(), port, timeout=timeout)
    ftp.login()
    try:
        ftp.set_pasv(True)
        appmeta_param = _ftp_size_quiet(ftp, f"/user/appmeta/{title_id}/param.json")
        has_appmeta = appmeta_param is not None
        for root in roots:
            norm_root = normalize_storage_root(root)
            title_root = f"{norm_root}/homebrew/{title_id}"
            data_root = f"{norm_root}/{DATA_SLUG}"
            eboot_size = _ftp_size_quiet(ftp, f"{title_root}/eboot.bin")
            param_size = _ftp_size_quiet(ftp, f"{title_root}/sce_sys/param.json")
            ffpkg_size = _ftp_size_quiet(ftp, f"{norm_root}/homebrew/{title_id}.ffpkg")
            if eboot_size is not None or param_size is not None or ffpkg_size is not None:
                return InstalledTitleInfo(
                    title_id=title_id,
                    storage_root=norm_root,
                    title_root=title_root,
                    data_root=data_root,
                    has_eboot=eboot_size is not None,
                    has_param_json=param_size is not None,
                    has_appmeta=has_appmeta,
                    has_ffpkg=ffpkg_size is not None,
                    eboot_size=eboot_size,
                )
        return None
    finally:
        try:
            ftp.quit()
        except Exception:  # noqa: BLE001
            ftp.close()


def deploy_title_update(
    host: str,
    port: int = 2121,
    title_dir: Path = DEFAULT_TITLE_DIR,
    *,
    storage_root: str = "/mnt/ext1",
    update_eboot: bool = True,
    update_artwork: bool = True,
    update_ini: bool = False,
    dkb_ini: Path | None = None,
    sync_appmeta: bool = True,
    dry_run: bool = False,
    ftp_factory: Callable[[], Any] | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> DeployResult:
    """Fast incremental FTP update for an already-installed *TITLE_ID* on PS5.

    Updates only the requested components (``eboot.bin``, ``sce_sys/`` artwork + ``param.json``
    mirrored to ``/user/appmeta/<TITLE_ID>/``, and/or ``dkb.ini``) without re-uploading
    multi-GB RomFS/shader packs or touching ``saves/``.
    """
    resolved_storage = normalize_storage_root(storage_root)
    title_root, data_root = storage_paths(resolved_storage)
    resolved_title = Path(title_dir)
    sce_sys = resolved_title / "sce_sys"

    dirs: list[str] = [
        assert_safe_remote(title_root),
        assert_safe_remote(f"{title_root}/sce_sys"),
    ]
    plan: list[tuple[Path, str]] = []

    if update_eboot:
        eboot = resolved_title / "eboot.bin"
        if eboot.is_file():
            plan.append((eboot, _assert_writable_remote(f"{title_root}/eboot.bin")))
        libc = resolved_title / "sce_module" / "libc.prx"
        if libc.is_file():
            dirs.append(assert_safe_remote(f"{title_root}/sce_module"))
            plan.append((libc, _assert_writable_remote(f"{title_root}/sce_module/libc.prx")))

    with tempfile.TemporaryDirectory(prefix="dkb_ps5_update_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        if update_ini:
            ini_src = dkb_ini if (dkb_ini is not None and Path(dkb_ini).is_file()) else (resolved_title / INI_NAME)
            if ini_src.is_file():
                dirs.append(assert_safe_remote(data_root))
                upload_ini = ini_src
                if resolved_storage != "/data":
                    raw_ini = ini_src.read_text(encoding="utf-8")
                    rewritten = raw_ini.replace(f"/data/{DATA_SLUG}/", f"{data_root}/").replace(
                        f"/data/{DATA_SLUG}", data_root
                    )
                    upload_ini = tmp_dir / INI_NAME
                    upload_ini.write_text(rewritten, encoding="utf-8", newline="\n")
                plan.append((upload_ini, _assert_writable_remote(f"{data_root}/{INI_NAME}")))

        appmeta_plan: list[tuple[Path, str]] = []
        if update_artwork:
            for fn in ("icon0.png", "pic0.dds", "pic1.dds"):
                p = sce_sys / fn
                if p.is_file():
                    plan.append((p, _assert_writable_remote(f"{title_root}/sce_sys/{fn}")))
                    if sync_appmeta:
                        appmeta_plan.append((p, _assert_writable_remote(f"{APPMETA_TITLE_ROOT}/{fn}")))
            param_p = sce_sys / "param.json"
            if param_p.is_file():
                plan.append((param_p, _assert_writable_remote(f"{title_root}/sce_sys/param.json")))
                if sync_appmeta:
                    appmeta_plan.append((param_p, _assert_writable_remote(f"{APPMETA_TITLE_ROOT}/param.json")))
            if sync_appmeta and appmeta_plan:
                dirs.append(assert_safe_remote(APPMETA_TITLE_ROOT))
                plan.extend(appmeta_plan)

        dedup_dirs = list(dict.fromkeys(dirs))
        if dry_run:
            return DeployResult(
                uploaded=[remote for _, remote in plan],
                skipped=[],
                dirs=dedup_dirs,
                dry_run=True,
            )

        if not host or not host.strip():
            raise ValueError("PS5 host is required when dry_run is False")

        def _log(msg: str) -> None:
            if progress_cb is not None:
                progress_cb(msg)

        has_dds = (sce_sys / "pic0.dds").is_file() and (sce_sys / "pic1.dds").is_file()
        uploaded: list[str] = []
        with DkbFullFtpDeployer(host=host.strip(), port=port, ftp_factory=ftp_factory) as deployer:
            appmeta_ready = True
            for d in dedup_dirs:
                if d == APPMETA_TITLE_ROOT:
                    try:
                        deployer.mkdir_p(d)
                    except Exception:  # noqa: BLE001
                        appmeta_ready = False
                        continue
                else:
                    deployer.mkdir_p(d)
                    deployer.chmod_777(d)
            if update_artwork and has_dds:
                for stale in ("pic0.png", "pic1.png"):
                    deployer.delete_quiet(f"{title_root}/sce_sys/{stale}")
                    if sync_appmeta and appmeta_ready:
                        try:
                            deployer.delete_quiet(f"{APPMETA_TITLE_ROOT}/{stale}")
                        except Exception:  # noqa: BLE001
                            pass
            for local_path, remote_path in plan:
                if remote_path.startswith(APPMETA_TITLE_ROOT + "/") and not appmeta_ready:
                    continue
                sz = local_path.stat().st_size
                _log(f"update ({sz:,} B): {remote_path}")
                uploaded.append(deployer.upload_file(local_path, remote_path, blocksize=1024 * 1024))

        return DeployResult(uploaded=uploaded, skipped=[], dirs=dedup_dirs, dry_run=False)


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
    if (
        norm not in ALLOWED_FFPKG_PATHS
        and not _FFPKG_PART_RE.fullmatch(norm)
        and not any(
            norm == prefix or norm.startswith(prefix + "/") for prefix in ALLOWED_REMOTE_PREFIXES
        )
    ):
        raise ValueError(
            f"Remote path {norm!r} is outside allowed prefixes {ALLOWED_REMOTE_PREFIXES}"
        )
    return norm


def is_protected_save_path(remote_path: str) -> bool:
    """Return True if *remote_path* targets ``<storage>/dkb-ps5/saves`` or anything inside it."""
    norm = assert_safe_remote(remote_path)
    return any(
        norm == save_prefix or norm.startswith(save_prefix + "/")
        for save_prefix in PROTECTED_SAVE_PREFIXES
    )


def _assert_writable_remote(remote_path: str) -> str:
    norm = assert_safe_remote(remote_path)
    if is_protected_save_path(norm):
        raise ProtectedSavePathError(
            f"Refusing to write or delete under protected save directory: {norm!r}"
        )
    return norm


def _matching_prefix(norm_path: str) -> str:
    for prefix in ALLOWED_REMOTE_PREFIXES:
        if norm_path == prefix or norm_path.startswith(prefix + "/"):
            return prefix
    raise ValueError(f"Remote path {norm_path!r} does not match allowed prefixes")


class DkbFullFtpDeployer:
    """Passive, save-safe, incremental FTP client confined to DKB PS5 paths."""

    def __init__(
        self,
        host: str,
        port: int = 2121,
        timeout: float = 300.0,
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
        try:
            ftp.connect(self.host, self.port, timeout=self.timeout)
        except OSError as exc:
            raise ConnectionError(
                f"Could not connect to PS5 FTP server at {self.host}:{self.port} ({exc}). "
                "Make sure ftpsrv is running on your PS5 (it stops automatically after rest mode or reboot)."
            ) from exc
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

    def __enter__(self) -> DkbFullFtpDeployer:
        self.connect()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def _require_ftp(self) -> Any:
        if self._ftp is None:
            raise RuntimeError("FTP connection is not open")
        return self._ftp

    def mkdir_p(self, remote_dir: str) -> None:
        """Create *remote_dir* starting from its allowed prefix without touching protected paths."""
        norm = assert_safe_remote(remote_dir)
        if any(norm.startswith(save_prefix + "/") for save_prefix in PROTECTED_SAVE_PREFIXES):
            raise ProtectedSavePathError(
                f"Refusing to create subdirectories inside protected save path: {norm!r}"
            )
        prefix = _matching_prefix(norm)
        ftp = self._require_ftp()

        # Ensure <storage_root>/homebrew exists when creating <storage_root>/homebrew/PPSA99200 on M.2/USB drives.
        if prefix.endswith(f"/homebrew/{TITLE_ID}"):
            homebrew_parent = prefix.rsplit("/", 1)[0]
            try:
                ftp.cwd(homebrew_parent)
            except ftplib.error_perm:
                try:
                    ftp.mkd(homebrew_parent)
                except ftplib.error_perm:
                    pass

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

    def chmod_777(self, remote_path: str) -> None:
        safe = assert_safe_remote(remote_path)
        if any(safe.startswith(save_prefix + "/") for save_prefix in PROTECTED_SAVE_PREFIXES):
            raise ProtectedSavePathError(
                f"Refusing to chmod inside protected save directory: {safe!r}"
            )
        ftp = self._require_ftp()
        try:
            ftp.sendcmd(f"SITE CHMOD 777 {safe}")
        except ftplib.error_perm:
            pass

    def size_if_exists(self, remote_path: str) -> int | None:
        """Query remote file size via FTP ``SIZE``; return ``None`` if absent or unsupported."""
        safe = assert_safe_remote(remote_path)
        ftp = self._require_ftp()
        try:
            if hasattr(ftp, "size"):
                res = ftp.size(safe)
                return int(res) if res is not None else None
            resp = ftp.sendcmd(f"SIZE {safe}")
            parts = str(resp).split()
            if parts and parts[0] == "213" and len(parts) >= 2:
                return int(parts[1])
        except (ftplib.error_perm, ftplib.error_reply, ValueError, OSError):
            return None
        return None

    def delete_quiet(self, remote_path: str) -> None:
        safe = _assert_writable_remote(remote_path)
        ftp = self._require_ftp()
        try:
            ftp.delete(safe)
        except ftplib.error_perm:
            pass
        except ftplib.error_reply as exc:
            if not str(exc).startswith("226"):
                raise

    def _reconnect(self) -> Any:
        self.close()
        self.connect()
        return self._require_ftp()

    def upload_file(
        self,
        local_path: Path,
        remote_path: str,
        blocksize: int = 512 * 1024,
        max_retries: int = 3,
    ) -> str:
        safe = _assert_writable_remote(remote_path)
        if not local_path.is_file():
            raise FileNotFoundError(f"Missing local artifact: {local_path}")
        ftp = self._require_ftp()

        last_exc: Exception | None = None
        for attempt in range(1, max(1, max_retries) + 1):
            try:
                self.delete_quiet(safe)
                with local_path.open("rb") as fp:
                    ftp.storbinary(f"STOR {safe}", fp, blocksize=blocksize)
                self.chmod_777(safe)
                return safe
            except (BrokenPipeError, ConnectionResetError, TimeoutError, EOFError, OSError) as exc:
                last_exc = exc
                if attempt >= max_retries:
                    raise
                ftp = self._reconnect()
        assert last_exc is not None
        raise last_exc

    def upload_staged(
        self,
        local_path: Path,
        remote_path: str,
        blocksize: int = 1024 * 1024,
        max_retries: int = 3,
    ) -> str:
        """Upload *local_path* to `<remote>.<uuid>.part`, verify SIZE, and atomically rename."""
        remote = _assert_writable_remote(remote_path)
        if not local_path.is_file():
            raise FileNotFoundError(f"Missing local artifact: {local_path}")
        local_size = local_path.stat().st_size
        temporary = f"{remote}.{uuid.uuid4().hex}.part"
        try:
            self.upload_file(local_path, temporary, blocksize=blocksize, max_retries=max_retries)
            received = self.size_if_exists(temporary)
            if received is not None and received != local_size:
                raise OSError(
                    f"FTP transfer size mismatch for {remote}: expected {local_size} B, got {received} B"
                )
            ftp = self._require_ftp()
            if hasattr(ftp, "rename"):
                ftp.rename(temporary, remote)
            else:
                ftp.sendcmd(f"RNFR {temporary}")
                ftp.sendcmd(f"RNTO {remote}")
            self.chmod_777(remote)
            return remote
        except BaseException:
            with suppress(*ftplib.all_errors, OSError, RuntimeError):
                self.delete_quiet(temporary)
            raise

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


def _collect_tree_uploads(
    local_root: Path,
    remote_root: str,
) -> tuple[list[str], list[tuple[Path, str]]]:
    """Collect subdirectories and file upload pairs under *local_root*."""
    if not local_root.is_dir():
        return [], []
    extra_dirs: list[str] = []
    uploads: list[tuple[Path, str]] = []
    seen_dirs: set[str] = set()
    for path in sorted(local_root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(local_root).as_posix()
        remote_file = _assert_writable_remote(f"{remote_root}/{rel}")
        remote_parent = posixpath.dirname(remote_file)
        if remote_parent not in seen_dirs:
            seen_dirs.add(remote_parent)
            extra_dirs.append(remote_parent)
        uploads.append((path, remote_file))
    return extra_dirs, uploads


def _build_full_upload_plan(
    title_dir: Path,
    *,
    storage_root: str = "/data",
    stage_dir: Path | None = None,
    dkb_ini: Path | None = None,
    prompts_dir: Path | None = None,
    prompts_layout: str = "western",
    shader_cache_dir: Path | None = None,
    game_dir: Path | None = None,
    include_shaders: bool = True,
    include_prompts: bool = True,
    include_game: bool = True,
) -> tuple[list[str], list[tuple[Path, str]]]:
    """Build directory creation list and ordered upload plan with ``param.json`` strictly LAST."""
    title_root, data_root = storage_paths(storage_root)
    eboot = title_dir / "eboot.bin"
    libc_prx = title_dir / "sce_module" / "libc.prx"
    param_json = title_dir / "sce_sys" / "param.json"

    for required in (eboot, libc_prx, param_json):
        if not required.is_file():
            raise FileNotFoundError(f"Missing required deployment artifact: {required}")

    dirs: list[str] = [assert_safe_remote(d) for d in planned_dirs_for_storage(storage_root)]
    plan: list[tuple[Path, str]] = [
        (eboot, _assert_writable_remote(f"{title_root}/eboot.bin")),
        (libc_prx, _assert_writable_remote(f"{title_root}/sce_module/libc.prx")),
    ]

    # Write storage marker beside eboot.bin so runtime resolves the chosen drive on boot (/app0/dkb_data_root.txt).
    marker_root = stage_dir if stage_dir is not None else title_dir
    marker_file = marker_root / "dkb_data_root.txt"
    if stage_dir is not None:
        marker_root.mkdir(parents=True, exist_ok=True)
        marker_file.write_text(f"{data_root}\n", encoding="utf-8", newline="\n")
    plan.append((marker_file, _assert_writable_remote(f"{title_root}/dkb_data_root.txt")))

    # PS5 shadowmount / ShellUI displays full-screen 4K covers reliably ONLY when sce_sys/
    # has the exact 4-file layout (icon0.png, pic0.dds, pic1.dds, param.json) without PNG clashes.
    has_dds_covers = (title_dir / "sce_sys" / "pic0.dds").is_file() and (
        title_dir / "sce_sys" / "pic1.dds"
    ).is_file()
    art_names = (
        ("icon0.png", "pic0.dds", "pic1.dds")
        if has_dds_covers
        else ("icon0.png", "pic0.png", "pic1.png", "pic0.dds", "pic1.dds")
    )
    for art_name in art_names:
        art_path = title_dir / "sce_sys" / art_name
        if art_path.is_file():
            plan.append((art_path, _assert_writable_remote(f"{title_root}/sce_sys/{art_name}")))

    ini_path = Path(dkb_ini) if dkb_ini is not None else (title_dir / "dkb.ini")
    if ini_path.is_file():
        upload_ini = ini_path
        if normalize_storage_root(storage_root) != "/data" and stage_dir is not None:
            raw_ini = ini_path.read_text(encoding="utf-8")
            rewritten = raw_ini.replace("/data/dkb-ps5/", f"{data_root}/").replace(
                "/data/dkb-ps5", data_root
            )
            upload_ini = stage_dir / "dkb.ini"
            upload_ini.write_text(rewritten, encoding="utf-8", newline="\n")
        plan.append((upload_ini, _assert_writable_remote(f"{data_root}/dkb.ini")))

    romfs_idx = title_dir / "romfs-index.bin"
    if not romfs_idx.is_file():
        romfs_idx = PROJECT_ROOT / "build" / "dkb458752" / "romfs-index.bin"
    if romfs_idx.is_file():
        plan.append((romfs_idx, _assert_writable_remote(f"{data_root}/romfs-index.bin")))

    aoc_idx = title_dir / "aoc-0" / "aoc-index.bin"
    if not aoc_idx.is_file():
        aoc_idx = PROJECT_ROOT / "build" / "dkb458752" / "aoc-0" / "aoc-index.bin"
    if aoc_idx.is_file():
        plan.append((aoc_idx, _assert_writable_remote(f"{data_root}/aoc-0/aoc-index.bin")))

    if include_game:
        aoc_romfs_bin = title_dir / "aoc-0" / "romfs.bin"
        if aoc_romfs_bin.is_file():
            plan.append((aoc_romfs_bin, _assert_writable_remote(f"{data_root}/aoc-0/romfs.bin")))

    if include_prompts and prompts_dir is not None and Path(prompts_dir).is_dir():
        resolved_prompts = Path(prompts_dir)
        remote_prompts_name = (
            PROMPTS_DIR_NAMES["nintendo"]
            if prompts_layout == "nintendo" or resolved_prompts.name == PROMPTS_DIR_NAMES["nintendo"]
            else prompts_dir_name_for_layout(prompts_layout)
        )
        extra_dirs, prompt_uploads = _collect_tree_uploads(
            resolved_prompts,
            f"{data_root}/{remote_prompts_name}",
        )
        dirs.extend(extra_dirs)
        plan.extend(prompt_uploads)

    if include_shaders:
        resolved_shaders: Path | None = None
        if shader_cache_dir is not None and Path(shader_cache_dir).is_dir():
            resolved_shaders = Path(shader_cache_dir)
        title_shaders = title_dir / "shader-cache"
        if (resolved_shaders is None or not (resolved_shaders / "shader-cache.pack").is_file()) and (
            title_shaders / "shader-cache.pack"
        ).is_file():
            resolved_shaders = title_shaders
        if resolved_shaders is not None and resolved_shaders.is_dir():
            extra_dirs, shader_uploads = _collect_tree_uploads(
                resolved_shaders,
                f"{data_root}/shader-cache",
            )
            dirs.extend(extra_dirs)
            plan.extend(shader_uploads)

    if include_game:
        staged_game = title_dir / "game"
        staged_exefs = staged_game / "exefs"
        staged_romfs_bin = staged_game / "romfs" / "romfs.bin"
        if staged_exefs.is_dir():
            extra_dirs, exefs_uploads = _collect_tree_uploads(
                staged_exefs,
                f"{data_root}/game/exefs",
            )
            dirs.extend(extra_dirs)
            plan.extend(exefs_uploads)
        if staged_romfs_bin.is_file():
            plan.append(
                (staged_romfs_bin, _assert_writable_remote(f"{data_root}/game/romfs/romfs.bin"))
            )
        elif game_dir is not None and Path(game_dir).is_dir():
            gd = Path(game_dir)
            exefs_sub = gd / "updates" / "458752" / "exefs"
            if not exefs_sub.is_dir():
                exefs_sub = gd / "exefs"
            if not staged_exefs.is_dir() and exefs_sub.is_dir():
                extra_dirs, exefs_uploads = _collect_tree_uploads(
                    exefs_sub,
                    f"{data_root}/game/exefs",
                )
                dirs.extend(extra_dirs)
                plan.extend(exefs_uploads)
            romfs_sub = gd / "romfs"
            if (romfs_sub / "romfs.bin").is_file():
                plan.append(
                    (
                        romfs_sub / "romfs.bin",
                        _assert_writable_remote(f"{data_root}/game/romfs/romfs.bin"),
                    )
                )
            elif romfs_sub.is_dir():
                extra_dirs, romfs_uploads = _collect_tree_uploads(
                    romfs_sub,
                    f"{data_root}/game/romfs",
                )
                dirs.extend(extra_dirs)
                plan.extend(romfs_uploads)

    # param.json MUST be uploaded strictly LAST so the PS5 launcher only activates a complete bundle.
    plan.append((param_json, _assert_writable_remote(f"{title_root}/sce_sys/param.json")))

    dedup_dirs = list(dict.fromkeys(dirs))
    return dedup_dirs, plan


def deploy_full_title(
    host: str,
    port: int = 2121,
    title_dir: Path = DEFAULT_TITLE_DIR,
    *,
    storage_root: str = "/data",
    dkb_ini: Path | None = None,
    prompts_dir: Path | None = DEFAULT_PROMPTS_DIR,
    prompts_layout: str = "western",
    shader_cache_dir: Path | None = DEFAULT_SHADER_CACHE_DIR,
    game_dir: Path | None = None,
    include_shaders: bool = True,
    include_prompts: bool = True,
    include_game: bool = True,
    force: bool = False,
    dry_run: bool = False,
    ftp_factory: Callable[[], Any] | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> DeployResult:
    """Deploy the complete PPSA99200 bundle and PS5 data layout over passive FTP."""
    resolved_storage = normalize_storage_root(storage_root)
    title_root, _ = storage_paths(resolved_storage)
    resolved_title = Path(title_dir)
    resolved_prompts = (
        default_prompts_dir(prompts_layout)
        if prompts_dir == DEFAULT_PROMPTS_DIR and prompts_layout == "nintendo"
        else prompts_dir
    )

    with tempfile.TemporaryDirectory(prefix="dkb_ps5_deploy_") as tmp_dir_str:
        dirs, plan = _build_full_upload_plan(
            resolved_title,
            storage_root=resolved_storage,
            stage_dir=Path(tmp_dir_str),
            dkb_ini=dkb_ini,
            prompts_dir=resolved_prompts,
            prompts_layout=prompts_layout,
            shader_cache_dir=shader_cache_dir,
            game_dir=game_dir,
            include_shaders=include_shaders,
            include_prompts=include_prompts,
            include_game=include_game,
        )

        if dry_run:
            return DeployResult(
                uploaded=[remote for _, remote in plan],
                skipped=[],
                dirs=dirs,
                dry_run=True,
            )

        if not host or not host.strip():
            raise ValueError("PS5 host is required when dry_run is False")

        def _log(msg: str) -> None:
            if progress_cb is not None:
                progress_cb(msg)

        uploaded: list[str] = []
        skipped: list[str] = []
        has_dds_covers = (resolved_title / "sce_sys" / "pic0.dds").is_file() and (
            resolved_title / "sce_sys" / "pic1.dds"
        ).is_file()

        with DkbFullFtpDeployer(host=host.strip(), port=port, ftp_factory=ftp_factory) as deployer:
            for remote_dir in dirs:
                deployer.mkdir_p(remote_dir)
                deployer.chmod_777(remote_dir)
                _log(f"mkdir {remote_dir}")

            if has_dds_covers:
                # Remove stale PNG backgrounds so PS5 shadowmount/ShellUI renders 4K BC7 DDS cleanly.
                for stale_png in ("pic0.png", "pic1.png"):
                    deployer.delete_quiet(f"{title_root}/sce_sys/{stale_png}")

            for local_path, remote_path in plan:
                if remote_path == f"{title_root}/sce_sys/param.json":
                    # Mirror sce_sys/{icon0.png, pic0.dds, pic1.dds, param.json} to /user/appmeta/<TITLE_ID>/
                    # right before {title_root}/sce_sys/param.json so SceShellUI updates immediately
                    # while param.json stays strictly LAST in both locations.
                    sce_sys_local = resolved_title / "sce_sys"
                    if sce_sys_local.is_dir():
                        try:
                            deployer.mkdir_p(APPMETA_TITLE_ROOT)
                            if has_dds_covers:
                                for stale_png in ("pic0.png", "pic1.png"):
                                    deployer.delete_quiet(f"{APPMETA_TITLE_ROOT}/{stale_png}")
                            for fn in ("icon0.png", "pic0.dds", "pic1.dds", "param.json"):
                                fp = sce_sys_local / fn
                                if fp.is_file():
                                    ap_dst = _assert_writable_remote(f"{APPMETA_TITLE_ROOT}/{fn}")
                                    _log(f"appmeta ({fp.stat().st_size:,} B): {ap_dst}")
                                    uploaded.append(deployer.upload_file(fp, ap_dst, blocksize=1024 * 1024))
                        except Exception:  # noqa: BLE001
                            pass
                local_size = local_path.stat().st_size
                basename = posixpath.basename(remote_path)
                if not force and local_size > SIZE_SKIP_MIN_BYTES and basename not in ALWAYS_UPLOAD_NAMES:
                    remote_size = deployer.size_if_exists(remote_path)
                    if should_skip_by_size(remote_path, local_size, remote_size, force=force):
                        skipped.append(remote_path)
                        _log(f"skip (SIZE={local_size}): {remote_path}")
                        continue
                _log(f"upload ({local_size:,} B): {remote_path}")
                if _is_staged_upload(remote_path):
                    uploaded.append(deployer.upload_staged(local_path, remote_path, blocksize=1024 * 1024))
                else:
                    uploaded.append(deployer.upload_file(local_path, remote_path, blocksize=1024 * 1024))

        return DeployResult(
            uploaded=uploaded,
            skipped=skipped,
            dirs=dirs,
            dry_run=False,
        )


def deploy_ffpkg(
    host: str,
    port: int = 2121,
    ffpkg_path: Path | None = None,
    *,
    storage_root: str = "/data",
    dkb_ini: Path | None = None,
    force_ini: bool = False,
    dry_run: bool = False,
    ftp_factory: Callable[[], Any] | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> DeployResult:
    """Upload a verified all-in-one ShadowMountPlus .ffpkg image to <storage_root>/homebrew/.

    Optionally uploads ``dkb.ini`` to ``<data_root>/dkb.ini`` ONLY if not already present on
    the PS5 (unless ``force_ini=True``). Never touches ``<data_root>/saves/``.
    """
    resolved_storage = normalize_storage_root(storage_root)
    if ffpkg_path is None or not Path(ffpkg_path).is_file():
        raise FileNotFoundError(f"Missing .ffpkg image to deploy: {ffpkg_path}")
    local_ffpkg = Path(ffpkg_path)
    remote_dir = f"{resolved_storage}/homebrew"
    remote_ffpkg = _assert_writable_remote(f"{remote_dir}/{TITLE_ID}.ffpkg")
    _, data_root = storage_paths(resolved_storage)

    ini_src: Path | None = (
        Path(dkb_ini) if (dkb_ini is not None and Path(dkb_ini).is_file()) else None
    )
    remote_ini = _assert_writable_remote(f"{data_root}/dkb.ini") if ini_src is not None else None

    planned_dirs = [remote_dir]
    planned_uploads = [remote_ffpkg]
    if remote_ini is not None:
        planned_dirs.append(assert_safe_remote(data_root))
        planned_uploads.append(remote_ini)

    if dry_run:
        return DeployResult(uploaded=planned_uploads, skipped=[], dirs=planned_dirs, dry_run=True)

    if not host or not host.strip():
        raise ValueError("PS5 host is required when dry_run is False")

    def _log(msg: str) -> None:
        if progress_cb is not None:
            progress_cb(msg)

    uploaded: list[str] = []
    skipped: list[str] = []
    with DkbFullFtpDeployer(host=host.strip(), port=port, ftp_factory=ftp_factory) as deployer:
        ftp = deployer._require_ftp()
        try:
            ftp.cwd(remote_dir)
        except ftplib.error_perm:
            try:
                ftp.mkd(remote_dir)
            except ftplib.error_perm:
                pass
        try:
            ftp.sendcmd(f"SITE CHMOD 777 {remote_dir}")
        except ftplib.error_perm:
            pass

        size = local_ffpkg.stat().st_size
        _log(f"upload .ffpkg ({size / (1024**3):.2f} GiB): {remote_ffpkg}")
        uploaded.append(deployer.upload_staged(local_ffpkg, remote_ffpkg, blocksize=1024 * 1024))

        if ini_src is not None and remote_ini is not None:
            deployer.mkdir_p(data_root)
            deployer.chmod_777(data_root)
            existing_size = deployer.size_if_exists(remote_ini)
            if existing_size is not None and not force_ini:
                skipped.append(remote_ini)
                _log(f"skip existing {remote_ini} (preserving user PS5 config)")
            else:
                with tempfile.TemporaryDirectory(prefix="dkb_ps5_ini_") as tmp_dir:
                    upload_ini = ini_src
                    if resolved_storage != "/data":
                        raw_ini = ini_src.read_text(encoding="utf-8")
                        rewritten = raw_ini.replace("/data/dkb-ps5/", f"{data_root}/").replace(
                            "/data/dkb-ps5", data_root
                        )
                        upload_ini = Path(tmp_dir) / "dkb.ini"
                        upload_ini.write_text(rewritten, encoding="utf-8", newline="\n")
                    _log(f"upload initial {remote_ini}")
                    uploaded.append(deployer.upload_file(upload_ini, remote_ini, blocksize=256 * 1024))

    return DeployResult(uploaded=uploaded, skipped=skipped, dirs=planned_dirs, dry_run=False)
