# dkb-ps5-recomp — Unified game dump resolver (folder, .nup, .nx, .xci, .nsp, .zip, .tar*, .7z).
# SPDX-License-Identifier: GPL-3.0-or-later
"""Accept either an extracted game dump folder OR a single container/archive file."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

NUP_SUFFIXES: tuple[str, ...] = (".nup", ".nx")
ENCRYPTED_SWITCH_SUFFIXES: tuple[str, ...] = (".xci", ".nsp")
ARCHIVE_SUFFIXES: tuple[str, ...] = (
    ".zip",
    ".7z",
    ".tar",
    ".tgz",
    ".tar.gz",
    ".tar.xz",
    ".txz",
    ".tar.bz2",
    ".tbz2",
)
SUPPORTED_FILE_SUFFIXES: tuple[str, ...] = (
    NUP_SUFFIXES + ENCRYPTED_SWITCH_SUFFIXES + ARCHIVE_SUFFIXES
)

EXEFS_REQUIRED: tuple[str, ...] = ("main", "sdk", "rtld", "main.npdm")
EXTRACT_STAMP = ".extract_stamp.json"
ROMFS_SHORT_OK: float = 0.01


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def load_expected_for_exefs(exefs_dir: Path, upstream_root: Path | None) -> dict[str, Any] | None:
    """Return parsed ``tools/data/expected-*.json`` matching ``exefs/main`` SHA-256, or None."""
    if upstream_root is None:
        return None
    main_path = exefs_dir / "main"
    data_dir = upstream_root / "tools" / "data"
    if not main_path.is_file() or not data_dir.is_dir():
        return None
    main_sha = _sha256_file(main_path).lower()
    for cand in sorted(data_dir.glob("expected-*.json")):
        try:
            data = json.loads(cand.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        want = str((data.get("exefs_sha256") or {}).get("main", "")).lower()
        if want and want == main_sha:
            return data
    return None


def validate_romfs_file_count(
    count: int,
    expected_data: dict[str, Any] | None,
    *,
    path_label: str = "",
    warn_cb: Callable[[str], None] | None = None,
) -> str:
    """Apply upstream v0.5.7's 1% RomFS file-count tolerance check.

    Accepts counts between ``romfs_file_count_update_only`` (e.g. 3.2.0 update-only dumps)
    and ``romfs_file_count`` without warning; warns when missing <=1% or when extra files are
    present; raises ``ValueError`` when >1% of expected files are missing.
    """
    if not expected_data:
        return "ok"
    most = expected_data.get("romfs_file_count")
    least = expected_data.get("romfs_file_count_update_only", most)
    if most is None or least is None:
        return "ok"

    version = str(expected_data.get("display_version") or "unknown")
    loc = f" in {path_label}" if path_label else ""
    if least <= count <= most:
        return "ok"
    if count < least:
        min_ok = least * (1.0 - ROMFS_SHORT_OK)
        if count < min_ok:
            raise ValueError(
                f"Incomplete RomFS{loc}: found {count:,} files, expected at least {least:,} "
                f"for {version} (>1% missing; minimum tolerated {int(min_ok):,})."
            )
        if warn_cb is not None:
            warn_cb(
                f"[romfs] WARNING: RomFS{loc} has {count:,} files, slightly below expected "
                f"{least:,} for {version} (within 1% tolerance)."
            )
        return "warn_short"

    if warn_cb is not None:
        warn_cb(
            f"[romfs] WARNING: RomFS{loc} has {count:,} files (expected {most:,} for {version}; "
            "extra files or mods present)."
        )
    return "warn_extra"


def _scan_rel_files(root: Path, out: set[str]) -> None:
    stack = [str(root)]
    root_str = str(root)
    while stack:
        cur = stack.pop()
        with os.scandir(cur) as it:
            for entry in it:
                if entry.name.startswith("."):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    out.add(os.path.relpath(entry.path, root_str).replace(os.sep, "/"))


def _count_romfs_files_for_dump(dump_root: Path) -> int | None:
    """Count merged loose RomFS files for *dump_root* (supporting base+update or flat romfs)."""
    merged: set[str] = set()
    base_romfs = dump_root / "base" / "romfs"
    upd_romfs = dump_root / "updates" / "458752" / "romfs"
    if base_romfs.is_dir() or upd_romfs.is_dir():
        if base_romfs.is_dir():
            _scan_rel_files(base_romfs, merged)
        if upd_romfs.is_dir():
            _scan_rel_files(upd_romfs, merged)
        return len(merged)
    if dump_root.parent.name == "updates" and (dump_root.parent.parent / "base" / "romfs").is_dir():
        _scan_rel_files(dump_root.parent.parent / "base" / "romfs", merged)
        if (dump_root / "romfs").is_dir():
            _scan_rel_files(dump_root / "romfs", merged)
        return len(merged)
    flat_romfs = dump_root / "romfs"
    if flat_romfs.is_dir():
        _scan_rel_files(flat_romfs, merged)
        return len(merged)
    return None


def _validate_dump_romfs_if_known(
    dump_root: Path,
    upstream_root: Path | None,
    warn_cb: Callable[[str], None] | None,
) -> None:
    expected = load_expected_for_exefs(dump_root / "exefs", upstream_root)
    if expected is None:
        return
    count = _count_romfs_files_for_dump(dump_root)
    if count is None:
        return
    validate_romfs_file_count(count, expected, path_label=str(dump_root), warn_cb=warn_cb)


def _normalized_suffix(path: Path) -> str:
    name = path.name.lower()
    for multi in (".tar.gz", ".tar.xz", ".tar.bz2"):
        if name.endswith(multi):
            return multi
    return path.suffix.lower()


def is_supported_game_file(path: Path) -> bool:
    """Return True if *path* has a supported container or archive extension."""
    return _normalized_suffix(path) in SUPPORTED_FILE_SUFFIXES


def is_encrypted_switch_file(path: Path) -> bool:
    """Return True if *path* is an encrypted Switch container (``.xci`` or ``.nsp``)."""
    return _normalized_suffix(path) in ENCRYPTED_SWITCH_SUFFIXES


def _is_exefs_dir(d: Path, *, allow_missing: bool = False) -> bool:
    if allow_missing and d.is_symlink() and not d.is_dir():
        return False
    if not allow_missing and not d.is_dir():
        return False
    for name in EXEFS_REQUIRED:
        path = d / name
        try:
            info = path.stat()
        except FileNotFoundError:
            if allow_missing and not path.is_symlink():
                continue
            return False
        except OSError:
            return False
        if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
            return False
    return True


def _update_sort_key(path: Path) -> tuple[int, str]:
    try:
        return (int(path.name), path.name)
    except ValueError:
        return (-1, path.name)


def locate_extracted_dump(root: Path, max_depth: int = 3) -> Path | None:
    """Find a directory containing ``exefs/{main,sdk,rtld,main.npdm}`` under *root*.

    Prefers the highest-version ``updates/<ver>/exefs`` over ``base/exefs`` so
    `.ffpkg` staging always matches the updated ExeFS compiled into ``eboot.bin``.
    """
    if not root.is_dir():
        return None
    updates_dir = root / "updates"
    if updates_dir.is_dir():
        for upd in sorted((p for p in updates_dir.iterdir() if p.is_dir()), key=_update_sort_key, reverse=True):
            if _is_exefs_dir(upd / "exefs"):
                return upd
    if _is_exefs_dir(root / "exefs"):
        return root
    queue: list[tuple[Path, int]] = [(root, 0)]
    while queue:
        cur, depth = queue.pop(0)
        if depth >= max_depth:
            continue
        try:
            children = sorted(p for p in cur.iterdir() if p.is_dir())
        except OSError:
            continue
        # Visit updates/ before base/ at every level
        children.sort(key=lambda p: (0 if p.name.lower() == "updates" else 1, p.name))
        for child in children:
            if child.name.lower() == "updates":
                for upd in sorted((p for p in child.iterdir() if p.is_dir()), key=_update_sort_key, reverse=True):
                    if _is_exefs_dir(upd / "exefs"):
                        return upd
            if _is_exefs_dir(child / "exefs"):
                return child
            queue.append((child, depth + 1))
    return None


def _safe_extract_zip(archive: Path, dest: Path) -> None:
    dest_resolved = dest.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "r") as zf:
        for info in zf.infolist():
            member_path = (dest_resolved / info.filename).resolve()
            if dest_resolved != member_path and dest_resolved not in member_path.parents:
                raise ValueError(f"Unsafe zip member path outside target directory: {info.filename}")
        zf.extractall(dest_resolved)


def _safe_extract_tar(archive: Path, dest: Path) -> None:
    dest_resolved = dest.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:*") as tf:
        for member in tf.getmembers():
            member_path = (dest_resolved / member.name).resolve()
            if dest_resolved != member_path and dest_resolved not in member_path.parents:
                raise ValueError(f"Unsafe tar member path outside target directory: {member.name}")
        try:
            tf.extractall(dest_resolved, filter="data")
        except TypeError:
            tf.extractall(dest_resolved)


def _extract_7z(archive: Path, dest: Path) -> None:
    seven_zip = shutil.which("7z") or shutil.which("7zz")
    if not seven_zip:
        raise RuntimeError(
            "7z/7zz is required to unpack .7z game archives. Install p7zip/7zip or unpack the folder first."
        )
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run([seven_zip, "x", "-y", f"-o{dest}", str(archive)], check=True)


def _stamp_for(source: Path) -> dict[str, object]:
    st = source.stat()
    return {
        "source": str(source.resolve()),
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
    }


def _extract_inventory(
    root: Path,
    expected: dict[str, int | str | None] | None = None,
) -> dict[str, int | str | None]:
    """Record regular-file sizes, directory entries, and literal symlink targets."""
    inventory: dict[str, int | str | None] = {}
    pending = list(root.iterdir())
    while pending:
        path = pending.pop()
        name = path.relative_to(root).as_posix()
        if name == EXTRACT_STAMP or (expected is not None and name not in expected):
            continue
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            inventory[name] = os.readlink(path)
        elif stat.S_ISREG(info.st_mode):
            inventory[name] = info.st_size
        elif stat.S_ISDIR(info.st_mode):
            inventory[name] = None
            pending.extend(path.iterdir())
    return inventory


def _validate_extracted_symlinks(extract_root: Path, extracted: Path) -> None:
    """Reject any symlink escaping *extract_root* and ensure required ExeFS stays inside."""
    package_root = extract_root.resolve()
    for name in EXEFS_REQUIRED:
        try:
            resolved = (extracted / "exefs" / name).resolve()
        except RuntimeError as exc:
            raise ValueError(f"Symlink loop in extracted ExeFS: {extracted / 'exefs' / name}") from exc
        if not resolved.is_relative_to(package_root):
            raise ValueError(f"Extracted ExeFS points outside the game package: {extracted}")

    pending = list(extract_root.iterdir())
    while pending:
        path = pending.pop()
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            try:
                resolved = path.resolve()
            except RuntimeError as exc:
                raise ValueError(f"Symlink loop in extracted package: {path}") from exc
            if not resolved.is_relative_to(package_root):
                raise ValueError(
                    f"Extracted symlink points outside the game package: {path} -> {os.readlink(path)}"
                )
        elif stat.S_ISDIR(info.st_mode):
            pending.extend(path.iterdir())


def _default_keys_path(explicit: Path | None) -> Path | None:
    if explicit is not None and explicit.is_file():
        return explicit
    candidate = Path.home() / ".switch" / "prod.keys"
    if candidate.is_file():
        return candidate
    return None


def resolve_game_source(
    source: Path,
    *,
    work_dir: Path,
    upstream_root: Path | None = None,
    keys_path: Path | None = None,
    allow_encrypted: bool = True,
    log_cb: Callable[[str], None] | None = None,
) -> Path:
    """Resolve a user-supplied folder OR file into an extracted game directory with ``exefs/``.

    Supported inputs:
    - Directory containing ``exefs/`` + ``romfs/`` (directly or nested up to 3 levels), or a
      directory containing a single supported container file (``.nup``/``.nx``/``.xci``/``.nsp``).
    - Single ``.nup`` / ``.nx`` Switch 2 container (extracted via upstream ``tools/extract_nup.py``).
    - Single ``.xci`` / ``.nsp`` Switch container (extracted via upstream ``tools/extract.py`` + ``prod.keys``
      when ``allow_encrypted=True``).
    - Compressed archive (``.zip``, ``.7z``, ``.tar``, ``.tar.gz``, ``.tgz``, ``.tar.xz``, ``.tar.bz2``).
    """

    def _log(msg: str) -> None:
        if log_cb is not None:
            log_cb(msg)

    src = source.expanduser()
    if not src.exists():
        raise FileNotFoundError(f"Game source does not exist: {src}")

    if src.is_dir():
        found = locate_extracted_dump(src)
        if found is not None:
            _validate_dump_romfs_if_known(found, upstream_root, _log)
            return found
        # Fallback: folder containing a single container file (e.g. a folder with game.nup)
        containers = sorted(
            p for p in src.iterdir() if p.is_file() and _normalized_suffix(p) in (NUP_SUFFIXES + ENCRYPTED_SWITCH_SUFFIXES)
        )
        if len(containers) == 1:
            _log(f"Found container inside folder: {containers[0].name}")
            src = containers[0]
        else:
            # Allow directories that already contain a loose RomFS or partial layout when callers
            # only need romfs/ (e.g., prompt generation or dry-run tests).
            if ((src / "romfs").is_dir() or (src / "romfs.bin").is_file()) and _is_exefs_dir(
                src / "exefs", allow_missing=True
            ):
                return src
            raise ValueError(
                f"No valid exefs/ (main, sdk, rtld, main.npdm) or supported game container found in: {src}"
            )

    if not is_supported_game_file(src):
        raise ValueError(
            f"Unsupported game file format '{src.name}'. Expected a folder or one of: "
            + ", ".join(SUPPORTED_FILE_SUFFIXES)
        )

    suffix = _normalized_suffix(src)
    if suffix in ENCRYPTED_SWITCH_SUFFIXES and not allow_encrypted:
        raise ValueError(
            f"Encrypted Switch container '{src.name}' ({suffix}) is rejected by decrypted-only policy. "
            "Please provide an extracted decrypted game dump folder (exefs/ + romfs/) or an unencrypted .nup/.nx/archive."
        )
    safe_stem = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in src.stem)[:64] or "dump"
    extract_root = work_dir / f"extracted-{safe_stem}"
    if extract_root.is_symlink():
        raise ValueError(f"Extraction cache directory is a symbolic link: {extract_root}")
    stamp_path = extract_root / EXTRACT_STAMP
    want_stamp = _stamp_for(src)

    if stamp_path.is_file():
        try:
            saved = json.loads(stamp_path.read_text(encoding="utf-8"))
            if isinstance(saved, dict) and saved.get("archive") == want_stamp:
                inventory = saved.get("inventory")
                if (
                    isinstance(inventory, dict)
                    and inventory
                    and _extract_inventory(extract_root, inventory) == inventory
                ):
                    cached = locate_extracted_dump(extract_root)
                    if (
                        cached is not None
                        and cached.relative_to(extract_root).as_posix() == saved.get("dump")
                    ):
                        _validate_extracted_symlinks(extract_root, cached)
                        _validate_dump_romfs_if_known(cached, upstream_root, _log)
                        _log(f"Reusing already-extracted dump in {cached}")
                        return cached
        except (OSError, ValueError):
            pass

    if extract_root.exists():
        shutil.rmtree(extract_root)
    extract_root.mkdir(parents=True, exist_ok=True)

    if suffix in NUP_SUFFIXES:
        if upstream_root is None or not (upstream_root / "tools" / "extract_nup.py").is_file():
            raise RuntimeError(
                "Upstream dkb-pc-recomp/tools/extract_nup.py is required to unpack .nup/.nx containers."
            )
        _log(f"Extracting Switch 2 container ({src.name}) -> {extract_root} ...")
        subprocess.run(
            [
                sys.executable,
                str(upstream_root / "tools" / "extract_nup.py"),
                str(src),
                "--select",
                "latest",
                "--out",
                str(extract_root),
            ],
            check=True,
        )
    elif suffix in ENCRYPTED_SWITCH_SUFFIXES:
        if upstream_root is None or not (upstream_root / "tools" / "extract.py").is_file():
            raise RuntimeError(
                "Upstream dkb-pc-recomp/tools/extract.py is required to unpack .xci/.nsp containers."
            )
        resolved_keys = _default_keys_path(keys_path)
        if resolved_keys is None:
            raise RuntimeError(
                "Encrypted .xci/.nsp extraction requires a user-supplied prod.keys file "
                "(pass --keys or place it at ~/.switch/prod.keys)."
            )
        _log(f"Extracting Switch container ({src.name}) with user keys -> {extract_root} ...")
        subprocess.run(
            [
                sys.executable,
                str(upstream_root / "tools" / "extract.py"),
                "--base",
                str(src),
                "--keys",
                str(resolved_keys),
                "--work",
                str(extract_root),
            ],
            check=True,
        )
    elif suffix == ".zip":
        _log(f"Unpacking ZIP archive ({src.name}) -> {extract_root} ...")
        _safe_extract_zip(src, extract_root)
    elif suffix == ".7z":
        _log(f"Unpacking 7z archive ({src.name}) -> {extract_root} ...")
        _extract_7z(src, extract_root)
    else:
        _log(f"Unpacking tar archive ({src.name}) -> {extract_root} ...")
        _safe_extract_tar(src, extract_root)

    extracted = locate_extracted_dump(extract_root)
    if extracted is None:
        # Check if archive wrapped a single .nup/.nx/.xci/.nsp file
        nested = sorted(
            p
            for p in extract_root.rglob("*")
            if p.is_file() and _normalized_suffix(p) in (NUP_SUFFIXES + ENCRYPTED_SWITCH_SUFFIXES)
        )
        if len(nested) != 1:
            raise RuntimeError(
                f"Extracted '{src.name}' into {extract_root}, but no valid exefs/ (main, sdk, rtld, main.npdm) was found."
            )
        with tempfile.TemporaryDirectory(dir=work_dir) as staging:
            container = Path(staging) / (safe_stem + nested[0].suffix)
            nested[0].rename(container)
            return resolve_game_source(
                container,
                work_dir=work_dir,
                upstream_root=upstream_root,
                keys_path=keys_path,
                allow_encrypted=allow_encrypted,
                log_cb=log_cb,
            )

    _validate_extracted_symlinks(extract_root, extracted)
    _validate_dump_romfs_if_known(extracted, upstream_root, _log)
    stamp = {
        "archive": want_stamp,
        "dump": extracted.relative_to(extract_root).as_posix(),
        "inventory": _extract_inventory(extract_root),
    }
    stamp_path.write_text(json.dumps(stamp, indent=2), encoding="utf-8")
    _log(f"Ready extracted dump: {extracted}")
    return extracted
