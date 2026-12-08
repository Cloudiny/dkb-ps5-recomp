#!/usr/bin/env python3
"""Empirical audit of dkb-pc-recomp contracts against PS5 RADV libvulkan_radeon.ps5.a."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RADEON_A = (
    PROJECT_ROOT / "third_party" / "ps5-sdk" / "kit" / "lib" / "libvulkan_radeon.ps5.a"
)
DEFAULT_LLVM_NM = PROJECT_ROOT / "third_party" / "ps5-sdk" / "tools" / "bin" / "llvm-nm"
DEFAULT_MD_OUT = PROJECT_ROOT / "docs" / "PORT_INVENTORY.md"
DEFAULT_JSON_OUT = PROJECT_ROOT / "docs" / "port_inventory.json"

MACRO_TO_VK_EXT: dict[str, str] = {
    "VK_KHR_SWAPCHAIN_EXTENSION_NAME": "VK_KHR_swapchain",
    "VK_KHR_PUSH_DESCRIPTOR_EXTENSION_NAME": "VK_KHR_push_descriptor",
    "VK_EXT_DEPTH_CLIP_CONTROL_EXTENSION_NAME": "VK_EXT_depth_clip_control",
    "VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME": "VK_EXT_external_memory_host",
}

KEY_OPTIONAL_EXTS: tuple[str, ...] = (
    "VK_EXT_mesh_shader",
    "VK_KHR_display",
    "VK_EXT_descriptor_buffer",
    "VK_AMD_buffer_marker",
    "VK_EXT_external_memory_host",
    "VK_EXT_memory_budget",
    "VK_EXT_hdr_metadata",
    "VK_EXT_graphics_pipeline_library",
    "VK_KHR_compute_shader_derivatives",
)

API_GROUP_PREFIXES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "telemetry_child",
        (
            "plat_load_",
            "plat_cpu_load",
            "plat_gpu_load",
            "plat_mem_info",
            "plat_mem_avail",
            "plat_mem_trim",
            "plat_commit_info",
            "plat_mem_walk",
            "plat_mem_resident",
            "plat_vm_stats",
            "plat_self_cpu_ns",
            "plat_op_",
            "plat_child_",
        ),
    ),
    (
        "threads",
        ("plat_thread_", "plat_cpu_", "plat_process_affinity", "plat_yield", "plat_pause"),
    ),
    ("intr", ("plat_intr_",)),
    ("fibers", ("plat_fiber_",)),
    (
        "time",
        (
            "plat_now_",
            "plat_counter",
            "plat_timer_",
            "plat_console_hide",
            "plat_sleep_",
            "plat_wait_",
            "plat_scale",
        ),
    ),
    (
        "sync_atomics",
        (
            "plat_mutex_",
            "plat_cond_",
            "plat_rmutex_",
            "plat_once",
            "plat_event_",
            "plat_inc",
            "plat_dec",
            "plat_add",
            "plat_xadd",
            "plat_xchg",
            "plat_cas",
            "plat_or64",
        ),
    ),
    (
        "virtual_mem",
        (
            "plat_mem_reserve",
            "plat_mem_alloc",
            "plat_mem_commit",
            "plat_mem_decommit",
            "plat_mem_protect",
            "plat_mem_state",
            "plat_mem_written",
            "plat_mem_prewrite",
            "plat_mem_seal",
            "plat_mem_access_hook",
            "plat_mem_fault_",
            "plat_mem_lazy",
            "plat_mem_probe_hooks",
            "plat_mem_read",
            "plat_mem_readable",
            "plat_aligned_",
            "plat_crash_",
            "plat_reexec",
        ),
    ),
    (
        "process_random",
        (
            "plat_exit",
            "plat_setenv",
            "plat_process_",
            "plat_unix_",
            "plat_local",
            "plat_gmtime",
            "plat_tz_",
            "plat_run_self",
            "plat_random",
        ),
    ),
    (
        "files_fs",
        (
            "plat_file_",
            "plat_dir_",
            "plat_full_path",
            "plat_append_",
            "plat_fs_",
            "plat_fseek64",
            "plat_ftell64",
            "plat_temp_dir",
            "plat_exe_",
            "plat_module_of",
            "plat_last_sep",
            "plat_getenv",
            "plat_ui_language",
            "plat_user_locale",
            "plat_font_path",
            "plat_os_version",
            "plat_firmware_ids",
            "plat_stderr_path",
            "plat_clipboard_set",
            "plat_open_folder",
            "plat_lib_",
        ),
    ),
)


def _display_path(path: Path) -> str:
    """Format *path* relative to PROJECT_ROOT (or ../dkb-pc-recomp) without symlink deref."""
    abs_path = Path(os.path.abspath(path))
    abs_root = Path(os.path.abspath(PROJECT_ROOT))
    try:
        return abs_path.relative_to(abs_root).as_posix()
    except ValueError:
        pass
    try:
        rel_parent = abs_path.relative_to(abs_root.parent)
        if rel_parent.parts and rel_parent.parts[0] == "dkb-pc-recomp":
            return f"../{rel_parent.as_posix()}"
    except ValueError:
        pass
    return str(path)


def resolve_upstream_root(explicit: Path | None) -> Path:
    """Resolve upstream dkb-pc-recomp from CLI arg, DKB_UPSTREAM_SRC, third_party/, or ../dkb-pc-recomp."""
    if explicit is not None:
        return explicit.expanduser().resolve()
    env_val = os.environ.get("DKB_UPSTREAM_SRC", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    vendored = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
    if vendored.is_dir():
        return vendored.resolve()
    return (PROJECT_ROOT.parent / "dkb-pc-recomp").resolve()


def parse_required_vk_extensions(vk_device_text: str) -> list[str]:
    """Extract required Vulkan device extension names from k_required_ext[] in runtime/vk_device.c."""
    match = re.search(
        r"k_required_ext\s*\[\s*\]\s*=\s*\{([^}]*)\}",
        vk_device_text,
        re.DOTALL,
    )
    if not match:
        raise ValueError("Could not locate k_required_ext[] in runtime/vk_device.c")
    body = match.group(1)
    tokens = re.findall(r'"([^"]+)"|\b(VK_[A-Z0-9_]+_EXTENSION_NAME)\b', body)
    result: list[str] = []
    for literal, macro in tokens:
        if literal:
            result.append(literal)
        elif macro:
            result.append(MACRO_TO_VK_EXT.get(macro, macro))
    return result


def probe_archive_extensions(archive_path: Path, candidates: list[str]) -> dict[str, bool]:
    """Check whether each NUL-terminated Vulkan extension string appears in *archive_path*."""
    if not archive_path.is_file():
        raise FileNotFoundError(f"RADV archive not found: {archive_path}")
    blob = archive_path.read_bytes()
    return {name: ((name.encode("ascii") + b"\x00") in blob) for name in candidates}


def check_icd_symbol(archive_path: Path, llvm_nm: Path | None) -> bool:
    """Verify vk_icdGetInstanceProcAddr is exported by *archive_path* via llvm-nm or byte scan."""
    if not archive_path.is_file():
        raise FileNotFoundError(f"RADV archive not found: {archive_path}")
    if llvm_nm is not None and llvm_nm.is_file():
        res = subprocess.run(
            [str(llvm_nm), "--defined-only", "-g", str(archive_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return bool(
                re.search(r"\bvk_icdGetInstanceProcAddr\b", res.stdout)
            )
    return b"vk_icdGetInstanceProcAddr" in archive_path.read_bytes()


def catalog_platform_apis(platform_h_text: str) -> dict[str, list[str]]:
    """Catalog and group all plat_* function declarations/definitions in platform.h."""
    found = sorted(set(re.findall(r"\b(plat_[a-z0-9_]+)\s*\(", platform_h_text)))
    grouped: dict[str, list[str]] = {group: [] for group, _ in API_GROUP_PREFIXES}
    grouped["other"] = []
    for sym in found:
        placed = False
        for group, prefixes in API_GROUP_PREFIXES:
            if any(sym.startswith(pref) for pref in prefixes):
                grouped[group].append(sym)
                placed = True
                break
        if not placed:
            grouped["other"].append(sym)
    if not grouped["other"]:
        grouped.pop("other")
    return grouped


def audit_upstream(
    upstream_root: Path,
    radeon_archive: Path,
    llvm_nm: Path | None = None,
) -> dict:
    """Run empirical contract audit of upstream dkb-pc-recomp against PS5 RADV."""
    vk_device_path = upstream_root / "runtime" / "vk_device.c"
    platform_h_path = upstream_root / "runtime" / "platform" / "platform.h"
    if not vk_device_path.is_file() or not platform_h_path.is_file():
        raise FileNotFoundError(f"Expected runtime files missing under {upstream_root}")

    required_list = parse_required_vk_extensions(vk_device_path.read_text(encoding="utf-8"))
    combined_candidates = list(dict.fromkeys([*required_list, *KEY_OPTIONAL_EXTS]))
    probed = probe_archive_extensions(radeon_archive, combined_candidates)
    required_map = {ext: probed[ext] for ext in required_list}
    optional_map = {ext: probed[ext] for ext in KEY_OPTIONAL_EXTS}
    platform_groups = catalog_platform_apis(platform_h_path.read_text(encoding="utf-8"))

    return {
        "upstream_root": _display_path(upstream_root),
        "radeon_archive": _display_path(radeon_archive),
        "has_vk_icdGetInstanceProcAddr": check_icd_symbol(radeon_archive, llvm_nm),
        "required_extensions": required_map,
        "required_ext_missing": [ext for ext, ok in required_map.items() if not ok],
        "optional_extensions": optional_map,
        "platform_api_count": sum(len(v) for v in platform_groups.values()),
        "platform_apis": platform_groups,
    }


def write_inventory(report: dict, md_path: Path, json_path: Path) -> None:
    """Write human-readable Markdown and machine-readable JSON audit inventories."""
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# Inventario Empírico del Port `dkb-pc-recomp` → PS5",
        "",
        f"- **Upstream:** `{report['upstream_root']}`",
        f"- **Archivo RADV:** `{report['radeon_archive']}`",
        f"- **`vk_icdGetInstanceProcAddr` exportado:** `{report['has_vk_icdGetInstanceProcAddr']}`",
        f"- **Total APIs `plat_*` catalogadas:** `{report['platform_api_count']}`",
        "",
        "## Extensiones Vulkan Obligatorias (`runtime/vk_device.c:k_required_ext[]`)",
        "",
        "| Extensión | Presente en `libvulkan_radeon.ps5.a` |",
        "|---|---|",
    ]
    for ext, present in report["required_extensions"].items():
        lines.append(f"| `{ext}` | {'OK' if present else 'MISSING'} |")

    lines.extend(
        [
            "",
            "## Extensiones Clave Opcionales y Diagnóstico RADV",
            "",
            "| Extensión | Presente en `libvulkan_radeon.ps5.a` |",
            "|---|---|",
        ]
    )
    for ext, present in report["optional_extensions"].items():
        lines.append(f"| `{ext}` | {'OK' if present else 'no-detectada'} |")

    lines.extend(["", "## Catálogo de Grupos `runtime/platform/platform.h`", ""])
    for group, syms in report["platform_apis"].items():
        lines.append(f"### `{group}` ({len(syms)})")
        lines.append("")
        lines.append(", ".join(f"`{s}`" for s in syms))
        lines.append("")

    md_path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit dkb-pc-recomp against PS5 RADV SDK"
    )
    parser.add_argument("--upstream", type=Path, default=None)
    parser.add_argument("--radeon-a", type=Path, default=DEFAULT_RADEON_A)
    parser.add_argument("--llvm-nm", type=Path, default=DEFAULT_LLVM_NM)
    parser.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT)
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT)
    args = parser.parse_args(argv)

    upstream = resolve_upstream_root(args.upstream)
    report = audit_upstream(upstream, args.radeon_a, args.llvm_nm)
    write_inventory(report, args.md_out, args.json_out)
    print(f"[ok] Wrote {args.md_out} and {args.json_out}")
    if report["required_ext_missing"]:
        print(
            f"[warn] Missing required extension strings in archive: {report['required_ext_missing']}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
