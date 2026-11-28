# dkb-ps5-recomp — Full, save-safe, incremental PS5 FTP deployer for PPSA99200.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Safe incremental FTP deployer for the full Donkey Kong Bananza PS5 bundle."""

from __future__ import annotations

import ftplib
import posixpath
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from builder import PROJECT_ROOT, REMOTE_DATA_ROOT, REMOTE_TITLE_ROOT, TITLE_ID

DEFAULT_TITLE_DIR = PROJECT_ROOT / "out" / f"{TITLE_ID}-vulkan"
PROMPTS_DIR_NAMES: dict[str, str] = {
    "western": "romfs-patches-ps",
    "nintendo": "romfs-patches-ps-nintendo",
}
DEFAULT_PROMPTS_DIR = PROJECT_ROOT / "build" / PROMPTS_DIR_NAMES["western"]
DEFAULT_PROMPTS_NINTENDO_DIR = PROJECT_ROOT / "build" / PROMPTS_DIR_NAMES["nintendo"]
DEFAULT_SHADER_CACHE_DIR = PROJECT_ROOT / "build" / "shader-cache"

ALWAYS_UPLOAD_NAMES: frozenset[str] = frozenset(
    {
        "dkb_xlate.id",
        "dkb.ini",
        "param.json",
        "manifest.tsv",
    }
)
SIZE_SKIP_MIN_BYTES = 65536  # 64 KiB

ALLOWED_REMOTE_PREFIXES: tuple[str, ...] = (
    REMOTE_TITLE_ROOT,
    REMOTE_DATA_ROOT,
)

PROTECTED_SAVE_PREFIX = f"{REMOTE_DATA_ROOT}/saves"

PLANNED_REMOTE_DIRS: tuple[str, ...] = (
    REMOTE_DATA_ROOT,
    f"{REMOTE_DATA_ROOT}/logs",
    f"{REMOTE_DATA_ROOT}/mesa-cache",
    f"{REMOTE_DATA_ROOT}/shader-cache",
    f"{REMOTE_DATA_ROOT}/romfs-patches-ps",
    f"{REMOTE_DATA_ROOT}/romfs-patches-ps-nintendo",
    f"{REMOTE_DATA_ROOT}/game",
    f"{REMOTE_DATA_ROOT}/game/exefs",
    f"{REMOTE_DATA_ROOT}/game/romfs",
    f"{REMOTE_DATA_ROOT}/aoc-0",
    PROTECTED_SAVE_PREFIX,
    REMOTE_TITLE_ROOT,
    f"{REMOTE_TITLE_ROOT}/sce_module",
    f"{REMOTE_TITLE_ROOT}/sce_sys",
)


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

    Small files (<= 64 KiB) and mutable control/config/manifest files
    (``dkb_xlate.id``, ``dkb.ini``, ``param.json``, ``manifest.tsv``) are
    always uploaded so same-size updates are never skipped.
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


@dataclass
class DeployResult:
    """Summary returned by :func:`deploy_full_title`."""

    uploaded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    dirs: list[str] = field(default_factory=list)
    dry_run: bool = False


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


def is_protected_save_path(remote_path: str) -> bool:
    """Return True if *remote_path* targets ``/data/dkb-ps5/saves`` or anything inside it."""
    norm = assert_safe_remote(remote_path)
    return norm == PROTECTED_SAVE_PREFIX or norm.startswith(PROTECTED_SAVE_PREFIX + "/")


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
        """Create *remote_dir* starting from its allowed prefix without touching parent dirs."""
        norm = assert_safe_remote(remote_dir)
        if norm.startswith(PROTECTED_SAVE_PREFIX + "/"):
            raise ProtectedSavePathError(
                f"Refusing to create subdirectories inside protected save path: {norm!r}"
            )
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

    def chmod_777(self, remote_path: str) -> None:
        safe = assert_safe_remote(remote_path)
        if safe.startswith(PROTECTED_SAVE_PREFIX + "/"):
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

    def upload_file(
        self,
        local_path: Path,
        remote_path: str,
        blocksize: int = 512 * 1024,
    ) -> str:
        safe = _assert_writable_remote(remote_path)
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
    eboot = title_dir / "eboot.bin"
    libc_prx = title_dir / "sce_module" / "libc.prx"
    param_json = title_dir / "sce_sys" / "param.json"

    for required in (eboot, libc_prx, param_json):
        if not required.is_file():
            raise FileNotFoundError(f"Missing required deployment artifact: {required}")

    dirs: list[str] = [assert_safe_remote(d) for d in PLANNED_REMOTE_DIRS]
    plan: list[tuple[Path, str]] = [
        (eboot, _assert_writable_remote(f"{REMOTE_TITLE_ROOT}/eboot.bin")),
        (libc_prx, _assert_writable_remote(f"{REMOTE_TITLE_ROOT}/sce_module/libc.prx")),
    ]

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
            plan.append((art_path, _assert_writable_remote(f"{REMOTE_TITLE_ROOT}/sce_sys/{art_name}")))

    ini_path = Path(dkb_ini) if dkb_ini is not None else (title_dir / "dkb.ini")
    if ini_path.is_file():
        plan.append((ini_path, _assert_writable_remote(f"{REMOTE_DATA_ROOT}/dkb.ini")))

    romfs_idx = title_dir / "romfs-index.bin"
    if not romfs_idx.is_file():
        romfs_idx = PROJECT_ROOT / "build" / "dkb458752" / "romfs-index.bin"
    if romfs_idx.is_file():
        plan.append((romfs_idx, _assert_writable_remote(f"{REMOTE_DATA_ROOT}/romfs-index.bin")))

    aoc_idx = title_dir / "aoc-0" / "aoc-index.bin"
    if not aoc_idx.is_file():
        aoc_idx = PROJECT_ROOT / "build" / "dkb458752" / "aoc-0" / "aoc-index.bin"
    if aoc_idx.is_file():
        plan.append((aoc_idx, _assert_writable_remote(f"{REMOTE_DATA_ROOT}/aoc-0/aoc-index.bin")))

    if include_game:
        aoc_romfs_bin = title_dir / "aoc-0" / "romfs.bin"
        if aoc_romfs_bin.is_file():
            plan.append((aoc_romfs_bin, _assert_writable_remote(f"{REMOTE_DATA_ROOT}/aoc-0/romfs.bin")))

    if include_prompts and prompts_dir is not None and Path(prompts_dir).is_dir():
        resolved_prompts = Path(prompts_dir)
        remote_prompts_name = (
            PROMPTS_DIR_NAMES["nintendo"]
            if prompts_layout == "nintendo" or resolved_prompts.name == PROMPTS_DIR_NAMES["nintendo"]
            else prompts_dir_name_for_layout(prompts_layout)
        )
        extra_dirs, prompt_uploads = _collect_tree_uploads(
            resolved_prompts,
            f"{REMOTE_DATA_ROOT}/{remote_prompts_name}",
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
                f"{REMOTE_DATA_ROOT}/shader-cache",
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
                f"{REMOTE_DATA_ROOT}/game/exefs",
            )
            dirs.extend(extra_dirs)
            plan.extend(exefs_uploads)
        if staged_romfs_bin.is_file():
            plan.append(
                (staged_romfs_bin, _assert_writable_remote(f"{REMOTE_DATA_ROOT}/game/romfs/romfs.bin"))
            )
        elif game_dir is not None and Path(game_dir).is_dir():
            gd = Path(game_dir)
            exefs_sub = gd / "updates" / "458752" / "exefs"
            if not exefs_sub.is_dir():
                exefs_sub = gd / "exefs"
            if not staged_exefs.is_dir() and exefs_sub.is_dir():
                extra_dirs, exefs_uploads = _collect_tree_uploads(
                    exefs_sub,
                    f"{REMOTE_DATA_ROOT}/game/exefs",
                )
                dirs.extend(extra_dirs)
                plan.extend(exefs_uploads)
            romfs_sub = gd / "romfs"
            if (romfs_sub / "romfs.bin").is_file():
                plan.append(
                    (
                        romfs_sub / "romfs.bin",
                        _assert_writable_remote(f"{REMOTE_DATA_ROOT}/game/romfs/romfs.bin"),
                    )
                )
            elif romfs_sub.is_dir():
                extra_dirs, romfs_uploads = _collect_tree_uploads(
                    romfs_sub,
                    f"{REMOTE_DATA_ROOT}/game/romfs",
                )
                dirs.extend(extra_dirs)
                plan.extend(romfs_uploads)

    # param.json MUST be uploaded strictly LAST so the PS5 launcher only activates a complete bundle.
    plan.append((param_json, _assert_writable_remote(f"{REMOTE_TITLE_ROOT}/sce_sys/param.json")))

    dedup_dirs = list(dict.fromkeys(dirs))
    return dedup_dirs, plan


def deploy_full_title(
    host: str,
    port: int = 2121,
    title_dir: Path = DEFAULT_TITLE_DIR,
    *,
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
    resolved_title = Path(title_dir)
    resolved_prompts = (
        default_prompts_dir(prompts_layout)
        if prompts_dir == DEFAULT_PROMPTS_DIR and prompts_layout == "nintendo"
        else prompts_dir
    )
    dirs, plan = _build_full_upload_plan(
        resolved_title,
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
                deployer.delete_quiet(f"{REMOTE_TITLE_ROOT}/sce_sys/{stale_png}")

        for local_path, remote_path in plan:
            local_size = local_path.stat().st_size
            basename = posixpath.basename(remote_path)
            if not force and local_size > SIZE_SKIP_MIN_BYTES and basename not in ALWAYS_UPLOAD_NAMES:
                remote_size = deployer.size_if_exists(remote_path)
                if should_skip_by_size(remote_path, local_size, remote_size, force=force):
                    skipped.append(remote_path)
                    _log(f"skip (SIZE={local_size}): {remote_path}")
                    continue
            _log(f"upload ({local_size:,} B): {remote_path}")
            uploaded.append(deployer.upload_file(local_path, remote_path, blocksize=1024 * 1024))

    return DeployResult(
        uploaded=uploaded,
        skipped=skipped,
        dirs=dirs,
        dry_run=False,
    )
