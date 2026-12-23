#!/usr/bin/env python3
# dkb-ps5-recomp — Cross-compile the dkb-pc-recomp runtime archive for PS5.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Cross-compile the PS5 runtime static archive (headless Phase 1; extensible to Vulkan Phase 2)."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    import cc_gen_cached  # scripts/ sibling: importable when run as a script
except ImportError:  # imported as scripts.build_runtime_ps5 (e.g. from tests)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import cc_gen_cached

PROJECT_ROOT = Path(__file__).resolve().parent.parent
_ENV_UPSTREAM = os.environ.get("DKB_UPSTREAM_SRC", "").strip()
_ENV_SDK = os.environ.get("DKB_PS5_SDK_SRC", "").strip()
_VENDORED_UPSTREAM = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
UPSTREAM_RUNTIME = (
    Path(_ENV_UPSTREAM).expanduser().resolve() / "runtime"
    if _ENV_UPSTREAM
    else (
        _VENDORED_UPSTREAM / "runtime"
        if _VENDORED_UPSTREAM.is_dir()
        else PROJECT_ROOT.parent / "dkb-pc-recomp" / "runtime"
    )
)
PS5_DIR = PROJECT_ROOT / "ps5"
PS5_INCLUDE_DIR = PS5_DIR / "include"
SDK_DIR = (
    Path(_ENV_SDK).expanduser().resolve()
    if _ENV_SDK
    else PROJECT_ROOT / "third_party" / "ps5-sdk"
)
KIT_DIR = SDK_DIR / "kit"
TOOLS_DIR = SDK_DIR / "tools" / "bin"
STAGED_HEADERS_DIR = PROJECT_ROOT / "build" / "ps5-headers"

SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import setup_ps5_headers  # noqa: E402

FOREIGN_FILES = frozenset(
    {
        "dkb.rc",
        "darwin.c",
        "linux.c",
        "win32.c",
        "prof_win.c",
        "switch2_bluez.c",
        "switch2_win.c",
        "renhdrum_recomp_bridge.c",
        "vk_dlssg.cpp",
        "vk_xess.c",
        "vk_fsr4fi.c",
    }
)

HEADLESS_SKIP_FILES = frozenset(
    {
        "gfx_window.c",
        "gfx_window_sdl.c",
        "gfx_window_win.c",
    }
)


def write_if_changed(path: Path, text: str) -> bool:
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return True


def write_rsp(path: Path, args: list[str]) -> str:
    lines = []
    for arg in args:
        escaped = arg.replace("\\", "/").replace('"', '\\"')
        lines.append(f'"{escaped}"\n')
    path.write_text("".join(lines), encoding="utf-8")
    return f"@{path}"


PS5_LOWLEVEL_WRAP_FLAGS: tuple[str, ...] = (
    "--wrap=clock_gettime",
    "--wrap=linear_context_with_opts",
    "--wrap=ps5_heap_malloc",
    "--wrap=ps5_heap_calloc",
    "--wrap=ps5_heap_memalign",
    "--wrap=ps5_heap_realloc",
    "--wrap=ps5_heap_free",
    "--wrap=ps5_heap_usable_size",
    "--wrap=ps5_heap_owns",
)


def resolve_ar() -> Path:
    for candidate in (
        TOOLS_DIR / "llvm-ar",
        shutil.which("llvm-ar"),
        shutil.which("ar"),
    ):
        if candidate:
            p = Path(candidate)
            if p.is_file():
                return p
    raise FileNotFoundError("Could not locate llvm-ar or ar in ps5-sdk/tools/bin or PATH")


BUNDLED_HEADERS_DIR = PROJECT_ROOT / "kit_bundle" / "ps5-headers"


def ensure_staged_headers() -> Path:
    for candidate in (STAGED_HEADERS_DIR, BUNDLED_HEADERS_DIR):
        if (
            (candidate / "vma" / "vk_mem_alloc.h").is_file()
            and (candidate / "zstd.h").is_file()
            and (candidate / "opus" / "opus.h").is_file()
        ):
            return candidate
    return setup_ps5_headers.stage_ps5_headers(STAGED_HEADERS_DIR)


def generate_menu_font_header(inc_dir: Path) -> Path:
    """Emit standard C byte array header for Roboto-Medium.ttf (avoids clang #embed quirks)."""
    font_path = UPSTREAM_RUNTIME / "ui" / "fonts" / "Roboto-Medium.ttf"
    if not font_path.is_file():
        raise FileNotFoundError(f"Missing upstream menu font: {font_path}")
    raw = font_path.read_bytes()
    if len(raw) < 100_000:
        raise ValueError(f"Unexpectedly small menu font {font_path}: {len(raw)} bytes")
    out = inc_dir / "dkb_menu_font_data.h"
    # Fast check: only regenerate if missing or size header comment differs
    header_tag = f"/* dkb-ps5-recomp generated font header: Roboto-Medium.ttf ({len(raw)} bytes) */\n"
    if out.is_file():
        try:
            with out.open("r", encoding="ascii") as f:
                if f.readline() == header_tag:
                    return out
        except OSError:
            pass
    lines = [
        header_tag,
        "#pragma once\n",
        f"static const unsigned char roboto_ttf[{len(raw)}] = {{\n",
    ]
    for i in range(0, len(raw), 16):
        chunk = raw[i : i + 16]
        lines.append("    " + ",".join(f"0x{b:02x}" for b in chunk) + ",\n")
    lines.append("};\n")
    write_if_changed(out, "".join(lines))
    return out


def generate_headless_headers(
    inc_dir: Path,
    write_layout: bool = True,
    write_romfs: bool = True,
) -> None:
    romfs_path = inc_dir / "romfs_config.h"
    layout_path = inc_dir / "layout.h"
    if write_romfs:
        romfs_cfg = (
            "// Phase 1 PS5 headless RomFS placeholder; do not edit.\n"
            "#pragma once\n"
            "#define ROMFS_IMAGE_SIZE 0ull\n"
            '#define ROMFS_IMAGE_SHA256 "0000000000000000000000000000000000000000000000000000000000000000"\n'
            '#define ROMFS_INDEX_SHA256 "0000000000000000000000000000000000000000000000000000000000000000"\n'
            "#define ROMFS_FILE_COUNT 0ull\n"
        )
        write_if_changed(romfs_path, romfs_cfg)
    else:
        romfs_path.unlink(missing_ok=True)

    if write_layout:
        layout_h = (
            "// Phase 1 PS5 headless module layout placeholder; do not edit.\n"
            "#pragma once\n"
            "#define MOD_MAIN_BASE 0x7000000000ull\n"
            "#define MOD_MAIN_SIZE 0x100000ull\n"
            "#define MOD_SDK_BASE 0x7000100000ull\n"
            "#define MOD_SDK_SIZE 0x100000ull\n"
            "#define MOD_COUNT 16\n"
            "#define MOD_LIST(X) X(main, MAIN) X(sdk, SDK)\n"
        )
        write_if_changed(layout_path, layout_h)
    else:
        layout_path.unlink(missing_ok=True)


PS5_VULKAN_REPLACED_FILES = {
    "menu.cpp",
    "binds_page.cpp",
    "vk_splash.c",
    "splash_model.c",
    "splash_text.c",
}


def is_skipped_upstream(src: Path, mode: str) -> tuple[bool, str]:
    name = src.name
    stem = src.stem
    if stem.endswith("_probe") or stem.endswith("_probe_win"):
        return True, "standalone probe"
    if (
        stem.endswith("_win")
        or stem.endswith("_sdl")
        or stem.startswith("imgui_impl_sdl")
        or stem.startswith("imgui_impl_win")
        or name in FOREIGN_FILES
    ):
        return True, "foreign OS/window/transport"
    if mode == "headless":
        if name.startswith("vk_") or name in HEADLESS_SKIP_FILES:
            return True, "vulkan/window excluded in headless mode"
    elif mode == "vulkan":
        if name in PS5_VULKAN_REPLACED_FILES:
            return True, "replaced by PS5-native menu/splash implementation"
    return False, ""


def stage_ps5_branded_source(src: Path, rel: str, stage_dir: Path) -> Path:
    """Return a PS5-adapted staged copy of specific upstream files without modifying dkb-pc-recomp."""
    if rel == "ui_text.c":
        text = src.read_text(encoding="utf-8")
        text = text.replace('"DKB Recomp %s, game %s"', '"DKB PS5 Recomp %s, game %s"')
        text = text.replace('"DKB Recomp %s, игра %s"', '"DKB PS5 Recomp %s, игра %s"')
        text = text.replace("for a class of PC.", "for PlayStation 5.")
        if "const char *menu_text(UiTextId id) {" in text:
            text = text.replace(
                "const char *menu_text(UiTextId id) {",
                "const char *dkb_upstream_menu_text(UiTextId id) {",
                1,
            )
            text += (
                "\nextern const char *dkb_ps5_menu_text(UiTextId id);\n"
                "const char *menu_text(UiTextId id) { return dkb_ps5_menu_text(id); }\n"
            )
        out = stage_dir / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        write_if_changed(out, text)
        return out

    if rel == "vk_framegen.c":
        text = src.read_text(encoding="utf-8")
        old_fifo_check = 'else if (strcmp(pmode, "mailbox") && strcmp(pmode, "immediate"))'
        if text.count(old_fifo_check) != 1:
            raise RuntimeError(
                f"Expected exact FIFO guard once in {src}, found {text.count(old_fifo_check)}"
            )
        # On PS5, wsi_common_videoout only exposes VK_PRESENT_MODE_FIFO_KHR. Allow 2x (AMD FSR 3.1
        # via vk_fg_show) over FIFO, bounded by fg_pace_over_refresh(S.interval, hz) for 30->60 @ 60Hz
        # and up to 60->120 @ 120Hz (same FIFO+extra-swapchain pattern used on native Linux/PS5).
        text = text.replace(
            old_fifo_check,
            'else if (mode != 2 && strcmp(pmode, "mailbox") && strcmp(pmode, "immediate"))',
            1,
        )
        out = stage_dir / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        write_if_changed(out, text)
        return out

    if rel == "vk_present.c":
        text = src.read_text(encoding="utf-8")
        old_count = "uint32_t count = caps.minImageCount + 1;"
        if text.count(old_count) != 1:
            raise RuntimeError(
                f"Expected swapchain image count line once in {src}, found {text.count(old_count)}"
            )
        new_count = (
            'const char *fg_cfg = cfg_value("DKB_FRAME_GEN");\n'
            '    const int fg_on = fg_cfg && *fg_cfg && strcmp(fg_cfg, "off");\n'
            "    uint32_t count = caps.minImageCount + 1 + (fg_on ? 1u : 0u);"
        )
        text = text.replace(old_count, new_count, 1)

        old_live = (
            "static void present_setting_live(int first) {\n"
            "    static char present[16];   // the DKB_VK_PRESENT the swapchain was made with\n"
            '    const char *e = cfg_value("DKB_VK_PRESENT");'
        )
        if text.count(old_live) != 1:
            raise RuntimeError(
                f"Expected present_setting_live block once in {src}, found {text.count(old_live)}"
            )
        new_live = (
            "static void present_setting_live(int first) {\n"
            "    static int fg_was_on = -1;\n"
            '    const char *fg_live = cfg_value("DKB_FRAME_GEN");\n'
            '    int fg_now_on = fg_live && *fg_live && strcmp(fg_live, "off") ? 1 : 0;\n'
            "    if (!first && fg_was_on != -1 && fg_now_on != fg_was_on) gfx_window_mark_dirty();\n"
            "    fg_was_on = fg_now_on;\n"
            "    static char present[16];   // the DKB_VK_PRESENT the swapchain was made with\n"
            '    const char *e = cfg_value("DKB_VK_PRESENT");'
        )
        text = text.replace(old_live, new_live, 1)
        out = stage_dir / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        write_if_changed(out, text)
        return out

    if rel == "vk_pipeline.c":
        text = src.read_text(encoding="utf-8")
        old_workers = "int n = cpus / 4 < 2 ? 2 : cpus / 4 > MAX_WORKERS ? MAX_WORKERS : (int)(cpus / 4);"
        if text.count(old_workers) != 1:
            raise RuntimeError(
                f"Expected workers_start thread-count line once in {src}, found {text.count(old_workers)}"
            )
        # PS5 has a 720 MiB FMEM ceiling: cap background graphics pipeline compilation to 1 worker
        # so pipe_sync=0 safely enables pipeline-keys.bin recording, boot prebuild, and non-blocking
        # graphics pipeline builds without 4 concurrent RADV LLVM/ACO compiles exhausting FMEM (Issue #20).
        new_workers = "(void)cpus;\n    int n = 1;"
        text = text.replace(old_workers, new_workers, 1)
        out = stage_dir / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        write_if_changed(out, text)
        return out

    return src


def _default_build_root() -> Path:
    """Return writable build directory (outside read-only SquashFS in AppImage mode)."""
    if os.environ.get("DKB_APPIMAGE_ROOT", "").strip():
        cwd = Path.cwd()
        if str(cwd).startswith("/tmp/.mount_") or not os.access(cwd, os.W_OK):
            return Path.home() / "PS5DkbBuilder-out" / "build"
        root = cwd.parent if cwd.name == "out" and os.access(cwd.parent, os.W_OK) else cwd
        return root / "build"
    return PROJECT_ROOT / "build"


def collect_sources(
    mode: str,
    build_root: Path | None = None,
) -> tuple[list[tuple[Path, str]], list[dict[str, str]]]:
    """Return ([(src_path, rel_label)], skipped_records) for *mode*."""
    if not UPSTREAM_RUNTIME.is_dir():
        raise FileNotFoundError(f"Missing upstream runtime directory: {UPSTREAM_RUNTIME}")

    sources: list[tuple[Path, str]] = []
    skipped: list[dict[str, str]] = []
    resolved_build_root = (build_root if build_root is not None else _default_build_root()).resolve()
    stage_dir = resolved_build_root / mode / "ps5_ui"

    patterns = ["*.c", "*.cpp", "platform/*.c"]
    if mode == "vulkan":
        patterns.extend(
            [
                "ui/*.cpp",
                "third_party/imgui/*.cpp",
                "third_party/imgui/backends/*.cpp",
            ]
        )

    upstream_candidates = sorted(
        {p for pat in patterns for p in UPSTREAM_RUNTIME.glob(pat)},
        key=lambda p: p.relative_to(UPSTREAM_RUNTIME).as_posix(),
    )
    for src in upstream_candidates:
        rel = src.relative_to(UPSTREAM_RUNTIME).as_posix()
        skip, reason = is_skipped_upstream(src, mode)
        if skip:
            skipped.append({"path": f"upstream/{rel}", "reason": reason})
            continue
        effective_src = stage_ps5_branded_source(src, rel, stage_dir) if mode == "vulkan" else src
        sources.append((effective_src, f"upstream/{rel}"))

    ps5_sources = [
        PS5_DIR / "dkb_platform_ps5.c",
        PS5_DIR / "dkb_mem_ps5.c",
        PS5_DIR / "dkb_fast_mem_ps5.c",
        PS5_DIR / "dkb_clock_wrap_ps5.c",
        PS5_DIR / "dkb_heap_guard_ps5.c",
        PS5_DIR / "dkb_display_ps5.c",
        PS5_DIR / "dkb_input_ps5.c",
        PS5_DIR / "dkb_audio_ps5.c",
    ]
    if mode == "vulkan":
        ps5_sources.extend(
            [
                PS5_DIR / "dkb_vk_dispatch.c",
                PS5_DIR / "dkb_video_ps5.c",
                PS5_DIR / "dkb_sdl_shim.c",
                PS5_DIR / "dkb_fg_bridge.c",
                PS5_DIR / "dkb_splash_ps5.c",
                PS5_DIR / "dkb_ui_text_ps5.c",
                PS5_DIR / "dkb_binds_ps5.cpp",
                PS5_DIR / "dkb_menu_ps5.cpp",
            ]
        )
    ps5_sources.append(PS5_DIR / "dkb_headless_stubs.c")

    for src in ps5_sources:
        if not src.is_file():
            raise FileNotFoundError(f"Missing PS5 runtime source: {src}")
        sources.append((src, f"ps5/{src.name}"))

    return sources, skipped


def parse_depfile(dep_path: Path) -> list[Path]:
    """Entries of a clang ``-MD`` depfile. Kept for diagnostics; rebuild
    decisions are content-keyed (see needs_rebuild)."""
    if not dep_path.is_file():
        return []
    raw = dep_path.read_text(encoding="utf-8", errors="replace").replace("\\\n", " ")
    if ":" not in raw:
        return []
    _, deps_part = raw.split(":", 1)
    deps: list[Path] = []
    for token in shlex.split(deps_part):
        deps.append(Path(token))
    return deps


def needs_rebuild(src: Path, obj: Path, dep: Path, cmd_sig: str, sig_path: Path, content_keyed: bool = False) -> bool:
    """True when the object must be recompiled.

    Default (mtime mode): command changed, source or any depfile entry is
    newer than the object — the upstream behavior.

    ``content_keyed`` mode: only the signature decides. It covers the command
    with build paths normalized, include-directory contents, the compiler and
    the source bytes, so a freshly extracted builder tree re-dating every file
    cannot force a rebuild of identical inputs. Header edits are caught by the
    signature, not by the depfile."""
    if not obj.is_file() or not sig_path.is_file():
        return True
    if sig_path.read_text(encoding="utf-8") != cmd_sig:
        return True
    if content_keyed:
        return False
    obj_mtime = obj.stat().st_mtime
    if src.stat().st_mtime > obj_mtime:
        return True
    deps = parse_depfile(dep)
    if not deps:
        return True
    for d in deps:
        if not d.is_file() or d.stat().st_mtime > obj_mtime:
            return True
    return False


def build_runtime(
    mode: str,
    jobs: int,
    force: bool = False,
    gen_dir: Path | None = None,
    romfs_config: Path | None = None,
    build_root: Path | None = None,
    content_sig: bool = False,
) -> Path:
    if mode not in ("headless", "vulkan"):
        raise ValueError(f"Unsupported runtime build mode: {mode!r}")

    t0 = time.monotonic()
    clang = TOOLS_DIR / "clang"
    if not clang.is_file():
        raise FileNotFoundError(f"Missing PS5 SDK clang: {clang}")
    kit_json_path = KIT_DIR / "kit.json"
    if not kit_json_path.is_file():
        raise FileNotFoundError(f"Missing PS5 SDK kit.json: {kit_json_path}")

    resolved_gen_dir: Path | None = None
    if gen_dir is not None:
        resolved_gen_dir = gen_dir.resolve()
        if not (resolved_gen_dir / "layout.h").is_file():
            raise FileNotFoundError(f"Missing layout.h in --gen-dir: {resolved_gen_dir}")

    resolved_romfs_dir: Path | None = None
    if romfs_config is not None:
        p = romfs_config.resolve()
        if p.is_dir():
            if not (p / "romfs_config.h").is_file():
                raise FileNotFoundError(f"Missing romfs_config.h in --romfs-config dir: {p}")
            resolved_romfs_dir = p
        elif p.is_file():
            resolved_romfs_dir = p.parent
        else:
            raise FileNotFoundError(f"Missing --romfs-config path: {p}")

    ar = resolve_ar()
    staged_headers = ensure_staged_headers()

    resolved_build_root = (build_root if build_root is not None else _default_build_root()).resolve()
    mode_dir = resolved_build_root / mode
    inc_dir = mode_dir / "include"
    obj_dir = mode_dir / "obj"
    archive_path = resolved_build_root / (
        "libdkbrt_ps5.a" if mode == "vulkan" else f"libdkbrt_{mode}_ps5.a"
    )
    manifest_path = mode_dir / "runtime_manifest.json"

    obj_dir.mkdir(parents=True, exist_ok=True)
    generate_headless_headers(
        inc_dir,
        write_layout=(resolved_gen_dir is None),
        write_romfs=(resolved_romfs_dir is None),
    )
    if mode == "vulkan":
        generate_menu_font_header(inc_dir)

    kit_data = json.loads(kit_json_path.read_text(encoding="utf-8"))
    place = lambda s: s.replace("{kit}", str(KIT_DIR))
    target_flags = [place(f) for f in kit_data["target_flags"]]

    extra_inc_flags: list[str] = []
    if resolved_gen_dir is not None:
        extra_inc_flags.append(f"-I{resolved_gen_dir}")
    if resolved_romfs_dir is not None and resolved_romfs_dir != resolved_gen_dir:
        extra_inc_flags.append(f"-I{resolved_romfs_dir}")

    common_flags = [
        *target_flags,
        "-march=znver2",
        "-ffp-contract=off",
        "-O3",
        "-DNDEBUG",
        "-ffunction-sections",
        "-fdata-sections",
        "-fno-strict-aliasing",
        "-DDKB_PS5=1",
        *(
            [
                "-DDKB_PS5_VULKAN=1",
                # Avoid symbol collision with Mesa RADV's internal vk_sync_finish() in libvulkan_radeon.ps5.a
                "-Dvk_sync_finish=dkb_vk_sync_finish",
                # Disable ImGui POSIX fork()/execvp() shell opener (unavailable on PS5)
                "-DIMGUI_DISABLE_DEFAULT_SHELL_FUNCTIONS=1",
            ]
            if mode == "vulkan"
            else []
        ),
        "-isystem",
        str(staged_headers),
        "-isystem",
        str(staged_headers / "vma"),
        f"-I{PS5_DIR}",
        f"-I{PS5_INCLUDE_DIR}",
        f"-I{UPSTREAM_RUNTIME}",
        f"-I{UPSTREAM_RUNTIME / 'ui'}",
        *(
            [f"-I{UPSTREAM_RUNTIME / 'third_party' / 'imgui'}"]
            if mode == "vulkan"
            else []
        ),
        *extra_inc_flags,
        f"-I{inc_dir}",
    ]
    cpp_extra_flags = [
        "-std=c++20",
        f"-I{UPSTREAM_RUNTIME / 'third_party' / 'eglantine'}",
        "-fno-exceptions",
    ]

    sources, skipped = collect_sources(mode, build_root=resolved_build_root)
    digest_cache: dict[str, str] = {}
    tasks: list[tuple[Path, str, Path, Path, Path, list[str], str]] = []
    for src, label in sources:
        rel_no_ext = label.replace("/", "__")
        obj = obj_dir / f"{rel_no_ext}.o"
        dep = obj_dir / f"{rel_no_ext}.d"
        sig = obj_dir / f"{rel_no_ext}.sig"
        flags = list(common_flags)
        if src.suffix == ".cpp":
            flags.extend(cpp_extra_flags)
        if src.name == "dkb_fast_mem_ps5.c":
            flags.extend(["-fno-builtin-memcmp", "-fno-builtin-bcmp"])
        cmd = [str(clang), *flags, "-MD", "-MF", str(dep), "-c", str(src), "-o", str(obj)]
        # Content-keyed signature (only with the object cache): identical
        # inputs keep the object across builder trees, even with fresh
        # timestamps. See scripts/cc_gen_cached.py.
        cmd_sig = (
            cc_gen_cached.object_key(cmd, resolved_build_root, digest_cache)
            if content_sig
            else "\n".join(cmd)
        )
        tasks.append((src, label, obj, dep, sig, cmd, cmd_sig))

    expected_artifacts = {p for _, _, obj, dep, sig, _, _ in tasks for p in (obj, dep, sig)}
    for stale in obj_dir.iterdir():
        if stale.is_file() and stale.suffix in (".o", ".d", ".sig") and stale not in expected_artifacts:
            stale.unlink(missing_ok=True)

    rebuilt = 0
    failures: list[dict[str, str]] = []

    def compile_one(item: tuple[Path, str, Path, Path, Path, list[str], str]) -> tuple[str, bool, str | None]:
        src, label, obj, dep, sig, cmd, cmd_sig = item
        if not force and not needs_rebuild(src, obj, dep, cmd_sig, sig, content_keyed=content_sig):
            return label, False, None
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            err = f"{res.stdout}\n{res.stderr}".strip()
            return label, True, err
        sig.write_text(cmd_sig, encoding="utf-8")
        return label, True, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        for label, did_compile, err in pool.map(compile_one, tasks):
            if err is not None:
                failures.append({"file": label, "error": err})
                print(f"[FAIL] {label}:\n{err}", file=sys.stderr)
            elif did_compile:
                rebuilt += 1

    try:
        archive_label = str(archive_path.relative_to(PROJECT_ROOT))
    except ValueError:
        archive_label = str(archive_path)
    compiled_labels = [label for _, label, *_ in tasks]
    manifest = {
        "mode": mode,
        "archive": archive_label,
        "compiled": compiled_labels,
        "compiled_count": len(compiled_labels),
        "rebuilt_count": rebuilt,
        "skipped": skipped,
        "skipped_count": len(skipped),
        "failed": failures,
        "failed_count": len(failures),
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    if failures:
        raise SystemExit(f"Compilation failed for {len(failures)} file(s); see {manifest_path}")

    obj_paths = [str(obj) for _, _, obj, *_ in tasks]
    archive_path.unlink(missing_ok=True)
    ar_res = subprocess.run(
        [str(ar), "rcs", str(archive_path), *obj_paths],
        capture_output=True,
        text=True,
        check=False,
    )
    if ar_res.returncode != 0:
        raise SystemExit(f"{ar} failed (rc={ar_res.returncode}):\n{ar_res.stderr}")

    dt = time.monotonic() - t0
    size_mib = archive_path.stat().st_size / (1024 * 1024)
    print(
        f"[ok] {mode}: {len(tasks)} TUs ({rebuilt} compiled, {len(tasks) - rebuilt} cached), "
        f"{archive_label} ({size_mib:.2f} MiB) in {dt:.2f}s"
    )
    return archive_path


def run_link_check(mode: str, archive_path: Path) -> None:
    clang = TOOLS_DIR / "clang"
    lld = TOOLS_DIR / "ld.lld"
    nm = TOOLS_DIR / "llvm-nm"
    kit_data = json.loads((KIT_DIR / "kit.json").read_text(encoding="utf-8"))
    place = lambda s: s.replace("{kit}", str(KIT_DIR))
    target_flags = [place(f) for f in kit_data["target_flags"]]

    check_dir = PROJECT_ROOT / "build" / mode / "link_check"
    check_dir.mkdir(parents=True, exist_ok=True)

    modules_c = check_dir / "modules.c"
    modules_text = """/* Generated dummy modules harness for --link-check; do not edit. */
#include <stdint.h>
#include "dispatch.h"
#include "host.h"

static void link_check_stub_fn(Cpu *c) { (void)c; }
static const uint64_t link_check_fn_addrs[] = { 0x7000000000ull };
static const GuestFn link_check_fn_ptrs[] = { link_check_stub_fn };

const RtLayoutEntry rt_layout[] = {
    {"main", 0x7000000000ull, 0x100000ull},
};
const int rt_layout_count = 1;

int rt_linked_modules(RtModule *out, int max) {
    if (max > 0) {
        out[0] = (RtModule){"main", 0x7000000000ull, 0x100000ull, link_check_fn_addrs, link_check_fn_ptrs, 1};
        return 1;
    }
    return 0;
}

const RtFileHash rt_exefs_sha256[] = {
    {"main", "0000000000000000000000000000000000000000000000000000000000000000"},
};
const int rt_exefs_sha256_count = 1;

const RtModPatch rt_mod_patches[] = {
    {0, 0, 0, 0},
};
const int rt_mod_patch_count = 0;

const char rt_default_exefs[] = "/data/dkb-ps5/exefs";
const char rt_default_romfs[] = "/data/dkb-ps5/romfs";
const char rt_default_profile[] = "/data/dkb-ps5/profile";
const int rt_game_version = 0;
const char rt_game_target[] = "dkb100";
const char rt_game_display[] = "1.0.0";
const char rt_port_version[] = "0.6.0-ps5";
"""
    write_if_changed(modules_c, modules_text)

    modules_o = check_dir / "modules.o"
    staged_headers = ensure_staged_headers()
    inc_dir = PROJECT_ROOT / "build" / mode / "include"
    cc_cmd = [
        str(clang),
        *target_flags,
        "-march=znver2",
        "-ffp-contract=off",
        "-O2",
        "-DNDEBUG",
        "-ffunction-sections",
        "-fdata-sections",
        "-DDKB_PS5=1",
        "-isystem",
        str(staged_headers),
        f"-I{PS5_DIR}",
        f"-I{PS5_INCLUDE_DIR}",
        f"-I{UPSTREAM_RUNTIME}",
        f"-I{UPSTREAM_RUNTIME / 'ui'}",
        f"-I{inc_dir}",
        "-c",
        str(modules_c),
        "-o",
        str(modules_o),
    ]
    cc_res = subprocess.run(cc_cmd, capture_output=True, text=True, check=False)
    if cc_res.returncode != 0:
        raise SystemExit(f"modules.c compile failed:\n{cc_res.stderr}")

    lk = kit_data["link"]
    sdk_lib = KIT_DIR / "sdk" / "target" / "lib"
    stubs = [str(KIT_DIR / "lib" / "stubs" / n) for n in ("libSceAgc.so", "libSceAgcDriver.so")]
    opus_objs = sorted(str(p) for p in (KIT_DIR / "obj").glob("opus_*.o"))
    ffmpeg_libs = (
        [
            "--start-group",
            str(KIT_DIR / "lib" / "libavcodec.a"),
            str(KIT_DIR / "lib" / "libdav1d.a"),
            str(KIT_DIR / "lib" / "libavutil.a"),
            "--end-group",
        ]
        if mode == "vulkan"
        else []
    )
    elf = check_dir / "link_check.elf"
    link_map = check_dir / "link_check.map"

    link_args = (
        [
            "-m",
            "elf_x86_64",
            "-pie",
            "--eh-frame-hdr",
            "-z",
            "max-page-size=0x4000",
            "-mllvm",
            "-emulated-tls",
            "-T",
            str(PS5_DIR / "ps5-dkb.ld"),
            "-L",
            str(KIT_DIR / "link" / "native"),
        ]
        + [place(a) for a in lk["flags"]]
        + list(PS5_LOWLEVEL_WRAP_FLAGS)
        + [
            "--version-script",
            str(KIT_DIR / "link" / "native" / "app-symbols.map"),
            "--exclude-libs=ALL",
            "--gc-sections",
            "-e",
            "_start",
            f"-Map={link_map}",
            "-o",
            str(elf),
            str(KIT_DIR / "obj" / "app_crt.o"),
            str(modules_o),
            "--whole-archive",
            str(archive_path),
            "--no-whole-archive",
            *opus_objs,
            str(KIT_DIR / "lib" / "libzstd.a"),
            *ffmpeg_libs,
        ]
        + stubs
        + [place(a) for a in lk["inputs"]]
        + ["--as-needed"]
        + sorted(str(sdk_lib / f) for f in os.listdir(sdk_lib) if f.endswith(".so"))
        + ["--hash-style=gnu"]
    )
    rsp_path = check_dir / "link.rsp"
    link_res = subprocess.run(
        [str(lld), write_rsp(rsp_path, link_args)],
        capture_output=True,
        text=True,
        check=False,
    )
    if link_res.returncode != 0:
        print("ld.lld link failed:", file=sys.stderr)
        if link_res.stdout:
            print(link_res.stdout, file=sys.stderr)
        if link_res.stderr:
            print(link_res.stderr, file=sys.stderr)
        raise SystemExit(link_res.returncode)

    exported = set((KIT_DIR / "link" / "exported.txt").read_text(encoding="utf-8").split())

    def undefined(kinds: tuple[str, ...]) -> list[str]:
        nm_res = subprocess.run(
            [str(nm), "-D", "--undefined-only", str(elf)],
            capture_output=True,
            text=True,
            check=True,
        )
        syms: set[str] = set()
        for line in nm_res.stdout.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] in kinds:
                syms.add(parts[1].split("@")[0])
        return sorted(syms)

    weak_unexported = [s for s in undefined(("w", "v")) if s not in exported]
    if weak_unexported:
        link_args_weak = link_args + [f"--defsym={s}=0" for s in weak_unexported]
        relink_res = subprocess.run(
            [str(lld), write_rsp(rsp_path, link_args_weak)],
            capture_output=True,
            text=True,
            check=False,
        )
        if relink_res.returncode != 0:
            print("ld.lld weak-symbol re-link failed:", file=sys.stderr)
            if relink_res.stderr:
                print(relink_res.stderr, file=sys.stderr)
            raise SystemExit(relink_res.returncode)

    unresolved = [s for s in undefined(("U",)) if s not in exported]
    if unresolved:
        print("ERROR: unresolved U imports outside kit/link/exported.txt:", file=sys.stderr)
        for s in unresolved:
            print(f"  {s}", file=sys.stderr)
        raise SystemExit(1)

    print(f"[ok] link-check: {elf.relative_to(PROJECT_ROOT)} linked cleanly (0 unresolved U imports)")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Cross-compile PS5 dkb-pc-recomp runtime archive.")
    parser.add_argument(
        "--mode",
        choices=("headless", "vulkan"),
        default="headless",
        help="Runtime build mode (default: headless).",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=max(1, os.cpu_count() or 4),
        help="Parallel compile jobs (default: CPU count).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force recompiling all translation units.",
    )
    parser.add_argument(
        "--link-check",
        action="store_true",
        help="Verify PS5 PIE test-link with ld.lld and check exported.txt.",
    )
    parser.add_argument(
        "--gen-dir",
        type=Path,
        default=None,
        help="Optional generated C directory containing real layout.h (and patches.h).",
    )
    parser.add_argument(
        "--romfs-config",
        type=Path,
        default=None,
        help="Optional path to real romfs_config.h (or directory containing it).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    archive = build_runtime(
        args.mode,
        jobs=args.jobs,
        force=args.force,
        gen_dir=args.gen_dir,
        romfs_config=args.romfs_config,
    )
    if args.link_check:
        run_link_check(args.mode, archive)
    return 0


if __name__ == "__main__":
    sys.exit(main())
