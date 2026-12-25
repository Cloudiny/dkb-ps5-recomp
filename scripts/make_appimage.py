#!/usr/bin/env python3
# dkb-ps5-recomp — PS5DkbBuilder Linux AppImage packager.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage AppDir and package PS5DkbBuilder-v<version>-linux-x64.AppImage (zero game files/keys)."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import builder  # noqa: E402
from builder.artwork import generate_dkb_artwork  # noqa: E402

APP_NAME = "PS5DkbBuilder"
APP_VERSION = builder.__version__
DEFAULT_APPIMAGE_NAME = f"{APP_NAME}-v{APP_VERSION}-linux-x64.AppImage"
DEFAULT_APPDIR = PROJECT_ROOT / "build" / "AppDir"
DEFAULT_OUT_PATH = PROJECT_ROOT / "out" / DEFAULT_APPIMAGE_NAME

ISOLATED_HEADER_ENTRIES: tuple[str, ...] = (
    "vulkan",
    "vk_video",
    "opus",
    "zstd.h",
    "zstd_errors.h",
    "vma",
)

FORBIDDEN_EXTENSIONS: tuple[str, ...] = (".xci", ".nsp", ".nup", ".nx", ".keys", ".bfarc.zs", ".ffpkg")
FORBIDDEN_DIRS: frozenset[str] = frozenset({"romfs", "exefs"})
FORBIDDEN_FILENAMES: frozenset[str] = frozenset(
    {"prod.keys", "title.keys", "eboot.bin", "romfs-index.bin", "aoc-index.bin"}
)

_LEGACY_TOKENS: tuple[str, ...] = (
    "o" "ot",
    "l" "ongshot",
    "t" "otk",
    "hy" "rule",
    "PPSA" "99198",
    "PPSA" "99199",
)
_LEGACY_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(tok) for tok in _LEGACY_TOKENS) + r")\b",
    re.IGNORECASE,
)


def _check_forbidden_relpath(rel_posix: str) -> str | None:
    parts = [p.lower() for p in Path(rel_posix).parts]
    for p in parts:
        if p in FORBIDDEN_DIRS:
            return f"forbidden directory '{p}' in {rel_posix}"
        if p == "__pycache__":
            return f"bytecode cache directory '__pycache__' in {rel_posix}"
    name_lower = Path(rel_posix).name.lower()
    if name_lower in FORBIDDEN_FILENAMES:
        return f"forbidden filename '{name_lower}' in {rel_posix}"
    if any(name_lower.endswith(ext) for ext in FORBIDDEN_EXTENSIONS):
        return f"forbidden extension in {rel_posix}"
    if name_lower.endswith((".pyc", ".pyo")):
        return f"bytecode file '{name_lower}' in {rel_posix}"
    return None


def assert_appdir_clean(appdir: Path) -> None:
    """Abort immediately if any game dump, key file, bytecode, or legacy token exists in *appdir*."""
    for root, dirnames, filenames in os.walk(appdir, followlinks=False):
        cur = Path(root)
        for d in dirnames:
            rel_dir = (cur / d).relative_to(appdir).as_posix()
            if d.lower() in FORBIDDEN_DIRS:
                raise RuntimeError(f"AppDir hygiene violation: forbidden directory '{rel_dir}'")
            if d == "__pycache__":
                raise RuntimeError(f"AppDir hygiene violation: __pycache__ leaked at '{rel_dir}'")
        for fname in filenames:
            fpath = cur / fname
            rel = fpath.relative_to(appdir).as_posix()
            reason = _check_forbidden_relpath(rel)
            if reason is not None:
                raise RuntimeError(f"AppDir hygiene violation: {reason}")
            if fpath.is_file() and not fpath.is_symlink():
                if rel.startswith(
                    (
                        "usr/share/dkb-ps5-recomp/third_party/dkb-pc-recomp/",
                        "usr/share/dkb-ps5-recomp/third_party/ps5-sdk/",
                        "usr/share/dkb-ps5-recomp/tools/ufs2tool/",
                    )
                ):
                    continue
                try:
                    text = fpath.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    continue
                match = _LEGACY_PATTERN.search(text)
                if match is not None:
                    raise RuntimeError(
                        f"AppDir hygiene violation: legacy token '{match.group(0)}' in {rel}"
                    )


def _file_sha256(path: Path, chunk_size: int = 65536) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def _copy_clean_tree(src: Path, dst: Path) -> None:
    shutil.copytree(
        src,
        dst,
        symlinks=False,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )


def _copy_isolated_headers(src_headers: Path, dst_headers: Path) -> None:
    dst_headers.mkdir(parents=True, exist_ok=True)
    for entry in ISOLATED_HEADER_ENTRIES:
        src = src_headers / entry
        if not src.exists():
            continue
        dst = dst_headers / entry
        if src.is_dir():
            shutil.copytree(
                src,
                dst,
                symlinks=False,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
            )
        else:
            shutil.copy2(src, dst, follow_symlinks=True)


def _write_apprun(appdir: Path) -> Path:
    apprun = appdir / "AppRun"
    apprun.write_text(
        """#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

APPDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SHARE_ROOT="$APPDIR/usr/share/dkb-ps5-recomp"

export PYTHONPATH="$SHARE_ROOT:$SHARE_ROOT/pydeps${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONSAFEPATH=1
export PYTHONDONTWRITEBYTECODE=1
export DKB_APPIMAGE_ROOT="$SHARE_ROOT"

if [ -z "${DKB_PS5_SDK_SRC:-}" ] && [ -d "$SHARE_ROOT/third_party/ps5-sdk" ]; then
    export DKB_PS5_SDK_SRC="$SHARE_ROOT/third_party/ps5-sdk"
fi

if [ "$#" -eq 0 ]; then
    exec python3 -m builder.cli --help
else
    exec python3 -m builder.cli "$@"
fi
""",
        encoding="utf-8",
    )
    apprun.chmod(0o755)
    return apprun


def _write_desktop(appdir: Path) -> Path:
    desktop = appdir / f"{APP_NAME}.desktop"
    desktop.write_text(
        f"""[Desktop Entry]
Type=Application
Name={APP_NAME}
Comment=Native PS5 Fat/Slim Packager & Safe FTP Deployer for Donkey Kong Bananza (PPSA99200)
Exec=AppRun
Icon={APP_NAME}
Terminal=false
Categories=Utility;Development;
""",
        encoding="utf-8",
    )
    return desktop


def _write_icon(appdir: Path) -> Path:
    with tempfile.TemporaryDirectory() as tmp:
        art = generate_dkb_artwork(Path(tmp))
        icon_dst = appdir / f"{APP_NAME}.png"
        shutil.copy2(art["icon0.png"], icon_dst)
        shutil.copy2(art["icon0.png"], appdir / ".DirIcon")
        return icon_dst


def stage_appdir(
    appdir: Path,
    bundle_sdk: bool = False,
    bundle_xlate: bool = True,
    bundle_runtime_lib: bool = True,
) -> Path:
    """Stage clean game-free *appdir* ready for AppRun testing or appimagetool."""
    appdir = Path(appdir)
    if appdir.exists():
        shutil.rmtree(appdir)
    share_root = appdir / "usr" / "share" / "dkb-ps5-recomp"
    share_root.mkdir(parents=True, exist_ok=True)

    for dir_name in ("builder", "scripts", "ps5"):
        _copy_clean_tree(PROJECT_ROOT / dir_name, share_root / dir_name)
    # Headless port release (PORT_CONTRACT.md): omit standalone GUI from the AppImage.
    (share_root / "builder" / "gui.py").unlink(missing_ok=True)

    ufs2_src = PROJECT_ROOT / "tools" / "ufs2tool"
    if ufs2_src.is_dir():
        _copy_clean_tree(ufs2_src, share_root / "tools" / "ufs2tool")

    compat_src = PROJECT_ROOT / "builder" / "compat_compression_zstd.py"
    if compat_src.is_file():
        compat_dir = share_root / "pydeps" / "compression"
        compat_dir.mkdir(parents=True, exist_ok=True)
        (compat_dir / "__init__.py").write_text("from . import zstd\n__all__ = ['zstd']\n", encoding="utf-8")
        shutil.copy2(compat_src, compat_dir / "zstd.py")

    if (PROJECT_ROOT / "port_config.json").is_file():
        shutil.copy2(PROJECT_ROOT / "port_config.json", share_root / "port_config.json")
    (share_root / "docs").mkdir(parents=True, exist_ok=True)
    shutil.copy2(PROJECT_ROOT / "docs" / "ps5_vk_caps.json", share_root / "docs" / "ps5_vk_caps.json")
    shutil.copy2(PROJECT_ROOT / "LICENSE", share_root / "LICENSE")
    shutil.copy2(PROJECT_ROOT / "README.md", share_root / "README.md")
    if (PROJECT_ROOT / "CREDITS.md").is_file():
        shutil.copy2(PROJECT_ROOT / "CREDITS.md", share_root / "CREDITS.md")

    vendored_upstream = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
    if vendored_upstream.is_dir():
        up_dst = share_root / "third_party" / "dkb-pc-recomp"
        up_dst.mkdir(parents=True, exist_ok=True)
        for sub in ("recomp", "runtime", "tools"):
            if (vendored_upstream / sub).is_dir():
                _copy_clean_tree(vendored_upstream / sub, up_dst / sub)
        for fname in ("LICENSE", "LICENSE-MIT", "THIRD_PARTY_NOTICES.md", "VERSION"):
            fp = vendored_upstream / fname
            if fp.is_file():
                shutil.copy2(fp, up_dst / fname)

    if bundle_runtime_lib:
        runtime_a = PROJECT_ROOT / "build" / "libdkbrt_ps5.a"
        if runtime_a.is_file():
            (share_root / "build").mkdir(parents=True, exist_ok=True)
            shutil.copy2(runtime_a, share_root / "build" / "libdkbrt_ps5.a")
        headers_src = PROJECT_ROOT / "build" / "ps5-headers"
        if headers_src.is_dir():
            _copy_isolated_headers(headers_src, share_root / "build" / "ps5-headers")

    if bundle_xlate:
        xlate_bin = PROJECT_ROOT / "build" / "xlate" / "dkb_xlate"
        xlate_id = PROJECT_ROOT / "build" / "xlate" / "dkb_xlate.id"
        prep_bin = PROJECT_ROOT / "build" / "xlate" / "dkb_ps5_shader_prep"
        if xlate_bin.is_file() or prep_bin.is_file():
            xlate_dst = share_root / "build" / "xlate"
            xlate_dst.mkdir(parents=True, exist_ok=True)
            if xlate_bin.is_file():
                shutil.copy2(xlate_bin, xlate_dst / "dkb_xlate")
                (xlate_dst / "dkb_xlate").chmod(0o755)
            if xlate_id.is_file():
                shutil.copy2(xlate_id, xlate_dst / "dkb_xlate.id")
            if prep_bin.is_file():
                shutil.copy2(prep_bin, xlate_dst / "dkb_ps5_shader_prep")
                (xlate_dst / "dkb_ps5_shader_prep").chmod(0o755)

    if bundle_sdk:
        sdk_src = PROJECT_ROOT / "third_party" / "ps5-sdk"
        if not sdk_src.is_dir():
            raise FileNotFoundError(
                f"Cannot bundle PS5 SDK (--bundle-sdk): directory not found at {sdk_src}"
            )
        (share_root / "third_party").mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            sdk_src,
            share_root / "third_party" / "ps5-sdk",
            symlinks=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
        )
        sdk_sce_sys = share_root / "third_party" / "ps5-sdk" / "kit" / "title" / "sce_sys"
        if sdk_sce_sys.is_dir():
            for pat in ("*.png", "*.dds"):
                for fp in sdk_sce_sys.glob(pat):
                    fp.unlink(missing_ok=True)

    _write_icon(appdir)
    _write_desktop(appdir)
    _write_apprun(appdir)
    assert_appdir_clean(appdir)
    return appdir


def find_appimagetool() -> Path:
    """Locate ``appimagetool`` on PATH or ``~/.local/bin/appimagetool``."""
    which = shutil.which("appimagetool")
    if which:
        return Path(which)
    local_bin = Path.home() / ".local" / "bin" / "appimagetool"
    if local_bin.is_file() and os.access(local_bin, os.X_OK):
        return local_bin
    raise FileNotFoundError(
        "appimagetool not found on PATH or ~/.local/bin/appimagetool."
    )


def _find_squashfs_offset(appimage_path: Path) -> int:
    proc = subprocess.run(
        [str(appimage_path), "--appimage-offset"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip().isdigit():
        return int(proc.stdout.strip())
    data = appimage_path.read_bytes()
    idx = data.find(b"hsqs")
    if idx < 0:
        raise RuntimeError(f"Could not find SquashFS superblock in {appimage_path}")
    return idx


def list_appimage_squashfs(appimage_path: Path) -> list[str]:
    """Return SquashFS member paths inside *appimage_path* via ``unsquashfs -l``."""
    unsquashfs = shutil.which("unsquashfs")
    if not unsquashfs:
        raise FileNotFoundError("unsquashfs is required to verify AppImage SquashFS hygiene.")
    offset = _find_squashfs_offset(appimage_path)
    proc = subprocess.run(
        [unsquashfs, "-o", str(offset), "-l", str(appimage_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    entries: list[str] = []
    for line in proc.stdout.splitlines():
        if line == "squashfs-root":
            continue
        if line.startswith("squashfs-root/"):
            entries.append(line[len("squashfs-root/") :])
    return entries


def _assert_squashfs_clean(appimage_path: Path) -> None:
    entries = list_appimage_squashfs(appimage_path)
    if not entries:
        raise RuntimeError(f"SquashFS listing is empty for {appimage_path}")
    for entry in entries:
        reason = _check_forbidden_relpath(entry)
        if reason is not None:
            raise RuntimeError(f"SquashFS hygiene violation inside {appimage_path}: {reason}")


def build_appimage(
    appdir: Path = DEFAULT_APPDIR,
    out_path: Path = DEFAULT_OUT_PATH,
    *,
    bundle_sdk: bool = False,
    bundle_xlate: bool = True,
    bundle_runtime_lib: bool = True,
) -> Path:
    """Stage *appdir*, build *out_path* via ``appimagetool``, write ``.sha256``, and verify SquashFS."""
    staged = stage_appdir(
        appdir,
        bundle_sdk=bundle_sdk,
        bundle_xlate=bundle_xlate,
        bundle_runtime_lib=bundle_runtime_lib,
    )
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()

    tool = find_appimagetool()
    env = os.environ.copy()
    env["ARCH"] = "x86_64"

    cmd_direct = [str(tool), "--no-appstream", str(staged), str(out_path)]
    proc = subprocess.run(cmd_direct, env=env, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not out_path.is_file():
        cmd_extract = [
            str(tool),
            "--appimage-extract-and-run",
            "--no-appstream",
            str(staged),
            str(out_path),
        ]
        proc2 = subprocess.run(cmd_extract, env=env, capture_output=True, text=True, check=False)
        if proc2.returncode != 0 or not out_path.is_file():
            raise RuntimeError(
                f"appimagetool failed.\nDirect stderr:\n{proc.stderr}\n"
                f"Extract-and-run stderr:\n{proc2.stderr}"
            )

    out_path.chmod(0o755)
    sha_hex = _file_sha256(out_path)
    sha_path = Path(f"{out_path}.sha256")
    sha_path.write_text(f"{sha_hex}  {out_path.name}\n", encoding="utf-8")

    _assert_squashfs_clean(out_path)
    return out_path


def prepare_build_prerequisites(
    *,
    need_xlate: bool = True,
    need_runtime_lib: bool = True,
) -> None:
    """Bootstrap all reproducible build prerequisites from a fresh git clone."""
    scripts_dir = PROJECT_ROOT / "scripts"
    headers_dir = PROJECT_ROOT / "build" / "ps5-headers"
    if need_runtime_lib and not (
        (headers_dir / "vma" / "vk_mem_alloc.h").is_file() and (headers_dir / "zstd.h").is_file()
    ):
        print("[bootstrap] Staging isolated PS5 headers into build/ps5-headers/...")
        subprocess.run([sys.executable, str(scripts_dir / "setup_ps5_headers.py")], cwd=PROJECT_ROOT, check=True)

    if need_xlate:
        xlate_dir = PROJECT_ROOT / "build" / "xlate"
        if not (xlate_dir / "dkb_xlate").is_file():
            print("[bootstrap] Building host dkb_xlate into build/xlate/...")
            subprocess.run(
                [sys.executable, str(scripts_dir / "prepare_ps5_shaders.py"), "--build-xlate"],
                cwd=PROJECT_ROOT,
                check=True,
            )
        print("[bootstrap] Ensuring host dkb_ps5_shader_prep is up-to-date (locked to docs/ps5_vk_caps.json)...")
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import prepare_ps5_shaders  # noqa: PLC0415

        caps = prepare_ps5_shaders.load_ps5_caps()
        prepare_ps5_shaders.build_ps5_shader_prep_tool(caps=caps, xlate_dir=xlate_dir)

    if need_runtime_lib:
        sdk_dir = Path(os.environ.get("DKB_PS5_SDK_SRC", "").strip() or (PROJECT_ROOT / "third_party" / "ps5-sdk"))
        if not (sdk_dir / "kit" / "kit.json").is_file():
            print("[bootstrap] Downloading/setting up PS5 SDK into third_party/ps5-sdk/...")
            dl_cmd = [sys.executable, str(scripts_dir / "setup_ps5_sdk.py")]
            if not os.environ.get("DKB_PS5_SDK_SRC", "").strip():
                dl_cmd.append("--download")
            subprocess.run(dl_cmd, cwd=PROJECT_ROOT, check=True)
        print("[bootstrap] Ensuring static PS5 Vulkan runtime (build/libdkbrt_ps5.a) is up-to-date...")
        subprocess.run(
            [sys.executable, str(scripts_dir / "build_runtime_ps5.py"), "--mode", "vulkan"],
            cwd=PROJECT_ROOT,
            check=True,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Stage build/AppDir and build PS5DkbBuilder Linux x86_64 AppImage."
    )
    parser.add_argument("--appdir", type=Path, default=DEFAULT_APPDIR)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH)
    parser.add_argument("--bundle-sdk", action="store_true", help="Bundle third_party/ps5-sdk inside AppDir.")
    parser.add_argument("--no-xlate", action="store_true", help="Do not bundle build/xlate/dkb_xlate.")
    parser.add_argument("--no-runtime-lib", action="store_true", help="Do not bundle libdkbrt_ps5.a or ps5-headers.")
    parser.add_argument("--prepare-all", action="store_true", help="Bootstrap headers, dkb_xlate, dkb_ps5_shader_prep, and libdkbrt_ps5.a from a clean clone before packaging.")
    parser.add_argument("--stage-only", action="store_true", help="Only stage AppDir without invoking appimagetool.")
    args = parser.parse_args(argv)

    if args.prepare_all:
        prepare_build_prerequisites(
            need_xlate=not args.no_xlate,
            need_runtime_lib=not args.no_runtime_lib,
        )

    if args.stage_only:
        staged = stage_appdir(
            args.appdir,
            bundle_sdk=args.bundle_sdk,
            bundle_xlate=not args.no_xlate,
            bundle_runtime_lib=not args.no_runtime_lib,
        )
        print(f"[ok] Staged clean AppDir: {staged}")
        return 0

    out_path = build_appimage(
        args.appdir,
        args.out,
        bundle_sdk=args.bundle_sdk,
        bundle_xlate=not args.no_xlate,
        bundle_runtime_lib=not args.no_runtime_lib,
    )
    sha_line = Path(f"{out_path}.sha256").read_text(encoding="utf-8").strip()
    print(f"[ok] Built AppImage: {out_path} ({out_path.stat().st_size:,} B)")
    print(f"[ok] SHA-256: {sha_line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
