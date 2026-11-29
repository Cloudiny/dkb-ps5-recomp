#!/usr/bin/env python3
# dkb-ps5-recomp — Lock offline shader cache identity and TKSPACK1 packing to verified PS5 Vulkan caps.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline PS5 shader cache preparation, xlate_id verification, and TKSPACK1 packing wrapper."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_upstream_root() -> Path:
    env_upstream = os.environ.get("DKB_UPSTREAM_SRC", "").strip()
    if env_upstream:
        return Path(env_upstream).expanduser().resolve()
    return PROJECT_ROOT.parent / "dkb-pc-recomp"


UPSTREAM_ROOT = _resolve_upstream_root()
UPSTREAM_TOOLS = UPSTREAM_ROOT / "tools"
DEFAULT_CAPS_PATH = PROJECT_ROOT / "docs" / "ps5_vk_caps.json"
DEFAULT_XLATE_DIR = PROJECT_ROOT / "build" / "xlate"
DEFAULT_SHADER_CACHE_DIR = PROJECT_ROOT / "build" / "shader-cache"
XLATE_EXE_NAME = "dkb_xlate.exe" if os.name == "nt" else "dkb_xlate"

if str(UPSTREAM_TOOLS) not in sys.path:
    sys.path.insert(0, str(UPSTREAM_TOOLS))

HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _import_upstream(module_name: str):
    """Import an upstream tool module without writing bytecode into dkb-pc-recomp/tools."""
    if str(UPSTREAM_TOOLS) not in sys.path:
        sys.path.insert(0, str(UPSTREAM_TOOLS))
    prev_dont_write = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        return __import__(module_name)
    finally:
        sys.dont_write_bytecode = prev_dont_write


def _is_power_of_two(value: int) -> bool:
    return value > 0 and (value & (value - 1)) == 0


def load_ps5_caps(caps_path: Path = DEFAULT_CAPS_PATH) -> dict[str, Any]:
    """Load and validate docs/ps5_vk_caps.json."""
    if not caps_path.is_file():
        raise FileNotFoundError(f"Missing PS5 Vulkan caps JSON: {caps_path}")
    data = json.loads(caps_path.read_text(encoding="utf-8"))
    vk_caps = data.get("vk_caps")
    if not isinstance(vk_caps, dict):
        raise ValueError(f"Missing 'vk_caps' object in {caps_path}")

    for key in ("float64", "sbuf_align", "subgroup", "gather_bits"):
        if key not in vk_caps:
            raise ValueError(f"Missing vk_caps.{key} in {caps_path}")

    f64 = int(vk_caps["float64"])
    if f64 not in (0, 1):
        raise ValueError(f"vk_caps.float64 must be 0 or 1, got {f64}")

    sbuf_align = int(vk_caps["sbuf_align"])
    if sbuf_align != 0 and not _is_power_of_two(sbuf_align):
        raise ValueError(f"vk_caps.sbuf_align must be 0 or a power of two, got {sbuf_align}")

    subgroup = vk_caps["subgroup"]
    if not isinstance(subgroup, list) or len(subgroup) != 4:
        raise ValueError(f"vk_caps.subgroup must be [vs, fs, cs, gs], got {subgroup!r}")
    for stage_name, sg in zip(("vs", "fs", "cs", "gs"), subgroup):
        if not isinstance(sg, int) or not _is_power_of_two(sg):
            raise ValueError(f"vk_caps.subgroup[{stage_name}] must be a power of two, got {sg!r}")

    gather_bits = int(vk_caps["gather_bits"])
    if gather_bits < 0:
        raise ValueError(f"vk_caps.gather_bits must be >= 0, got {gather_bits}")

    return data


def base_xlate_identity(*, defined_float_minmax: bool = False) -> str:
    """Compute the upstream dkb_xlate.id SHA-256 hex digest via dkb-pc-recomp/tools/build_xlate.py."""
    build_xlate = _import_upstream("build_xlate")
    return build_xlate.identity(defined_float_minmax=defined_float_minmax)


def compute_ps5_xlate_id(
    caps: dict[str, Any],
    base_xlate_id: str | None = None,
    *,
    defined_float_minmax: bool = False,
) -> str:
    """Compute the effective 64-char SHA-256 shader cache identity matching runtime/gfx_shader.c.

    Mirrors runtime/gfx_shader.c:353-380 (`gfx_shader_set_host` + `gfx_shader_set_geometry_host`):
      1. Start from the 32-byte base translator identity (`dkb_xlate.id` / `DKB_XLATE_ID`).
      2. Mix `TKHO f64=<int> sbuf=<u32> sg=<vs>,<fs>,<cs>[ gather=<u32>]` unless all values
         match the runtime defaults (float64=1, sbuf_align=0, sg=[32,32,32], gather_bits=0).
      3. Mix `TKHG` + little-endian uint32 geometry subgroup size unless gs == 32.
    """
    vk_caps = caps["vk_caps"] if "vk_caps" in caps else caps
    float64 = int(vk_caps["float64"])
    sbuf_align = int(vk_caps["sbuf_align"])
    vs_sg, fs_sg, cs_sg, gs_sg = (int(x) for x in vk_caps["subgroup"])
    gather_bits = int(vk_caps["gather_bits"])

    if not _is_power_of_two(gs_sg):
        raise ValueError(f"Invalid geometry subgroup size: {gs_sg}")

    raw_base = base_xlate_id.strip() if base_xlate_id is not None else base_xlate_identity(
        defined_float_minmax=defined_float_minmax
    )
    if HEX64_RE.fullmatch(raw_base):
        cur = bytes.fromhex(raw_base)
    else:
        cur = hashlib.sha256(raw_base.encode("utf-8")).digest()

    is_default_host = (
        bool(float64)
        and sbuf_align == 0
        and vs_sg == 32
        and fs_sg == 32
        and cs_sg == 32
        and gather_bits == 0
    )
    if not is_default_host:
        tag = f"TKHO f64={float64} sbuf={sbuf_align} sg={vs_sg},{fs_sg},{cs_sg}"
        if gather_bits:
            tag += f" gather={gather_bits}"
        cur = hashlib.sha256(cur + tag.encode("ascii")).digest()

    if gs_sg != 32:
        cur = hashlib.sha256(cur + b"TKHG" + struct.pack("<I", gs_sg)).digest()

    return cur.hex()


def ps5_host_caps_env(caps: dict[str, Any]) -> dict[str, str]:
    """Return environment overrides aligning dkb-pc-recomp offline shader preparation to PS5 caps."""
    vk_caps = caps["vk_caps"] if "vk_caps" in caps else caps
    float64 = int(vk_caps["float64"])
    sbuf_align = int(vk_caps["sbuf_align"])
    vs_sg, fs_sg, cs_sg, _gs_sg = (int(x) for x in vk_caps["subgroup"])
    gather_bits = int(vk_caps["gather_bits"])

    env: dict[str, str] = {
        "DKB_VK_NO_FLOAT64": "0" if float64 else "1",
        "DKB_VK_SSBO_ALIGN": str(sbuf_align),
        "DKB_VK_SUBGROUP_PIN": "1" if (fs_sg == 32 or cs_sg == 32) else "0",
        "DKB_VK_SUBGROUP": str(min(vs_sg, fs_sg, cs_sg)),
        "DKB_GATHER_BIAS": str(gather_bits),
        "DKB_GPL": "0",
        "DKB_FEEDBACK": "restart",
    }
    return env


def detect_dotnet() -> dict[str, Any]:
    """Detect whether the .NET SDK is available on PATH (required for tools/build_xlate.py)."""
    dotnet = shutil.which("dotnet")
    if not dotnet:
        return {"available": False, "path": None, "sdks": []}
    res = subprocess.run([dotnet, "--list-sdks"], capture_output=True, text=True, check=False)
    sdks = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    return {"available": res.returncode == 0 and bool(sdks), "path": dotnet, "sdks": sdks}


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _resolve_base_id(
    base_xlate_id: str | None = None,
    *,
    defined_float_minmax: bool = False,
) -> str:
    if base_xlate_id is not None:
        return base_xlate_id.strip().lower()
    return base_xlate_identity(defined_float_minmax=defined_float_minmax)


def resolve_xlate_binary(xlate_dir: Path | None = None) -> Path:
    """Return expected path to the built host dkb_xlate binary under build/xlate/."""
    base_dir = (xlate_dir if xlate_dir is not None else DEFAULT_XLATE_DIR).resolve()
    return base_dir / XLATE_EXE_NAME


def verify_xlate_binary(
    xlate_dir: Path | None = None,
    *,
    base_xlate_id: str | None = None,
    defined_float_minmax: bool = False,
) -> dict[str, Any]:
    """Verify the built host dkb_xlate binary exists, matches base identity, and passes host probes."""
    exe = resolve_xlate_binary(xlate_dir)
    if not exe.is_file():
        raise FileNotFoundError(f"Host dkb_xlate binary not found: {exe}")
    if os.name != "nt" and not os.access(exe, os.X_OK):
        raise PermissionError(f"Host dkb_xlate binary is not executable: {exe}")

    expected_id = _resolve_base_id(base_xlate_id, defined_float_minmax=defined_float_minmax)
    id_file = exe.with_suffix(".id")
    if not id_file.is_file():
        raise FileNotFoundError(f"Missing translator identity file: {id_file}")
    recorded_id = id_file.read_text(encoding="ascii").strip().lower()
    if recorded_id != expected_id:
        raise ValueError(
            f"Translator identity mismatch in {id_file}: expected {expected_id}, got {recorded_id}"
        )

    probe_res = subprocess.run(
        [str(exe), "--probe-nvn2-c0"],
        capture_output=True,
        text=True,
        check=False,
    )
    if probe_res.returncode != 0 or "probe-nvn2-c0: passed" not in probe_res.stdout:
        raise RuntimeError(
            f"dkb_xlate --probe-nvn2-c0 failed (rc={probe_res.returncode}): "
            f"stdout={probe_res.stdout!r} stderr={probe_res.stderr!r}"
        )

    serve_res = subprocess.run(
        [str(exe), "--serve"],
        input="",
        capture_output=True,
        text=True,
        check=False,
    )
    if serve_res.returncode != 0:
        raise RuntimeError(
            f"dkb_xlate --serve EOF probe failed (rc={serve_res.returncode}): "
            f"stdout={serve_res.stdout!r} stderr={serve_res.stderr!r}"
        )

    return {
        "binary": str(exe),
        "size_bytes": exe.stat().st_size,
        "id_file": str(id_file),
        "xlate_id": expected_id,
        "probe_nvn2_c0": probe_res.stdout.strip(),
        "probe_returncode": probe_res.returncode,
        "serve_eof_returncode": serve_res.returncode,
        "verified": True,
    }


def _write_id_and_manifest_files(
    target_dir: Path,
    caps: dict[str, Any],
    base_id: str,
    effective_id: str,
    extra_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    target_dir.mkdir(parents=True, exist_ok=True)
    id_path = target_dir / "dkb_xlate.id"
    id_path.write_text(base_id + "\n", encoding="ascii")

    manifest: dict[str, Any] = {
        "title_id": str(caps.get("title_id", "PPSA99200")),
        "gpu": str(caps.get("gpu", "PlayStation 5 GPU (RADV NAVI21)")),
        "vk_caps": caps["vk_caps"],
        "host_env": ps5_host_caps_env(caps),
        "base_xlate_id": base_id,
        "effective_ps5_xlate_id": effective_id,
        "xlate_id_file": str(id_path),
    }
    if extra_fields:
        manifest.update(extra_fields)

    (target_dir / "ps5_shader_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def write_ps5_shader_id_and_manifest(
    out_dir: Path = DEFAULT_SHADER_CACHE_DIR,
    caps: dict[str, Any] | None = None,
    base_xlate_id: str | None = None,
    *,
    xlate_dir: Path | None = None,
    verify_xlate: bool = False,
    defined_float_minmax: bool = False,
) -> dict[str, Any]:
    """Compute PS5 shader identity locked to docs/ps5_vk_caps.json and write dkb_xlate.id + manifest."""
    resolved_caps = caps if caps is not None else load_ps5_caps(DEFAULT_CAPS_PATH)
    base_id = _resolve_base_id(base_xlate_id, defined_float_minmax=defined_float_minmax)
    effective_id = compute_ps5_xlate_id(
        resolved_caps,
        base_xlate_id=base_id,
        defined_float_minmax=defined_float_minmax,
    )

    target_dir = out_dir.resolve()
    extra: dict[str, Any] = {"defined_float_minmax": defined_float_minmax}
    if verify_xlate:
        extra["xlate_verification"] = verify_xlate_binary(
            xlate_dir,
            base_xlate_id=base_id,
            defined_float_minmax=defined_float_minmax,
        )

    pack_path = target_dir / "shader-cache.pack"
    if pack_path.is_file():
        extra["pack_file"] = str(pack_path)
        extra["pack_size_bytes"] = pack_path.stat().st_size
        extra["pack_sha256"] = _file_sha256(pack_path)

    return _write_id_and_manifest_files(
        target_dir=target_dir,
        caps=resolved_caps,
        base_id=base_id,
        effective_id=effective_id,
        extra_fields=extra,
    )


def pack_ps5_shader_cache(
    cache_dir: Path,
    out_dir: Path | None = None,
    keep: bool = False,
    caps: dict[str, Any] | None = None,
    base_xlate_id: str | None = None,
    *,
    defined_float_minmax: bool = False,
) -> dict[str, Any]:
    """Fold loose shader cache files into TKSPACK1 shader-cache.pack and emit dkb_xlate.id."""
    pack_shader_cache = _import_upstream("pack_shader_cache")

    resolved_cache = cache_dir.resolve()
    if not resolved_cache.is_dir():
        raise FileNotFoundError(f"Shader cache directory does not exist: {resolved_cache}")

    resolved_caps = caps if caps is not None else load_ps5_caps(DEFAULT_CAPS_PATH)
    base_id = _resolve_base_id(base_xlate_id, defined_float_minmax=defined_float_minmax)
    effective_id = compute_ps5_xlate_id(
        resolved_caps,
        base_xlate_id=base_id,
        defined_float_minmax=defined_float_minmax,
    )

    packed_count, folded_new, skipped_count, pack_size = pack_shader_cache.pack(
        resolved_cache,
        keep=keep,
    )
    src_pack = resolved_cache / pack_shader_cache.PACK
    target_dir = out_dir.resolve() if out_dir is not None else resolved_cache
    target_dir.mkdir(parents=True, exist_ok=True)

    dst_pack = target_dir / pack_shader_cache.PACK
    if src_pack.is_file() and dst_pack != src_pack:
        shutil.copy2(src_pack, dst_pack)

    pack_sha = _file_sha256(dst_pack) if dst_pack.is_file() else ""
    return _write_id_and_manifest_files(
        target_dir=target_dir,
        caps=resolved_caps,
        base_id=base_id,
        effective_id=effective_id,
        extra_fields={
            "pack_file": str(dst_pack),
            "packed_count": packed_count,
            "folded_new": folded_new,
            "skipped_count": skipped_count,
            "pack_size_bytes": pack_size,
            "pack_sha256": pack_sha,
        },
    )


def run_build_xlate(out_dir: Path | None = None, *, defined_float_minmax: bool = False) -> int:
    """Invoke upstream dkb-pc-recomp/tools/build_xlate.py to build host dkb_xlate into build/xlate/."""
    dotnet_info = detect_dotnet()
    if not dotnet_info["available"]:
        print("ERROR: dotnet SDK not found on PATH; cannot run tools/build_xlate.py", file=sys.stderr)
        return 1
    target_out = (out_dir if out_dir is not None else DEFAULT_XLATE_DIR).resolve()
    target_out.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-B", str(UPSTREAM_TOOLS / "build_xlate.py")]
    if defined_float_minmax:
        cmd.append("--defined-float-minmax")
    cmd.extend(["--out", str(target_out)])
    res = subprocess.run(cmd, cwd=UPSTREAM_ROOT, check=False)
    return res.returncode


def run_prepare_shaders(
    build_dir: Path,
    caps: dict[str, Any],
    romfs: Path | None = None,
    exefs: Path | None = None,
    no_run: bool = False,
) -> int:
    """Invoke upstream dkb-pc-recomp/tools/prepare_shaders.py with PS5 caps environment."""
    env = dict(os.environ)
    env.update(ps5_host_caps_env(caps))
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = [sys.executable, "-B", str(UPSTREAM_TOOLS / "prepare_shaders.py"), str(build_dir.resolve())]
    if romfs is not None:
        cmd.extend(["--romfs", str(romfs.resolve())])
    if exefs is not None:
        cmd.extend(["--exefs", str(exefs.resolve())])
    if no_run:
        cmd.append("--no-run")
    res = subprocess.run(cmd, cwd=UPSTREAM_ROOT, env=env, check=False)
    return res.returncode


_PS5_SHADER_PREP_MAIN_TEMPLATE = r"""/* Host offline NVN2 shader translator locked to docs/ps5_vk_caps.json.
 * Generated by scripts/prepare_ps5_shaders.py; do not edit manually. */
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "gfx.h"
#include "sha256.h"
#include "platform/platform.h"

unsigned rt_trace = 0;
const int rt_game_version = 0; /* 0 = Donkey Kong Bananza */

void rt_log_raw(const char *p, size_t n) { fwrite(p, 1, n, stderr); }
void rt_vlogf(const char *fmt, va_list ap) { vfprintf(stderr, fmt, ap); }
void rt_logf(const char *fmt, ...) { va_list ap; va_start(ap, fmt); vfprintf(stderr, fmt, ap); va_end(ap); }
void rt_log(const char *fmt, ...) {
    fprintf(stderr, "[ps5-prep] ");
    va_list ap; va_start(ap, fmt); vfprintf(stderr, fmt, ap); va_end(ap);
    fputc('\n', stderr);
}
_Noreturn void rt_fatal(const char *fmt, ...) {
    fprintf(stderr, "FATAL: ");
    va_list ap; va_start(ap, fmt); vfprintf(stderr, fmt, ap); va_end(ap);
    fputc('\n', stderr);
    exit(1);
}
void rt_sha256(const void *p, size_t n, uint8_t out[32]) { sha256(p, n, out); }
int kern_core_away(void) { return 0; }
void kern_core_back(int *away) { (void)away; }
uint64_t perf_begin(void) { return 0; }
void perf_end(int kind, uint64_t t0) { (void)kind; (void)t0; }
void boot_progress_step(const char *label, uint64_t total) { (void)label; (void)total; }
void boot_progress_add(uint64_t delta) { (void)delta; }
void boot_progress_work(const char *what) { (void)what; }
uint32_t *spirv_instance_c4(const uint32_t *words, uint64_t n, uint64_t *out_n) {
    (void)words; (void)n; if (out_n) *out_n = 0; return NULL;
}
int SDL_SetClipboardText(const char *text) { (void)text; return 0; }

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s <seed_dir> [threads] [procs]\n", argv[0]);
        return 2;
    }
    const char *dir = argv[1];
    int threads = argc > 2 ? atoi(argv[2]) : 12;
    int procs = argc > 3 ? atoi(argv[3]) : 8;
    setvbuf(stdout, NULL, _IONBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);

    const uint32_t ps5_sg[3] = { __VS_SG__, __FS_SG__, __CS_SG__ };
    gfx_shader_set_host(__FLOAT64__, __SBUF_ALIGN__, ps5_sg, __GATHER_BITS__);
    gfx_shader_set_geometry_host(__GS_SG__);

    return gfx_shader_prepare_seed(dir, threads, procs);
}
"""


def build_ps5_shader_prep_tool(
    caps: dict[str, Any],
    xlate_dir: Path | None = None,
    upstream_root: Path | None = None,
    *,
    work_dir: Path | None = None,
    force: bool = False,
) -> Path:
    """Compile (or reuse pre-bundled) host native Linux ``dkb_ps5_shader_prep`` locked to *caps*."""
    resolved_xlate_dir = (xlate_dir if xlate_dir is not None else DEFAULT_XLATE_DIR).resolve()
    bundled_bin = resolved_xlate_dir / "dkb_ps5_shader_prep"

    vk_caps = caps["vk_caps"] if "vk_caps" in caps else caps
    vs_sg, fs_sg, cs_sg, gs_sg = (int(x) for x in vk_caps["subgroup"])
    src_text = (
        _PS5_SHADER_PREP_MAIN_TEMPLATE
        .replace("__FLOAT64__", str(int(vk_caps["float64"])))
        .replace("__SBUF_ALIGN__", str(int(vk_caps["sbuf_align"])))
        .replace("__VS_SG__", str(vs_sg))
        .replace("__FS_SG__", str(fs_sg))
        .replace("__CS_SG__", str(cs_sg))
        .replace("__GS_SG__", str(gs_sg))
        .replace("__GATHER_BITS__", str(int(vk_caps["gather_bits"])))
    )

    # In AppImage mode, resolved_xlate_dir lives inside a read-only SquashFS mount.
    # Reuse a pre-bundled executable dkb_ps5_shader_prep immediately when available.
    xlate_writable = resolved_xlate_dir.is_dir() and os.access(resolved_xlate_dir, os.W_OK)
    if not force and bundled_bin.is_file() and os.access(bundled_bin, os.X_OK):
        stub_in_xlate = resolved_xlate_dir / "ps5_shader_prep_main.c"
        if not xlate_writable or (
            stub_in_xlate.is_file() and stub_in_xlate.read_text(encoding="utf-8") == src_text
        ):
            return bundled_bin

    # Choose a guaranteed writable build directory for compiling dkb_ps5_shader_prep.
    if work_dir is not None:
        build_dir = work_dir.resolve()
    elif xlate_writable or (not resolved_xlate_dir.exists() and os.access(resolved_xlate_dir.parent, os.W_OK)):
        build_dir = resolved_xlate_dir
    else:
        build_dir = Path.home() / "PS5DkbBuilder-out" / "build" / "xlate-prep"

    resolved_upstream = (upstream_root if upstream_root is not None else _resolve_upstream_root()).resolve()
    up_runtime = resolved_upstream / "runtime"
    egl_dir = up_runtime / "third_party" / "eglantine"
    if not (up_runtime / "gfx_shader.c").is_file() or not egl_dir.is_dir():
        raise FileNotFoundError(f"Missing upstream runtime/eglantine under {resolved_upstream}")

    build_dir.mkdir(parents=True, exist_ok=True)
    out_bin = build_dir / "dkb_ps5_shader_prep"
    stub_c = build_dir / "ps5_shader_prep_main.c"
    if (
        not force
        and out_bin.is_file()
        and os.access(out_bin, os.X_OK)
        and stub_c.is_file()
        and stub_c.read_text(encoding="utf-8") == src_text
    ):
        return out_bin

    cc = shutil.which("clang") or shutil.which("gcc")
    cxx = shutil.which("clang++") or shutil.which("g++")
    if not cc or not cxx:
        raise FileNotFoundError("Host C/C++ compiler (clang/clang++ or gcc/g++) is required to build dkb_ps5_shader_prep")

    stub_c.write_text(src_text, encoding="utf-8", newline="\n")
    obj_dir = build_dir / "prep_obj"
    obj_dir.mkdir(parents=True, exist_ok=True)

    c_srcs = [
        stub_c,
        up_runtime / "gfx_shader.c",
        up_runtime / "sha256.c",
        up_runtime / "cfg.c",
        up_runtime / "platform" / "linux.c",
        up_runtime / "platform" / "common.c",
    ]
    cpp_srcs = [up_runtime / "nvn2_lower.cpp"] + sorted(egl_dir.rglob("*.cpp"))

    def _compile_one(item: tuple[Path, bool]) -> str:
        src, is_cpp = item
        tag = hashlib.sha1(str(src).encode("utf-8")).hexdigest()[:12]
        obj = obj_dir / f"{src.stem}_{tag}.o"
        if not force and obj.is_file() and obj.stat().st_mtime >= src.stat().st_mtime:
            return str(obj)
        if is_cpp:
            cmd = [cxx, "-O2", "-std=c++20", "-fno-exceptions", f"-I{up_runtime}", f"-I{egl_dir}", "-c", str(src), "-o", str(obj)]
        else:
            cmd = [cc, "-O2", "-std=gnu11", "-D_GNU_SOURCE", f"-I{up_runtime}", "-c", str(src), "-o", str(obj)]
        subprocess.run(cmd, check=True)
        return str(obj)

    items = [(s, False) for s in c_srcs] + [(s, True) for s in cpp_srcs]
    max_workers = min(len(items), max(2, os.cpu_count() or 4))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        objs = list(pool.map(_compile_one, items))

    subprocess.run([cxx, "-O2", "-o", str(out_bin), *objs, "-lpthread", "-lm", "-ldl"], check=True)
    return out_bin


def _augment_seed_nvn2_with_exefs_and_sead(
    seed_bin: Path,
    romfs_dir: Path,
    exefs_dir: Path | None,
    upstream_root: Path,
    log_cb: Callable[[str], None],
) -> int:
    """Append embedded ExeFS NSO0 shaders and bare sead primitive_drawer NVN2 stages into *seed_bin*."""
    import collections

    tools_dir = str(upstream_root / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    census = _import_upstream("dkb_shader_census")
    sc = _import_upstream("shader_census")
    romfs_idx = _import_upstream("romfs_index")

    extra: dict[bytes, tuple[str, bytes, bytes, str]] = {}
    errs: collections.Counter[str] = collections.Counter()

    # 1. Scan decompressed ExeFS NSO0 modules (main, sdk) for embedded BNSH/NDSR shaders.
    if exefs_dir is not None and exefs_dir.is_dir():
        for mod_name in ("main", "sdk"):
            mod_path = exefs_dir / mod_name
            if not mod_path.is_file():
                continue
            try:
                blob = sc.nso_image(mod_path)
                census.walk(blob, f"exefs/{mod_name}", extra, errs)
            except Exception as exc:
                log_cb(f"[shaders] note: skipping exefs/{mod_name} scan ({exc})")

    # 2. Extract bare sead primitive_drawer_nvn2_shader.bin (2 stages: VS + FS) from packed romfs.bin.
    index_json = romfs_dir / "index.json"
    if index_json.is_file():
        try:
            index = json.loads(index_json.read_text(encoding="utf-8"))
            for row in index.get("files", []):
                if row.get("path") == "Lib/sead/primitive_renderer/primitive_drawer_nvn2_shader.bin":
                    with romfs_idx.open_image(romfs_dir, index) as stream:
                        stream.seek(row["offset"])
                        raw = stream.read(row["size"])
                    if len(raw) >= 16:
                        vs_ctl, fs_ctl, vs_code, fs_code = struct.unpack_from("<4I", raw, 0)
                        for st_name, ctl_off, code_off in (("vs", vs_ctl, vs_code), ("ps", fs_ctl, fs_code)):
                            if ctl_off + 0x48 <= len(raw) and raw[ctl_off : ctl_off + 8] == census.CONTROL_MAGIC:
                                ctl_sz, code_len = census.stage_sizes(raw[ctl_off : ctl_off + 0xD8])
                                if ctl_off + ctl_sz <= len(raw) and code_off + code_len <= len(raw):
                                    ctl = raw[ctl_off : ctl_off + ctl_sz]
                                    code = raw[code_off : code_off + code_len]
                                    extra.setdefault(
                                        hashlib.md5(ctl + code).digest(),
                                        (st_name, ctl, code, "sead/primitive_drawer"),
                                    )
                    break
        except Exception as exc:
            log_cb(f"[shaders] note: skipping sead primitive_drawer scan ({exc})")

    if not extra:
        return 0

    existing = bytearray(seed_bin.read_bytes())
    if len(existing) < 12 or existing[:8] != b"DKBN2SD1":
        return 0
    old_count = struct.unpack_from("<I", existing, 8)[0]
    pad4 = lambda b: b + bytes(-len(b) % 4)
    added = 0
    for key in sorted(extra):
        st_name, ctl, code, _ = extra[key]
        st_id = census.STAGE_IDS.get(st_name)
        if st_id is None:
            continue
        existing += struct.pack("<III", st_id, len(ctl), len(code)) + pad4(ctl) + pad4(code)
        added += 1
    if added:
        struct.pack_into("<I", existing, 8, old_count + added)
        seed_bin.write_bytes(existing)
        log_cb(f"[shaders] Augmented seed-nvn2.bin with +{added} ExeFS/sead stages (total={old_count + added})")
    return added


def prepare_offline_ps5_shader_cache(
    romfs_dir: Path,
    out_dir: Path = DEFAULT_SHADER_CACHE_DIR,
    caps: dict[str, Any] | None = None,
    *,
    exefs_dir: Path | None = None,
    xlate_dir: Path | None = None,
    upstream_root: Path | None = None,
    threads: int | None = None,
    procs: int | None = None,
    force: bool = False,
    log_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Generate a complete offline PS5 ``shader-cache.pack`` + ``dkb_xlate.id`` from packed *romfs_dir*."""
    def _log(msg: str) -> None:
        if log_cb is not None:
            log_cb(msg)
        else:
            print(msg, flush=True)

    resolved_caps = caps if caps is not None else load_ps5_caps(DEFAULT_CAPS_PATH)
    resolved_upstream = (upstream_root if upstream_root is not None else _resolve_upstream_root()).resolve()
    resolved_xlate_dir = (xlate_dir if xlate_dir is not None else DEFAULT_XLATE_DIR).resolve()
    target_dir = out_dir.resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    xlate_exe = resolve_xlate_binary(resolved_xlate_dir)
    if not xlate_exe.is_file():
        writable_xlate = target_dir.parent / "xlate"
        _log(f"[shaders] Building host dkb_xlate into {writable_xlate}...")
        rc = run_build_xlate(writable_xlate)
        xlate_exe = resolve_xlate_binary(writable_xlate)
        resolved_xlate_dir = writable_xlate
        if rc != 0 or not xlate_exe.is_file():
            raise RuntimeError(f"Failed to build host dkb_xlate (rc={rc})")

    xlate_id_file = xlate_exe.with_suffix(".id")
    if xlate_id_file.is_file():
        base_id = xlate_id_file.read_text(encoding="ascii").strip().lower()
    else:
        base_id = base_xlate_identity()

    pack_path = target_dir / "shader-cache.pack"
    out_id_path = target_dir / "dkb_xlate.id"
    if (
        not force
        and pack_path.is_file()
        and pack_path.stat().st_size > (1 << 20)
        and out_id_path.is_file()
        and out_id_path.read_text(encoding="ascii").strip().lower() == base_id
    ):
        _log(
            f"[shaders] Reusing existing PS5 shader-cache.pack "
            f"({pack_path.stat().st_size / (1024 * 1024):.1f} MiB, xlate_id={base_id[:16]}...)"
        )
        return write_ps5_shader_id_and_manifest(
            out_dir=target_dir,
            caps=resolved_caps,
            base_xlate_id=base_id,
            xlate_dir=resolved_xlate_dir,
        )

    resolved_romfs = romfs_dir.resolve()
    if not (resolved_romfs / "romfs.bin").is_file() or not (resolved_romfs / "index.json").is_file():
        raise FileNotFoundError(
            f"Expected packed romfs.bin + index.json under {resolved_romfs} for offline shader census"
        )

    seed_work = target_dir.parent / "shaders-nvn2"
    seed_work.mkdir(parents=True, exist_ok=True)
    seed_bin = seed_work / "seed-nvn2.bin"
    if force or not seed_bin.is_file() or seed_bin.stat().st_size < 16:
        census_py = resolved_upstream / "tools" / "dkb_shader_census.py"
        _log(f"[shaders] Scanning NVN2 shaders from {resolved_romfs} -> {seed_bin}...")
        census_env = os.environ.copy()
        census_env["PYTHONDONTWRITEBYTECODE"] = "1"
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(census_py),
                "--romfs",
                str(resolved_romfs),
                "--out",
                str(seed_work),
            ],
            cwd=resolved_upstream,
            env=census_env,
            check=True,
        )
        _augment_seed_nvn2_with_exefs_and_sead(
            seed_bin=seed_bin,
            romfs_dir=resolved_romfs,
            exefs_dir=exefs_dir,
            upstream_root=resolved_upstream,
            log_cb=_log,
        )

    _log("[shaders] Preparing host PS5 shader pre-translator (locked to docs/ps5_vk_caps.json)...")
    prep_bin = build_ps5_shader_prep_tool(
        caps=resolved_caps,
        xlate_dir=resolved_xlate_dir,
        upstream_root=resolved_upstream,
        work_dir=target_dir.parent / "xlate-prep",
        force=force,
    )

    cpu = os.cpu_count() or 8
    t_count = threads if threads and threads > 0 else min(16, max(4, cpu))
    p_count = procs if procs and procs > 0 else min(8, max(2, cpu // 2))

    prep_env = os.environ.copy()
    prep_env.update(ps5_host_caps_env(resolved_caps))
    prep_env["DKB_XLATE"] = str(xlate_exe)
    prep_env["DKB_XLATE_ID"] = base_id
    prep_env["DKB_SHADER_CACHE"] = str(target_dir)

    _log(f"[shaders] Translating NVN2 seed pack ({t_count} threads, {p_count} dkb_xlate workers)...")
    subprocess.run(
        [str(prep_bin), str(seed_work), str(t_count), str(p_count)],
        env=prep_env,
        check=True,
    )

    # Ensure nvn2-origins.bin (if written next to seed) lands in target_dir too.
    seed_origins = seed_work / "nvn2-origins.bin"
    if seed_origins.is_file() and not (target_dir / "nvn2-origins.bin").is_file():
        shutil.copy2(seed_origins, target_dir / "nvn2-origins.bin")

    _log(f"[shaders] Packing TKSPACK1 shader-cache.pack in {target_dir}...")
    return pack_ps5_shader_cache(
        cache_dir=target_dir,
        out_dir=target_dir,
        keep=False,
        caps=resolved_caps,
        base_xlate_id=base_id,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Lock offline shader cache identity and TKSPACK1 packing to verified PS5 Vulkan caps."
    )
    parser.add_argument(
        "--caps",
        type=Path,
        default=DEFAULT_CAPS_PATH,
        help=f"Path to PS5 Vulkan capabilities JSON (default: {DEFAULT_CAPS_PATH}).",
    )
    parser.add_argument(
        "--check-caps",
        action="store_true",
        help="Validate docs/ps5_vk_caps.json, print base & effective PS5 xlate_id, and check dotnet.",
    )
    parser.add_argument(
        "--build-xlate",
        action="store_true",
        help="Build host dkb_xlate via dkb-pc-recomp/tools/build_xlate.py into build/xlate/ (or --xlate-dir).",
    )
    parser.add_argument(
        "--verify-xlate",
        action="store_true",
        help="Probe the built host dkb_xlate binary (--probe-nvn2-c0 and --serve EOF) and verify its .id.",
    )
    parser.add_argument(
        "--write-id",
        action="store_true",
        help="Compute PS5 shader identity locked to docs/ps5_vk_caps.json and write dkb_xlate.id + ps5_shader_manifest.json.",
    )
    parser.add_argument(
        "--write-manifest",
        action="store_true",
        help="Alias for --write-id: write dkb_xlate.id + ps5_shader_manifest.json into build/shader-cache/ (or --out-dir).",
    )
    parser.add_argument(
        "--xlate-dir",
        type=Path,
        default=None,
        help=f"Directory containing host dkb_xlate binary (default: {DEFAULT_XLATE_DIR}).",
    )
    parser.add_argument(
        "--prepare-dir",
        type=Path,
        default=None,
        help="Run dkb-pc-recomp/tools/prepare_shaders.py for this PC build directory with PS5 caps env.",
    )
    parser.add_argument(
        "--romfs",
        type=Path,
        default=None,
        help="Optional RomFS directory passed through to prepare_shaders.py.",
    )
    parser.add_argument(
        "--exefs",
        type=Path,
        default=None,
        help="Optional ExeFS directory passed through to prepare_shaders.py.",
    )
    parser.add_argument(
        "--no-run",
        action="store_true",
        help="Pass --no-run to prepare_shaders.py (emit seed files only).",
    )
    parser.add_argument(
        "--pack-dir",
        type=Path,
        default=None,
        help="Pack a loose shader-cache directory into TKSPACK1 shader-cache.pack + dkb_xlate.id.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory for --write-id/--write-manifest, --pack-dir, or standalone --build-xlate.",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="Keep loose files when packing with --pack-dir.",
    )
    parser.add_argument(
        "--prepare-ps5-romfs",
        type=Path,
        default=None,
        help="Run full offline PS5 NVN2 shader census + host translation + TKSPACK1 pack from packed romfs dir.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force rebuilding host shader prep tool and re-translating shaders.",
    )
    parser.add_argument(
        "--defined-float-minmax",
        action="store_true",
        help="Use upstream --defined-float-minmax patch set when computing identity / building xlate.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        caps = load_ps5_caps(args.caps)
        write_manifest = args.write_id or args.write_manifest
        did_action = False

        if args.check_caps or (
            not args.build_xlate
            and not args.verify_xlate
            and not write_manifest
            and args.prepare_dir is None
            and args.prepare_ps5_romfs is None
            and args.pack_dir is None
        ):
            did_action = True
            base_id = base_xlate_identity(defined_float_minmax=args.defined_float_minmax)
            effective_id = compute_ps5_xlate_id(
                caps,
                base_xlate_id=base_id,
                defined_float_minmax=args.defined_float_minmax,
            )
            summary = {
                "caps_path": str(args.caps),
                "title_id": caps.get("title_id", "PPSA99200"),
                "gpu": caps.get("gpu", "PlayStation 5 GPU (RADV NAVI21)"),
                "vk_caps": caps["vk_caps"],
                "base_xlate_id": base_id,
                "effective_ps5_xlate_id": effective_id,
                "host_env": ps5_host_caps_env(caps),
                "dotnet": detect_dotnet(),
            }
            print(json.dumps(summary, indent=2))

        xlate_dir = args.xlate_dir
        if xlate_dir is None:
            if args.build_xlate and args.out_dir is not None and not write_manifest and args.pack_dir is None:
                xlate_dir = args.out_dir
            else:
                xlate_dir = DEFAULT_XLATE_DIR

        if args.build_xlate:
            did_action = True
            rc = run_build_xlate(xlate_dir, defined_float_minmax=args.defined_float_minmax)
            if rc != 0:
                return rc

        if write_manifest:
            did_action = True
            cache_out = args.out_dir if args.out_dir is not None else DEFAULT_SHADER_CACHE_DIR
            manifest = write_ps5_shader_id_and_manifest(
                out_dir=cache_out,
                caps=caps,
                xlate_dir=xlate_dir,
                verify_xlate=args.verify_xlate,
                defined_float_minmax=args.defined_float_minmax,
            )
            print(json.dumps(manifest, indent=2))
        elif args.verify_xlate:
            did_action = True
            probe = verify_xlate_binary(
                xlate_dir,
                defined_float_minmax=args.defined_float_minmax,
            )
            print(json.dumps(probe, indent=2))

        if args.prepare_dir is not None:
            did_action = True
            rc = run_prepare_shaders(
                args.prepare_dir,
                caps=caps,
                romfs=args.romfs,
                exefs=args.exefs,
                no_run=args.no_run,
            )
            if rc != 0:
                return rc

        if args.prepare_ps5_romfs is not None:
            did_action = True
            cache_out = args.out_dir if args.out_dir is not None else DEFAULT_SHADER_CACHE_DIR
            manifest = prepare_offline_ps5_shader_cache(
                romfs_dir=args.prepare_ps5_romfs,
                out_dir=cache_out,
                caps=caps,
                exefs_dir=args.exefs,
                xlate_dir=xlate_dir,
                force=args.force,
            )
            print(json.dumps(manifest, indent=2))

        if args.pack_dir is not None:
            did_action = True
            manifest = pack_ps5_shader_cache(
                cache_dir=args.pack_dir,
                out_dir=args.out_dir,
                keep=args.keep,
                caps=caps,
                defined_float_minmax=args.defined_float_minmax,
            )
            print(json.dumps(manifest, indent=2))

        return 0 if did_action else 1
    except (FileNotFoundError, PermissionError, ValueError, RuntimeError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
