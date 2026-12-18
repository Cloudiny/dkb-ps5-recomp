# dkb-ps5-recomp — Tests for static Vulkan RADV ICD dispatch generator & PS5 cross-compile.
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GEN_SCRIPT = PROJECT_ROOT / "scripts" / "gen_dkb_vk_dispatch.py"
OUT_C = PROJECT_ROOT / "ps5" / "dkb_vk_dispatch.c"
PS5_DIR = PROJECT_ROOT / "ps5"
SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
CLANG = SDK_DIR / "tools" / "bin" / "clang"
LLVM_NM = SDK_DIR / "tools" / "bin" / "llvm-nm"
STAGED_HEADERS_DIR = PROJECT_ROOT / "build" / "ps5-headers"
VK_CORE_H = STAGED_HEADERS_DIR / "vulkan" / "vulkan_core.h"
VMA_H = STAGED_HEADERS_DIR / "vma" / "vk_mem_alloc.h"
_VENDORED_UPSTREAM = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
UPSTREAM_RUNTIME_DIR = (_VENDORED_UPSTREAM if _VENDORED_UPSTREAM.is_dir() else (PROJECT_ROOT.parent / "dkb-pc-recomp")) / "runtime"

LEGACY_TOKENS: tuple[str, ...] = (
    "o" "ot",
    "l" "ongshot",
    "t" "otk",
    "hy" "rule",
    "PPSA" "99198",
    "PPSA" "99199",
)
LEGACY_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(tok) for tok in LEGACY_TOKENS) + r")\b",
    re.IGNORECASE,
)

REQUIRED_EXPLICIT_SYMBOLS: tuple[str, ...] = (
    "dkb_vk_dispatch_reset",
    "vkGetInstanceProcAddr",
    "vkGetDeviceProcAddr",
    "vkCreateInstance",
    "vkDestroyInstance",
    "vkCreateDevice",
    "vkDestroyDevice",
    "vkCmdDraw",
    "vkCmdDispatch",
    "vkCmdPushDescriptorSetKHR",
    "vkGetMemoryHostPointerPropertiesEXT",
    "vkCmdWriteBufferMarkerAMD",
    "vkGetPhysicalDeviceDisplayPropertiesKHR",
    "vkGetDisplayModePropertiesKHR",
    "vkCreateDisplayPlaneSurfaceKHR",
    "vkGetPhysicalDeviceDisplayPlanePropertiesKHR",
    "vkGetDisplayPlaneSupportedDisplaysKHR",
    "vkCreateSwapchainKHR",
    "vkDestroySwapchainKHR",
    "vkGetSwapchainImagesKHR",
    "vkAcquireNextImageKHR",
    "vkQueuePresentKHR",
    "vkGetPhysicalDeviceSurfaceSupportKHR",
    "vkGetPhysicalDeviceSurfaceCapabilitiesKHR",
    "vkGetPhysicalDeviceSurfaceFormatsKHR",
    "vkGetPhysicalDeviceSurfacePresentModesKHR",
    "vkDestroySurfaceKHR",
)


def _vulkan_core_prototypes() -> set[str]:
    text = VK_CORE_H.read_text(encoding="utf-8")
    return set(
        re.findall(
            r"VKAPI_ATTR\s+[A-Za-z0-9_*\s]+?\s+VKAPI_CALL\s+(vk[A-Z][A-Za-z0-9_]*)\s*\(",
            text,
        )
    )


def _expected_runtime_vk_symbols() -> set[str]:
    assert UPSTREAM_RUNTIME_DIR.is_dir(), f"Missing upstream runtime: {UPSTREAM_RUNTIME_DIR}"
    protos = _vulkan_core_prototypes()
    excluded = {"vk_dlssg.cpp", "vk_xess.c", "vk_fsr4fi.c"}
    files: list[Path] = sorted(
        [p for p in UPSTREAM_RUNTIME_DIR.glob("vk_*.c") if p.name not in excluded]
        + [p for p in UPSTREAM_RUNTIME_DIR.glob("vk_*.cpp") if p.name not in excluded]
        + list((UPSTREAM_RUNTIME_DIR / "ui").glob("*.cpp"))
        + [UPSTREAM_RUNTIME_DIR / "third_party" / "imgui" / "backends" / "imgui_impl_vulkan.cpp"]
    )
    if VMA_H.is_file():
        files.append(VMA_H)

    found: set[str] = set()
    for path in files:
        if not path.is_file():
            continue
        txt = path.read_text(encoding="utf-8", errors="ignore")
        for sym in re.findall(r"\b(vk[A-Z][A-Za-z0-9_]*)\b", txt):
            if sym in protos:
                found.add(sym)
    return found


def _cross_compile_dispatch(src: Path, obj: Path, depfile: Path) -> None:
    kit_data = json.loads((KIT_DIR / "kit.json").read_text(encoding="utf-8"))
    target_flags = [flag.replace("{kit}", str(KIT_DIR)) for flag in kit_data["target_flags"]]
    cmd = [
        str(CLANG),
        *target_flags,
        "-march=znver2",
        "-ffp-contract=off",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-isystem",
        str(STAGED_HEADERS_DIR),
        f"-I{PS5_DIR}",
        "-MD",
        "-MF",
        str(depfile),
        "-c",
        str(src),
        "-o",
        str(obj),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, (
        f"clang cross-compile failed (rc={res.returncode}):\n"
        f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    )
    assert res.stderr.strip() == "", f"Unexpected compiler warnings/stderr:\n{res.stderr}"
    assert obj.is_file() and obj.stat().st_size > 0


def test_generator_produces_gpl3_clean_dispatch_c(tmp_path: Path) -> None:
    assert GEN_SCRIPT.is_file(), f"Missing generator script: {GEN_SCRIPT}"
    generated_copy = tmp_path / "dkb_vk_dispatch.c"
    res = subprocess.run(
        [sys.executable, str(GEN_SCRIPT), "--out", str(generated_copy)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Generator failed:\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    assert generated_copy.is_file()
    assert OUT_C.is_file(), f"Missing checked-in generated file: {OUT_C}"

    text = generated_copy.read_text(encoding="utf-8")
    assert text == OUT_C.read_text(encoding="utf-8"), (
        f"{OUT_C} is out of sync with {GEN_SCRIPT}; re-run scripts/gen_dkb_vk_dispatch.py"
    )
    assert "SPDX-License-Identifier: GPL-3.0-or-later" in text
    assert LEGACY_PATTERN.findall(text) == []

    for required_token in (
        "vk_icdGetInstanceProcAddr",
        "g_dkb_vk_instance",
        "g_dkb_vk_device",
        "g_dkb_vk_get_dev_proc",
        "dkb_vk_dispatch_reset",
    ):
        assert required_token in text, f"Missing required dispatch symbol/state: {required_token}"


def test_cross_compile_and_zero_usr_include_leakage(tmp_path: Path) -> None:
    assert OUT_C.is_file(), f"Missing {OUT_C}"
    obj = tmp_path / "dkb_vk_dispatch.o"
    depfile = tmp_path / "dkb_vk_dispatch.d"
    _cross_compile_dispatch(OUT_C, obj, depfile)

    deps_text = depfile.read_text(encoding="utf-8")
    for line in deps_text.splitlines():
        for token in line.replace("\\", "").split():
            if token.endswith(":"):
                continue
            assert not token.startswith("/usr/include/"), (
                f"Header leakage from /usr/include detected: {token}"
            )


def test_defined_symbols_cover_runtime_and_wsi(tmp_path: Path) -> None:
    assert OUT_C.is_file(), f"Missing {OUT_C}"
    obj = tmp_path / "dkb_vk_dispatch.o"
    depfile = tmp_path / "dkb_vk_dispatch.d"
    _cross_compile_dispatch(OUT_C, obj, depfile)

    nm_res = subprocess.run(
        [str(LLVM_NM), "--defined-only", "-g", str(obj)],
        capture_output=True,
        text=True,
        check=True,
    )
    defined: set[str] = set()
    for line in nm_res.stdout.splitlines():
        parts = line.strip().split()
        if len(parts) >= 3:
            defined.add(parts[-1])

    for sym in REQUIRED_EXPLICIT_SYMBOLS:
        assert sym in defined, f"Missing required exported symbol: {sym}"

    runtime_vk_syms = _expected_runtime_vk_symbols()
    assert len(runtime_vk_syms) >= 170, (
        f"Expected at least 170 runtime vk* symbols, found {len(runtime_vk_syms)}"
    )
    missing = sorted(runtime_vk_syms - defined)
    assert missing == [], f"Missing runtime vk* symbols in dkb_vk_dispatch.o: {missing}"


def test_generation_invalidation_and_reset_behavior(tmp_path: Path) -> None:
    assert OUT_C.is_file(), f"Missing {OUT_C}"
    host_cc = shutil.which("cc") or shutil.which("clang")
    if not host_cc:
        pytest.skip("No host C compiler available for behavioral harness")

    harness = tmp_path / "test_harness.c"
    harness.write_text(
        r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <vulkan/vulkan.h>

void dkb_vk_dispatch_reset(void);

static int g_draw_gen1_calls = 0;
static int g_draw_gen2_calls = 0;
static int g_inst_gen = 0;
static int g_dev_gen = 0;
static VkInstance g_fake_inst = (VkInstance)(uintptr_t)0x1001;
static VkDevice g_fake_dev1 = (VkDevice)(uintptr_t)0x2001;
static VkDevice g_fake_dev2 = (VkDevice)(uintptr_t)0x2002;
static VkDevice g_last_gdpa_dev = VK_NULL_HANDLE;
static VkInstance g_last_icd_gdpa_inst = VK_NULL_HANDLE;

static VKAPI_ATTR void VKAPI_CALL fake_draw_gen1(
    VkCommandBuffer cb, uint32_t vc, uint32_t ic, uint32_t fv, uint32_t fi) {
    (void)cb; (void)vc; (void)ic; (void)fv; (void)fi;
    g_draw_gen1_calls++;
}

static VKAPI_ATTR void VKAPI_CALL fake_draw_gen2(
    VkCommandBuffer cb, uint32_t vc, uint32_t ic, uint32_t fv, uint32_t fi) {
    (void)cb; (void)vc; (void)ic; (void)fv; (void)fi;
    g_draw_gen2_calls++;
}

static VKAPI_ATTR VkResult VKAPI_CALL fake_create_instance(
    const VkInstanceCreateInfo *ci, const VkAllocationCallbacks *alloc, VkInstance *out) {
    (void)ci; (void)alloc;
    g_inst_gen++;
    *out = (VkInstance)(uintptr_t)(0x1000 + g_inst_gen);
    g_fake_inst = *out;
    return VK_SUCCESS;
}

static VKAPI_ATTR void VKAPI_CALL fake_destroy_instance(
    VkInstance inst, const VkAllocationCallbacks *alloc) {
    (void)inst; (void)alloc;
}

static VKAPI_ATTR VkResult VKAPI_CALL fake_create_device(
    VkPhysicalDevice pd, const VkDeviceCreateInfo *ci, const VkAllocationCallbacks *alloc, VkDevice *out) {
    (void)pd; (void)ci; (void)alloc;
    g_dev_gen++;
    *out = (g_dev_gen == 1) ? g_fake_dev1 : g_fake_dev2;
    return VK_SUCCESS;
}

static VKAPI_ATTR void VKAPI_CALL fake_destroy_device(
    VkDevice dev, const VkAllocationCallbacks *alloc) {
    (void)dev; (void)alloc;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL fake_gdpa(VkDevice dev, const char *name) {
    g_last_gdpa_dev = dev;
    if (strcmp(name, "vkDestroyDevice") == 0) return (PFN_vkVoidFunction)fake_destroy_device;
    if (strcmp(name, "vkCmdDraw") == 0) {
        return (dev == g_fake_dev1) ? (PFN_vkVoidFunction)fake_draw_gen1
                                    : (PFN_vkVoidFunction)fake_draw_gen2;
    }
    return NULL;
}

PFN_vkVoidFunction vk_icdGetInstanceProcAddr(VkInstance inst, const char *name) {
    if (strcmp(name, "vkCreateInstance") == 0) return (PFN_vkVoidFunction)fake_create_instance;
    if (strcmp(name, "vkDestroyInstance") == 0) return (PFN_vkVoidFunction)fake_destroy_instance;
    if (strcmp(name, "vkCreateDevice") == 0) return (PFN_vkVoidFunction)fake_create_device;
    if (strcmp(name, "vkGetDeviceProcAddr") == 0) {
        g_last_icd_gdpa_inst = inst;
        return (PFN_vkVoidFunction)fake_gdpa;
    }
    return NULL;
}

int main(void) {
    VkInstance inst = VK_NULL_HANDLE;
    VkInstanceCreateInfo ici;
    memset(&ici, 0, sizeof(ici));
    ici.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
    assert(vkCreateInstance(&ici, NULL, &inst) == VK_SUCCESS);
    assert(inst != VK_NULL_HANDLE);

    assert(vkGetInstanceProcAddr(inst, "vkCreateDevice") == (PFN_vkVoidFunction)fake_create_device);

    VkDevice dev1 = VK_NULL_HANDLE;
    VkDeviceCreateInfo dci;
    memset(&dci, 0, sizeof(dci));
    dci.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO;
    assert(vkCreateDevice((VkPhysicalDevice)(uintptr_t)0x3001, &dci, NULL, &dev1) == VK_SUCCESS);
    assert(dev1 == g_fake_dev1);

    assert(vkGetDeviceProcAddr(dev1, "vkCmdDraw") == (PFN_vkVoidFunction)fake_draw_gen1);
    assert(g_last_icd_gdpa_inst == inst);
    assert(g_last_gdpa_dev == dev1);

    VkCommandBuffer cb = (VkCommandBuffer)(uintptr_t)0x4001;
    vkCmdDraw(cb, 3, 1, 0, 0);
    vkCmdDraw(cb, 3, 1, 0, 0);
    assert(g_draw_gen1_calls == 2);
    assert(g_draw_gen2_calls == 0);

    vkDestroyDevice(dev1, NULL);

    VkDevice dev2 = VK_NULL_HANDLE;
    assert(vkCreateDevice((VkPhysicalDevice)(uintptr_t)0x3001, &dci, NULL, &dev2) == VK_SUCCESS);
    assert(dev2 == g_fake_dev2);

    vkCmdDraw(cb, 3, 1, 0, 0);
    assert(g_draw_gen1_calls == 2);
    assert(g_draw_gen2_calls == 1);

    dkb_vk_dispatch_reset();
    assert(vkGetDeviceProcAddr(dev2, "vkCmdDraw") == NULL);

    vkDestroyInstance(inst, NULL);
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "test_harness"
    cmd = [
        host_cc,
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-isystem",
        str(STAGED_HEADERS_DIR),
        str(OUT_C),
        str(harness),
        "-o",
        str(exe),
    ]
    comp = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert comp.returncode == 0, (
        f"Host harness compile failed:\nstdout:\n{comp.stdout}\nstderr:\n{comp.stderr}"
    )
    run = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    assert run.returncode == 0, f"Host harness failed:\nstdout:\n{run.stdout}\nstderr:\n{run.stderr}"


def test_host_memory_import_backs_and_blocks_unbacked_va(tmp_path: Path) -> None:
    """Verify vkAllocateMemory & vkGetMemoryHostPointerPropertiesEXT gate RADV on dkb_ps5_mem_back_import."""
    text = OUT_C.read_text(encoding="utf-8")
    assert "dkb_ps5_mem_back_import" in text
    assert "VK_ERROR_OUT_OF_HOST_MEMORY" in text
    assert "VK_ERROR_INVALID_EXTERNAL_HANDLE" in text

    mem_c = (PROJECT_ROOT / "ps5" / "dkb_mem_ps5.c").read_text(encoding="utf-8")
    plat_h = (PROJECT_ROOT / "ps5" / "dkb_plat_ps5.h").read_text(encoding="utf-8")
    assert "int dkb_ps5_mem_back_import(uint64_t addr, uint64_t n)" in plat_h
    assert "int dkb_ps5_mem_back_import(uint64_t addr, uint64_t n)" in mem_c

    host_cc = shutil.which("cc") or shutil.which("clang")
    if not host_cc:
        pytest.skip("No host C compiler available for host-import behavioral harness")

    harness = tmp_path / "test_import_gate.c"
    harness.write_text(
        r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <vulkan/vulkan.h>

void dkb_vk_dispatch_reset(void);

static int g_back_result = 0;
static int g_back_calls = 0;
static uint64_t g_last_addr = 0;
static uint64_t g_last_len = 0;
static int g_icd_alloc_calls = 0;
static int g_icd_props_calls = 0;

int dkb_ps5_mem_back_import(uint64_t addr, uint64_t n) {
    g_back_calls++;
    g_last_addr = addr;
    g_last_len = n;
    return g_back_result;
}

static VKAPI_ATTR VkResult VKAPI_CALL fake_alloc(
    VkDevice dev, const VkMemoryAllocateInfo *ai, const VkAllocationCallbacks *alloc, VkDeviceMemory *mem) {
    (void)dev; (void)ai; (void)alloc;
    g_icd_alloc_calls++;
    *mem = (VkDeviceMemory)(uintptr_t)0x9001;
    return VK_SUCCESS;
}

static VKAPI_ATTR VkResult VKAPI_CALL fake_props(
    VkDevice dev, VkExternalMemoryHandleTypeFlagBits ht, const void *ptr, VkMemoryHostPointerPropertiesEXT *props) {
    (void)dev; (void)ht; (void)ptr; (void)props;
    g_icd_props_calls++;
    return VK_SUCCESS;
}

static VKAPI_ATTR VkResult VKAPI_CALL fake_create_instance(
    const VkInstanceCreateInfo *ci, const VkAllocationCallbacks *alloc, VkInstance *out) {
    (void)ci; (void)alloc;
    *out = (VkInstance)(uintptr_t)0x1001;
    return VK_SUCCESS;
}

static VKAPI_ATTR VkResult VKAPI_CALL fake_create_device(
    VkPhysicalDevice pd, const VkDeviceCreateInfo *ci, const VkAllocationCallbacks *alloc, VkDevice *out) {
    (void)pd; (void)ci; (void)alloc;
    *out = (VkDevice)(uintptr_t)0x2001;
    return VK_SUCCESS;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL fake_gdpa(VkDevice dev, const char *name) {
    (void)dev;
    if (strcmp(name, "vkAllocateMemory") == 0) return (PFN_vkVoidFunction)fake_alloc;
    if (strcmp(name, "vkGetMemoryHostPointerPropertiesEXT") == 0) return (PFN_vkVoidFunction)fake_props;
    return NULL;
}

PFN_vkVoidFunction vk_icdGetInstanceProcAddr(VkInstance inst, const char *name) {
    (void)inst;
    if (strcmp(name, "vkCreateInstance") == 0) return (PFN_vkVoidFunction)fake_create_instance;
    if (strcmp(name, "vkCreateDevice") == 0) return (PFN_vkVoidFunction)fake_create_device;
    if (strcmp(name, "vkGetDeviceProcAddr") == 0) return (PFN_vkVoidFunction)fake_gdpa;
    return NULL;
}

int main(void) {
    VkInstance inst = VK_NULL_HANDLE;
    VkInstanceCreateInfo ici = { .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO };
    assert(vkCreateInstance(&ici, NULL, &inst) == VK_SUCCESS);

    VkDevice dev = VK_NULL_HANDLE;
    VkDeviceCreateInfo dci = { .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO };
    assert(vkCreateDevice((VkPhysicalDevice)(uintptr_t)0x3001, &dci, NULL, &dev) == VK_SUCCESS);

    VkImportMemoryHostPointerInfoEXT imp = {
        .sType = VK_STRUCTURE_TYPE_IMPORT_MEMORY_HOST_POINTER_INFO_EXT,
        .pHostPointer = (void *)(uintptr_t)0x447bbc000ULL,
    };
    VkMemoryAllocateInfo ai = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .pNext = &imp,
        .allocationSize = 0x44000ULL,
    };
    VkDeviceMemory mem = VK_NULL_HANDLE;

    /* Backing failure MUST abort before reaching RADV ICD (prevents PS5 kernel panic). */
    g_back_result = 0;
    assert(vkAllocateMemory(dev, &ai, NULL, &mem) == VK_ERROR_OUT_OF_HOST_MEMORY);
    assert(g_back_calls == 1);
    assert(g_last_addr == 0x447bbc000ULL && g_last_len == 0x44000ULL);
    assert(g_icd_alloc_calls == 0);

    VkMemoryHostPointerPropertiesEXT props = { .sType = VK_STRUCTURE_TYPE_MEMORY_HOST_POINTER_PROPERTIES_EXT };
    assert(vkGetMemoryHostPointerPropertiesEXT(dev, VK_EXTERNAL_MEMORY_HANDLE_TYPE_HOST_ALLOCATION_BIT_EXT,
           (void *)(uintptr_t)0x447bbc000ULL, &props) == VK_ERROR_INVALID_EXTERNAL_HANDLE);
    assert(g_icd_props_calls == 0);

    /* Backing success proceeds into ICD normally. */
    g_back_result = 1;
    assert(vkAllocateMemory(dev, &ai, NULL, &mem) == VK_SUCCESS);
    assert(g_icd_alloc_calls == 1);
    assert(vkGetMemoryHostPointerPropertiesEXT(dev, VK_EXTERNAL_MEMORY_HANDLE_TYPE_HOST_ALLOCATION_BIT_EXT,
           (void *)(uintptr_t)0x447bbc000ULL, &props) == VK_SUCCESS);
    assert(g_icd_props_calls == 1);
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "test_import_gate"
    comp = subprocess.run(
        [host_cc, "-O2", "-Wall", "-Wextra", "-Werror", "-isystem", str(STAGED_HEADERS_DIR),
         str(OUT_C), str(harness), "-o", str(exe)],
        capture_output=True, text=True, check=False,
    )
    assert comp.returncode == 0, f"Compile failed:\n{comp.stderr}"
    run = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    assert run.returncode == 0, f"Run failed:\n{run.stderr}"
