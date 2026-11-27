from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
PS5_INCLUDE_DIR = PROJECT_ROOT / "ps5" / "include"
SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
CLANG = SDK_DIR / "tools" / "bin" / "clang"
DEFAULT_STAGED_DIR = PROJECT_ROOT / "build" / "ps5-headers"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import setup_ps5_headers  # noqa: E402

EXPECTED_SHIM_HEADERS: tuple[str, ...] = (
    "SDL3/SDL.h",
    "SDL3/SDL_vulkan.h",
    "SDL3/SDL_clipboard.h",
    "SDL3/SDL_gamepad.h",
    "SDL3/SDL_version.h",
    "vpx/vpx_decoder.h",
    "vpx/vp8dx.h",
)

EXPECTED_TOP_LEVEL_ENTRIES: tuple[str, ...] = (
    "opus",
    "vk_video",
    "vma",
    "vulkan",
    "zstd.h",
    "zstd_errors.h",
)

FORBIDDEN_GLIBC_HEADERS: tuple[str, ...] = (
    "stdio.h",
    "stdlib.h",
    "string.h",
    "stdint.h",
    "pthread.h",
    "unistd.h",
    "features.h",
)


def test_stage_ps5_headers_creates_only_allowed_entries(tmp_path: Path) -> None:
    fake_vma = tmp_path / "src_vma" / "vk_mem_alloc.h"
    fake_vma.parent.mkdir(parents=True)
    fake_vma.write_text("// stub VMA header\n", encoding="utf-8")

    out_dir = tmp_path / "ps5-headers"
    setup_ps5_headers.stage_ps5_headers(out_dir, vma_header=fake_vma)

    top_entries = sorted(p.name for p in out_dir.iterdir())
    assert top_entries == list(EXPECTED_TOP_LEVEL_ENTRIES)

    assert (out_dir / "vulkan").is_symlink()
    assert (out_dir / "vulkan").resolve() == Path("/usr/include/vulkan").resolve()
    assert (out_dir / "vk_video").is_symlink()
    assert (out_dir / "vk_video").resolve() == Path("/usr/include/vk_video").resolve()
    assert (out_dir / "opus").is_symlink()
    assert (out_dir / "opus").resolve() == Path("/usr/include/opus").resolve()
    assert (out_dir / "zstd.h").is_symlink()
    assert (out_dir / "zstd.h").resolve() == Path("/usr/include/zstd.h").resolve()
    assert (out_dir / "zstd_errors.h").is_symlink()
    assert (out_dir / "zstd_errors.h").resolve() == Path("/usr/include/zstd_errors.h").resolve()

    vma_entries = sorted(p.name for p in (out_dir / "vma").iterdir())
    assert vma_entries == ["vk_mem_alloc.h"]
    assert (out_dir / "vma" / "vk_mem_alloc.h").is_file()

    for forbidden in FORBIDDEN_GLIBC_HEADERS:
        assert not (out_dir / forbidden).exists()


def test_stage_ps5_headers_uses_dkb_vma_header_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_vma = tmp_path / "env_vma" / "vk_mem_alloc.h"
    fake_vma.parent.mkdir(parents=True)
    fake_vma.write_text("#define DKB_TEST_VMA_MARKER 1\n", encoding="utf-8")

    monkeypatch.setenv("DKB_VMA_HEADER", str(fake_vma))
    out_dir = tmp_path / "staged-env"
    setup_ps5_headers.stage_ps5_headers(out_dir)

    staged_vma = out_dir / "vma" / "vk_mem_alloc.h"
    assert staged_vma.is_file()
    assert "DKB_TEST_VMA_MARKER" in staged_vma.read_text(encoding="utf-8")


def test_ps5_shim_headers_exist_with_gpl3_license() -> None:
    for rel in EXPECTED_SHIM_HEADERS:
        path = PS5_INCLUDE_DIR / rel
        assert path.is_file(), f"Missing PS5 shim header: {path}"
        content = path.read_text(encoding="utf-8")
        assert "GPL-3.0-or-later" in content, f"{path} missing SPDX GPL-3.0-or-later header"


def _resolve_staged_headers_dir(tmp_path: Path) -> Path:
    if (DEFAULT_STAGED_DIR / "vma" / "vk_mem_alloc.h").is_file():
        return DEFAULT_STAGED_DIR
    out_dir = tmp_path / "ps5-headers"
    setup_ps5_headers.stage_ps5_headers(out_dir)
    return out_dir


def _load_target_flags() -> list[str]:
    kit_json = KIT_DIR / "kit.json"
    assert kit_json.is_file(), f"Missing PS5 SDK kit.json: {kit_json}"
    assert CLANG.is_file(), f"Missing PS5 SDK clang: {CLANG}"
    kit_data = json.loads(kit_json.read_text(encoding="utf-8"))
    return [flag.replace("{kit}", str(KIT_DIR)) for flag in kit_data["target_flags"]]


def test_cross_compile_c_and_cpp20_probes_with_isolated_headers(tmp_path: Path) -> None:
    staged_dir = _resolve_staged_headers_dir(tmp_path)
    target_flags = _load_target_flags()

    c_probe = tmp_path / "probe.c"
    c_probe.write_text(
        """
#include <vulkan/vulkan.h>
#include <opus/opus.h>
#include <zstd.h>
#include <SDL3/SDL.h>
#include <SDL3/SDL_gamepad.h>
#include <SDL3/SDL_vulkan.h>
#include <SDL3/SDL_clipboard.h>
#include <SDL3/SDL_version.h>
#include <vpx/vpx_decoder.h>
#include <vpx/vp8dx.h>

#if !SDL_VERSION_ATLEAST(3, 4, 18)
#error "Expected SDL_VERSION_ATLEAST(3, 4, 18)"
#endif

static void SDLCALL dummy_audio_cb(void *userdata, SDL_AudioStream *stream, int additional, int total) {
    (void)userdata;
    (void)stream;
    (void)additional;
    (void)total;
}

int probe_fn(void) {
    SDL_AudioSpec spec = {SDL_AUDIO_F32, 2, 48000};
    SDL_Event ev = {0};
    ev.type = SDL_EVENT_KEY_DOWN;
    ev.key.scancode = SDL_SCANCODE_ESCAPE;
    ev.key.key = SDLK_ESCAPE;
    ev.key.down = true;
    ev.key.repeat = false;

    SDL_VirtualJoystickDesc vdesc;
    SDL_INIT_INTERFACE(&vdesc);
    vdesc.type = SDL_JOYSTICK_TYPE_GAMEPAD;
    vdesc.naxes = SDL_GAMEPAD_AXIS_COUNT;
    vdesc.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;

    vpx_codec_dec_cfg_t cfg = {2u, 960u, 540u};
    vpx_codec_ctx_t ctx = {0};
    (void)spec;
    (void)ev;
    (void)vdesc;
    (void)cfg;
    (void)ctx;
    (void)dummy_audio_cb;
    (void)VPX_IMG_FMT_I420;
    (void)VPX_PLANE_Y;
    (void)VP9D_SET_ROW_MT;
    (void)ZSTD_VERSION_NUMBER;
    (void)OPUS_OK;
    return VK_SUCCESS == 0 ? 0 : 1;
}
""",
        encoding="utf-8",
    )

    cpp_probe = tmp_path / "probe.cpp"
    cpp_probe.write_text(
        """
#define VMA_STATIC_VULKAN_FUNCTIONS 0
#define VMA_DYNAMIC_VULKAN_FUNCTIONS 1
#include <vulkan/vulkan.h>
#include <vk_mem_alloc.h>
#include <SDL3/SDL.h>
#include <SDL3/SDL_gamepad.h>
#include <SDL3/SDL_version.h>

static_assert(SDL_VERSION_ATLEAST(3, 4, 18), "SDL version macro in C++20");

int probe_cpp(VmaAllocator allocator) {
    SDL_GamepadType gt = SDL_GAMEPAD_TYPE_STEAM;
    return allocator == VK_NULL_HANDLE && gt == SDL_GAMEPAD_TYPE_STEAM ? 0 : 1;
}
""",
        encoding="utf-8",
    )

    common_flags = [
        str(CLANG),
        *target_flags,
        "-march=znver2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-isystem",
        str(staged_dir),
        "-isystem",
        str(staged_dir / "vma"),
        f"-I{PS5_INCLUDE_DIR}",
    ]
    assert "/usr/include" not in common_flags

    c_obj = tmp_path / "probe_c.o"
    c_cmd = [*common_flags, "-H", "-c", str(c_probe), "-o", str(c_obj)]
    c_res = subprocess.run(c_cmd, capture_output=True, text=True, check=False)
    assert c_res.returncode == 0, (
        f"C probe failed (rc={c_res.returncode}):\nstdout:\n{c_res.stdout}\nstderr:\n{c_res.stderr}"
    )
    assert c_obj.is_file() and c_obj.stat().st_size > 0
    for forbidden in FORBIDDEN_GLIBC_HEADERS:
        assert f"/usr/include/{forbidden}" not in c_res.stderr, (
            f"Host glibc header /usr/include/{forbidden} leaked into C probe"
        )

    c_order_probe = tmp_path / "probe_sdl_before_vk.c"
    c_order_probe.write_text(
        """
#include <SDL3/SDL.h>
#include <SDL3/SDL_vulkan.h>
#include <vulkan/vulkan.h>

int probe_order(SDL_Window *win, VkInstance inst, VkSurfaceKHR *surf) {
    return SDL_Vulkan_CreateSurface(win, inst, NULL, surf) ? 0 : 1;
}
""",
        encoding="utf-8",
    )
    c_order_obj = tmp_path / "probe_order.o"
    c_order_res = subprocess.run(
        [*common_flags, "-c", str(c_order_probe), "-o", str(c_order_obj)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert c_order_res.returncode == 0, (
        f"C SDL-before-Vulkan order probe failed (rc={c_order_res.returncode}):\n"
        f"stdout:\n{c_order_res.stdout}\nstderr:\n{c_order_res.stderr}"
    )

    cpp_obj = tmp_path / "probe_cpp.o"
    cpp_cmd = [*common_flags, "-H", "-std=c++20", "-c", str(cpp_probe), "-o", str(cpp_obj)]
    cpp_res = subprocess.run(cpp_cmd, capture_output=True, text=True, check=False)
    assert cpp_res.returncode == 0, (
        f"C++20 probe failed (rc={cpp_res.returncode}):\nstdout:\n{cpp_res.stdout}\nstderr:\n{cpp_res.stderr}"
    )
    assert cpp_obj.is_file() and cpp_obj.stat().st_size > 0
    for forbidden in FORBIDDEN_GLIBC_HEADERS:
        assert f"/usr/include/{forbidden}" not in cpp_res.stderr, (
            f"Host glibc header /usr/include/{forbidden} leaked into C++20 probe"
        )

    cpp_gamepad_probe = tmp_path / "probe_gamepad_standalone.cpp"
    cpp_gamepad_probe.write_text(
        """
#include <SDL3/SDL_gamepad.h>
#include <SDL3/SDL_version.h>

static_assert(SDL_VERSION_ATLEAST(3, 4, 18), "SDL_VERSION_ATLEAST");

int probe_pad(SDL_Gamepad *pad) {
    return SDL_GetGamepadType(pad) == SDL_GAMEPAD_TYPE_STEAM ? 1 : 0;
}
""",
        encoding="utf-8",
    )
    cpp_pad_obj = tmp_path / "probe_pad.o"
    cpp_pad_res = subprocess.run(
        [*common_flags, "-std=c++20", "-c", str(cpp_gamepad_probe), "-o", str(cpp_pad_obj)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cpp_pad_res.returncode == 0, (
        f"C++20 standalone SDL_gamepad probe failed (rc={cpp_pad_res.returncode}):\n"
        f"stdout:\n{cpp_pad_res.stdout}\nstderr:\n{cpp_pad_res.stderr}"
    )
