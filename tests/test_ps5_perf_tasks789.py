"""Tests for PS5 hardware performance Tasks 7 (commit batching), 8 (hard links), and 9 (sampling profiler)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PS5_DIR = PROJECT_ROOT / "ps5"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
PROF_REPORT = PROJECT_ROOT / "third_party" / "dkb-pc-recomp" / "tools" / "prof_report.py"


def _fn_body(src: str, signature: str) -> str:
    start = src.index(signature)
    brace = src.index("{", start)
    depth = 0
    for idx in range(brace, len(src)):
        ch = src[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[start:idx + 1]
    raise AssertionError(f"Unclosed function body for {signature}")


def test_task7_commit_batching_and_redundant_sync_removal() -> None:
    mem_c = (PS5_DIR / "dkb_mem_ps5.c").read_text(encoding="utf-8")
    assert 'cfg_get("DKB_PS5_COMMIT_BATCH_KIB")' in mem_c
    assert "ensure_batch_backed_locked(" in mem_c
    assert "dkb_ps5_mem_fault_stats(" in mem_c

    back_range = _fn_body(mem_c, "int dkb_ps5_mem_back_range(")
    back_import = _fn_body(mem_c, "int dkb_ps5_mem_back_import(")
    assert "sync_hw_prot_locked" not in back_range
    assert "sync_hw_prot_locked" not in back_import

    fg_c = (PS5_DIR / "dkb_fg_bridge.c").read_text(encoding="utf-8")
    assert "dkb_ps5_mem_fault_stats" in fg_c
    assert "faults=%llu fault_us=%llu" in fg_c


def test_task8_plat_fs_link_uses_link_syscall() -> None:
    plat_c = (PS5_DIR / "dkb_platform_ps5.c").read_text(encoding="utf-8")
    link_fn = _fn_body(plat_c, "int plat_fs_link(")
    assert "normalize_path(existing" in link_fn
    assert "normalize_path(path" in link_fn
    assert "link(ne, np)" in link_fn
    assert "map_fs_err(errno)" in link_fn


def test_task9_profiler_wiring_and_prof_report_compatibility(tmp_path: Path) -> None:
    prof_c = (PS5_DIR / "dkb_prof_ps5.c").read_text(encoding="utf-8")
    for sym in ("int prof_sampler_start(void)", "void prof_sampler_frame(", "void prof_sampler_write(void)"):
        assert sym in prof_c
    assert "SIGUSR1" in prof_c
    assert "SIGUSR2" not in prof_c
    assert "prof.flag" in prof_c
    assert 'cfg_get("DKB_PROFILE")' in prof_c

    build_rt = (SCRIPTS_DIR / "build_runtime_ps5.py").read_text(encoding="utf-8")
    assert 'PS5_DIR / "dkb_prof_ps5.c"' in build_rt

    plat_c = (PS5_DIR / "dkb_platform_ps5.c").read_text(encoding="utf-8")
    assert "dkb_prof_register_thread(pthread_self(), tid);" in plat_c
    assert "dkb_prof_unregister_thread(tid);" in plat_c

    # End-to-end check against upstream tools/prof_report.py with the exact format emitted by dkb_prof_ps5.c
    prof_txt = tmp_path / "prof-1.txt"
    map_txt = tmp_path / "dkb.map"
    prof_txt.write_text(
        "\n".join([
            "dkb-prof 1",
            "base 0x400000",
            "period_us 1000",
            "samples 150",
            "thread 1 100 90",
            "thread 2 50 40",
            "module 0x400000 0x10000 eboot.bin",
            "module 0x80000000 0x20000 libkernel.sprx",
            "rip 0x401010 80",
            "rip 0x402020 50",
            "rip 0x80001234 20",
        ]) + "\n",
        encoding="utf-8",
    )
    map_txt.write_text(
        "\n".join([
            "00400000 00000000     0                 .text",
            "00001000 00000200     4                 f_guest_hot",
            "00002000 00000300     4                 vk_exec_replay",
        ]) + "\n",
        encoding="utf-8",
    )
    res = subprocess.run(
        [sys.executable, str(PROF_REPORT), str(prof_txt), str(map_txt)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "f_guest_hot" in res.stdout
    assert "vk_exec_replay" in res.stdout
    assert "guest (f_*)" in res.stdout
    assert "runtime host (exe)" in res.stdout
    assert "outside: libkernel.sprx" in res.stdout
