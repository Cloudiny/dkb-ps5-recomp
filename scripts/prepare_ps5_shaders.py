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
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_upstream_root() -> Path:
    env_upstream = os.environ.get("DKB_UPSTREAM_SRC", "").strip()
    if env_upstream:
        return Path(env_upstream).expanduser().resolve()
    vendored = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
    if vendored.is_dir():
        return vendored
    return PROJECT_ROOT.parent / "dkb-pc-recomp"


UPSTREAM_ROOT = _resolve_upstream_root()
UPSTREAM_TOOLS = UPSTREAM_ROOT / "tools"
DEFAULT_CAPS_PATH = PROJECT_ROOT / "docs" / "ps5_vk_caps.json"
XLATE_EXE_NAME = "dkb_xlate.exe" if os.name == "nt" else "dkb_xlate"
BUNDLED_XLATE_DIR = PROJECT_ROOT / "kit_bundle" / "xlate"
DEFAULT_XLATE_DIR = (
    BUNDLED_XLATE_DIR
    if (BUNDLED_XLATE_DIR / XLATE_EXE_NAME).is_file()
    else PROJECT_ROOT / "build" / "xlate"
)
DEFAULT_SHADER_CACHE_DIR = PROJECT_ROOT / "build" / "shader-cache"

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


def _upstream_python_env(
    tools_dir: Path,
    base_env: dict[str, str] | None = None,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build subprocess env so upstream scripts import sibling tools under PYTHONSAFEPATH=1."""
    env = dict(base_env if base_env is not None else os.environ)
    env.pop("PYTHONSAFEPATH", None)
    tools_str = str(tools_dir.resolve())
    existing = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
    if tools_str not in existing:
        existing.insert(0, tools_str)
    env["PYTHONPATH"] = os.pathsep.join(existing)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if extra:
        env.update(extra)
    return env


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


SPIRV_MAGIC = 0x07230203


def validate_spirv_module(blob: bytes) -> None:
    """Validate SPIR-V header, instruction boundaries, entry point, and function balance."""
    total_len = len(blob)
    if total_len < 20 or total_len % 4 != 0:
        raise ValueError(f"Invalid SPIR-V byte length: {total_len}")
    magic, _version, _gen, _bound, _schema = struct.unpack_from("<5I", blob, 0)
    if magic != SPIRV_MAGIC:
        raise ValueError(f"Invalid SPIR-V magic: 0x{magic:08x}")

    offset = 20
    has_entry_point = False
    in_function = False
    while offset < total_len:
        word, = struct.unpack_from("<I", blob, offset)
        word_count = word >> 16
        opcode = word & 0xFFFF
        if word_count < 1 or offset + word_count * 4 > total_len:
            raise ValueError(
                f"Truncated or invalid SPIR-V instruction at byte {offset}: "
                f"word_count={word_count}, len={total_len}"
            )
        if opcode == 15:  # OpEntryPoint
            has_entry_point = True
        elif opcode == 54:  # OpFunction
            if in_function:
                raise ValueError(f"Nested OpFunction at byte {offset}")
            in_function = True
        elif opcode == 56:  # OpFunctionEnd
            if not in_function:
                raise ValueError(f"Unmatched OpFunctionEnd at byte {offset}")
            in_function = False
        offset += word_count * 4

    if offset != total_len:
        raise ValueError(f"SPIR-V instruction stream did not end at EOF ({offset} != {total_len})")
    if not has_entry_point:
        raise ValueError("SPIR-V module missing OpEntryPoint")
    if in_function:
        raise ValueError("SPIR-V module has unclosed OpFunction")


def _validate_pack_spvs(pack_path: Path) -> None:
    """Verify TKSPACK1 structure and run validate_spirv_module() on every .spv entry."""
    with open(pack_path, "rb") as fh:
        size = os.fstat(fh.fileno()).st_size
        head = fh.read(16)
        if len(head) != 16 or head[:8] != b"TKSPACK1":
            raise ValueError(f"{pack_path}: invalid TKSPACK1 header")
        count, _reserved = struct.unpack_from("<II", head, 8)
        raw_index = fh.read(48 * count)
        if len(raw_index) != 48 * count:
            raise ValueError(f"{pack_path}: truncated TKSPACK1 index")
        for i in range(count):
            name_bytes, kind, length, offset = struct.unpack_from("<32sIIQ", raw_index, 48 * i)
            if offset + length > size:
                raise ValueError(f"{pack_path}: entry {i} out of bounds")
            if kind == 1:
                fh.seek(offset)
                blob = fh.read(length)
                if len(blob) != length:
                    raise ValueError(f"{pack_path}: truncated .spv entry {name_bytes.hex()}")
                try:
                    validate_spirv_module(blob)
                except ValueError as exc:
                    raise ValueError(f"{pack_path} ({name_bytes.hex()}.spv): {exc}") from exc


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
        "ps5_shader_prep_version": _PS5_SHADER_PREP_VERSION,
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

    for spv_path in sorted(resolved_cache.glob("*.spv")):
        if spv_path.is_file():
            try:
                validate_spirv_module(spv_path.read_bytes())
            except ValueError as exc:
                raise ValueError(f"{spv_path}: {exc}") from exc

    packed_count, folded_new, skipped_count, pack_size = pack_shader_cache.pack(
        resolved_cache,
        keep=keep,
    )
    src_pack = resolved_cache / pack_shader_cache.PACK
    target_dir = out_dir.resolve() if out_dir is not None else resolved_cache
    target_dir.mkdir(parents=True, exist_ok=True)

    dst_pack = target_dir / pack_shader_cache.PACK
    if src_pack.is_file():
        _validate_pack_spvs(src_pack)
        if dst_pack != src_pack:
            fd, tmp_name = tempfile.mkstemp(
                dir=target_dir,
                prefix=f".{dst_pack.name}.",
                suffix=".tmp",
            )
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as dst_fh, open(src_pack, "rb") as src_fh:
                    shutil.copyfileobj(src_fh, dst_fh, length=1 << 20)
                    dst_fh.flush()
                    os.fsync(dst_fh.fileno())
                os.replace(tmp_path, dst_pack)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise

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
    res = subprocess.run(cmd, cwd=UPSTREAM_ROOT, env=_upstream_python_env(UPSTREAM_TOOLS), check=False)
    return res.returncode


def run_prepare_shaders(
    build_dir: Path,
    caps: dict[str, Any],
    romfs: Path | None = None,
    exefs: Path | None = None,
    no_run: bool = False,
) -> int:
    """Invoke upstream dkb-pc-recomp/tools/prepare_shaders.py with PS5 caps environment."""
    env = _upstream_python_env(UPSTREAM_TOOLS, extra=ps5_host_caps_env(caps))
    cmd = [sys.executable, "-B", str(UPSTREAM_TOOLS / "prepare_shaders.py"), str(build_dir.resolve())]
    if romfs is not None:
        cmd.extend(["--romfs", str(romfs.resolve())])
    if exefs is not None:
        cmd.extend(["--exefs", str(exefs.resolve())])
    if no_run:
        cmd.append("--no-run")
    res = subprocess.run(cmd, cwd=UPSTREAM_ROOT, env=env, check=False)
    return res.returncode


_PS5_SHADER_PREP_VERSION = 2

_PS5_SHADER_PREP_MAIN_TEMPLATE = r"""/* Host offline NVN2 shader translator locked to docs/ps5_vk_caps.json.
 * Generated by scripts/prepare_ps5_shaders.py; do not edit manually. */
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "gfx.h"
#include "nvn_geometry_control.h"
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
int SDL_SetClipboardText(const char *text) { (void)text; return 0; }

typedef struct {
    const uint8_t *ctl;
    uint32_t mask;
} GsDoneKey;

static int gs_seen_add(GsDoneKey **arr, size_t *n, size_t *cap, const uint8_t *ctl, uint32_t mask) {
    for (size_t i = 0; i < *n; i++) {
        if ((*arr)[i].ctl == ctl && (*arr)[i].mask == mask) return 0;
    }
    if (*n == *cap) {
        size_t next = *cap ? (*cap * 2) : 64;
        GsDoneKey *grown = realloc(*arr, next * sizeof *grown);
        if (!grown) return 0;
        *arr = grown;
        *cap = next;
    }
    (*arr)[(*n)++] = (GsDoneKey){ ctl, mask };
    return 1;
}

static int prepare_nvn2_gs(const char *dir) {
    char gs_path[1024];
    snprintf(gs_path, sizeof gs_path, "%s/seed-nvn2-gs.bin", dir);
    FILE *f = fopen(gs_path, "rb");
    if (!f) return 0;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (sz < 12) { fclose(f); return 0; }
    uint8_t *buf = malloc((size_t)sz);
    if (!buf || fread(buf, 1, (size_t)sz, f) != (size_t)sz || memcmp(buf, "DKBGS001", 8) != 0) {
        fclose(f);
        free(buf);
        return 0;
    }
    fclose(f);

    uint32_t count = 0;
    memcpy(&count, buf + 8, 4);
    const uint8_t *at = buf + 12;
    const uint8_t *end = buf + sz;

    GsDoneKey *done = NULL;
    size_t done_n = 0, done_cap = 0;
    uint32_t ok_cnt = 0, fail_cnt = 0, unlowered_cnt = 0;

    for (uint32_t i = 0; i < count; i++) {
        if ((size_t)(end - at) < 24) break;
        uint32_t lens[6];
        memcpy(lens, at, 24);
        at += 24;
        const uint8_t *blobs[6];
        int oob = 0;
        for (int b = 0; b < 6; b++) {
            size_t padded = ((size_t)lens[b] + 3u) & ~(size_t)3u;
            if ((size_t)(end - at) < padded) { oob = 1; break; }
            blobs[b] = lens[b] ? at : NULL;
            at += padded;
        }
        if (oob || !blobs[0] || !blobs[1]) break;

        const uint8_t *gnctl = NULL, *gncode = NULL;
        if (!nvn2_lower(blobs[0], blobs[1], &gnctl, &gncode)) {
            unlowered_cnt++;
            continue;
        }
        uint32_t glength = 0;
        memcpy(&glength, gnctl + 0x704, 4);

        uint32_t masks[4];
        size_t nmasks = 0;
        masks[nmasks++] = 0u; /* depth-only pass (fs_in == 0) */

        if (blobs[2] && blobs[3]) {
            const uint8_t *vnctl = NULL, *vncode = NULL;
            if (nvn2_lower(blobs[2], blobs[3], &vnctl, &vncode)) {
                uint32_t vlength = 0;
                memcpy(&vlength, vnctl + 0x704, 4);
                GfxShaderAnswers va;
                memset(&va, 0, sizeof va);
                memset(va.tex_type, GFX_TEX_2D, sizeof va.tex_type);
                const GfxShader *s_vs = gfx_shader_get(GFX_STAGE_VS, vnctl, vncode, vlength, NULL, &va);
                GfxShaderIo io[32];
                uint32_t vs_out = s_vs ? gfx_shader_outputs(s_vs, io) : 0u;
                if (blobs[4] && blobs[5]) {
                    const uint8_t *pnctl = NULL, *pncode = NULL;
                    if (nvn2_lower(blobs[4], blobs[5], &pnctl, &pncode)) {
                        uint32_t plength = 0;
                        memcpy(&plength, pnctl + 0x704, 4);
                        GfxShaderAnswers pa;
                        memset(&pa, 0, sizeof pa);
                        memset(pa.tex_type, GFX_TEX_2D, sizeof pa.tex_type);
                        const GfxShader *s_ps = gfx_shader_get(GFX_STAGE_FS, pnctl, pncode, plength, NULL, &pa);
                        uint32_t fs_in = s_ps ? gfx_shader_inputs(s_ps, io) : 0u;
                        uint32_t m = vs_out & fs_in;
                        if (m != 0u) masks[nmasks++] = m;
                    }
                }
                if (vs_out != 0u) {
                    int dup = 0;
                    for (size_t k = 0; k < nmasks; k++) if (masks[k] == vs_out) dup = 1;
                    if (!dup && nmasks < 4) masks[nmasks++] = vs_out;
                }
            }
        }

        for (size_t mi = 0; mi < nmasks; mi++) {
            uint32_t mask = masks[mi];
            if (!gs_seen_add(&done, &done_n, &done_cap, gnctl, mask)) continue;

            uint32_t skip[8];
            skip[0] = 0x0fffffffu;
            for (unsigned k = 1; k < 8; k++) skip[k] = UINT32_MAX;
            for (unsigned l = 0; l < 32; l++) {
                if ((mask >> l) & 1u) skip[1 + l / 8] &= ~(15u << ((l % 8) * 4));
            }
            uint8_t copy[0x880];
            memcpy(copy, gnctl, sizeof copy);
            if (nvn_geometry_control_pack_lowered(copy, sizeof copy, gncode, glength, skip)) {
                GfxShaderAnswers ga;
                memset(&ga, 0, sizeof ga);
                memset(ga.tex_type, GFX_TEX_2D, sizeof ga.tex_type);
                ga.geometry_input = GFX_GEOMETRY_TRIANGLES;
                if (gfx_shader_get(GFX_STAGE_GS, copy, gncode, glength, NULL, &ga)) ok_cnt++;
                else fail_cnt++;
            } else if (mask == 0u) {
                /* Non-passthrough native GS: pre-translate for triangles/points/lines inputs. */
                static const uint8_t inputs[3] = {
                    GFX_GEOMETRY_TRIANGLES, GFX_GEOMETRY_POINTS, GFX_GEOMETRY_LINES
                };
                for (int gi = 0; gi < 3; gi++) {
                    GfxShaderAnswers ga;
                    memset(&ga, 0, sizeof ga);
                    memset(ga.tex_type, GFX_TEX_2D, sizeof ga.tex_type);
                    ga.geometry_input = inputs[gi];
                    if (gfx_shader_get(GFX_STAGE_GS, gnctl, gncode, glength, NULL, &ga)) ok_cnt++;
                    else fail_cnt++;
                }
            }
        }
    }

    rt_log("gfx_shader: prepared NVN 2 GS pack (%u records, %zu unique variants): %u ok, %u failed, %u unlowered",
           count, done_n, ok_cnt, fail_cnt, unlowered_cnt);
    free(done);
    free(buf);
    return 0;
}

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

    int rc = gfx_shader_prepare_seed(dir, threads, procs);
    if (rc != 0) return rc;
    return prepare_nvn2_gs(dir);
}
"""


MIN_HOST_CLANG_MAJOR = 19


def _clang_major(compiler: str) -> int | None:
    """Return the major version of a clang driver, or None if it is not clang (e.g. gcc) or cannot run."""
    try:
        out = subprocess.run([compiler, "--version"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"clang version (\d+)", out)
    return int(match.group(1)) if match else None


def _sdk_host_clang() -> Path | None:
    """The PS5 SDK's bundled clang (a full LLVM driver that also targets the Linux host)."""
    env_sdk = os.environ.get("DKB_PS5_SDK_SRC", "").strip()
    roots = [Path(env_sdk).expanduser()] if env_sdk else []
    roots.append(PROJECT_ROOT / "third_party" / "ps5-sdk")
    for root in roots:
        cand = root / "tools" / "bin" / "clang"
        if cand.is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def select_host_clang() -> tuple[list[str], list[str]]:
    """Pick host C and C++ compiler commands able to build dkb_ps5_shader_prep.

    The upstream runtime needs clang >= 19 (``__builtin_bitreverse*``, clang vector semantics): gcc
    cannot compile it, so it is never used. Order: versioned ``clang-N``/``clang++-N`` on PATH, plain
    ``clang``/``clang++`` when recent enough, then the PS5 SDK's bundled clang (driven as C++ with
    ``--driver-mode=g++``), so hosts without a system clang still build.
    """
    for major in (21, 20, 19):
        cc, cxx = shutil.which(f"clang-{major}"), shutil.which(f"clang++-{major}")
        if cc and cxx:
            return [cc], [cxx]
    cc, cxx = shutil.which("clang"), shutil.which("clang++")
    if cc and cxx and (_clang_major(cc) or 0) >= MIN_HOST_CLANG_MAJOR:
        return [cc], [cxx]
    sdk_clang = _sdk_host_clang()
    if sdk_clang is not None and (_clang_major(str(sdk_clang)) or 0) >= MIN_HOST_CLANG_MAJOR:
        return [str(sdk_clang)], [str(sdk_clang), "--driver-mode=g++"]
    raise FileNotFoundError(
        f"Host clang >= {MIN_HOST_CLANG_MAJOR} (and clang++) is required to build dkb_ps5_shader_prep; gcc cannot "
        "compile the upstream runtime. Install clang-19 or newer (e.g. `sudo apt install clang-19`) or set "
        "DKB_PS5_SDK_SRC to a ps5-sdk containing tools/bin/clang."
    )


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

    # In AppImage mode, pre-bundled binaries live inside a read-only SquashFS mount.
    # Search both resolved_xlate_dir and DEFAULT_XLATE_DIR / PROJECT_ROOT/build/xlate so a
    # pre-bundled executable dkb_ps5_shader_prep is always reused before falling back to host compile.
    xlate_writable = resolved_xlate_dir.is_dir() and os.access(resolved_xlate_dir, os.W_OK)
    if not force:
        seen_dirs: set[Path] = set()
        for cand_dir in (resolved_xlate_dir, DEFAULT_XLATE_DIR.resolve(), (PROJECT_ROOT / "build" / "xlate").resolve()):
            if cand_dir in seen_dirs:
                continue
            seen_dirs.add(cand_dir)
            cand_bin = cand_dir / "dkb_ps5_shader_prep"
            if cand_bin.is_file() and os.access(cand_bin, os.X_OK):
                cand_writable = cand_dir.is_dir() and os.access(cand_dir, os.W_OK)
                stub_in_dir = cand_dir / "ps5_shader_prep_main.c"
                if not cand_writable or (
                    stub_in_dir.is_file() and stub_in_dir.read_text(encoding="utf-8") == src_text
                ):
                    return cand_bin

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

    cc, cxx = select_host_clang()

    stub_c.write_text(src_text, encoding="utf-8", newline="\n")
    obj_dir = build_dir / "prep_obj"
    obj_dir.mkdir(parents=True, exist_ok=True)
    # Stub SDL3/SDL_clipboard.h so host dkb_ps5_shader_prep compiles cleanly without system SDL3 dev headers.
    prep_inc = build_dir / "prep_inc"
    sdl3_inc = prep_inc / "SDL3"
    sdl3_inc.mkdir(parents=True, exist_ok=True)
    (sdl3_inc / "SDL_clipboard.h").write_text(
        "#pragma once\nint SDL_SetClipboardText(const char *text);\n",
        encoding="utf-8",
    )

    c_srcs = [
        stub_c,
        up_runtime / "gfx_shader.c",
        up_runtime / "spirv_out_components.c",
        up_runtime / "spirv_gs_fallback.c",
        up_runtime / "spirv_instance_c4.c",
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
            cmd = [*cxx, "-O2", "-std=c++20", "-fno-exceptions", f"-I{up_runtime}", f"-I{egl_dir}", "-c", str(src), "-o", str(obj)]
        else:
            cmd = [*cc, "-O2", "-std=gnu11", "-D_GNU_SOURCE", f"-I{up_runtime}", f"-I{prep_inc}", "-c", str(src), "-o", str(obj)]
        subprocess.run(cmd, check=True)
        return str(obj)

    items = [(s, False) for s in c_srcs] + [(s, True) for s in cpp_srcs]
    max_workers = min(len(items), max(2, os.cpu_count() or 4))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        objs = list(pool.map(_compile_one, items))

    subprocess.run([*cxx, "-O2", "-o", str(out_bin), *objs, "-lpthread", "-lm", "-ldl"], check=True)
    return out_bin


def _ps5_stage_of_code(code: bytes) -> str | None:
    """Classify an NVN2 code buffer, preserving raw Ampere compute SASS and GS (type 4)."""
    if len(code) < 4:
        return None
    w0, = struct.unpack_from("<I", code, 0)
    if (w0 & 31) in (1, 2) and ((w0 >> 5) & 31) == 4:
        shader_type = (w0 >> 10) & 15
        if shader_type == 1:
            return "vs"
        if shader_type == 4:
            return "gs"
        if shader_type == 5:
            return "ps"
        if shader_type in (2, 3):  # tessellation
            return None
    return "cs"


def _ps5_sharcb_stages(data: bytes, census: Any):
    """Yield (stage, control, code) for every stage in a BAHS archive.

    Deduplicates on (control_at, code_off) rather than control_at alone because Nintendo
    BAHS archives reuse one control block across multiple shader code variations.
    """
    if data[:4] != b"BAHS" or len(data) < 32:
        return
    start, pool_size, pool = struct.unpack_from("<3I", data, 20)
    if not 32 <= start <= pool or pool + pool_size > len(data):
        return
    controls = set()
    at = start
    while (at := data.find(census.CONTROL_MAGIC, at, pool)) >= 0:
        controls.add(at)
        at += 4
    seen: set[tuple[int, int]] = set()
    for record in range(start, pool - 16, 4):
        code_off, size, offset = struct.unpack_from("<QIi", data, record)
        control_at = record + offset
        pair = (control_at, code_off)
        if control_at not in controls or pair in seen or not 0x40 <= size <= 0x200:
            continue
        control = data[control_at : control_at + size]
        if len(control) < 0x48:
            continue
        ctl_size, length = census.stage_sizes(control)
        if ctl_size > len(control) or not length or pool + code_off + length > pool + pool_size:
            continue
        code = data[pool + code_off : pool + code_off + length]
        stage = _ps5_stage_of_code(code)
        if stage:
            seen.add(pair)
            yield stage, control[:ctl_size], code


def _ps5_ndsr_stages(data: bytes, census: Any):
    """Yield (stage, control, code) for every stage in an NDSR archive (dedup by control_at, code_at)."""
    if data[:4] != b"NDSR":
        return
    controls = set()
    at = 0
    while (at := data.find(census.CONTROL_MAGIC, at)) >= 0:
        controls.add(at)
        at += 4
    if not controls:
        return
    seen: set[tuple[int, int]] = set()
    for entry in range(12, min(controls) - 12, 4):
        control_at, _, code_at = struct.unpack_from("<III", data, entry)
        pair = (control_at, code_at)
        if control_at not in controls or pair in seen or control_at + 0x48 > len(data):
            continue
        control = data[control_at : control_at + 0xD8]
        ctl_size, length = census.stage_sizes(control)
        if ctl_size > len(control) or not length or code_at + length > len(data):
            continue
        code = data[code_at : code_at + length]
        stage = _ps5_stage_of_code(code)
        if stage:
            seen.add(pair)
            yield stage, control[:ctl_size], code


def _ps5_bnsh_gs_programs(data: bytes, census: Any):
    """Yield dicts containing 'gs' and optional paired 'vs'/'ps' (control, code) tuples from a BNSH."""
    if data[:4] != b"BNSH" or census.checked(data, 12, 2) != b"\xff\xfe":
        return
    size, = struct.unpack_from("<I", data, 28)
    data = census.checked(data, 0, size)
    count, variations = struct.unpack_from("<IQ", data, 124)
    census.checked(data, variations, count * 64)
    for i in range(count):
        program, = struct.unpack_from("<Q", data, variations + i * 64 + 16)
        census.checked(data, program, 56)
        stages_here: dict[str, tuple[bytes, bytes]] = {}
        for st_name, relative in (("vs", 8), ("gs", 32), ("ps", 40)):
            offset, = struct.unpack_from("<Q", data, program + relative)
            if not offset:
                continue
            control_off, code_off, code_size, control_size = struct.unpack_from(
                "<QQII", census.checked(data, offset + 8, 24)
            )
            control = census.checked(data, control_off, control_size)
            if control[:8] != census.CONTROL_MAGIC:
                continue
            ctl_size, length = census.stage_sizes(control)
            code = census.checked(data, code_off, code_size)
            if ctl_size > len(control) or not length or length > len(code):
                continue
            stages_here[st_name] = (control[:ctl_size], code[:length])
        if "gs" in stages_here:
            yield stages_here


def _read_existing_seed_keys(existing: bytes) -> set[tuple[int, bytes]]:
    """Return {(stage_id, md5(control + code))} already present in a DKBN2SD1 seed buffer."""
    keys: set[tuple[int, bytes]] = set()
    if len(existing) < 12 or existing[:8] != b"DKBN2SD1":
        return keys
    count = struct.unpack_from("<I", existing, 8)[0]
    pos = 12
    end = len(existing)
    for _ in range(count):
        if pos + 12 > end:
            break
        st_id, ctl_len, code_len = struct.unpack_from("<III", existing, pos)
        pos += 12
        ctl_pad = (ctl_len + 3) & ~3
        code_pad = (code_len + 3) & ~3
        if pos + ctl_pad + code_pad > end:
            break
        ctl = existing[pos : pos + ctl_len]
        code = existing[pos + ctl_pad : pos + ctl_pad + code_len]
        keys.add((st_id, hashlib.md5(ctl + code).digest()))
        pos += ctl_pad + code_pad
    return keys


def _augment_seed_nvn2_with_exefs_and_sead(
    seed_bin: Path,
    romfs_dir: Path,
    exefs_dir: Path | None,
    upstream_root: Path,
    log_cb: Callable[[str], None],
) -> int:
    """Augment *seed_bin* with ExeFS, sead, recovered BAHS/NDSR stages, and emit seed-nvn2-gs.bin."""
    import collections

    tools_dir = str(upstream_root / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    census = _import_upstream("dkb_shader_census")
    sc = _import_upstream("shader_census")
    romfs_idx = _import_upstream("romfs_index")

    extra: dict[tuple[str, bytes], tuple[str, bytes, bytes, str]] = {}
    gs_records: dict[bytes, tuple[bytes, bytes, bytes, bytes, bytes, bytes]] = {}
    errs: collections.Counter[str] = collections.Counter()

    def _add_gs_record(
        gs_ctl: bytes,
        gs_code: bytes,
        vs_pair: tuple[bytes, bytes] | None = None,
        ps_pair: tuple[bytes, bytes] | None = None,
    ) -> None:
        vs_ctl, vs_code = vs_pair if vs_pair is not None else (b"", b"")
        ps_ctl, ps_code = ps_pair if ps_pair is not None else (b"", b"")
        rec_key = hashlib.md5(gs_ctl + gs_code + vs_ctl + vs_code + ps_ctl + ps_code).digest()
        gs_records.setdefault(rec_key, (gs_ctl, gs_code, vs_ctl, vs_code, ps_ctl, ps_code))

    def _walk_ps5_recovery(data: bytes, name: str) -> None:
        if data[:4] == census.ZSTD:
            data = census.zstd_decompress(data)
        if data[:4] == b"SARC":
            for member, raw in census.sarc(data).items():
                _walk_ps5_recovery(raw, f"{name}/{member}")
            return
        if data[:4] in (b"BAHS", b"NDSR"):
            it = _ps5_sharcb_stages(data, census) if data[:4] == b"BAHS" else _ps5_ndsr_stages(data, census)
            for st_name, ctl, code in it:
                if st_name == "gs":
                    _add_gs_record(ctl, code)
                elif st_name in census.STAGE_IDS:
                    extra.setdefault((st_name, hashlib.md5(ctl + code).digest()), (st_name, ctl, code, name))
            return
        pos = 0
        while (pos := data.find(census.BNSH, pos)) >= 0:
            size, = struct.unpack_from("<I", census.checked(data, pos + 28, 4))
            try:
                for stages_here in _ps5_bnsh_gs_programs(census.checked(data, pos, size), census):
                    gs_ctl, gs_code = stages_here["gs"]
                    _add_gs_record(gs_ctl, gs_code, stages_here.get("vs"), stages_here.get("ps"))
            except (ValueError, struct.error):
                pass
            pos += max(size, 8)

    # 1. Scan decompressed ExeFS NSO0 modules (main, sdk) for embedded BNSH/BAHS/NDSR shaders.
    if exefs_dir is not None and exefs_dir.is_dir():
        for mod_name in ("main", "sdk"):
            mod_path = exefs_dir / mod_name
            if not mod_path.is_file():
                continue
            try:
                blob = sc.nso_image(mod_path)
                exefs_found: dict[bytes, tuple[str, bytes, bytes, str]] = {}
                census.walk(blob, f"exefs/{mod_name}", exefs_found, errs)
                for digest, (st_name, ctl, code, origin_name) in exefs_found.items():
                    extra.setdefault((st_name, digest), (st_name, ctl, code, origin_name))
                _walk_ps5_recovery(blob, f"exefs/{mod_name}")
            except Exception as exc:
                log_cb(f"[shaders] note: skipping exefs/{mod_name} scan ({exc})")

    # 2. Scan RomFS SHADER_DIRS for:
    #    - bare sead primitive_drawer_nvn2_shader.bin (2 stages: VS + FS),
    #    - BAHS/NDSR stages missed by upstream dkb_shader_census.py (shared control_at + compute SASS),
    #    - BNSH/BAHS geometry shaders (stage=gs) with paired VS/PS for passthrough mask reflection.
    index_json = romfs_dir / "index.json"
    if index_json.is_file():
        try:
            index = json.loads(index_json.read_text(encoding="utf-8"))
            with romfs_idx.open_image(romfs_dir, index) as stream:
                for row in index.get("files", []):
                    rel_path = row.get("path", "")
                    if rel_path == "Lib/sead/primitive_renderer/primitive_drawer_nvn2_shader.bin":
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
                                            (st_name, hashlib.md5(ctl + code).digest()),
                                            (st_name, ctl, code, "sead/primitive_drawer"),
                                        )
                        continue
                    if row["size"] > census.MAX_FILE or not rel_path.startswith(census.SHADER_DIRS):
                        continue
                    stream.seek(row["offset"])
                    raw = stream.read(row["size"])
                    if raw[:4] not in (census.ZSTD, b"SARC", b"FSHA", b"BNSH", b"BAHS", b"NDSR") and census.BNSH not in raw:
                        continue
                    try:
                        _walk_ps5_recovery(raw, rel_path)
                    except Exception:
                        pass
        except Exception as exc:
            log_cb(f"[shaders] note: skipping RomFS PS5 recovery scan ({exc})")

    pad4 = lambda b: b + bytes(-len(b) % 4)
    added = 0
    if seed_bin.is_file() and extra:
        existing = bytearray(seed_bin.read_bytes())
        if len(existing) >= 12 and existing[:8] == b"DKBN2SD1":
            old_count = struct.unpack_from("<I", existing, 8)[0]
            seen_keys = _read_existing_seed_keys(bytes(existing))
            for key in sorted(extra):
                st_name, ctl, code, _ = extra[key]
                st_id = census.STAGE_IDS.get(st_name)
                if st_id is None:
                    continue
                dedup_key = (st_id, hashlib.md5(ctl + code).digest())
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                existing += struct.pack("<III", st_id, len(ctl), len(code)) + pad4(ctl) + pad4(code)
                added += 1
            if added:
                struct.pack_into("<I", existing, 8, old_count + added)
                seed_bin.write_bytes(existing)
                log_cb(
                    f"[shaders] Augmented seed-nvn2.bin with +{added} ExeFS/sead/BAHS/NDSR stages "
                    f"(total={old_count + added})"
                )

    gs_bin = seed_bin.parent / "seed-nvn2-gs.bin"
    if gs_records:
        gs_blob = bytearray(b"DKBGS001" + struct.pack("<I", len(gs_records)))
        for rec_key in sorted(gs_records):
            gs_ctl, gs_code, vs_ctl, vs_code, ps_ctl, ps_code = gs_records[rec_key]
            gs_blob += struct.pack(
                "<6I",
                len(gs_ctl),
                len(gs_code),
                len(vs_ctl),
                len(vs_code),
                len(ps_ctl),
                len(ps_code),
            )
            gs_blob += (
                pad4(gs_ctl)
                + pad4(gs_code)
                + pad4(vs_ctl)
                + pad4(vs_code)
                + pad4(ps_ctl)
                + pad4(ps_code)
            )
        gs_bin.write_bytes(gs_blob)
        log_cb(f"[shaders] Wrote {len(gs_records)} GS program records -> {gs_bin}")
    elif gs_bin.is_file():
        gs_bin.unlink()

    return added + len(gs_records)


def _stage_prepared_list(target_dir: Path) -> None:
    """Copy the translator's variant list next to shader-cache.pack.

    The runtime builds every compute pipeline it names in the background at boot. Without it, each one is built
    while the game waits, the first time it is used.
    """
    src = target_dir.parent / "shaders-nvn2" / "shader-prepared.bin"
    if src.is_file():
        shutil.copy2(src, target_dir / src.name)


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
    manifest_path = target_dir / "ps5_shader_manifest.json"
    recorded_prep_ver = 0
    if manifest_path.is_file():
        try:
            recorded_prep_ver = int(json.loads(manifest_path.read_text(encoding="utf-8")).get("ps5_shader_prep_version", 0))
        except Exception:
            recorded_prep_ver = 0
    if (
        not force
        and pack_path.is_file()
        and pack_path.stat().st_size > (1 << 20)
        and out_id_path.is_file()
        and out_id_path.read_text(encoding="ascii").strip().lower() == base_id
        and recorded_prep_ver >= _PS5_SHADER_PREP_VERSION
    ):
        _stage_prepared_list(target_dir)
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
    gs_bin = seed_work / "seed-nvn2-gs.bin"
    if force or not seed_bin.is_file() or seed_bin.stat().st_size < 16 or not gs_bin.is_file():
        census_py = resolved_upstream / "tools" / "dkb_shader_census.py"
        _log(f"[shaders] Scanning NVN2 shaders from {resolved_romfs} -> {seed_bin}...")
        census_env = _upstream_python_env(resolved_upstream / "tools")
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

    # Stage loose translated shader files in a fast local scratch directory (/tmp or ~/.cache)
    # before folding into TKSPACK1 shader-cache.pack (avoids 1000x NTFS/SMB/WSL2 metadata overhead).
    fast_base: Path | None = None
    for cand_tmp in (Path("/tmp"), Path.home() / ".cache" / "ps5-dkb-builder"):
        try:
            cand_tmp.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(cand_tmp).free >= 4 * (1024**3):
                fast_base = cand_tmp
                break
        except OSError:
            continue

    fast_sc_dir = Path(
        tempfile.mkdtemp(prefix="dkb_ps5_sc_", dir=str(fast_base) if fast_base else None)
    )
    try:
        if pack_path.is_file():
            shutil.copy2(pack_path, fast_sc_dir / "shader-cache.pack")

        prep_env = os.environ.copy()
        prep_env.update(ps5_host_caps_env(resolved_caps))
        prep_env["DKB_XLATE"] = str(xlate_exe)
        prep_env["DKB_XLATE_ID"] = base_id
        prep_env["DKB_SHADER_CACHE"] = str(fast_sc_dir)

        _log(
            f"[shaders] Translating NVN2 seed pack ({t_count} threads, {p_count} dkb_xlate workers, "
            f"scratch={fast_sc_dir})..."
        )
        subprocess.run(
            [str(prep_bin), str(seed_work), str(t_count), str(p_count)],
            env=prep_env,
            check=True,
        )

        # Ensure nvn2-origins.bin (from scratch or next to seed) lands in target_dir too.
        for origin_src in (fast_sc_dir / "nvn2-origins.bin", seed_work / "nvn2-origins.bin"):
            if origin_src.is_file() and not (target_dir / "nvn2-origins.bin").is_file():
                shutil.copy2(origin_src, target_dir / "nvn2-origins.bin")
                break

        _stage_prepared_list(target_dir)

        seed_stage_count = 0
        if seed_bin.is_file() and seed_bin.stat().st_size >= 12:
            with open(seed_bin, "rb") as sf:
                shead = sf.read(12)
            if len(shead) == 12 and shead[:8] == b"DKBN2SD1":
                seed_stage_count = int(struct.unpack_from("<I", shead, 8)[0])

        _log(f"[shaders] Packing TKSPACK1 shader-cache.pack -> {target_dir}...")
        manifest = pack_ps5_shader_cache(
            cache_dir=fast_sc_dir,
            out_dir=target_dir,
            keep=False,
            caps=resolved_caps,
            base_xlate_id=base_id,
        )
        if seed_stage_count > 0 and int(manifest.get("packed_count", 0)) == 0:
            raise RuntimeError(
                f"Offline PS5 shader preparation produced an empty shader-cache.pack "
                f"(packed_count=0) despite {seed_stage_count} stages in {seed_bin}"
            )
        return manifest
    finally:
        shutil.rmtree(fast_sc_dir, ignore_errors=True)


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
