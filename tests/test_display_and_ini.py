# dkb-ps5-recomp — Tests for PS5 VK_KHR_display WSI backend and dkb.ini generator.
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PS5_DIR = PROJECT_ROOT / "ps5"
PS5_INCLUDE_DIR = PS5_DIR / "include"
DISPLAY_C = PS5_DIR / "dkb_display_ps5.c"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
GEN_INI_SCRIPT = SCRIPTS_DIR / "gen_ps5_dkb_ini.py"
CAPS_JSON = PROJECT_ROOT / "docs" / "ps5_vk_caps.json"

SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
CLANG = SDK_DIR / "tools" / "bin" / "clang"
LLVM_NM = SDK_DIR / "tools" / "bin" / "llvm-nm"
STAGED_HEADERS_DIR = PROJECT_ROOT / "build" / "ps5-headers"
_VENDORED_UPSTREAM = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
UPSTREAM_ROOT = _VENDORED_UPSTREAM if _VENDORED_UPSTREAM.is_dir() else (PROJECT_ROOT.parent / "dkb-pc-recomp")
UPSTREAM_RUNTIME_DIR = UPSTREAM_ROOT / "runtime"
CFG_C = UPSTREAM_RUNTIME_DIR / "cfg.c"

REQUIRED_WSYS_EXPORTS: tuple[str, ...] = (
    "dkb_display_probe_init",
    "wsys_open",
    "wsys_surface",
    "wsys_client_size",
    "wsys_minimized",
    "wsys_resize",
    "wsys_probe_focus",
    "wsys_probe_escape",
    "wsys_probe_click",
    "gfx_window_vk_extensions",
    "gfx_window_vk_presentable",
)


def _load_target_flags() -> list[str]:
    kit_json = KIT_DIR / "kit.json"
    assert kit_json.is_file(), f"Missing PS5 SDK kit.json: {kit_json}"
    assert CLANG.is_file(), f"Missing PS5 SDK clang: {CLANG}"
    kit_data = json.loads(kit_json.read_text(encoding="utf-8"))
    return [flag.replace("{kit}", str(KIT_DIR)) for flag in kit_data["target_flags"]]


def _cross_compile_display(obj: Path, depfile: Path, extra_inc: list[str] | None = None) -> None:
    assert DISPLAY_C.is_file(), f"Missing {DISPLAY_C}"
    assert UPSTREAM_RUNTIME_DIR.is_dir(), f"Missing {UPSTREAM_RUNTIME_DIR}"
    assert STAGED_HEADERS_DIR.is_dir(), f"Missing {STAGED_HEADERS_DIR}"

    target_flags = _load_target_flags()
    cmd = [
        str(CLANG),
        *target_flags,
        "-march=znver2",
        "-ffp-contract=off",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        f"-I{UPSTREAM_RUNTIME_DIR}",
        "-isystem",
        str(STAGED_HEADERS_DIR),
        *(extra_inc or []),
        f"-I{PS5_DIR}",
        f"-I{PS5_INCLUDE_DIR}",
        "-MD",
        "-MF",
        str(depfile),
        "-c",
        str(DISPLAY_C),
        "-o",
        str(obj),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, (
        f"clang failed for {DISPLAY_C.name} (rc={res.returncode}):\n"
        f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    )
    assert res.stderr.strip() == "", f"Unexpected compiler warnings:\n{res.stderr}"
    assert obj.is_file() and obj.stat().st_size > 0


def test_cross_compile_display_ps5_and_export_wsys_symbols(tmp_path: Path) -> None:
    assert LLVM_NM.is_file(), f"Missing llvm-nm: {LLVM_NM}"
    obj = tmp_path / "dkb_display_ps5.o"
    depfile = tmp_path / "dkb_display_ps5.d"

    _cross_compile_display(obj, depfile)

    deps_text = depfile.read_text(encoding="utf-8")
    for line in deps_text.splitlines():
        for token in line.replace("\\", "").split():
            if token.endswith(":"):
                continue
            assert not token.startswith("/usr/include/"), (
                f"Host /usr/include header leaked: {token}"
            )

    nm_res = subprocess.run(
        [str(LLVM_NM), "--defined-only", "-g", str(obj)],
        capture_output=True,
        text=True,
        check=True,
    )
    exported: set[str] = set()
    for line in nm_res.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] in ("T", "D", "R", "B", "W"):
            exported.add(parts[2])

    missing = [sym for sym in REQUIRED_WSYS_EXPORTS if sym not in exported]
    assert missing == [], f"Missing exported display/wsys symbols: {missing}"


def test_cross_compile_display_ps5_against_real_gfx_wsys_h(tmp_path: Path) -> None:
    vma_dir = STAGED_HEADERS_DIR / "vma"
    assert (vma_dir / "vk_mem_alloc.h").is_file(), f"Missing staged VMA header under {vma_dir}"
    obj = tmp_path / "dkb_display_ps5_wsys.o"
    depfile = tmp_path / "dkb_display_ps5_wsys.d"

    _cross_compile_display(obj, depfile, extra_inc=["-isystem", str(vma_dir)])

    deps_text = depfile.read_text(encoding="utf-8")
    assert "gfx_wsys.h" in deps_text, "Expected real runtime/gfx_wsys.h to be included"


def test_display_source_contains_vk_khr_display_pipeline() -> None:
    text = DISPLAY_C.read_text(encoding="utf-8")
    for token in (
        "SPDX-License-Identifier: GPL-3.0-or-later",
        "dkb_display_probe_init",
        "vkGetPhysicalDeviceDisplayPropertiesKHR",
        "vkGetDisplayModePropertiesKHR",
        "vkGetPhysicalDeviceDisplayPlanePropertiesKHR",
        "vkGetDisplayPlaneSupportedDisplaysKHR",
        "vkCreateDisplayPlaneSurfaceKHR",
        "gfx_window_set_refresh",
        "gfx_cfg_window_size",
        "DKB_PS5_RES",
        "DKB_PS5_HZ",
        "VK_KHR_SURFACE_EXTENSION_NAME",
        "VK_KHR_DISPLAY_EXTENSION_NAME",
    ):
        assert token in text, f"{DISPLAY_C.name} missing required token: {token}"


def _parse_cfg_c_known_and_metas() -> tuple[set[str], dict[str, tuple[str, str | None]]]:
    assert CFG_C.is_file(), f"Missing upstream cfg.c: {CFG_C}"
    text = CFG_C.read_text(encoding="utf-8")

    known_match = re.search(r"static const char \*const known\[\]\s*=\s*\{(.*?)\};", text, re.DOTALL)
    assert known_match, "Could not parse known[] from cfg.c"
    known_keys = set(re.findall(r'"([A-Z0-9_]+)"', known_match.group(1)))
    assert len(known_keys) > 100

    metas_match = re.search(r"static const CfgMeta metas\[\]\s*=\s*\{(.*?)\};", text, re.DOTALL)
    assert metas_match, "Could not parse metas[] from cfg.c"
    metas: dict[str, tuple[str, str | None]] = {}
    for m in re.finditer(
        r'\{\s*"([A-Z0-9_]+)"\s*,\s*"([^"]*)"\s*,\s*(?:"([^"]*)"|NULL)\s*,\s*(?:LIVE|RESTART)\s*\}',
        metas_match.group(1),
    ):
        metas[m.group(1)] = (m.group(2), m.group(3))
    return known_keys, metas


def _parse_ini(text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";") or line.startswith("["):
            continue
        assert "=" in line, f"Invalid INI line {lineno}: {line!r}"
        k, v = line.split("=", 1)
        key = k.strip().upper()
        val = v.strip()
        if len(val) >= 2 and val.startswith('"') and val.endswith('"'):
            val = val[1:-1]
        assert key not in parsed, f"Duplicate INI key {key} at line {lineno}"
        parsed[key] = val
    return parsed


def _assert_valid_cfg_ini(ini_text: str) -> dict[str, str]:
    known_keys, metas = _parse_cfg_c_known_and_metas()
    kv = _parse_ini(ini_text)
    assert kv, "Generated dkb.ini has no key-value pairs"

    for key, val in kv.items():
        assert key in known_keys, f"INI key {key!r} is NOT in dkb-pc-recomp/runtime/cfg.c known[]"
        assert val != "", f"INI key {key!r} has empty value"
        if key in metas:
            _default, values_spec = metas[key]
            if values_spec is not None:
                if "|" in values_spec:
                    choices = values_spec.split("|")
                    assert val in choices, (
                        f"INI key {key}={val!r} not in cfg.c allowed choices {choices}"
                    )
                elif ".." in values_spec:
                    lo_s, hi_s = values_spec.split("..", 1)
                    num = float(val)
                    assert float(lo_s) <= num <= float(hi_s), (
                        f"INI key {key}={val!r} outside cfg.c range {values_spec}"
                    )
    return kv


def _import_gen_ini():
    assert GEN_INI_SCRIPT.is_file(), f"Missing generator script: {GEN_INI_SCRIPT}"
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import gen_ps5_dkb_ini  # noqa: PLC0415

    return gen_ps5_dkb_ini


@pytest.mark.parametrize(
    ("res", "hz", "frame_gen", "expected_fg", "expected_fg_by", "expected_present", "expected_fps"),
    [
        ("1920x1080", 60, "off", "off", "builtin", "fifo", "60"),
        ("2560x1440", 60, "off", "off", "builtin", "fifo", "60"),
        ("3840x2160", 60, "off", "off", "builtin", "fifo", "60"),
        ("1920x1080", 120, "off", "off", "builtin", "fifo", "120"),
        ("2560x1440", 60, "fsr3", "2x", "fsr3", "mailbox", "30"),
        ("3840x2160", 60, "fsr3", "2x", "fsr3", "mailbox", "30"),
        ("1920x1080", 60, "fsr3", "2x", "fsr3", "mailbox", "30"),
        ("2560x1440", 120, "fsr3", "2x", "fsr3", "mailbox", "60"),
        ("3840x2160", 120, "fsr3", "2x", "fsr3", "mailbox", "60"),
        ("1920x1080", 120, "fsr3", "2x", "fsr3", "mailbox", "60"),
    ],
)
def test_gen_ps5_dkb_ini_variants_are_valid_for_cfg_c(
    res: str,
    hz: int,
    frame_gen: str,
    expected_fg: str,
    expected_fg_by: str,
    expected_present: str,
    expected_fps: str,
) -> None:
    gen_ini = _import_gen_ini()
    caps = json.loads(CAPS_JSON.read_text(encoding="utf-8"))
    ini_text = gen_ini.generate_dkb_ini(caps=caps, res=res, hz=hz, frame_gen=frame_gen)

    kv = _assert_valid_cfg_ini(ini_text)

    # Mandatory PS5 Fat/Slim RADV NAVI21 safety defaults
    assert kv["GPL"] == "0"
    assert kv["PIPE_SYNC"] == "0"
    assert kv["FEEDBACK"] == "layout"
    assert kv["REPLAY_THREADS"] == "4"
    assert kv["PS5_WRITE_WATCH"] == "0"
    assert kv["PS5_LOCK_WAKE_ONE"] == "1"
    assert kv["PS5_COMMIT_BATCH_KIB"] == "256"
    assert kv["PS5_CCX_PIN"] == "1"
    assert kv["PS5_CFG_VER"] == "2"
    assert kv["WB_AHEAD"] == "1"
    assert kv["ZSTD_NATIVE"] == "1"
    assert kv["DRAW_DISTANCE"] == "100"
    assert kv["SMAA"] == "fxaa"
    assert kv["ASTC_BC"] == "1"
    assert kv["ASTC_BC1"] == "1"
    assert kv["VK_SUBGROUP_PIN"] == "1"
    assert kv["MEMORY"] == "import"
    assert kv["MIRROR_BUDGET"] == "1536"
    assert kv["MEM_AVAIL_RESERVE_MB"] == "220"
    assert kv["VRAM_HEADROOM"] == "0"
    assert kv["ASYNC_PREEMPT"] == "0"
    assert kv["MUTEX_SPIN"] == "0"

    # Display, FSR 3.1 (v0.6.0), and frame-gen checks
    assert kv["WINDOW_SIZE"] == res
    assert kv["OUTPUT_RES"] == res
    assert kv["UPSCALER"] == "fsr3"
    assert kv["OBJMV"] == "2"
    assert kv["REACTIVE_MASK"] == "on"
    assert kv["FSR3_SHARPNESS"] == "0"
    assert kv["FSR3_SHADING_CHANGE"] == "100"
    assert kv["LOD_BIAS"] == "amd"
    assert kv["FRAME_GEN"] == expected_fg
    assert kv["FRAME_GEN_BY"] == expected_fg_by
    assert kv["VK_PRESENT"] == expected_present
    assert kv["FPS_LIMIT"] == expected_fps
    assert kv["PERF_OVERLAY"] == "fps"
    assert kv["PAD_PROMPTS"] == "playstation"
    assert kv["AMIIBO_DIR"] == "/data/dkb-ps5/amiibo"


def test_gen_ps5_dkb_ini_falls_back_to_mirror_when_shadow_on_nonzero() -> None:
    gen_ini = _import_gen_ini()
    caps = json.loads(CAPS_JSON.read_text(encoding="utf-8"))
    caps["ext_mem_host"]["status"] = "FALLBACK_SHADOW_ON"
    caps["ext_mem_host"]["shadow_on"] = 1

    ini_text = gen_ini.generate_dkb_ini(caps=caps, res="1920x1080", hz=60, frame_gen="off")
    kv = _assert_valid_cfg_ini(ini_text)
    assert kv["MEMORY"] == "mirror"
    assert kv["MIRROR_BUDGET"] == "1536"

    ini_m2 = gen_ini.generate_dkb_ini(
        caps=caps, res="2560x1440", hz=120, frame_gen="fsr3", storage_root="/mnt/ext1"
    )
    kv_m2 = _assert_valid_cfg_ini(ini_m2)
    assert kv_m2["SHADER_CACHE"] == "/mnt/ext1/dkb-ps5/shader-cache"
    assert kv_m2["PIPELINE_CACHE"] == "/mnt/ext1/dkb-ps5/pipeline-cache.bin"
    assert kv_m2["ROMFS_MODS"] == "/mnt/ext1/dkb-ps5/mods"
    assert kv_m2["AMIIBO_DIR"] == "/mnt/ext1/dkb-ps5/amiibo"


def test_gen_ps5_dkb_ini_cli_writes_file(tmp_path: Path) -> None:
    out_ini = tmp_path / "dkb.ini"
    res = subprocess.run(
        [
            sys.executable,
            str(GEN_INI_SCRIPT),
            "--caps",
            str(CAPS_JSON),
            "--res",
            "2560x1440",
            "--hz",
            "120",
            "--frame-gen",
            "fsr3",
            "--out",
            str(out_ini),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"CLI failed:\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    assert out_ini.is_file()
    kv = _assert_valid_cfg_ini(out_ini.read_text(encoding="utf-8"))
    assert kv["WINDOW_SIZE"] == "2560x1440"
    assert kv["FRAME_GEN"] == "2x"
    assert kv["FRAME_GEN_BY"] == "fsr3"
    assert kv["SPLASH"] == "0"


def test_ps5_default_ini_is_1440p_no_splash_and_menu_has_no_pc_controls() -> None:
    """Verify PS5 default dkb.ini uses 3840x2160 (4K FSR 3.1) + FPS Badge + splash=0 and minimalist 4-tab English PS5 menu."""
    gen_ini = _import_gen_ini()
    caps = json.loads(CAPS_JSON.read_text(encoding="utf-8"))
    ini_text = gen_ini.generate_dkb_ini(caps=caps)
    kv = _assert_valid_cfg_ini(ini_text)
    assert kv["WINDOW_SIZE"] == "3840x2160"
    assert kv["OUTPUT_RES"] == "3840x2160"
    assert kv["PERF_OVERLAY"] == "fps"
    assert kv["SPLASH"] == "0"
    assert "3840x2160" in gen_ini.VALID_RES

    menu_cpp = (PROJECT_ROOT / "ps5" / "dkb_menu_ps5.cpp").read_text(encoding="utf-8")
    binds_cpp = (PROJECT_ROOT / "ps5" / "dkb_binds_ps5.cpp").read_text(encoding="utf-8")
    text_c = (PROJECT_ROOT / "ps5" / "dkb_ui_text_ps5.c").read_text(encoding="utf-8")
    splash_c = (PROJECT_ROOT / "ps5" / "dkb_splash_ps5.c").read_text(encoding="utf-8")

    # Keeps DK bananas crest + modernized dkb-ps5-recomp branding + safe PS5 defaults reset + real embedded font check
    assert "draw_bananas" in menu_cpp
    assert "dkb-ps5-recomp" in menu_cpp
    assert "%ux%u  \\xC2\\xB7  PS5 %s  \\xC2\\xB7  Game %s" in menu_cpp
    assert "reset_ps5_recommended_defaults" in menu_cpp
    assert "static_assert(sizeof(roboto_ttf) > 100000" in menu_cpp
    assert '"DKB_PIPE_SYNC", "0"' in menu_cpp
    assert '"DKB_SPLASH", "0"' in menu_cpp
    assert "3840x2160 (4K FSR 3.1 Default)" in menu_cpp
    assert "ps5_hud_pos.txt" in menu_cpp
    assert "HUD_POS_TOP_CENTER" in menu_cpp

    # 100% English UI catalog (no Spanish branch) and minimalist 4 tabs (no Audio, Amiibo, HDR, Color Calibration)
    assert "kPs5TextEs" not in text_c
    assert "Top Center (Default)" in text_c
    assert "FPS Badge (Default)" in text_c
    for removed in (
        "TAB_SOUND",
        "tab_sound",
        "rows_ps5_amiibo",
        "DKB_AMIIBO",
        "rows_ps5_hdr",
        "DKB_HDR",
        "rows_ps5_color",
        "DKB_COLOR_PRESET",
        "DKB_MENU_LANG",
    ):
        assert removed not in menu_cpp, f"Removed UI feature still present in dkb_menu_ps5.cpp: {removed}"

    # Zero PC-only options in PS5 menu/binds/texts
    for forbidden in (
        "DKB_ULTRAWIDE",
        "DKB_MOUSE_CAMERA",
        "DKB_MOUSE_SENS",
        "DKB_WINDOW_MODE\" ,",
        "DKB_GPU_INDEX",
        "DKB_CRT_FILTER",
        "DKB_SWITCH2",
        "UI_MENU_TAB_ADVANCED",
        "UI_MENU_MOUSE_KEYBOARD",
        "F11",
        "Steam Deck",
    ):
        assert forbidden not in menu_cpp, f"PC-only token leaked into dkb_menu_ps5.cpp: {forbidden}"
        assert forbidden not in binds_cpp, f"PC-only token leaked into dkb_binds_ps5.cpp: {forbidden}"
        assert forbidden not in text_c, f"PC-only token leaked into dkb_ui_text_ps5.c: {forbidden}"

    # No-op splash disables PC startup screen
    assert "int vk_splash_up(void)" in splash_c
    assert "int vk_splash_hold(" in splash_c
    assert "return 0;" in splash_c

    # Native 60 FPS on PS5: FrameGen toggle and Mailbox UI toggle remain omitted from the PS5 menu
    assert "row_ps5_frame_gen" not in menu_cpp
    assert 'cfg_set("DKB_FRAME_GEN", "off")' in menu_cpp
    assert 'cfg_set("DKB_DRAW_DISTANCE", "100")' in menu_cpp
    assert 'cfg_set("DKB_PS5_CFG_VER", "2")' in menu_cpp
    assert 'opt_choice_list("DKB_VK_PRESENT"' not in menu_cpp

    display_c = (PROJECT_ROOT / "ps5" / "dkb_display_ps5.c").read_text(encoding="utf-8")
    assert "DKB_FRAME_GEN" in display_c

    build_rt = (PROJECT_ROOT / "scripts" / "build_runtime_ps5.py").read_text(encoding="utf-8")
    assert 'rel == "vk_framegen.c"' in build_rt
    assert 'rel == "vk_present.c"' in build_rt

    # Clean PS5 Shell exit via sceSystemServiceLoadExec("exit", NULL) avoids CE-108255-1
    plat_c = (PROJECT_ROOT / "ps5" / "dkb_platform_ps5.c").read_text(encoding="utf-8")
    assert 'sceSystemServiceLoadExec("exit", NULL)' in plat_c

    # Rule 14 attribution + v0.6.0 PS5 menu controls & safe defaults
    assert "github.com/Cloudiny" in menu_cpp
    assert "PS5 PORT // GITHUB.COM/CLOUDINY" in menu_cpp
    for token in (
        '"DKB_OBJMV"',
        '"DKB_REACTIVE_MASK"',
        '"DKB_FSR3_SHARPNESS"',
        '"DKB_LOD_BIAS"',
        '"DKB_REPLAY_THREADS"',
        '"DKB_DRAW_DISTANCE"',
        '"DKB_SMAA"',
        '"DKB_ZSTD_NATIVE"',
        '"DKB_FOV"',
        '"DKB_COOP"',
        '"DKB_GYRO_CALIBRATION"',
        '"pt-BR"',
        '"pl"',
        'rt_patch_set("dkbtall")',
        'cfg_set("DKB_PERF_OVERLAY", "fps")',
        'cfg_set("DKB_OBJMV", "2")',
        'cfg_set("DKB_REACTIVE_MASK", "on")',
        'cfg_set("DKB_FSR3_SHARPNESS", "0")',
        'cfg_set("DKB_FSR3_SHADING_CHANGE", "100")',
        'cfg_set("DKB_LOD_BIAS", "amd")',
        'cfg_set("DKB_MUTEX_SPIN", "0")',
        'cfg_set("DKB_REPLAY_THREADS", "4")',
        'cfg_set("DKB_FEEDBACK", "layout")',
        'cfg_set("DKB_PS5_WRITE_WATCH", "0")',
        'cfg_set("DKB_PS5_LOCK_WAKE_ONE", "1")',
        'cfg_set("DKB_PS5_COMMIT_BATCH_KIB", "256")',
        'cfg_set("DKB_PS5_CCX_PIN", "1")',
        'cfg_set("DKB_WB_AHEAD", "1")',
        'cfg_set("DKB_DRAW_DISTANCE", "100")',
        'cfg_set("DKB_SMAA", "fxaa")',
        'cfg_set("DKB_ZSTD_NATIVE", "1")',
    ):
        assert token in menu_cpp, f"Missing expected v0.6.0 menu token in dkb_menu_ps5.cpp: {token}"

    cli_py = (PROJECT_ROOT / "builder" / "cli.py").read_text(encoding="utf-8")
    gui_py = (PROJECT_ROOT / "builder" / "gui.py").read_text(encoding="utf-8")
    assert '"3840x2160"' in cli_py
    assert '3840x2160 (4K Experimental)' in gui_py
