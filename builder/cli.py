# dkb-ps5-recomp — Bilingual ES/EN CLI for PS5DkbBuilder.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Command-line interface for PS5DkbBuilder (check, layout, build, and safe FTP deploy)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from builder import PROJECT_ROOT, REMOTE_DATA_ROOT, REMOTE_TITLE_ROOT, TITLE_ID, __version__
from builder.artwork import ArtworkOptions, generate_dkb_artwork
from builder.bc7_dds import generate_ps5_home_dds
from builder.ffpkg import build_ffpkg
from builder.game_source import locate_extracted_dump, resolve_game_source
from builder.ftp_deploy import (
    DEFAULT_PROMPTS_DIR,
    DEFAULT_SHADER_CACHE_DIR,
    DEFAULT_TITLE_DIR,
    SUPPORTED_STORAGE_ROOTS,
    default_prompts_dir,
    deploy_ffpkg,
    deploy_full_title,
    deploy_title_update,
    detect_installed_title,
    normalize_storage_root,
    prompts_dir_name_for_layout,
    storage_paths,
)

VENDORED_UPSTREAM_ROOT = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
UPSTREAM_ROOT = VENDORED_UPSTREAM_ROOT if VENDORED_UPSTREAM_ROOT.is_dir() else (PROJECT_ROOT.parent / "dkb-pc-recomp")
SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
HEADERS_DIR = PROJECT_ROOT / "build" / "ps5-headers"
CAPS_PATH = PROJECT_ROOT / "docs" / "ps5_vk_caps.json"
RUNTIME_ARCHIVE = PROJECT_ROOT / "build" / "libdkbrt_ps5.a"
XLATE_BIN = PROJECT_ROOT / "build" / "xlate" / "dkb_xlate"
VULKAN_EBOOT = PROJECT_ROOT / "out" / f"{TITLE_ID}-vulkan" / "eboot.bin"


def is_appimage_mode() -> bool:
    """Return True when running inside the PS5DkbBuilder AppImage."""
    return bool(os.environ.get("DKB_APPIMAGE_ROOT", "").strip())


def writable_work_root() -> Path:
    """Return a guaranteed writable workspace root (outside read-only SquashFS in AppImage mode)."""
    if is_appimage_mode():
        cwd = Path.cwd()
        if str(cwd).startswith("/tmp/.mount_") or not os.access(cwd, os.W_OK):
            return Path.home() / "PS5DkbBuilder-out"
        # Avoid dumping build/ directly in $HOME when launched from a desktop file manager;
        # prefer the repo workspace containing $APPIMAGE if present, else ~/PS5DkbBuilder-out.
        if cwd == Path.home():
            appimage_bin = os.environ.get("APPIMAGE", "").strip()
            if appimage_bin:
                for parent in Path(appimage_bin).resolve().parents:
                    if (parent / "third_party" / "ps5-sdk").is_dir() and os.access(parent, os.W_OK):
                        return parent
            return Path.home() / "PS5DkbBuilder-out"
        # Avoid .../out/out/PPSA99200-vulkan if launched from inside an `out/` directory.
        if cwd.name == "out" and os.access(cwd.parent, os.W_OK):
            return cwd.parent
        return cwd
    return PROJECT_ROOT


def default_title_dir() -> Path:
    """Return mutable default PPSA99200 output directory (writable path in AppImage mode)."""
    if is_appimage_mode():
        return writable_work_root() / "out" / f"{TITLE_ID}-vulkan"
    return DEFAULT_TITLE_DIR


def default_cli_prompts_dir(layout: str = "western") -> Path:
    """Return mutable default PlayStation prompt overlay directory (writable path in AppImage mode)."""
    if is_appimage_mode():
        return writable_work_root() / "build" / prompts_dir_name_for_layout(layout)
    return default_prompts_dir(layout)


def default_shaders_dir() -> Path:
    """Return mutable default PS5 shader cache directory (writable path in AppImage mode)."""
    if is_appimage_mode():
        return writable_work_root() / "build" / "shader-cache"
    return DEFAULT_SHADER_CACHE_DIR


def _is_valid_sdk(sdk_dir: Path) -> bool:
    return all(
        (sdk_dir / rel).is_file()
        for rel in (
            "kit/kit.json",
            "tools/bin/clang",
            "tools/bin/ld.lld",
            "tools/bin/ps5-native-tool",
        )
    )


def _is_valid_upstream(upstream_root: Path) -> bool:
    return (upstream_root / "runtime").is_dir() and (
        upstream_root / "tools" / "dkb_ps_prompts.py"
    ).is_file()


def _appimage_search_roots() -> list[Path]:
    """Return candidate directories near cwd or the launching $APPIMAGE binary."""
    roots: list[Path] = []
    cwd = Path.cwd()
    for base in (cwd, cwd.parent, writable_work_root()):
        if base not in roots:
            roots.append(base)
    appimage_bin = os.environ.get("APPIMAGE", "").strip()
    if appimage_bin:
        for parent in Path(appimage_bin).resolve().parents:
            if parent not in roots:
                roots.append(parent)
            if len(roots) >= 10:
                break
    return roots


def resolve_sdk_dir() -> Path:
    """Resolve PS5 SDK directory via DKB_PS5_SDK_SRC, bundled path, or AppImage ancestor dirs."""
    env_sdk = os.environ.get("DKB_PS5_SDK_SRC", "").strip()
    if env_sdk:
        return Path(env_sdk).expanduser()
    if SDK_DIR.exists():
        return SDK_DIR
    if is_appimage_mode():
        for root in _appimage_search_roots():
            cand = root / "third_party" / "ps5-sdk"
            if _is_valid_sdk(cand) or cand.exists():
                return cand
    return SDK_DIR


def resolve_upstream_root() -> Path:
    """Resolve upstream dkb-pc-recomp via DKB_UPSTREAM_SRC, vendored third_party, sibling path, or AppImage ancestor dirs."""
    env_upstream = os.environ.get("DKB_UPSTREAM_SRC", "").strip()
    if env_upstream:
        return Path(env_upstream).expanduser()
    if _is_valid_upstream(VENDORED_UPSTREAM_ROOT) or VENDORED_UPSTREAM_ROOT.exists():
        return VENDORED_UPSTREAM_ROOT
    if UPSTREAM_ROOT.exists():
        return UPSTREAM_ROOT
    if is_appimage_mode():
        app_root = Path(os.environ.get("DKB_APPIMAGE_ROOT", ""))
        app_vendored = app_root / "third_party" / "dkb-pc-recomp"
        if _is_valid_upstream(app_vendored) or app_vendored.exists():
            return app_vendored
        for root in _appimage_search_roots():
            for cand in (root / "third_party" / "dkb-pc-recomp", root / "dkb-pc-recomp", root.parent / "dkb-pc-recomp"):
                if _is_valid_upstream(cand) or cand.exists():
                    return cand
    return UPSTREAM_ROOT

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "check_header": f"PS5DkbBuilder v{__version__} ({TITLE_ID}) — Readiness Check",
        "sdk": "PS5 SDK (third_party/ps5-sdk)",
        "headers": "Isolated PS5 headers (build/ps5-headers)",
        "upstream": "Upstream dkb-pc-recomp",
        "caps": "Locked Vulkan caps (docs/ps5_vk_caps.json)",
        "runtime": "Static PS5 runtime (build/libdkbrt_ps5.a)",
        "xlate": "Shader translator (build/xlate/dkb_xlate)",
        "eboot": "Signed FSELF (out/PPSA99200-vulkan/eboot.bin)",
        "dotnet": ".NET SDK (shader translator)",
        "pyqt6": "PyQt6 (desktop GUI)",
        "ready": "READY",
        "missing": "MISSING",
        "external": "EXTERNAL",
        "built": "BUILT",
        "not_built": "NOT BUILT",
        "available": "AVAILABLE",
        "layout_header": f"PS5 Target Layout ({TITLE_ID}):",
        "need_game_dir": "ERROR: --game-dir (or DKB_GAME_DIR env var) is required for --build.",
        "need_sdk_env": (
            "ERROR: Valid PS5 SDK not found at {path}. "
            "Set DKB_PS5_SDK_SRC=/path/to/ps5-sdk before running --build."
        ),
        "need_upstream_env": (
            "ERROR: Valid upstream dkb-pc-recomp repo not found at {path}. "
            "Set DKB_UPSTREAM_SRC=/path/to/dkb-pc-recomp before running --build."
        ),
        "build_done": "Build + artwork + dkb.ini completed:",
        "deploy_done": "Deploy summary",
        "no_action": "Specify --check, --show-layout, --build, or --deploy-ftp <IP>. Use --help for options.",
    },
    "es": {
        "check_header": f"PS5DkbBuilder v{__version__} ({TITLE_ID}) — Verificación de Entorno",
        "sdk": "SDK de PS5 (third_party/ps5-sdk)",
        "headers": "Cabeceras PS5 aisladas (build/ps5-headers)",
        "upstream": "Repositorio base dkb-pc-recomp",
        "caps": "Capacidades Vulkan bloqueadas (docs/ps5_vk_caps.json)",
        "runtime": "Runtime estático PS5 (build/libdkbrt_ps5.a)",
        "xlate": "Traductor de shaders (build/xlate/dkb_xlate)",
        "eboot": "FSELF firmado (out/PPSA99200-vulkan/eboot.bin)",
        "dotnet": ".NET SDK (traductor de shaders)",
        "pyqt6": "PyQt6 (interfaz gráfica)",
        "ready": "LISTO",
        "missing": "FALTANTE",
        "external": "EXTERNO",
        "built": "COMPILADO",
        "not_built": "NO COMPILADO",
        "available": "DISPONIBLE",
        "layout_header": f"Estructura de Rutas en PS5 ({TITLE_ID}):",
        "need_game_dir": "ERROR: --game-dir (o la variable DKB_GAME_DIR) es obligatorio para --build.",
        "need_sdk_env": (
            "ERROR: No se encontró un SDK de PS5 válido en {path}. "
            "Define DKB_PS5_SDK_SRC=/ruta/al/ps5-sdk antes de ejecutar --build."
        ),
        "need_upstream_env": (
            "ERROR: No se encontró un repositorio dkb-pc-recomp válido en {path}. "
            "Define DKB_UPSTREAM_SRC=/ruta/a/dkb-pc-recomp antes de ejecutar --build."
        ),
        "build_done": "Compilación + arte + dkb.ini completados:",
        "deploy_done": "Resumen de despliegue",
        "no_action": "Indica --check, --show-layout, --build o --deploy-ftp <IP>. Usa --help para ver opciones.",
    },
}


def collect_readiness() -> dict[str, Any]:
    """Probe local PS5 toolchain, isolated headers, upstream repo, and built artifacts."""
    appimage_mode = is_appimage_mode()
    sdk_dir = resolve_sdk_dir()
    upstream_root = resolve_upstream_root()

    sdk_ok = _is_valid_sdk(sdk_dir)

    headers_bundled = HEADERS_DIR.exists()
    vma_hdr = HEADERS_DIR / "vma" / "vk_mem_alloc.h"
    zstd_hdr = HEADERS_DIR / "zstd.h"
    headers_ok = vma_hdr.is_file() and zstd_hdr.is_file()

    upstream_ok = _is_valid_upstream(upstream_root)

    caps_ok = CAPS_PATH.is_file()
    caps_summary = ""
    if caps_ok:
        try:
            caps = json.loads(CAPS_PATH.read_text(encoding="utf-8"))
            caps_summary = (
                f"{caps.get('gpu', 'RADV NAVI21')} | Vulkan {caps.get('vulkan_api', '?')} | "
                f"ext_mem_host={caps.get('ext_mem_host', {}).get('status', '?')}"
            )
        except (OSError, ValueError):
            caps_ok = False

    runtime_ok = RUNTIME_ARCHIVE.is_file()
    runtime_size = RUNTIME_ARCHIVE.stat().st_size if runtime_ok else 0

    xlate_ok = XLATE_BIN.is_file()
    xlate_size = XLATE_BIN.stat().st_size if xlate_ok else 0

    eboot_path = default_title_dir() / "eboot.bin"
    eboot_ok = eboot_path.is_file()
    eboot_size = eboot_path.stat().st_size if eboot_ok else 0

    dotnet_bin = shutil.which("dotnet")
    dotnet_version = ""
    if dotnet_bin:
        proc = subprocess.run([dotnet_bin, "--version"], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            dotnet_version = proc.stdout.strip()

    pyqt6_ok = importlib.util.find_spec("PyQt6") is not None

    return {
        "appimage_mode": appimage_mode,
        "sdk_dir": str(sdk_dir),
        "sdk_ok": sdk_ok,
        "headers_bundled": headers_bundled,
        "headers_ok": headers_ok,
        "upstream_root": str(upstream_root),
        "upstream_ok": upstream_ok,
        "caps_ok": caps_ok,
        "caps_summary": caps_summary,
        "runtime_ok": runtime_ok,
        "runtime_size": runtime_size,
        "xlate_ok": xlate_ok,
        "xlate_size": xlate_size,
        "eboot_path": str(eboot_path),
        "eboot_ok": eboot_ok,
        "eboot_size": eboot_size,
        "dotnet_ok": bool(dotnet_version),
        "dotnet_version": dotnet_version,
        "pyqt6_ok": pyqt6_ok,
    }


def format_check_report(info: dict[str, Any], lang: str = "en") -> tuple[str, int]:
    """Format bilingual readiness report and return ``(text, exit_code)``."""
    t = MESSAGES.get(lang, MESSAGES["en"])
    appimage_mode = bool(info.get("appimage_mode", False))
    lines = [t["check_header"], "=" * len(t["check_header"])]

    def _row(label: str, ok: bool, ok_txt: str, fail_txt: str, detail: str = "") -> None:
        tag = f"[{ok_txt}]" if ok else f"[{fail_txt}]"
        suffix = f" — {detail}" if detail else ""
        lines.append(f"  {tag:<14} {label}{suffix}")

    ext_fail_txt = t["external"] if appimage_mode else t["missing"]
    _row(t["sdk"], info["sdk_ok"], t["ready"], ext_fail_txt, info.get("sdk_dir", str(SDK_DIR)))
    _row(t["headers"], info["headers_ok"], t["ready"], t["missing"], str(HEADERS_DIR))
    _row(
        t["upstream"],
        info["upstream_ok"],
        t["ready"],
        ext_fail_txt,
        info.get("upstream_root", str(UPSTREAM_ROOT)),
    )
    _row(t["caps"], info["caps_ok"], t["ready"], t["missing"], info["caps_summary"])
    _row(
        t["runtime"],
        info["runtime_ok"],
        t["built"],
        t["not_built"],
        f"{info['runtime_size']:,} B ({info['runtime_size'] / (1024 * 1024):.2f} MiB)"
        if info["runtime_ok"]
        else str(RUNTIME_ARCHIVE),
    )
    if appimage_mode or info.get("xlate_ok"):
        xlate_size = int(info.get("xlate_size", 0))
        _row(
            t["xlate"],
            bool(info.get("xlate_ok")),
            t["built"],
            t["not_built"],
            f"{xlate_size:,} B ({xlate_size / (1024 * 1024):.2f} MiB)"
            if info.get("xlate_ok")
            else str(XLATE_BIN),
        )
    _row(
        t["eboot"],
        info["eboot_ok"],
        t["built"],
        t["not_built"],
        f"{info['eboot_size']:,} B ({info['eboot_size'] / (1024 * 1024):.2f} MiB)"
        if info["eboot_ok"]
        else info.get("eboot_path", str(VULKAN_EBOOT)),
    )
    _row(
        t["dotnet"],
        info["dotnet_ok"],
        t["available"],
        t["missing"],
        info["dotnet_version"] or "dotnet",
    )
    _row(t["pyqt6"], info["pyqt6_ok"], t["available"], t["missing"])

    if appimage_mode:
        headers_required = bool(info.get("headers_bundled", False))
        core_ok = bool(info["caps_ok"]) and (bool(info["headers_ok"]) if headers_required else True)
    else:
        core_ok = info["sdk_ok"] and info["headers_ok"] and info["upstream_ok"] and info["caps_ok"]
    return "\n".join(lines), (0 if core_ok else 1)


def format_layout(lang: str = "en", storage_root: str = "/data") -> str:
    """Render target PS5 single-file (.ffpkg) and loose-folder layouts for *storage_root*."""
    t = MESSAGES.get(lang, MESSAGES["en"])
    title_root, data_root = storage_paths(storage_root)
    storage_base = normalize_storage_root(storage_root)
    return "\n".join(
        [
            t["layout_header"],
            "",
            "[Single-file ShadowMountPlus .ffpkg layout (recommended)]",
            f"{storage_base}/homebrew/{TITLE_ID}.ffpkg   [mounted read-only at /app0/]",
            "├── eboot.bin",
            "├── dkb_data_root.txt",
            "├── dkb.ini                        (seeded to writable data root on first launch)",
            "├── sce_module/libc.prx",
            "├── sce_sys/{icon0.png, pic0.dds, pic1.dds, param.json}",
            "├── romfs-index.bin",
            "├── game/exefs/{main,sdk,rtld,main.npdm}",
            "├── game/romfs/romfs.bin",
            "├── shader-cache/{shader-cache.pack, nvn2-origins.bin, dkb_xlate.id}",
            "└── romfs-patches-ps*/",
            f"{data_root}/                           [writable runtime data]",
            "├── dkb.ini",
            "├── saves/                         (PROTECTED: never overwritten/deleted)",
            "├── logs/",
            "└── mesa-cache/",
            "",
            "[Loose-folder layout]",
            f"{title_root}/",
            "├── eboot.bin",
            "├── dkb_data_root.txt",
            "├── sce_module/libc.prx",
            "├── sce_sys/icon0.png              (512x512)",
            "├── sce_sys/pic0.dds               (3840x2160 4K BC7_UNORM; pic0.png fallback)",
            "├── sce_sys/pic1.dds               (3840x2160 4K BC7_UNORM; pic1.png fallback)",
            "└── sce_sys/param.json             (uploaded strictly LAST)",
            "",
            f"{data_root}/",
            "├── dkb.ini",
            "├── romfs-index.bin",
            "├── aoc-0/aoc-index.bin",
            "├── aoc-0/romfs.bin",
            "├── romfs-patches-ps/              (western layout: Cross=A/South)",
            "│   └── Font/*.Nin_Ounce_NVN2.bfarc.zs",
            "├── romfs-patches-ps-nintendo/     (nintendo layout: Circle=A/East)",
            "├── shader-cache/",
            "│   ├── shader-cache.pack",
            "│   ├── nvn2-origins.bin",
            "│   └── dkb_xlate.id",
            "├── mesa-cache/",
            "├── logs/",
            "├── saves/                         (PROTECTED: never overwritten/deleted)",
            "└── game/                          (staged ExeFS + packed merged romfs.bin)",
            "    ├── exefs/{main,sdk,rtld,main.npdm}",
            "    └── romfs/romfs.bin",
        ]
    )


def _run_logged(
    cmd: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    log_cb=None,
) -> None:
    """Execute *cmd* streaming combined stdout/stderr to *log_cb* (or stdout) and surface errors."""
    tail: list[str] = []
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    assert proc.stdout is not None
    for raw in proc.stdout:
        line = raw.rstrip("\r\n")
        if line:
            tail.append(line)
            if len(tail) > 15:
                tail.pop(0)
            if log_cb is not None:
                log_cb(line)
            else:
                print(line)
    rc = proc.wait()
    if rc != 0:
        detail = "\n".join(tail[-10:]) if tail else f"exit status {rc}"
        raise RuntimeError(f"{Path(cmd[1]).name if len(cmd) > 1 else cmd[0]} failed (rc={rc}):\n{detail}")


def _stage_file_link_or_copy(src: Path, dst: Path) -> None:
    """Stage *src* at *dst* using a hardlink when possible, falling back to copyfile (DrvFS-safe)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        try:
            if dst.resolve() == src.resolve():
                return
        except OSError:
            pass
        dst.unlink(missing_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def _stage_dir_link_or_copy(src_dir: Path, dst_dir: Path) -> None:
    """Mirror all files under *src_dir* into *dst_dir* via hardlink-or-copyfile."""
    if not src_dir.is_dir():
        return
    try:
        if src_dir.resolve() == dst_dir.resolve():
            return
    except OSError:
        pass
    for item in sorted(src_dir.rglob("*")):
        if item.is_file():
            rel = item.relative_to(src_dir)
            _stage_file_link_or_copy(item, dst_dir / rel)


def run_build_pipeline(
    *,
    game_dir: Path,
    title_dir: Path,
    res: str = "2560x1440",
    hz: int = 60,
    frame_gen: str = "off",
    storage_root: str = "/data",
    include_prompts: bool = True,
    prompts_layout: str = "western",
    prompts_dir: Path | None = None,
    include_shaders: bool = True,
    shaders_dir: Path | None = None,
    jobs: int | None = None,
    artwork_options: ArtworkOptions | None = None,
    keys_path: Path | None = None,
    mods_dir: Path | None = None,
    obj_cache_dir: Path | None = None,
    eboot_only: bool = False,
    log_cb=None,
    rumble: bool = True,
) -> Path:
    """Invoke build_dkb_ps5.py --mode vulkan, offline PS5 shader prep, gen_ps5_dkb_ini.py, artwork, and prompts.

    *game_dir* may be either an extracted game dump directory OR a single container/archive file
    (``.nup``, ``.nx``, ``.xci``, ``.nsp``, ``.zip``, ``.7z``, ``.tar*``).
    """
    def _log(msg: str) -> None:
        if log_cb is not None:
            log_cb(msg)

    using_custom_title = title_dir.resolve() != default_title_dir().resolve()
    env_work = os.environ.get("DKB_WORK_ROOT", "").strip() or os.environ.get("PORT_WORK_ROOT", "").strip()
    if env_work:
        sub_cwd = Path(env_work).expanduser()
    else:
        sub_cwd = (title_dir / ".work") if using_custom_title else writable_work_root()
    sub_cwd.mkdir(parents=True, exist_ok=True)
    resolved_prompts_dir = (
        prompts_dir
        if prompts_dir is not None
        else (
            (title_dir / prompts_dir_name_for_layout(prompts_layout))
            if using_custom_title
            else default_cli_prompts_dir(prompts_layout)
        )
    )
    resolved_shaders_dir = (
        shaders_dir
        if shaders_dir is not None
        else ((title_dir / "shader-cache") if using_custom_title else default_shaders_dir())
    )
    upstream_root = resolve_upstream_root()
    env = os.environ.copy()
    env["DKB_PS5_SDK_SRC"] = str(resolve_sdk_dir())
    env["DKB_UPSTREAM_SRC"] = str(upstream_root)
    if using_custom_title:
        env["DKB_WORK_ROOT"] = str(sub_cwd)

    effective_game_dir = game_dir
    if game_dir.is_file() or (
        not (game_dir / "exefs").is_dir() and not (game_dir / "updates" / "458752" / "exefs").is_dir()
    ):
        extract_work = sub_cwd / "extracted-dumps"
        effective_game_dir = resolve_game_source(
            game_dir,
            work_dir=extract_work,
            upstream_root=upstream_root,
            keys_path=keys_path,
            log_cb=log_cb,
        )

    norm_storage = normalize_storage_root(storage_root)
    build_cmd = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "build_dkb_ps5.py"),
        "--game-dir",
        str(effective_game_dir),
        "--mode",
        "vulkan",
        "--no-pack-romfs" if eboot_only else "--pack-romfs",
        "--storage",
        norm_storage,
        "--out-dir",
        str(title_dir),
    ]
    if jobs:
        build_cmd.extend(["--jobs", str(jobs)])
    if mods_dir is not None:
        build_cmd.extend(["--mods-dir", str(mods_dir)])
    if obj_cache_dir is not None:
        build_cmd.extend(["--obj-cache-dir", str(obj_cache_dir)])
    _run_logged(build_cmd, cwd=sub_cwd, env=env, log_cb=log_cb)

    xlate_id_hex: str | None = None
    packed_romfs_dir = title_dir / "game" / "romfs"
    staged_exefs_dir = title_dir / "game" / "exefs"
    if (not eboot_only) and include_shaders and (packed_romfs_dir / "romfs.bin").is_file() and (packed_romfs_dir / "index.json").is_file():
        xlate_dir = XLATE_BIN.parent if XLATE_BIN.is_file() else (sub_cwd / "build" / "xlate")
        _log(f"Preparing offline PS5 shader cache in {resolved_shaders_dir}...")
        shader_cmd = [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "prepare_ps5_shaders.py"),
            "--prepare-ps5-romfs",
            str(packed_romfs_dir),
            "--xlate-dir",
            str(xlate_dir),
            "--out-dir",
            str(resolved_shaders_dir),
        ]
        if staged_exefs_dir.is_dir():
            shader_cmd.extend(["--exefs", str(staged_exefs_dir)])
        _run_logged(shader_cmd, cwd=sub_cwd, env=env, log_cb=log_cb)
        # Rule 12b: ensure title_dir/shader-cache/ is self-contained (hyphenated name matches
        # dkb_platform_ps5.c and PS5RecompHub FTP deploy) even when shaders_dir is a sibling folder.
        title_shaders_dir = title_dir / "shader-cache"
        for fname in ("shader-cache.pack", "dkb_xlate.id", "nvn2-origins.bin"):
            src_f = resolved_shaders_dir / fname
            if src_f.is_file():
                _stage_file_link_or_copy(src_f, title_shaders_dir / fname)

    for id_cand in (
        resolved_shaders_dir / "dkb_xlate.id",
        XLATE_BIN.with_suffix(".id"),
        sub_cwd / "build" / "xlate" / "dkb_xlate.id",
    ):
        if id_cand.is_file():
            raw_id = id_cand.read_text(encoding="ascii", errors="ignore").strip().lower()
            if len(raw_id) == 64:
                xlate_id_hex = raw_id
                break

    ini_out = title_dir / "dkb.ini"
    effective_pad_layout = _effective_pad_layout(include_prompts, prompts_layout)
    if not include_prompts and log_cb is not None:
        log_cb(
            "[ini] --no-include-prompts active: setting pad_layout = xbox (Cross confirms, Circle cancels); "
            "on-screen glyphs stay Switch letters (changeable live in Options + Create -> Controls)."
        )
    ini_cmd = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "gen_ps5_dkb_ini.py"),
        "--res",
        res,
        "--hz",
        str(hz),
        "--frame-gen",
        frame_gen,
        "--storage",
        norm_storage,
        "--pad-layout",
        effective_pad_layout,
        "--packed-romfs",
        "--out",
        str(ini_out),
    ]
    if not rumble:
        ini_cmd.extend(["--rumble", "off"])
    if xlate_id_hex:
        ini_cmd.extend(["--xlate-id", xlate_id_hex])
    _run_logged(ini_cmd, cwd=sub_cwd, env=env, log_cb=log_cb)

    generate_dkb_artwork(title_dir / "sce_sys", options=artwork_options)
    generate_ps5_home_dds(title_dir / "sce_sys", options=artwork_options)

    if (not eboot_only) and include_prompts:
        prompts_cmd = _prompts_cmd(effective_game_dir, packed_romfs_dir, resolved_prompts_dir, prompts_layout)
        try:
            _run_logged(prompts_cmd, cwd=sub_cwd, env=env, log_cb=log_cb)
        except subprocess.CalledProcessError as exc:
            msg = (
                "PlayStation prompt generation failed. Note: update-only dumps (such as 3.2.0 update .nup) "
                "may omit base Font/Font*.Nin_Ounce_NVN2.bfarc.zs archives. Re-run with --no-include-prompts "
                "(sets pad_layout=xbox automatically) or provide a base+update dump."
            )
            if log_cb is not None:
                log_cb(f"[prompts] WARNING: {msg}")
            raise RuntimeError(f"{msg} (rc={exc.returncode})") from exc
        # Rule 12b: keep prompt overlay staged inside title_dir/ for self-contained loose builds.
        title_prompts_dir = title_dir / prompts_dir_name_for_layout(prompts_layout)
        _stage_dir_link_or_copy(resolved_prompts_dir, title_prompts_dir)

    return title_dir / "eboot.bin"


def _effective_pad_layout(include_prompts: bool, prompts_layout: str) -> str:
    """PlayStation positions (Cross confirm) unless the Nintendo-layout prompt pack was asked for."""
    if include_prompts:
        return "nintendo" if prompts_layout == "nintendo" else "auto"
    return "xbox"


def _prompts_cmd(effective_game_dir: Path, packed_romfs_dir: Path, out_dir: Path, layout: str) -> list[str]:
    """gen_ps_prompts.py command; reads the packed RomFS when it exists (always has the merged Font archives)."""
    packed = (packed_romfs_dir / "romfs.bin").is_file() and (packed_romfs_dir / "index.json").is_file()
    return [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "gen_ps_prompts.py"),
        "--romfs-dir",
        str(packed_romfs_dir if packed else effective_game_dir),
        "--out-dir",
        str(out_dir),
        "--layout",
        layout,
    ]


ARTWORK_URL_MAX_BYTES = 32 * 1024 * 1024


def fetch_artwork_url(url: str, kind: str, dest_dir: Path | None = None) -> Path:
    """Download a user-chosen artwork image (cover, logo or icon) and return its local path.

    Only http(s) URLs; the bytes must decode as an image. No artwork ships with this repository:
    the user picks the URL, exactly as with the GUI's "Fetch Image" button.
    """
    import tempfile
    import urllib.request

    if not url.startswith(("http://", "https://")):
        raise ValueError(f"expected an http(s) URL, got {url!r}")
    out_dir = Path(dest_dir) if dest_dir is not None else Path(tempfile.gettempdir()) / "dkb_ps5_art_dl"
    out_dir.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "PS5DkbBuilder"})
    with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
        data = resp.read(ARTWORK_URL_MAX_BYTES + 1)
    if len(data) > ARTWORK_URL_MAX_BYTES:
        raise ValueError(f"image is larger than {ARTWORK_URL_MAX_BYTES // (1024 * 1024)} MiB")
    import io

    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = (im.format or "").lower()
            im.verify()
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"not a readable image: {exc}") from exc
    ext = {"jpeg": ".jpg", "png": ".png", "webp": ".webp"}.get(fmt)
    if ext is None:
        raise ValueError(f"unsupported image format {fmt or 'unknown'!r}; expected PNG, JPG or WEBP")
    dst = out_dir / f"{kind}{ext}"
    dst.write_bytes(data)
    print(f"[art] downloaded {kind} image -> {dst}")
    return dst


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m builder.cli",
        description="PS5DkbBuilder — Bilingual ES/EN CLI for Donkey Kong Bananza PS5 (PPSA99200).",
    )
    parser.add_argument("--lang", choices=("en", "es"), default="en", help="UI language (en|es).")
    parser.add_argument("--check", action="store_true", help="Verify SDK, headers, upstream, caps, and artifacts.")
    parser.add_argument("--show-layout", action="store_true", help="Print /data/homebrew/PPSA99200/ and /data/dkb-ps5/ tree.")
    parser.add_argument("--build", action="store_true", help="Run full PS5 Vulkan build, dkb.ini, and artwork.")
    parser.add_argument(
        "--ffpkg",
        "--build-ffpkg",
        dest="ffpkg",
        action="store_true",
        help=f"Pack all-in-one ShadowMountPlus {TITLE_ID}.ffpkg (UFS2).",
    )
    parser.add_argument(
        "--ffpkg-out",
        type=Path,
        default=None,
        help=f"Output .ffpkg path (default: <title-dir>/../{TITLE_ID}.ffpkg).",
    )
    parser.add_argument(
        "--deploy-ftp",
        "--deploy",
        dest="deploy_ftp",
        metavar="IP",
        default=None,
        help="Deploy bundle (or .ffpkg when --ffpkg is set) to PS5 IP over passive FTP.",
    )
    parser.add_argument("--port", type=int, default=2121, help="PS5 ftpsrv port (default: 2121).")
    parser.add_argument("--dry-run", action="store_true", help="Plan FTP deploy without opening any connection.")
    parser.add_argument("--force", action="store_true", help="Re-upload files even if remote SIZE matches.")
    parser.add_argument(
        "--include-shaders",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Build and deploy offline PS5 shader-cache/ (default: enabled).",
    )
    parser.add_argument(
        "--include-game",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Deploy staged game/exefs + packed game/romfs/romfs.bin + aoc-0/romfs.bin (default: enabled).",
    )
    parser.add_argument(
        "--include-prompts",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Include PlayStation button prompt overlays (default: enabled on deploy).",
    )
    parser.add_argument("--prompts-layout", choices=("western", "nintendo"), default="western")
    parser.add_argument(
        "--game-dir",
        type=Path,
        default=None,
        help="External read-only game dump folder OR container/archive file (.nup/.nx/.xci/.nsp/.zip/.7z/.tar*).",
    )
    parser.add_argument(
        "--game-file",
        type=Path,
        default=None,
        help="Alias for --game-dir when pointing to a single container or archive file.",
    )
    parser.add_argument(
        "--keys",
        type=Path,
        default=None,
        help="Optional user-supplied prod.keys path (only needed for encrypted .xci/.nsp files).",
    )
    parser.add_argument(
        "--title-dir",
        type=Path,
        default=None,
        help="Staged PPSA99200 directory (default: out/PPSA99200-vulkan under repo or cwd in AppImage mode).",
    )
    parser.add_argument(
        "--prompts-dir",
        type=Path,
        default=None,
        help="PlayStation prompt overlay directory (default: build/romfs-patches-ps* under repo or cwd in AppImage mode).",
    )
    parser.add_argument(
        "--shaders-dir",
        type=Path,
        default=None,
        help="Prepared PS5 shader cache directory (default: build/shader-cache under repo or cwd in AppImage mode).",
    )
    parser.add_argument("--res", choices=("1920x1080", "2560x1440", "3840x2160"), default="2560x1440")
    parser.add_argument("--hz", type=int, choices=(30, 60, 120), default=60)
    parser.add_argument(
        "--rumble",
        choices=("on", "off"),
        default="on",
        help="DualSense vibration default written to dkb.ini (off = rumble_strength 0, rumble_triggers 0).",
    )
    parser.add_argument("--frame-gen", choices=("off", "fsr3"), default="off")
    parser.add_argument(
        "--storage",
        choices=SUPPORTED_STORAGE_ROOTS,
        default="/data",
        help="Target PS5 storage root: /data (Internal SSD), /mnt/ext1 (M.2 NVMe SSD), /mnt/ext0, or /mnt/usb0.",
    )
    parser.add_argument("--jobs", type=int, default=None, help="Parallel compile jobs for --build.")
    parser.add_argument(
        "--eboot-only",
        action="store_true",
        help="Compile/sign eboot.bin + dkb.ini + sce_sys only (skip RomFS packing, shaders, prompts, and .ffpkg).",
    )
    parser.add_argument(
        "--mods-dir",
        type=Path,
        default=None,
        help="Optional mods directory containing exefs/ (.ips, .ips32, .pchtxt) code patches.",
    )
    parser.add_argument(
        "--obj-cache-dir",
        type=Path,
        default=None,
        help=(
            "Persistent chunk-object cache shared across builds (or set DKB_OBJ_CACHE_DIR): "
            "a new build recompiles only chunks whose inputs changed."
        ),
    )
    parser.add_argument("--cover-image", type=Path, default=None, help="Optional user-supplied cover image (PNG/JPG/WEBP).")
    parser.add_argument("--logo-image", type=Path, default=None, help="Optional user-supplied transparent logo image (PNG/WEBP).")
    parser.add_argument("--icon-image", type=Path, default=None, help="Optional finished square Home Screen icon (PNG/JPG/WEBP); used as icon0.png as-is, without the logo overlay.")
    parser.add_argument("--cover-url", default=None, help="Download the cover image from this http(s) URL (same as the GUI's Fetch Image).")
    parser.add_argument("--logo-url", default=None, help="Download the transparent logo image from this http(s) URL.")
    parser.add_argument("--icon-url", default=None, help="Download the finished square icon from this http(s) URL.")
    parser.add_argument(
        "--overlay-logo-on-icon",
        "--logo-on-icon",
        dest="overlay_logo_on_icon",
        action="store_true",
        help="Overlay logo image onto 512x512 icon0.png (off by default).",
    )
    parser.add_argument(
        "--overlay-logo-on-pic0",
        "--logo-on-pic0",
        dest="overlay_logo_on_pic0",
        action="store_true",
        help="Overlay logo image onto 4K pic0.dds background (off by default).",
    )
    parser.add_argument("--artwork-fit", choices=("cover", "contain"), default="cover", help="Cover fit mode (cover|contain).")
    parser.add_argument("--cover-zoom", type=float, default=1.0, help="Cover zoom multiplier (1.0..2.5).")
    parser.add_argument("--cover-offset-x", type=float, default=0.0, help="Cover horizontal pan (-0.5..0.5).")
    parser.add_argument("--cover-offset-y", type=float, default=0.0, help="Cover vertical pan (-0.5..0.5).")
    parser.add_argument("--logo-scale", type=float, default=0.86, help="Logo width fraction on icon0.png (0.25..1.0).")
    parser.add_argument("--logo-offset-x", type=float, default=0.0, help="Logo horizontal offset (-0.5..0.5).")
    parser.add_argument("--logo-offset-y", type=float, default=0.30, help="Logo vertical offset (-0.5..0.5).")
    parser.add_argument("--generate-artwork", action="store_true", help="Generate/update sce_sys/{icon0,pic0,pic1}.png without rebuilding eboot.")
    parser.add_argument(
        "--detect-installed",
        action="store_true",
        help=f"Auto-detect whether {TITLE_ID} already exists on PS5 over FTP.",
    )
    parser.add_argument(
        "--update-only",
        action="store_true",
        help=f"Fast incremental FTP update for existing {TITLE_ID} (eboot.bin + sce_sys + appmeta).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    t = MESSAGES[args.lang]

    title_dir = args.title_dir if args.title_dir is not None else default_title_dir()
    prompts_dir = (
        args.prompts_dir
        if args.prompts_dir is not None
        else default_cli_prompts_dir(args.prompts_layout)
    )
    shaders_dir = args.shaders_dir if args.shaders_dir is not None else default_shaders_dir()

    for kind in ("cover", "logo", "icon"):
        url = getattr(args, f"{kind}_url")
        if url and getattr(args, f"{kind}_image") is None:
            try:
                setattr(args, f"{kind}_image", fetch_artwork_url(url, kind))
            except (OSError, ValueError) as exc:
                print(f"[err] --{kind}-url: {exc}", file=sys.stderr)
                return 2

    artwork_opts: ArtworkOptions | None = None
    if args.cover_image is not None or args.logo_image is not None or args.icon_image is not None:
        artwork_opts = ArtworkOptions(
            cover_image=args.cover_image,
            logo_image=args.logo_image,
            icon_image=args.icon_image,
            overlay_logo_on_icon=args.overlay_logo_on_icon,
            overlay_logo_on_pic0=args.overlay_logo_on_pic0,
            fit_mode=args.artwork_fit,
            cover_zoom=args.cover_zoom,
            cover_offset_x=args.cover_offset_x,
            cover_offset_y=args.cover_offset_y,
            logo_scale=args.logo_scale,
            logo_offset_x=args.logo_offset_x,
            logo_offset_y=args.logo_offset_y,
        )

    ran_action = False
    if args.generate_artwork:
        ran_action = True
        written = generate_dkb_artwork(title_dir / "sce_sys", options=artwork_opts)
        dds_written = generate_ps5_home_dds(title_dir / "sce_sys", options=artwork_opts)
        all_names = sorted(list(written.keys()) + list(dds_written.keys()))
        print(f"Artwork written to {title_dir / 'sce_sys'}: {', '.join(all_names)}")

    if args.check:
        ran_action = True
        report, rc = format_check_report(collect_readiness(), lang=args.lang)
        print(report)
        if rc != 0 and not (
            args.show_layout
            or args.build
            or args.ffpkg
            or args.detect_installed
            or args.deploy_ftp is not None
        ):
            return rc

    if args.show_layout:
        ran_action = True
        print(format_layout(lang=args.lang, storage_root=args.storage))

    raw_game_arg = (
        args.game_file
        or args.game_dir
        or (Path(os.environ["DKB_GAME_DIR"]) if os.environ.get("DKB_GAME_DIR") else None)
    )

    if args.build:
        ran_action = True
        if raw_game_arg is None:
            print(t["need_game_dir"], file=sys.stderr)
            return 2
        if is_appimage_mode():
            missing_env = False
            sdk_dir = resolve_sdk_dir()
            upstream_root = resolve_upstream_root()
            if not _is_valid_sdk(sdk_dir):
                print(t["need_sdk_env"].format(path=sdk_dir), file=sys.stderr)
                missing_env = True
            if not _is_valid_upstream(upstream_root):
                print(t["need_upstream_env"].format(path=upstream_root), file=sys.stderr)
                missing_env = True
            if missing_env:
                return 2
        eboot = run_build_pipeline(
            game_dir=raw_game_arg,
            title_dir=title_dir,
            res=args.res,
            hz=args.hz,
            frame_gen=args.frame_gen,
            storage_root=args.storage,
            include_prompts=args.include_prompts,
            prompts_layout=args.prompts_layout,
            prompts_dir=prompts_dir,
            include_shaders=args.include_shaders,
            shaders_dir=shaders_dir,
            jobs=args.jobs,
            artwork_options=artwork_opts,
            keys_path=args.keys,
            mods_dir=args.mods_dir,
            obj_cache_dir=args.obj_cache_dir,
            eboot_only=args.eboot_only,
            log_cb=print,
            rumble=args.rumble != "off",
        )
        print(f"{t['build_done']} {eboot}")

    ffpkg_path: Path | None = None
    if args.ffpkg:
        ran_action = True
        if raw_game_arg is not None:
            ffpkg_game = raw_game_arg
            if ffpkg_game.is_file() or (
                not (ffpkg_game / "exefs").is_dir() and locate_extracted_dump(ffpkg_game) is None
            ):
                ffpkg_game = resolve_game_source(
                    ffpkg_game,
                    work_dir=title_dir.parent / "extracted-dumps",
                    upstream_root=resolve_upstream_root(),
                    keys_path=args.keys,
                    log_cb=print,
                )
        elif (title_dir / "game" / "exefs").is_dir():
            ffpkg_game = title_dir / "game"
        else:
            print(t["need_game_dir"], file=sys.stderr)
            return 2
        ffpkg_path = build_ffpkg(
            title_dir,
            game_dir=ffpkg_game,
            shader_cache_dir=shaders_dir if args.include_shaders else None,
            prompts_dir=prompts_dir if args.include_prompts else None,
            include_shaders=args.include_shaders,
            include_prompts=args.include_prompts,
            storage_root=args.storage,
            out_ffpkg=args.ffpkg_out,
            progress_cb=print,
        )
        print(f"[ok] .ffpkg ready: {ffpkg_path}")

    if args.detect_installed:
        ran_action = True
        if not args.deploy_ftp:
            print("Pass --deploy-ftp <PS5_IP> with --detect-installed.", file=sys.stderr)
            return 2
        detected = detect_installed_title(args.deploy_ftp, args.port)
        if detected is None:
            print(f"[ps5] {TITLE_ID} not found on {args.deploy_ftp}:{args.port}.")
        else:
            sz = f"{detected.eboot_size / (1024 * 1024):.1f} MiB" if detected.eboot_size is not None else "n/a"
            print(
                f"[ps5] Detected {detected.title_id} at {detected.title_root} "
                f"(eboot={sz}, appmeta={detected.has_appmeta}, ffpkg={detected.has_ffpkg})"
            )

    if args.deploy_ftp is not None or args.dry_run:
        ran_action = True
        if args.update_only:
            target_storage = args.storage
            if args.deploy_ftp and not args.dry_run:
                detected = detect_installed_title(args.deploy_ftp, args.port)
                if detected is not None:
                    target_storage = detected.storage_root
                    print(f"[ps5] Auto-detected {detected.title_id} at {detected.title_root}; sending incremental update.")
            result = deploy_title_update(
                host=args.deploy_ftp or "",
                port=args.port,
                title_dir=title_dir,
                storage_root=target_storage,
                update_eboot=True,
                update_artwork=True,
                update_ini=False,
                sync_appmeta=True,
                dry_run=args.dry_run,
                progress_cb=print,
            )
        elif args.ffpkg:
            target_ffpkg = ffpkg_path if ffpkg_path is not None else (args.ffpkg_out or (title_dir.parent / f"{TITLE_ID}.ffpkg"))
            ini_cand = title_dir / "dkb.ini"
            result = deploy_ffpkg(
                host=args.deploy_ftp or "",
                port=args.port,
                ffpkg_path=target_ffpkg,
                storage_root=args.storage,
                dkb_ini=ini_cand if ini_cand.is_file() else None,
                dry_run=args.dry_run,
                progress_cb=print,
            )
        else:
            result = deploy_full_title(
                host=args.deploy_ftp or "",
                port=args.port,
                title_dir=title_dir,
                storage_root=args.storage,
                prompts_dir=prompts_dir,
                prompts_layout=args.prompts_layout,
                shader_cache_dir=shaders_dir,
                include_shaders=args.include_shaders,
                include_prompts=args.include_prompts,
                include_game=args.include_game,
                force=args.force,
                dry_run=args.dry_run,
                progress_cb=print,
            )
        print(
            f"{t['deploy_done']}: dry_run={result.dry_run}, "
            f"uploaded={len(result.uploaded)}, skipped={len(result.skipped)}"
        )

    if not ran_action:
        print(t["no_action"], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
