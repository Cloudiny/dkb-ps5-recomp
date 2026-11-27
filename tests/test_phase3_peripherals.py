# dkb-ps5-recomp — Phase 3 tests for DualSense 1P/2P, libSceAudioOut 240<->256, VP9 libavcodec, and SDL3 shim.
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
BUILD_DKB_SCRIPT = SCRIPTS_DIR / "build_dkb_ps5.py"
UPSTREAM_RUNTIME = PROJECT_ROOT.parent / "dkb-pc-recomp" / "runtime"
STAGED_HEADERS_DIR = PROJECT_ROOT / "build" / "ps5-headers"

SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
TOOLS_DIR = SDK_DIR / "tools" / "bin"
CLANG = TOOLS_DIR / "clang"
LLVM_NM = TOOLS_DIR / "llvm-nm"

VULKAN_ARCHIVE = PROJECT_ROOT / "build" / "libdkbrt_ps5.a"
VULKAN_MANIFEST = PROJECT_ROOT / "build" / "vulkan" / "runtime_manifest.json"
VULKAN_LINK_DIR = PROJECT_ROOT / "build" / "vulkan" / "link_check"
VULKAN_LINK_ELF = VULKAN_LINK_DIR / "link_check.elf"
VULKAN_LINK_MAP = VULKAN_LINK_DIR / "link_check.map"
VULKAN_LINK_RSP = VULKAN_LINK_DIR / "link.rsp"

PHASE3_SOURCES: tuple[str, ...] = (
    "dkb_input_ps5.c",
    "dkb_audio_ps5.c",
    "dkb_video_ps5.c",
    "dkb_sdl_shim.c",
)

STRONG_REQUIRED_SYMBOLS: tuple[str, ...] = (
    "vpx_codec_decode",
    "vpx_codec_vp9_dx",
    "vpx_codec_dec_init_ver",
    "vpx_codec_control_",
    "vpx_codec_get_frame",
    "vpx_codec_destroy",
    "vpx_codec_error",
    "vpx_codec_err_to_string",
    "SDL_Init",
    "SDL_OpenAudioDeviceStream",
    "SDL_PutAudioStreamData",
    "SDL_GetAudioStreamQueued",
    "SDL_GetGamepads",
    "SDL_OpenGamepad",
    "SDL_GetGamepadButton",
    "SDL_GetGamepadAxis",
    "SDL_GetGamepadSensorData",
    "SDL_RumbleGamepad",
    "SDL_PollEvent",
    "text_entry_run",
    "dkb_pad_poll",
)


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


def _unresolved_u_imports(elf: Path) -> list[str]:
    exported = set((KIT_DIR / "link" / "exported.txt").read_text(encoding="utf-8").split())
    nm_res = subprocess.run(
        [str(LLVM_NM), "-D", "--undefined-only", str(elf)],
        capture_output=True,
        text=True,
        check=True,
    )
    unresolved: list[str] = []
    for line in nm_res.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "U":
            sym = parts[1].split("@")[0]
            if sym not in exported:
                unresolved.append(sym)
    return sorted(set(unresolved))


def _archive_symbol_kinds(archive: Path) -> dict[str, set[str]]:
    nm_res = subprocess.run(
        [str(LLVM_NM), "--defined-only", "-g", str(archive)],
        capture_output=True,
        text=True,
        check=True,
    )
    kinds: dict[str, set[str]] = {}
    for line in nm_res.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3:
            _, kind, sym = parts
            kinds.setdefault(sym, set()).add(kind)
    return kinds


def test_phase3_sources_license_hygiene_and_strict_ps5_cross_compile(tmp_path: Path) -> None:
    from test_naming_hygiene import LEGACY_PATTERN

    target_flags = _load_target_flags()
    extra_inc: list[str] = [f"-I{PS5_DIR}", f"-I{PS5_INCLUDE_DIR}"]
    if UPSTREAM_RUNTIME.is_dir():
        extra_inc.extend(
            [
                f"-I{UPSTREAM_RUNTIME}",
                f"-I{UPSTREAM_RUNTIME / 'platform'}",
            ]
        )
    if STAGED_HEADERS_DIR.is_dir():
        extra_inc.extend(["-isystem", str(STAGED_HEADERS_DIR)])

    for name in PHASE3_SOURCES:
        src = PS5_DIR / name
        assert src.is_file(), f"Missing Phase 3 source: {src}"
        text = src.read_text(encoding="utf-8")
        assert "SPDX-License-Identifier: GPL-3.0-or-later" in text, (
            f"{name} missing SPDX-License-Identifier: GPL-3.0-or-later"
        )
        match = LEGACY_PATTERN.search(text)
        assert match is None, f"Legacy token '{match.group(0)}' found in {name}"

        obj = tmp_path / f"{src.stem}.o"
        dep = tmp_path / f"{src.stem}.d"
        cmd = [
            str(CLANG),
            *target_flags,
            "-march=znver2",
            "-ffp-contract=off",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-DDKB_PS5=1",
            "-DDKB_PS5_VULKAN=1",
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
            f"PS5 cross-compile failed for {name} (rc={res.returncode}):\n"
            f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )
        assert obj.is_file() and obj.stat().st_size > 0
        assert dep.is_file()
        leaks = _depfile_usr_include_leaks(dep)
        assert leaks == [], f"Host /usr/include/ leakage in {name}: {leaks}"

    # Verify dkb_input_ps5.c and dkb_audio_ps5.c also compile standalone in Phase 0 smoke mode (-I ps5 only)
    for smoke_name in ("dkb_input_ps5.c", "dkb_audio_ps5.c"):
        src = PS5_DIR / smoke_name
        obj = tmp_path / f"smoke_{src.stem}.o"
        cmd = [
            str(CLANG),
            *target_flags,
            "-march=znver2",
            "-ffp-contract=off",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{PS5_DIR}",
            "-c",
            str(src),
            "-o",
            str(obj),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        assert res.returncode == 0, (
            f"Phase 0 smoke compile failed for {smoke_name}:\n{res.stdout}\n{res.stderr}"
        )


def test_audio_ring_240_to_256_adapter_bit_exact_on_host(tmp_path: Path) -> None:
    audio_src = PS5_DIR / "dkb_audio_ps5.c"
    assert audio_src.is_file(), f"Missing {audio_src}"

    host_cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    assert host_cc is not None, "No host C compiler found for audio ring unit test"

    harness_c = tmp_path / "test_audio_ring.c"
    harness_c.write_text(
        r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DKB_PS5_HOST_TEST 1
#include "dkb_audio_ps5.c"

static int16_t gen_sample(uint64_t frame_idx, int ch) {
    /* Deterministic non-repeating pattern covering positive & negative int16 range */
    uint32_t v = (uint32_t)((frame_idx * 131u + (uint64_t)ch * 17389u) ^ (frame_idx >> 3));
    return (int16_t)((v & 0xFFFFu) - 32768u);
}

static int run_chunk_test(uint32_t push_frames, uint32_t iterations) {
    DkbAudioRing ring;
    dkb_audio_ring_init(&ring);

    int16_t *in_buf = (int16_t *)malloc((size_t)push_frames * 2u * sizeof(int16_t));
    int16_t out_grain[256 * 2];
    if (!in_buf) return 1;

    uint64_t pushed_total = 0;
    uint64_t popped_total = 0;
    uint32_t grains_out = 0;

    for (uint32_t it = 0; it < iterations; ++it) {
        for (uint32_t i = 0; i < push_frames; ++i) {
            in_buf[i * 2u + 0u] = gen_sample(pushed_total + i, 0);
            in_buf[i * 2u + 1u] = gen_sample(pushed_total + i, 1);
        }
        uint32_t pushed = dkb_audio_ring_push_s16(&ring, in_buf, push_frames);
        if (pushed != push_frames) {
            fprintf(stderr, "push_frames=%u iter=%u: expected %u pushed, got %u\n",
                    push_frames, it, push_frames, pushed);
            free(in_buf);
            return 2;
        }
        pushed_total += pushed;

        while (dkb_audio_ring_available(&ring) >= 256u) {
            int ok = dkb_audio_ring_pop_grain_256(&ring, out_grain);
            if (!ok) {
                fprintf(stderr, "pop_grain_256 failed when available >= 256\n");
                free(in_buf);
                return 3;
            }
            for (uint32_t i = 0; i < 256u; ++i) {
                int16_t exp_l = gen_sample(popped_total + i, 0);
                int16_t exp_r = gen_sample(popped_total + i, 1);
                if (out_grain[i * 2u + 0u] != exp_l || out_grain[i * 2u + 1u] != exp_r) {
                    fprintf(stderr,
                            "mismatch at push=%u frame=%llu: got (%d,%d) expected (%d,%d)\n",
                            push_frames, (unsigned long long)(popped_total + i),
                            out_grain[i * 2u + 0u], out_grain[i * 2u + 1u], exp_l, exp_r);
                    free(in_buf);
                    return 4;
                }
            }
            popped_total += 256u;
            grains_out++;
        }
    }

    uint32_t rem = dkb_audio_ring_available(&ring);
    if (popped_total + rem != pushed_total) {
        fprintf(stderr, "conservation mismatch: popped=%llu rem=%u pushed=%llu\n",
                (unsigned long long)popped_total, rem, (unsigned long long)pushed_total);
        free(in_buf);
        return 5;
    }

    /* Verify remaining tail frames are also bit-exact */
    if (rem > 0) {
        int16_t tail[256 * 2];
        uint32_t got = dkb_audio_ring_pop_s16(&ring, tail, rem);
        if (got != rem) {
            free(in_buf);
            return 6;
        }
        for (uint32_t i = 0; i < rem; ++i) {
            int16_t exp_l = gen_sample(popped_total + i, 0);
            int16_t exp_r = gen_sample(popped_total + i, 1);
            if (tail[i * 2u + 0u] != exp_l || tail[i * 2u + 1u] != exp_r) {
                free(in_buf);
                return 7;
            }
        }
    }

    if (dkb_audio_ring_available(&ring) != 0u) {
        free(in_buf);
        return 8;
    }

    printf("PASS push=%u iters=%u total=%llu grains=%u rem=%u\n",
           push_frames, iterations, (unsigned long long)pushed_total, grains_out, rem);
    free(in_buf);
    return 0;
}

int main(void) {
    if (dkb_audio_probe_init() != 1) {
        fprintf(stderr, "dkb_audio_probe_init() != 1\n");
        return 10;
    }
    if (dkb_audio_reported_period() != 480) {
        fprintf(stderr, "expected reported period 480, got %d\n", dkb_audio_reported_period());
        return 11;
    }
    int rc = run_chunk_test(240u, 50u);
    if (rc != 0) return rc;
    rc = run_chunk_test(480u, 50u);
    if (rc != 0) return rc;

    /* Test F32 stereo push + clamping + pop_grain_256 */
    DkbAudioRing ring;
    dkb_audio_ring_init(&ring);
    float f32[256 * 2];
    for (uint32_t i = 0; i < 256u; ++i) {
        f32[i * 2u + 0u] = (i == 0) ? 1.5f : (i == 1) ? -1.5f : 0.5f;
        f32[i * 2u + 1u] = (i == 0) ? -1.0f : 0.25f;
    }
    if (dkb_audio_ring_push_f32(&ring, f32, 256u, 2) != 256u) return 12;
    int16_t out[256 * 2];
    if (!dkb_audio_ring_pop_grain_256(&ring, out)) return 13;
    if (out[0] != 32767 || out[1] != -32767 || out[2] != -32767) {
        fprintf(stderr, "clamp check failed: %d %d %d\n", out[0], out[1], out[2]);
        return 14;
    }
    printf("PASS f32_clamp\n");
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "test_audio_ring"
    compile_res = subprocess.run(
        [
            host_cc,
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{PS5_DIR}",
            str(harness_c),
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert compile_res.returncode == 0, (
        f"Host audio ring test compile failed:\n{compile_res.stdout}\n{compile_res.stderr}"
    )

    run_res = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    assert run_res.returncode == 0, (
        f"Host audio ring test failed (rc={run_res.returncode}):\n"
        f"stdout:\n{run_res.stdout}\nstderr:\n{run_res.stderr}"
    )
    assert "PASS push=240 iters=50 total=12000 grains=46 rem=224" in run_res.stdout
    assert "PASS push=480 iters=50 total=24000 grains=93 rem=192" in run_res.stdout
    assert "PASS f32_clamp" in run_res.stdout


def test_vulkan_runtime_links_phase3_peripherals_with_strong_symbols() -> None:
    res = subprocess.run(
        [sys.executable, str(BUILD_RUNTIME_SCRIPT), "--mode", "vulkan", "--link-check"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, (
        f"build_runtime_ps5.py --mode vulkan --link-check failed (rc={res.returncode}):\n"
        f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    )

    assert VULKAN_MANIFEST.is_file(), f"Missing {VULKAN_MANIFEST}"
    manifest = json.loads(VULKAN_MANIFEST.read_text(encoding="utf-8"))
    assert manifest["failed_count"] == 0
    compiled_names = {Path(p).name for p in manifest["compiled"]}
    for name in PHASE3_SOURCES:
        assert name in compiled_names, f"Phase 3 TU missing from Vulkan runtime manifest: {name}"

    assert VULKAN_ARCHIVE.is_file()
    sym_kinds = _archive_symbol_kinds(VULKAN_ARCHIVE)
    for sym in STRONG_REQUIRED_SYMBOLS:
        kinds = sym_kinds.get(sym, set())
        assert "T" in kinds, f"Expected STRONG 'T' definition for {sym} in {VULKAN_ARCHIVE}, got {kinds}"
        assert "W" not in kinds, f"Found unexpected WEAK 'W' definition for {sym} in {VULKAN_ARCHIVE}: {kinds}"

    assert VULKAN_LINK_ELF.is_file()
    assert _unresolved_u_imports(VULKAN_LINK_ELF) == []

    # Verify FFmpeg + RADV + zstd + opus + ps5platform are wired into link.rsp and linked
    assert VULKAN_LINK_RSP.is_file()
    rsp_text = VULKAN_LINK_RSP.read_text(encoding="utf-8")
    for required_lib in (
        "libavcodec.a",
        "libdav1d.a",
        "libavutil.a",
        "libvulkan_radeon.ps5.a",
        "libzstd.a",
        "opus_",
        "libps5platform.a",
    ):
        assert required_lib in rsp_text, f"Missing {required_lib} in {VULKAN_LINK_RSP}"

    assert VULKAN_LINK_MAP.is_file()
    map_text = VULKAN_LINK_MAP.read_text(encoding="utf-8", errors="replace")
    assert "libavcodec.a" in map_text, "libavcodec.a objects were not pulled into link_check.elf"
    assert "libavutil.a" in map_text, "libavutil.a objects were not pulled into link_check.elf"

    # Verify real PS5 SDK peripheral imports are present in the linked ELF
    nm_dyn = subprocess.run(
        [str(LLVM_NM), "-D", "--undefined-only", str(VULKAN_LINK_ELF)],
        capture_output=True,
        text=True,
        check=True,
    )
    dyn_syms = {
        parts[1].split("@")[0]
        for line in nm_dyn.stdout.splitlines()
        if len(parts := line.split()) == 2 and parts[0] == "U"
    }
    for sce_sym in ("scePadReadState", "sceAudioOutOutput", "sceUserServiceGetLoginUserIdList"):
        assert sce_sym in dyn_syms, f"Expected PS5 SDK import {sce_sym} in {VULKAN_LINK_ELF}"


def test_build_dkb_ps5_wires_ffmpeg_archives_for_vulkan() -> None:
    text = BUILD_DKB_SCRIPT.read_text(encoding="utf-8")
    for lib in ("libavcodec.a", "libdav1d.a", "libavutil.a"):
        assert lib in text, f"scripts/build_dkb_ps5.py missing {lib} for Vulkan link"
