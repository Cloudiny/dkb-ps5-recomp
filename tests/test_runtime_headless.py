from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUILD_SCRIPT = PROJECT_ROOT / "scripts" / "build_runtime_ps5.py"
ARCHIVE_PATH = PROJECT_ROOT / "build" / "libdkbrt_headless_ps5.a"
MANIFEST_PATH = PROJECT_ROOT / "build" / "headless" / "runtime_manifest.json"
PS5_DIR = PROJECT_ROOT / "ps5"
PS5_INCLUDE_DIR = PS5_DIR / "include"
SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
TOOLS_DIR = SDK_DIR / "tools" / "bin"
CLANG = TOOLS_DIR / "clang"
LLD = TOOLS_DIR / "ld.lld"
LLVM_NM = TOOLS_DIR / "llvm-nm"
STAGED_HEADERS_DIR = PROJECT_ROOT / "build" / "ps5-headers"
_VENDORED_UPSTREAM = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
UPSTREAM_RUNTIME = (_VENDORED_UPSTREAM if _VENDORED_UPSTREAM.is_dir() else (PROJECT_ROOT.parent / "dkb-pc-recomp")) / "runtime"


def _write_rsp(path: Path, args: list[str]) -> str:
    lines = []
    for arg in args:
        escaped = arg.replace("\\", "/").replace('"', '\\"')
        lines.append(f'"{escaped}"\n')
    path.write_text("".join(lines), encoding="utf-8")
    return f"@{path}"


def test_build_runtime_ps5_headless_produces_archive_and_manifest() -> None:
    assert BUILD_SCRIPT.is_file(), f"Missing runtime build script: {BUILD_SCRIPT}"

    res = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--mode", "headless"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, (
        f"build_runtime_ps5.py --mode headless failed (rc={res.returncode}):\n"
        f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    )

    assert ARCHIVE_PATH.is_file(), f"Missing headless archive: {ARCHIVE_PATH}"
    archive_size = ARCHIVE_PATH.stat().st_size
    assert archive_size > 100_000, f"Archive too small ({archive_size} bytes): {ARCHIVE_PATH}"

    assert MANIFEST_PATH.is_file(), f"Missing runtime manifest: {MANIFEST_PATH}"
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert manifest["mode"] == "headless"
    assert manifest["failed_count"] == 0, f"Unexpected compile failures: {manifest}"

    compiled = manifest["compiled"]
    assert isinstance(compiled, list) and len(compiled) >= 40, (
        f"Expected at least 40 compiled files, got {len(compiled)}"
    )
    assert all(p.endswith((".c", ".cpp")) for p in compiled), (
        f"Non-C/C++ entries in compiled list: {compiled}"
    )

    compiled_names = {Path(p).name for p in compiled}
    assert "gfx_null.c" in compiled_names
    assert "main.c" in compiled_names
    assert "romfs.c" in compiled_names
    assert "dkb_platform_ps5.c" in compiled_names
    assert "dkb_mem_ps5.c" in compiled_names
    assert "dkb_headless_stubs.c" in compiled_names

    for forbidden in ("vk_backend.c", "gfx_window.c", "input_sdl.c", "linux.c", "win32.c", "aoc_probe.c"):
        assert forbidden not in compiled_names, f"Forbidden headless source compiled: {forbidden}"


def test_headless_archive_links_cleanly_against_ps5_exported_txt(tmp_path: Path) -> None:
    assert ARCHIVE_PATH.is_file(), f"Missing headless archive: {ARCHIVE_PATH}"
    assert CLANG.is_file() and LLD.is_file() and LLVM_NM.is_file()

    ld_text = (PS5_DIR / "ps5-dkb.ld").read_text(encoding="utf-8")
    assert "dkb_ovr" in ld_text and "dkb_obs" in ld_text, (
        "ps5-dkb.ld must KEEP dkb_ovr and dkb_obs sections for HOST_OVERRIDE/HOST_OBSERVER"
    )

    kit_data = json.loads((KIT_DIR / "kit.json").read_text(encoding="utf-8"))
    place = lambda s: s.replace("{kit}", str(KIT_DIR))
    target_flags = [place(f) for f in kit_data["target_flags"]]

    modules_c = tmp_path / "modules.c"
    modules_c.write_text(
        """
#include <stdint.h>
#include "dispatch.h"
#include "host.h"

static void stub_guest_fn(Cpu *c) { (void)c; }
static const uint64_t stub_fn_addrs[] = { 0x7000000000ull };
static const GuestFn stub_fn_ptrs[] = { stub_guest_fn };

const RtLayoutEntry rt_layout[] = {
    {"main", 0x7000000000ull, 0x100000ull},
};
const int rt_layout_count = 1;

int rt_linked_modules(RtModule *out, int max) {
    if (max > 0) {
        out[0] = (RtModule){"main", 0x7000000000ull, 0x100000ull, stub_fn_addrs, stub_fn_ptrs, 1};
        return 1;
    }
    return 0;
}

const RtFileHash rt_exefs_sha256[] = {
    {"main", "0000000000000000000000000000000000000000000000000000000000000000"},
};
const int rt_exefs_sha256_count = 1;

const char rt_default_exefs[] = "/data/dkb-ps5/exefs";
const char rt_default_romfs[] = "/data/dkb-ps5/romfs";
const char rt_default_profile[] = "/data/dkb-ps5/profile";
const int rt_game_version = 0;
const char rt_game_target[] = "dkb100";
const char rt_game_display[] = "1.0.0";
const char rt_port_version[] = "0.1.0-ps5";
""",
        encoding="utf-8",
    )

    modules_o = tmp_path / "modules.o"
    cc_cmd = [
        str(CLANG),
        *target_flags,
        "-march=znver2",
        "-ffp-contract=off",
        "-O2",
        "-ffunction-sections",
        "-fdata-sections",
        "-DDKB_PS5=1",
        f"-I{PS5_DIR}",
        f"-I{PS5_INCLUDE_DIR}",
        f"-I{UPSTREAM_RUNTIME}",
        "-isystem",
        str(STAGED_HEADERS_DIR),
        "-c",
        str(modules_c),
        "-o",
        str(modules_o),
    ]
    cc_res = subprocess.run(cc_cmd, capture_output=True, text=True, check=False)
    assert cc_res.returncode == 0, f"modules.c compile failed:\n{cc_res.stderr}"

    lk = kit_data["link"]
    sdk_lib = KIT_DIR / "sdk" / "target" / "lib"
    stubs = [str(KIT_DIR / "lib" / "stubs" / n) for n in ("libSceAgc.so", "libSceAgcDriver.so")]
    opus_objs = sorted(str(p) for p in (KIT_DIR / "obj").glob("opus_*.o"))
    assert opus_objs, f"Missing opus_*.o in {KIT_DIR / 'obj'}"

    elf = tmp_path / "headless_link_probe.elf"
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
            "--gc-sections",
            "-e",
            "_start",
            "-o",
            str(elf),
            str(KIT_DIR / "obj" / "app_crt.o"),
            str(modules_o),
            "--whole-archive",
            str(ARCHIVE_PATH),
            "--no-whole-archive",
            *opus_objs,
            str(KIT_DIR / "lib" / "libzstd.a"),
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
    nm_res = subprocess.run(
        [str(LLVM_NM), "-D", "--undefined-only", str(elf)],
        capture_output=True,
        text=True,
        check=True,
    )
    unresolved = []
    for line in nm_res.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "U":
            sym = parts[1].split("@")[0]
            if sym not in exported:
                unresolved.append(sym)
    assert unresolved == [], f"Unresolved U imports outside exported.txt: {sorted(set(unresolved))}"

    lc_res = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--mode", "headless", "--link-check"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert lc_res.returncode == 0, (
        f"build_runtime_ps5.py --link-check failed (rc={lc_res.returncode}):\n"
        f"stdout:\n{lc_res.stdout}\nstderr:\n{lc_res.stderr}"
    )
