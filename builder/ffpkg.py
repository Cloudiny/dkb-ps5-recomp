# dkb-ps5-recomp — ShadowMountPlus UFS2 All-in-One .ffpkg Packager (via BSD-2-Clause UFS2Tool).
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage an all-in-one /app0 tree and pack PPSA99200.ffpkg (UFS2) for PS5 ShadowMountPlus."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from builder import PROJECT_ROOT, REMOTE_DATA_ROOT, TITLE_ID
from builder.ftp_deploy import PROMPTS_DIR_NAMES, normalize_storage_root, storage_paths
from builder.game_source import EXEFS_REQUIRED, locate_extracted_dump

DEFAULT_UFS2TOOL_DLL = PROJECT_ROOT / "tools" / "ufs2tool" / "UFS2Tool.dll"
SHADER_CACHE_FILES: tuple[str, ...] = ("shader-cache.pack", "nvn2-origins.bin", "dkb_xlate.id")


def resolve_ufs2tool_dll() -> Path:
    """Locate bundled UFS2Tool.dll (works in repo checkout, env override, and AppImage)."""
    env_dll = os.environ.get("DKB_UFS2TOOL_DLL", "").strip()
    if env_dll:
        return Path(env_dll).expanduser()
    app_root = os.environ.get("DKB_APPIMAGE_ROOT", "").strip()
    if app_root:
        cand = Path(app_root).expanduser() / "tools" / "ufs2tool" / "UFS2Tool.dll"
        if cand.is_file():
            return cand
    return DEFAULT_UFS2TOOL_DLL


def _link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    if src.is_symlink():
        src = src.resolve(strict=True)
    elif not src.exists():
        raise FileNotFoundError(f"Missing staging source file: {src}")
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def _link_or_copy_tree(src_dir: Path, dst_dir: Path) -> int:
    count = 0
    for item in sorted(src_dir.rglob("*")):
        if item.is_symlink():
            try:
                item.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise FileNotFoundError(f"Unresolvable symbolic link: {item}") from exc
        if not item.is_file():
            continue
        rel = item.relative_to(src_dir)
        _link_or_copy(item, dst_dir / rel)
        count += 1
    return count


def _resolve_exefs_dir(title_dir: Path, game_dir: Path) -> Path:
    title_exefs = title_dir / "game" / "exefs"
    if title_exefs.is_dir() and all((title_exefs / f).is_file() for f in EXEFS_REQUIRED):
        return title_exefs
    if (game_dir / "exefs").is_dir():
        return game_dir / "exefs"
    located = locate_extracted_dump(game_dir)
    if located is not None and (located / "exefs").is_dir():
        return located / "exefs"
    raise FileNotFoundError(f"Game directory must contain exefs/: {game_dir}")


def _find_native_fsck_ufs() -> str | None:
    which_bin = shutil.which("fsck_ufs")
    if which_bin and Path(which_bin).name.startswith("fsck_ufs"):
        return which_bin
    sbin_bin = Path("/sbin/fsck_ufs")
    if sbin_bin.is_file() and os.access(sbin_bin, os.X_OK):
        return str(sbin_bin)
    return None


def build_ffpkg(
    title_dir: Path,
    *,
    game_dir: Path,
    romfs_bin: Path | None = None,
    romfs_index: Path | None = None,
    shader_cache_dir: Path | None = None,
    prompts_dir: Path | None = None,
    storage_root: str | None = None,
    include_shaders: bool = True,
    include_prompts: bool = True,
    out_ffpkg: Path | None = None,
    ufs2tool_dll: Path | None = None,
    dotnet: str = "dotnet",
    progress_cb: Callable[[str], None] | None = None,
) -> Path:
    """Pack a ShadowMountPlus-ready all-in-one UFS2 image (PPSA99200.ffpkg).

    Layout mounted read-only at /app0 by ShadowMountPlus:
      /eboot.bin
      /dkb_data_root.txt
      /sce_module/libc.prx
      /sce_sys/{param.json, icon0.png, pic0.dds|pic0.png, pic1.dds|pic1.png}
      /dkb.ini
      /romfs-index.bin
      /pipeline-keys.bin                         (if present; seeded to <data_root> on first launch)
      /shader-answers.bin                        (if present; seeded to <data_root> on first launch)
      /aoc-*/{aoc-index.bin, romfs.bin}          (if present; any aoc-0..aoc-31 slot)
      /game/exefs/{main, sdk, rtld, main.npdm}
      /game/romfs/romfs.bin                      (or loose romfs/ files)
      /shader-cache/{shader-cache.pack, nvn2-origins.bin, dkb_xlate.id}
      /romfs-patches-ps/                         (western prompts overlay, if present)
      /romfs-patches-ps-nintendo/                (nintendo prompts overlay, if present)

    Writable per-user saves and runtime caches live in <data_root> (default /data/dkb-ps5/):
      <data_root>/saves/user_<uid>/              (isolated per PS5 user profile)
      <data_root>/dkb.ini                        (seeded from /app0/dkb.ini on first launch)
      <data_root>/{logs, mesa-cache, pipeline-cache.bin}
    """
    log = progress_cb or (lambda _m: None)
    dll = Path(ufs2tool_dll) if ufs2tool_dll is not None else resolve_ufs2tool_dll()
    if not dll.is_file():
        raise FileNotFoundError(f"Bundled UFS2Tool.dll not found: {dll}")
    if shutil.which(dotnet) is None:
        raise RuntimeError(f"'{dotnet}' runtime is required to run UFS2Tool.dll")

    title_dir = Path(title_dir)
    game_dir = Path(game_dir)
    out_path = Path(out_ffpkg) if out_ffpkg is not None else (title_dir.parent / f"{TITLE_ID}.ffpkg")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    for req in (
        title_dir / "eboot.bin",
        title_dir / "sce_module" / "libc.prx",
        title_dir / "sce_sys" / "param.json",
    ):
        if not req.is_file():
            raise FileNotFoundError(f"Missing required PS5 title artifact for .ffpkg: {req}")

    exefs_src = _resolve_exefs_dir(title_dir, game_dir)
    norm_storage = normalize_storage_root(storage_root) if storage_root is not None else None
    _, data_root = storage_paths(norm_storage or "/data")

    with tempfile.TemporaryDirectory(
        dir=out_path.parent,
        prefix=f".{out_path.stem}_ffpkg_stage_",
    ) as tmp_stage_dir:
        stage_dir = Path(tmp_stage_dir)
        tmp_out = out_path.with_suffix(".ffpkg.tmp")
        log(f"[ffpkg] Staging all-in-one /app0 tree -> {stage_dir} ...")
        _link_or_copy(title_dir / "eboot.bin", stage_dir / "eboot.bin")
        _link_or_copy(title_dir / "sce_module" / "libc.prx", stage_dir / "sce_module" / "libc.prx")

        if norm_storage is not None:
            (stage_dir / "dkb_data_root.txt").write_text(f"{data_root}\n", encoding="utf-8", newline="\n")
        elif (title_dir / "dkb_data_root.txt").is_file():
            _link_or_copy(title_dir / "dkb_data_root.txt", stage_dir / "dkb_data_root.txt")
        else:
            (stage_dir / "dkb_data_root.txt").write_text(f"{REMOTE_DATA_ROOT}\n", encoding="utf-8", newline="\n")

        has_dds_covers = (title_dir / "sce_sys" / "pic0.dds").is_file() and (
            title_dir / "sce_sys" / "pic1.dds"
        ).is_file()
        sce_names = (
            ("param.json", "icon0.png", "pic0.dds", "pic1.dds")
            if has_dds_covers
            else ("param.json", "icon0.png", "pic0.png", "pic1.png", "pic0.dds", "pic1.dds")
        )
        for sname in sce_names:
            sp = title_dir / "sce_sys" / sname
            if sp.is_file():
                _link_or_copy(sp, stage_dir / "sce_sys" / sname)

        ini_src = title_dir / "dkb.ini"
        if ini_src.is_file():
            # Strip any dev xlate = listen://... line so the .ffpkg boots 100% offline.
            ini_lines = [
                ln
                for ln in ini_src.read_text(encoding="utf-8", errors="replace").splitlines()
                if not ln.strip().lower().startswith("xlate =")
                and not ln.strip().lower().startswith("xlate=")
            ]
            ini_text = "\n".join(ini_lines) + "\n"
            if norm_storage is not None and norm_storage != "/data":
                ini_text = ini_text.replace("/data/dkb-ps5/", f"{data_root}/").replace(
                    "/data/dkb-ps5", data_root
                )
            (stage_dir / "dkb.ini").write_text(ini_text, encoding="utf-8", newline="\n")

        # Optional recorded pipeline & shader-answer lists: seeded to <data_root>/ on first launch, so the boot
        # prewarm builds both graphics and compute pipelines before play instead of during it.
        keys_src = title_dir / "pipeline-keys.bin"
        if keys_src.is_file():
            _link_or_copy(keys_src, stage_dir / "pipeline-keys.bin")
        answers_src = title_dir / "shader-answers.bin"
        if answers_src.is_file():
            _link_or_copy(answers_src, stage_dir / "shader-answers.bin")

        n_ex = _link_or_copy_tree(exefs_src, stage_dir / "game" / "exefs")

        resolved_romfs_bin: Path | None = None
        if romfs_bin is not None and Path(romfs_bin).is_file():
            resolved_romfs_bin = Path(romfs_bin)
        else:
            for cand in (
                title_dir / "game" / "romfs" / "romfs.bin",
                game_dir / "romfs" / "romfs.bin",
                game_dir / "romfs.bin",
            ):
                if cand.is_file():
                    resolved_romfs_bin = cand
                    break

        if resolved_romfs_bin is not None:
            _link_or_copy(resolved_romfs_bin, stage_dir / "game" / "romfs" / "romfs.bin")
            romfs_desc = f"packed romfs.bin ({resolved_romfs_bin.stat().st_size / (1024**3):.2f} GiB)"
        elif (game_dir / "romfs").is_dir():
            n_rm = _link_or_copy_tree(game_dir / "romfs", stage_dir / "game" / "romfs")
            romfs_desc = f"loose romfs ({n_rm} files)"
        else:
            raise FileNotFoundError(f"Missing romfs.bin or romfs/ under {game_dir}")

        for idx_cand in (
            Path(romfs_index) if romfs_index is not None else None,
            title_dir / "romfs-index.bin",
            title_dir / ".work" / "build" / "dkb458752" / "romfs-index.bin",
            PROJECT_ROOT / "build" / "dkb458752" / "romfs-index.bin",
            game_dir / "romfs-index.bin",
        ):
            if idx_cand is not None and idx_cand.is_file():
                _link_or_copy(idx_cand, stage_dir / "romfs-index.bin")
                break

        # Optional DLC: bundle every aoc-<slot>/ found (aoc-0..aoc-31 is the range the
        # runtime scans next to the executable). Upstream only handled the aoc-0 slot,
        # but a dump's add-on package can occupy any slot (this one is aoc-1).
        aoc_staged: list[int] = []
        aoc_roots = (
            title_dir,
            title_dir / ".work" / "build" / "dkb458752",
            PROJECT_ROOT / "build" / "dkb458752",
        )
        for slot in range(32):
            for aoc_root in aoc_roots:
                aoc_dir = aoc_root / f"aoc-{slot}"
                if not aoc_dir.is_dir():
                    continue
                for fname in ("aoc-index.bin", "romfs.bin"):
                    src_f = aoc_dir / fname
                    dst_f = stage_dir / f"aoc-{slot}" / fname
                    if src_f.is_file() and not dst_f.exists():
                        _link_or_copy(src_f, dst_f)
                if (stage_dir / f"aoc-{slot}" / "romfs.bin").is_file() and slot not in aoc_staged:
                    aoc_staged.append(slot)
        if aoc_staged:
            log(
                "[ffpkg] Bundled optional DLC director"
                + ("ies " if len(aoc_staged) > 1 else "y ")
                + ", ".join(f"aoc-{slot}/" for slot in aoc_staged)
            )

        if include_shaders:
            shader_cands: list[Path] = []
            if shader_cache_dir is not None:
                sc = Path(shader_cache_dir)
                shader_cands.append(sc.parent if sc.is_file() else sc)
            shader_cands.append(title_dir / "shader-cache")
            if shader_cache_dir is None:
                shader_cands.append(PROJECT_ROOT / "build" / "shader-cache")

            staged_shader_names: set[str] = set()
            for sc_dir in shader_cands:
                if not sc_dir.is_dir():
                    continue
                for fname in SHADER_CACHE_FILES:
                    if fname in staged_shader_names:
                        continue
                    fp = sc_dir / fname
                    if fp.is_file():
                        _link_or_copy(fp, stage_dir / "shader-cache" / fname)
                        staged_shader_names.add(fname)
                if "shader-cache.pack" in staged_shader_names:
                    break
            if "shader-cache.pack" in staged_shader_names:
                pack_p = stage_dir / "shader-cache" / "shader-cache.pack"
                log(
                    f"[ffpkg] Bundled offline shader pack: {pack_p.name} "
                    f"({pack_p.stat().st_size / (1024**2):.1f} MiB)"
                )

        if include_prompts:
            staged_prompt_dirs: set[str] = set()
            if prompts_dir is not None:
                pdir = Path(prompts_dir)
                if pdir.is_dir():
                    target_name = (
                        pdir.name
                        if pdir.name in PROMPTS_DIR_NAMES.values()
                        else PROMPTS_DIR_NAMES["western"]
                    )
                    n_ps = _link_or_copy_tree(pdir, stage_dir / target_name)
                    if n_ps > 0:
                        staged_prompt_dirs.add(target_name)
                        log(f"[ffpkg] Bundled PlayStation prompts {target_name}/ ({n_ps} files)")

            for pname in PROMPTS_DIR_NAMES.values():
                if pname in staged_prompt_dirs:
                    continue
                cands = [title_dir / pname]
                if prompts_dir is None:
                    cands.append(PROJECT_ROOT / "build" / pname)
                for cand in cands:
                    if cand.is_dir():
                        n_ps = _link_or_copy_tree(cand, stage_dir / pname)
                        if n_ps > 0:
                            staged_prompt_dirs.add(pname)
                            log(f"[ffpkg] Bundled PlayStation prompts {pname}/ ({n_ps} files)")
                            break

        log(f"[ffpkg] Staged exefs ({n_ex} files) + {romfs_desc}. Packing UFS2 image {out_path.name} ...")
        tmp_out.unlink(missing_ok=True)
        try:
            subprocess.run(
                [
                    dotnet,
                    str(dll),
                    "newfs",
                    "-O",
                    "2",
                    "-b",
                    "65536",
                    "-f",
                    "65536",
                    "-m",
                    "0",
                    "-S",
                    "4096",
                    "-i",
                    "262144",
                    "-D",
                    str(stage_dir),
                    str(tmp_out),
                ],
                check=True,
            )

            log("[ffpkg] Verifying UFS2 filesystem integrity (fsck_ufs -nf) ...")
            fsck = subprocess.run(
                [dotnet, str(dll), "fsck_ufs", "-nf", str(tmp_out)],
                capture_output=True,
                text=True,
                check=False,
            )
            if fsck.returncode != 0 or "is clean" not in fsck.stdout:
                raise RuntimeError(
                    f"UFS2 integrity check failed (rc={fsck.returncode}):\n{fsck.stdout}\n{fsck.stderr}"
                )

            native_fsck = _find_native_fsck_ufs()
            if native_fsck is not None:
                n_fsck = subprocess.run(
                    [native_fsck, "-nf", str(tmp_out)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if n_fsck.returncode != 0:
                    raise RuntimeError(
                        f"fsck_ufs integrity check failed (rc={n_fsck.returncode}):\n"
                        f"{n_fsck.stdout}\n{n_fsck.stderr}"
                    )

            tmp_out.replace(out_path)
            size_gb = out_path.stat().st_size / (1024**3)
            log(f"[ok] All-in-one ShadowMountPlus .ffpkg ready & verified clean: {out_path} ({size_gb:.2f} GiB)")
            return out_path
        finally:
            tmp_out.unlink(missing_ok=True)
