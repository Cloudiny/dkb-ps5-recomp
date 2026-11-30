from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PS5_DIR = PROJECT_ROOT / "ps5"
PS5_INCLUDE_DIR = PS5_DIR / "include"
SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
TOOLS_DIR = SDK_DIR / "tools" / "bin"
CLANG = TOOLS_DIR / "clang"
LLD = TOOLS_DIR / "ld.lld"
LLVM_NM = TOOLS_DIR / "llvm-nm"
DEFAULT_STAGED_DIR = PROJECT_ROOT / "build" / "ps5-headers"

_VENDORED_UPSTREAM = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
UPSTREAM_RUNTIME = (_VENDORED_UPSTREAM if _VENDORED_UPSTREAM.is_dir() else (PROJECT_ROOT.parent / "dkb-pc-recomp")) / "runtime"
PLATFORM_H = UPSTREAM_RUNTIME / "platform" / "platform.h"
COMMON_C = UPSTREAM_RUNTIME / "platform" / "common.c"

SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import setup_ps5_headers  # noqa: E402


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//.*", "", text)
    return text


def _strip_aarch64_blocks(text: str) -> str:
    """Remove #if defined(__aarch64__) ... #endif sections not visible on x86_64-sie-ps5."""
    out_lines: list[str] = []
    skip_depth = 0
    for line in text.splitlines():
        stripped = line.strip()
        if skip_depth > 0:
            if stripped.startswith("#if"):
                skip_depth += 1
            elif stripped.startswith("#endif"):
                skip_depth -= 1
            continue
        if re.match(r"^#\s*if\s+defined\s*\(\s*__aarch64__\s*\)$", stripped):
            skip_depth = 1
            continue
        out_lines.append(line)
    return "\n".join(out_lines)


def parse_required_plat_symbols() -> tuple[set[str], set[str], set[str]]:
    """Return (required_x86_64_plat, common_c_plat, inline_plat) from live upstream contracts."""
    assert PLATFORM_H.is_file(), f"Missing upstream platform.h: {PLATFORM_H}"
    assert COMMON_C.is_file(), f"Missing upstream common.c: {COMMON_C}"

    header_x64 = _strip_comments(_strip_aarch64_blocks(PLATFORM_H.read_text(encoding="utf-8")))
    inline_syms = set(re.findall(r"static\s+inline\b[^;{]*?\b(plat_[a-zA-Z0-9_]+)\s*\(", header_x64))
    all_decls = set(re.findall(r"\b(plat_[a-zA-Z0-9_]+)\s*\(", header_x64))

    common_src = _strip_comments(COMMON_C.read_text(encoding="utf-8"))
    common_syms = set(
        re.findall(
            r"^(?:[a-zA-Z0-9_\s\*]+?)\b(plat_[a-zA-Z0-9_]+)\s*\([^;]*\)\s*\{",
            common_src,
            flags=re.M,
        )
    )

    required = all_decls - inline_syms - common_syms
    return required, common_syms, inline_syms


def _resolve_staged_headers_dir(tmp_path: Path) -> Path:
    if (DEFAULT_STAGED_DIR / "vma" / "vk_mem_alloc.h").is_file():
        return DEFAULT_STAGED_DIR
    out_dir = tmp_path / "ps5-headers"
    setup_ps5_headers.stage_ps5_headers(out_dir)
    return out_dir


def _nm_defined_globals(obj: Path) -> set[str]:
    res = subprocess.run(
        [str(LLVM_NM), "--defined-only", "-g", str(obj)],
        capture_output=True,
        text=True,
        check=True,
    )
    syms: set[str] = set()
    for line in res.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            syms.add(parts[2])
    return syms


def _write_rsp(path: Path, args: list[str]) -> str:
    lines = []
    for arg in args:
        escaped = arg.replace("\\", "/").replace('"', '\\"')
        lines.append(f'"{escaped}"\n')
    path.write_text("".join(lines), encoding="utf-8")
    return f"@{path}"


def test_ps5_platform_full_symbol_coverage_and_clean_link(tmp_path: Path) -> None:
    required_plat, common_expected, _inline = parse_required_plat_symbols()
    assert len(required_plat) >= 140, f"Expected >= 140 required plat_* symbols, got {len(required_plat)}"

    platform_ps5_c = PS5_DIR / "dkb_platform_ps5.c"
    mem_ps5_c = PS5_DIR / "dkb_mem_ps5.c"
    assert platform_ps5_c.is_file(), f"Missing PS5 platform implementation: {platform_ps5_c}"
    assert mem_ps5_c.is_file(), f"Missing PS5 memory implementation: {mem_ps5_c}"

    kit_data = json.loads((KIT_DIR / "kit.json").read_text(encoding="utf-8"))
    place = lambda s: s.replace("{kit}", str(KIT_DIR))
    target_flags = [place(flag) for flag in kit_data["target_flags"]]
    staged_dir = _resolve_staged_headers_dir(tmp_path)

    base_flags = [
        str(CLANG),
        *target_flags,
        "-march=znver2",
        "-ffp-contract=off",
        "-O2",
        "-Wall",
        "-Wextra",
        f"-I{PS5_DIR}",
        f"-I{UPSTREAM_RUNTIME}",
        f"-I{UPSTREAM_RUNTIME / 'platform'}",
        "-isystem",
        str(staged_dir),
        f"-I{PS5_INCLUDE_DIR}",
    ]
    assert "/usr/include" not in base_flags

    objs: dict[str, Path] = {}
    compile_jobs = [
        ("common", COMMON_C, False),
        ("dkb_mem_ps5", mem_ps5_c, True),
        ("dkb_platform_ps5", platform_ps5_c, True),
    ]
    for name, src, werror in compile_jobs:
        if werror:
            assert "GPL-3.0-or-later" in src.read_text(encoding="utf-8"), (
                f"{src.name} missing SPDX GPL-3.0-or-later header"
            )
        obj = tmp_path / f"{name}.o"
        cmd = [*base_flags, *(["-Werror", "-H"] if werror else []), "-c", str(src), "-o", str(obj)]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert res.returncode == 0, (
            f"clang failed for {src} (rc={res.returncode}):\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )
        if werror:
            assert "/usr/include/" not in res.stderr, (
                f"Host /usr/include header leaked while compiling {src.name}:\n{res.stderr}"
            )
        assert obj.is_file() and obj.stat().st_size > 0
        objs[name] = obj

    common_defs = _nm_defined_globals(objs["common"])
    mem_defs = _nm_defined_globals(objs["dkb_mem_ps5"])
    plat_defs = _nm_defined_globals(objs["dkb_platform_ps5"])

    common_plat = {s for s in common_defs if s.startswith("plat_")}
    mem_plat = {s for s in mem_defs if s.startswith("plat_")}
    plat_plat = {s for s in plat_defs if s.startswith("plat_")}

    assert common_expected.issubset(common_plat), (
        f"common.o missing expected common plat_* symbols: {sorted(common_expected - common_plat)}"
    )

    # Zero duplicate plat_* definitions across common.o, dkb_mem_ps5.o, and dkb_platform_ps5.o
    dup_common_mem = sorted(common_plat & mem_plat)
    dup_common_plat = sorted(common_plat & plat_plat)
    dup_mem_plat = sorted(mem_plat & plat_plat)
    assert not dup_common_mem, f"Duplicate plat_* between common.c and dkb_mem_ps5.c: {dup_common_mem}"
    assert not dup_common_plat, f"Duplicate plat_* between common.c and dkb_platform_ps5.c: {dup_common_plat}"
    assert not dup_mem_plat, f"Duplicate plat_* between dkb_mem_ps5.c and dkb_platform_ps5.c: {dup_mem_plat}"

    # 100% coverage of every required plat_* symbol in platform.h
    ps5_plat = mem_plat | plat_plat
    missing_plat = sorted(required_plat - ps5_plat)
    assert not missing_plat, (
        f"Missing {len(missing_plat)}/{len(required_plat)} plat_* symbols: {missing_plat}"
    )

    # Phase 0 arena helpers must remain preserved
    assert "dkb_mem_query_arena" in mem_defs, "dkb_mem_ps5.o missing Phase 0 dkb_mem_query_arena"
    assert "dkb_mem_avail_floor_ok" in mem_defs, "dkb_mem_ps5.o missing Phase 0 dkb_mem_avail_floor_ok"

    # Never redefine __wrap_* symbols already provided by libps5platform.a
    ps5_wraps = sorted(s for s in (mem_defs | plat_defs) if s.startswith("__wrap_"))
    assert not ps5_wraps, f"PS5 modules must not duplicate libps5platform.a wraps: {ps5_wraps}"

    # Compile a probe main() and link a PS5 PIE ELF against exported.txt + libps5platform.a
    probe_c = tmp_path / "plat_link_probe.c"
    probe_c.write_text(
        """
#include "platform/platform.h"
#include "dkb_plat_ps5.h"

int main(void) {
    DkbPs5Arena arena;
    uint64_t avail = 0, swap_free = 0, total = 0;
    int has_swap = 1;
    uint32_t err = 0;
    (void)dkb_mem_query_arena(&arena);
    (void)dkb_mem_avail_floor_ok(&arena);
    (void)plat_mem_avail(&avail, &swap_free, &total, &has_swap);
    (void)plat_now_ns();
    (void)plat_thread_id();
    (void)plat_mem_access_hook(NULL);
    (void)plat_mem_written(0, 4096, NULL, 1, 0);
    (void)plat_child_start("dkb_xlate", "--serve", &err);
    return 0;
}
""",
        encoding="utf-8",
    )
    probe_obj = tmp_path / "plat_link_probe.o"
    probe_res = subprocess.run(
        [*base_flags, "-Werror", "-c", str(probe_c), "-o", str(probe_obj)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe_res.returncode == 0, f"probe compile failed:\n{probe_res.stderr}"

    lk = kit_data["link"]
    sdk_lib = KIT_DIR / "sdk" / "target" / "lib"
    stubs = [str(KIT_DIR / "lib" / "stubs" / n) for n in ("libSceAgc.so", "libSceAgcDriver.so")]
    elf = tmp_path / "plat_probe.elf"

    # Link WITHOUT --gc-sections so every symbol referenced by dkb_platform_ps5.o and dkb_mem_ps5.o is checked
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
        + [
            "--version-script",
            str(KIT_DIR / "link" / "native" / "app-symbols.map"),
            "--exclude-libs=ALL",
            "-e",
            "_start",
            "-o",
            str(elf),
            str(KIT_DIR / "obj" / "app_crt.o"),
            str(probe_obj),
            str(objs["common"]),
            str(objs["dkb_mem_ps5"]),
            str(objs["dkb_platform_ps5"]),
        ]
        + stubs
        + [place(a) for a in lk["inputs"]]
        + ["--as-needed"]
        + sorted(str(sdk_lib / f) for f in os.listdir(sdk_lib) if f.endswith(".so"))
        + ["--hash-style=gnu"]
    )
    rsp_path = tmp_path / "link.rsp"
    link_res = subprocess.run(
        [str(LLD), _write_rsp(rsp_path, link_args)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert link_res.returncode == 0, (
        f"ld.lld failed (rc={link_res.returncode}):\nstdout:\n{link_res.stdout}\nstderr:\n{link_res.stderr}"
    )

    exported = set((KIT_DIR / "link" / "exported.txt").read_text(encoding="utf-8").split())
    nm_undef = subprocess.run(
        [str(LLVM_NM), "-D", "--undefined-only", str(elf)],
        capture_output=True,
        text=True,
        check=True,
    )
    unresolved: list[str] = []
    for line in nm_undef.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "U":
            sym = parts[1].split("@")[0]
            if sym not in exported:
                unresolved.append(sym)
    assert not unresolved, (
        f"Unexported PS5 dynamic imports found (not in exported.txt): {sorted(set(unresolved))}"
    )
