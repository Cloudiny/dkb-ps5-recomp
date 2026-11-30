from __future__ import annotations

import json
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PS5_DIR = PROJECT_ROOT / "ps5"
PS5_INCLUDE_DIR = PS5_DIR / "include"
SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
CLANG = SDK_DIR / "tools" / "bin" / "clang"
STAGED_HEADERS_DIR = PROJECT_ROOT / "build" / "ps5-headers"
_VENDORED_UPSTREAM = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
UPSTREAM_RUNTIME_DIR = (_VENDORED_UPSTREAM if _VENDORED_UPSTREAM.is_dir() else (PROJECT_ROOT.parent / "dkb-pc-recomp")) / "runtime"

EXPECTED_PS5_FILES: tuple[str, ...] = (
    "ps5-dkb.ld",
    "dkb_plat_ps5.h",
    "dkb_radv_fixes.h",
    "dkb_mem_ps5.c",
    "dkb_platform_ps5.c",
    "dkb_display_ps5.c",
    "dkb_input_ps5.c",
    "dkb_audio_ps5.c",
)


def test_ps5_scaffolding_files_and_linker_script_exist() -> None:
    for filename in EXPECTED_PS5_FILES:
        path = PS5_DIR / filename
        assert path.is_file(), f"Missing PS5 scaffolding file: {path}"

    ld_text = (PS5_DIR / "ps5-dkb.ld").read_text(encoding="utf-8")
    for token in ("INCLUDE ps5-pie.ld", "__eh_frame_start", "__eh_frame_end"):
        assert token in ld_text, f"ps5-dkb.ld missing {token}"

    plat_text = (PS5_DIR / "dkb_plat_ps5.h").read_text(encoding="utf-8")
    for token in (
        "DKB_PS5_MEM_FLOOR_MB",
        "DKB_PS5_DMEM_TOTAL_MB",
        "DKB_PS5_FMEM_BUDGET_MB",
        "DkbPs5Arena",
    ):
        assert token in plat_text, f"dkb_plat_ps5.h missing {token}"

    radv_text = (PS5_DIR / "dkb_radv_fixes.h").read_text(encoding="utf-8")
    for token in (
        "DKB_RADV_GPL",
        "DKB_RADV_REPLAY_THREADS",
        "DKB_RADV_ASTC_BC",
        "DKB_RADV_VK_SUBGROUP_PIN",
    ):
        assert token in radv_text, f"dkb_radv_fixes.h missing {token}"


def test_cross_compile_all_ps5_c_modules_with_werror(tmp_path: Path) -> None:
    kit_json = KIT_DIR / "kit.json"
    assert kit_json.is_file(), f"Missing PS5 SDK kit.json: {kit_json}"
    assert CLANG.is_file(), f"Missing PS5 SDK clang: {CLANG}"

    kit_data = json.loads(kit_json.read_text(encoding="utf-8"))
    target_flags = [flag.replace("{kit}", str(KIT_DIR)) for flag in kit_data["target_flags"]]

    c_files = sorted(PS5_DIR.glob("*.c"))
    assert len(c_files) >= 4, f"Expected at least 4 C files under {PS5_DIR}, found {len(c_files)}"

    extra_inc: list[str] = [f"-I{PS5_DIR}", f"-I{PS5_INCLUDE_DIR}"]
    if UPSTREAM_RUNTIME_DIR.is_dir():
        extra_inc.extend(
            [
                f"-I{UPSTREAM_RUNTIME_DIR}",
                f"-I{UPSTREAM_RUNTIME_DIR / 'platform'}",
            ]
        )
    if STAGED_HEADERS_DIR.is_dir():
        extra_inc.extend(["-isystem", str(STAGED_HEADERS_DIR)])

    for src in c_files:
        obj = tmp_path / f"{src.stem}.o"
        cmd = [
            str(CLANG),
            *target_flags,
            "-march=znver2",
            "-ffp-contract=off",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            *extra_inc,
            "-c",
            str(src),
            "-o",
            str(obj),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert res.returncode == 0, (
            f"clang failed for {src.name} (rc={res.returncode}):\n"
            f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )
        assert obj.is_file() and obj.stat().st_size > 0, (
            f"Expected non-empty object output for {src.name}: {obj}"
        )
