# dkb-ps5-recomp — Phase 3 tests for FG/FSR4 bridge, frame-hang watchdog, and PS prompts wrapper.
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PS5_DIR = PROJECT_ROOT / "ps5"
PS5_INCLUDE_DIR = PS5_DIR / "include"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
BUILD_RUNTIME_SCRIPT = SCRIPTS_DIR / "build_runtime_ps5.py"
GEN_PS_PROMPTS_SCRIPT = SCRIPTS_DIR / "gen_ps_prompts.py"
_VENDORED_UP = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
_EFFECTIVE_UP = _VENDORED_UP if _VENDORED_UP.is_dir() else (PROJECT_ROOT.parent / "dkb-pc-recomp")
UPSTREAM_PS_PROMPTS = _EFFECTIVE_UP / "tools" / "dkb_ps_prompts.py"
UPSTREAM_RUNTIME = _EFFECTIVE_UP / "runtime"
STAGED_HEADERS_DIR = PROJECT_ROOT / "build" / "ps5-headers"

SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
TOOLS_DIR = SDK_DIR / "tools" / "bin"
CLANG = TOOLS_DIR / "clang"


def _load_target_flags() -> list[str]:
    kit_json = KIT_DIR / "kit.json"
    assert kit_json.is_file(), f"Missing PS5 SDK kit.json: {kit_json}"
    assert CLANG.is_file(), f"Missing PS5 SDK clang: {CLANG}"
    kit_data = json.loads(kit_json.read_text(encoding="utf-8"))
    return [flag.replace("{kit}", str(KIT_DIR)) for flag in kit_data["target_flags"]]


def _depfile_usr_include_leaks(dep_path: Path) -> list[str]:
    raw = dep_path.read_text(encoding="utf-8", errors="replace").replace("\\\n", " ")
    _, _, rhs = raw.partition(":")
    return [tok for tok in rhs.split() if tok.startswith("/usr/include/")]


def test_fg_bridge_sources_license_hygiene_and_strict_ps5_cross_compile(tmp_path: Path) -> None:
    from test_naming_hygiene import LEGACY_PATTERN

    hdr = PS5_DIR / "dkb_fg_bridge.h"
    src = PS5_DIR / "dkb_fg_bridge.c"
    assert hdr.is_file(), f"Missing {hdr}"
    assert src.is_file(), f"Missing {src}"

    for path in (hdr, src):
        text = path.read_text(encoding="utf-8")
        assert "SPDX-License-Identifier: GPL-3.0-or-later" in text, (
            f"{path.name} missing SPDX-License-Identifier: GPL-3.0-or-later"
        )
        match = LEGACY_PATTERN.search(text)
        assert match is None, f"Legacy token '{match.group(0)}' found in {path.name}"

    hdr_text = hdr.read_text(encoding="utf-8")
    assert "DKB_PS5_ENABLE_NEURAL_FG" in hdr_text
    assert "DKB_PS5_ENABLE_FSR4_LITE" in hdr_text
    assert "DKB_PS5_FG_FSR3_HUDLESS" in hdr_text

    target_flags = _load_target_flags()
    extra_inc: list[str] = [f"-I{PS5_DIR}", f"-I{PS5_INCLUDE_DIR}"]
    if UPSTREAM_RUNTIME.is_dir():
        extra_inc.extend([f"-I{UPSTREAM_RUNTIME}", f"-I{UPSTREAM_RUNTIME / 'platform'}"])
    if STAGED_HEADERS_DIR.is_dir():
        extra_inc.extend(["-isystem", str(STAGED_HEADERS_DIR)])

    for variant, defines in (
        ("default", []),
        ("vulkan", ["-DDKB_PS5=1", "-DDKB_PS5_VULKAN=1"]),
    ):
        obj = tmp_path / f"dkb_fg_bridge_{variant}.o"
        dep = tmp_path / f"dkb_fg_bridge_{variant}.d"
        cmd = [
            str(CLANG),
            *target_flags,
            "-march=znver2",
            "-ffp-contract=off",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            *defines,
            *extra_inc,
            "-MD",
            "-MF",
            str(dep),
            "-c",
            str(src),
            "-o",
            str(obj),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert res.returncode == 0, (
            f"PS5 cross-compile failed ({variant}, rc={res.returncode}):\n"
            f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )
        assert obj.is_file() and obj.stat().st_size > 0
        assert dep.is_file()
        leaks = _depfile_usr_include_leaks(dep)
        assert leaks == [], f"Host /usr/include/ leakage ({variant}): {leaks}"


def test_fg_bridge_mode_selection_and_watchdog_on_host(tmp_path: Path) -> None:
    fg_src = PS5_DIR / "dkb_fg_bridge.c"
    fg_hdr = PS5_DIR / "dkb_fg_bridge.h"
    assert fg_hdr.is_file() and fg_src.is_file()

    host_cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    assert host_cc is not None, "No host C compiler found"

    harness_c = tmp_path / "test_fg_watchdog.c"
    harness_c.write_text(
        r"""
#include <stdio.h>
#include <stdint.h>

#define DKB_PS5_HOST_TEST 1
#include "dkb_fg_bridge.c"

static int check_fg_selection(int expect_neural_enabled, int expect_fsr4_enabled) {
    DkbPs5FgCaps caps_with_deriv;
    if (!dkb_fg_bridge_caps(&caps_with_deriv, 1)) return 1;
    if (caps_with_deriv.default_fg_mode != DKB_PS5_FG_FSR3_HUDLESS) return 2;
    if (caps_with_deriv.default_upscaler != DKB_PS5_UPSCALE_FSR3) return 3;
    if (caps_with_deriv.fsr3_hudless_ready != 1) return 4;
    if (caps_with_deriv.neural_fg_compiled != expect_neural_enabled) return 5;
    if (caps_with_deriv.fsr4_lite_compiled != expect_fsr4_enabled) return 6;

    DkbPs5FgCaps caps_no_deriv;
    if (!dkb_fg_bridge_caps(&caps_no_deriv, 0)) return 7;
    if (caps_no_deriv.compute_shader_derivatives != 0) return 8;

    if (dkb_fg_bridge_select_mode(DKB_PS5_FG_OFF, &caps_with_deriv) != DKB_PS5_FG_OFF) return 9;
    if (dkb_fg_bridge_select_mode(DKB_PS5_FG_FSR3_HUDLESS, &caps_with_deriv) != DKB_PS5_FG_FSR3_HUDLESS) return 10;

    enum DkbPs5FgMode m2 = dkb_fg_bridge_select_mode(DKB_PS5_FG_NEURAL_2X, &caps_with_deriv);
    enum DkbPs5FgMode m3 = dkb_fg_bridge_select_mode(DKB_PS5_FG_NEURAL_3X, &caps_with_deriv);
    if (expect_neural_enabled) {
        if (m2 != DKB_PS5_FG_NEURAL_2X || m3 != DKB_PS5_FG_NEURAL_3X) return 11;
    } else {
        if (m2 != DKB_PS5_FG_FSR3_HUDLESS || m3 != DKB_PS5_FG_FSR3_HUDLESS) return 12;
    }

    /* Missing compute_shader_derivatives MUST ALWAYS force FSR 3.1 HUDLess fallback */
    if (dkb_fg_bridge_select_mode(DKB_PS5_FG_NEURAL_2X, &caps_no_deriv) != DKB_PS5_FG_FSR3_HUDLESS) return 13;
    if (dkb_fg_bridge_select_mode(DKB_PS5_FG_NEURAL_3X, &caps_no_deriv) != DKB_PS5_FG_FSR3_HUDLESS) return 14;
    if (dkb_fg_bridge_select_mode(DKB_PS5_FG_NEURAL_2X, NULL) != DKB_PS5_FG_FSR3_HUDLESS) return 15;

    enum DkbPs5UpscalerMode u = dkb_fg_bridge_select_upscaler(DKB_PS5_UPSCALE_FSR4_LITE, &caps_with_deriv);
    if (expect_fsr4_enabled) {
        if (u != DKB_PS5_UPSCALE_FSR4_LITE) return 16;
    } else {
        if (u != DKB_PS5_UPSCALE_FSR3) return 17;
    }
    if (dkb_fg_bridge_select_upscaler(DKB_PS5_UPSCALE_FSR4_LITE, &caps_no_deriv) != DKB_PS5_UPSCALE_FSR3) return 18;
    if (dkb_fg_bridge_select_upscaler(DKB_PS5_UPSCALE_FSR3, &caps_with_deriv) != DKB_PS5_UPSCALE_FSR3) return 19;

    return 0;
}

static int check_watchdog(void) {
    DkbWatchdogState wd;
    dkb_watchdog_init(&wd);

    /* frame_count == 0 during early boot must never fire */
    if (dkb_watchdog_step(&wd, 0, 0) != 0) return 30;
    if (dkb_watchdog_step(&wd, 0, 12000) != 0) return 31;

    /* First rendered frame starts tracking */
    if (dkb_watchdog_step(&wd, 1, 12000) != 0) return 32;
    if (dkb_watchdog_step(&wd, 1, 14000) != 0) return 33;
    if (dkb_watchdog_step(&wd, 1, 19999) != 0) return 34;

    /* At >= 8000 ms frozen, stall fires once */
    if (dkb_watchdog_step(&wd, 1, 20000) != 1) return 35;
    if (dkb_watchdog_step(&wd, 1, 22000) != 0) return 36;
    if (dkb_watchdog_step(&wd, 1, 30000) != 0) return 37;

    /* Advancing frames resets stall timer cleanly */
    if (dkb_watchdog_step(&wd, 2, 30000) != 0) return 38;
    if (dkb_watchdog_step(&wd, 2, 37999) != 0) return 39;
    if (dkb_watchdog_step(&wd, 2, 38000) != 1) return 40;

    return 0;
}

int main(void) {
#if DKB_PS5_ENABLE_NEURAL_FG
    const int en_neural = 1;
#else
    const int en_neural = 0;
#endif
#if DKB_PS5_ENABLE_FSR4_LITE
    const int en_fsr4 = 1;
#else
    const int en_fsr4 = 0;
#endif
    int rc = check_fg_selection(en_neural, en_fsr4);
    if (rc != 0) {
        fprintf(stderr, "check_fg_selection failed: %d\n", rc);
        return rc;
    }
    rc = check_watchdog();
    if (rc != 0) {
        fprintf(stderr, "check_watchdog failed: %d\n", rc);
        return rc;
    }
    printf("PASS neural=%d fsr4=%d\n", en_neural, en_fsr4);
    return 0;
}
""",
        encoding="utf-8",
    )

    for label, extra_defs in (
        ("safe_defaults", []),
        ("hooks_enabled", ["-DDKB_PS5_ENABLE_NEURAL_FG=1", "-DDKB_PS5_ENABLE_FSR4_LITE=1"]),
    ):
        exe = tmp_path / f"test_fg_{label}"
        cc_res = subprocess.run(
            [
                host_cc,
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                f"-I{PS5_DIR}",
                *extra_defs,
                str(harness_c),
                "-o",
                str(exe),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert cc_res.returncode == 0, (
            f"Host test compile failed ({label}):\n{cc_res.stdout}\n{cc_res.stderr}"
        )
        run_res = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
        assert run_res.returncode == 0, (
            f"Host test run failed ({label}, rc={run_res.returncode}):\n"
            f"stdout:\n{run_res.stdout}\nstderr:\n{run_res.stderr}"
        )


def test_gen_ps_prompts_cli_check_dry_run_and_missing_romfs(tmp_path: Path) -> None:
    from test_naming_hygiene import LEGACY_PATTERN

    assert GEN_PS_PROMPTS_SCRIPT.is_file(), f"Missing {GEN_PS_PROMPTS_SCRIPT}"
    text = GEN_PS_PROMPTS_SCRIPT.read_text(encoding="utf-8")
    assert "SPDX-License-Identifier: GPL-3.0-or-later" in text
    assert LEGACY_PATTERN.search(text) is None

    # 1. --check verifies resolution of ../dkb-pc-recomp/tools/dkb_ps_prompts.py
    check_res = subprocess.run(
        [sys.executable, str(GEN_PS_PROMPTS_SCRIPT), "--check"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check_res.returncode == 0, (
        f"gen_ps_prompts.py --check failed (rc={check_res.returncode}):\n"
        f"stdout:\n{check_res.stdout}\nstderr:\n{check_res.stderr}"
    )
    assert str(UPSTREAM_PS_PROMPTS.resolve()) in check_res.stdout

    # 2. Missing RomFS directory produces clean error and non-zero exit (no traceback)
    missing_romfs = tmp_path / "does-not-exist"
    out_dir = tmp_path / "romfs-patches-ps"
    missing_res = subprocess.run(
        [
            sys.executable,
            str(GEN_PS_PROMPTS_SCRIPT),
            "--romfs-dir",
            str(missing_romfs),
            "--out-dir",
            str(out_dir),
            "--layout",
            "western",
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_res.returncode != 0
    assert "Traceback" not in missing_res.stderr
    assert "ERROR" in missing_res.stderr or "not found" in missing_res.stderr.lower()

    # 3. --dry-run on a mock loose RomFS Font tree succeeds without writing output files
    #    and resolves upstream romfs.c:500-525 default output directories per layout.
    mock_romfs = tmp_path / "mock_romfs"
    (mock_romfs / "Font").mkdir(parents=True)
    (mock_romfs / "Font" / "Font.Nin_Ounce_NVN2.bfarc.zs").write_bytes(b"stub")

    for layout, expected_upstream, expected_dir_name in (
        ("western", "xbox", "romfs-patches-ps"),
        ("nintendo", "nintendo", "romfs-patches-ps-nintendo"),
    ):
        dry_res = subprocess.run(
            [
                sys.executable,
                str(GEN_PS_PROMPTS_SCRIPT),
                "--romfs-dir",
                str(mock_romfs),
                "--layout",
                layout,
                "--dry-run",
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert dry_res.returncode == 0, (
            f"--dry-run failed for layout={layout}:\nstdout:\n{dry_res.stdout}\nstderr:\n{dry_res.stderr}"
        )
        assert expected_upstream in dry_res.stdout
        assert dry_res.stdout.strip().endswith(f"/{expected_dir_name}"), (
            f"Expected default out dir ending in /{expected_dir_name}, got: {dry_res.stdout!r}"
        )

        dry_explicit = subprocess.run(
            [
                sys.executable,
                str(GEN_PS_PROMPTS_SCRIPT),
                "--romfs-dir",
                str(mock_romfs),
                "--out-dir",
                str(out_dir),
                "--layout",
                layout,
                "--dry-run",
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert dry_explicit.returncode == 0
        assert not out_dir.exists(), "--dry-run must not create --out-dir"


def test_build_runtime_ps5_wires_fg_bridge_in_vulkan_mode() -> None:
    text = BUILD_RUNTIME_SCRIPT.read_text(encoding="utf-8")
    assert "dkb_fg_bridge.c" in text
    display_text = (PS5_DIR / "dkb_display_ps5.c").read_text(encoding="utf-8")
    assert "dkb_watchdog_start" in display_text
    dispatch_text = (PS5_DIR / "dkb_vk_dispatch.c").read_text(encoding="utf-8")
    assert "dkb_fg_bridge_note_frame" in dispatch_text


def _import_gen_ps_prompts():
    import importlib.util

    spec = importlib.util.spec_from_file_location("gen_ps_prompts_under_test", GEN_PS_PROMPTS_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_resolve_romfs_source_accepts_flat_dump(tmp_path: Path) -> None:
    gen = _import_gen_ps_prompts()
    font = tmp_path / "romfs" / "Font"
    font.mkdir(parents=True)
    (tmp_path / "exefs").mkdir()
    arc = font / "Font_A.Nin_Ounce_NVN2.bfarc.zs"
    arc.write_bytes(b"x")
    kind, root, archives = gen.resolve_romfs_source(tmp_path)
    assert kind == "loose"
    assert root == (tmp_path / "romfs").resolve()
    assert archives == [arc.resolve()]


def test_resolve_romfs_source_flat_dump_without_fonts_keeps_clear_error(tmp_path: Path) -> None:
    gen = _import_gen_ps_prompts()
    (tmp_path / "romfs" / "Font").mkdir(parents=True)
    with pytest.raises(FileNotFoundError, match="Font"):
        gen.resolve_romfs_source(tmp_path)


def test_prompts_cmd_prefers_packed_romfs(tmp_path: Path) -> None:
    sys.path.insert(0, str(PROJECT_ROOT))
    from builder import cli

    packed = tmp_path / "game" / "romfs"
    packed.mkdir(parents=True)
    (packed / "romfs.bin").write_bytes(b"x")
    (packed / "index.json").write_text("{}", encoding="utf-8")
    cmd = cli._prompts_cmd(tmp_path / "dump", packed, tmp_path / "out", "western")
    assert cmd[cmd.index("--romfs-dir") + 1] == str(packed)
    (packed / "romfs.bin").unlink()
    cmd = cli._prompts_cmd(tmp_path / "dump", packed, tmp_path / "out", "western")
    assert cmd[cmd.index("--romfs-dir") + 1] == str(tmp_path / "dump")


def test_pad_layout_is_playstation_without_prompt_pack() -> None:
    sys.path.insert(0, str(PROJECT_ROOT))
    from builder import cli

    assert cli._effective_pad_layout(False, "western") == "xbox"
    assert cli._effective_pad_layout(True, "western") == "auto"
    assert cli._effective_pad_layout(True, "nintendo") == "nintendo"


def test_artwork_icon_image_is_used_as_is_for_icon0(tmp_path: Path) -> None:
    Image = pytest.importorskip("PIL.Image")
    from builder.artwork import ArtworkOptions, generate_dkb_artwork

    cover = tmp_path / "cover.png"
    icon = tmp_path / "icon.png"
    Image.new("RGB", (1920, 1080), (0, 0, 255)).save(cover)
    Image.new("RGB", (800, 800), (255, 0, 0)).save(icon)

    written = generate_dkb_artwork(tmp_path / "sce_sys", options=ArtworkOptions(cover_image=cover, icon_image=icon))

    with Image.open(written["icon0.png"]) as im:
        assert im.size == (512, 512)
        assert im.convert("RGB").getpixel((256, 256)) == (255, 0, 0)
    with Image.open(written["pic1.png"]) as im:
        assert im.convert("RGB").getpixel((960, 540)) == (0, 0, 255)


def test_fetch_artwork_url_rejects_non_http_and_non_images(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Image = pytest.importorskip("PIL.Image")
    import io
    import urllib.request

    from builder import cli

    with pytest.raises(ValueError):
        cli.fetch_artwork_url("file:///etc/passwd", "cover", tmp_path)

    payload = {"data": b"<html>not an image</html>"}

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: _Resp(payload["data"]))
    with pytest.raises(ValueError):
        cli.fetch_artwork_url("https://example.invalid/a.png", "cover", tmp_path)

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(buf, format="PNG")
    payload["data"] = buf.getvalue()
    out = cli.fetch_artwork_url("https://example.invalid/a", "icon", tmp_path)
    assert out == tmp_path / "icon.png" and out.read_bytes() == payload["data"]
