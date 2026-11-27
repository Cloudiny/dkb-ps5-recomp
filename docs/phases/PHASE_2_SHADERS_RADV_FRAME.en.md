> 🌐 **Language / Idioma:** **English** | [Español](PHASE_2_SHADERS_RADV_FRAME.md)

# Phase 2 — Pre-Translated Shaders, RADV `NAVI21` & First Playable Frame

- **Entry Criteria:** Phase 1 passing (`phase-1-verified`) + frozen `vk_caps` tuple from Phase 0 (`phase-0-verified`).
- **Related Docs:** [ARCHITECTURE.en.md](../ARCHITECTURE.en.md) · [Formal Specification](../superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md) · [Prev: Phase 1](PHASE_1_PLATFORM_HEADLESS.en.md) · [Next: Phase 3](PHASE_3_DUALSENSE_FG_BUILDER.en.md)
- **Rollback Checkpoint:** `phase-2-verified`

---

## 1. Objective & Scope of Phase 2

Wire the complete `dkb-pc-recomp` graphics stack (`nvn2_lower.cpp`, `gfx_shader.c`, `vk_device.c`, `vk_memory.c`, `vk_texture.c`, `vk_astc_bc1.c`, `vk_pipeline.c`, `vk_exec*.c`, `vk_present.c`, `vk_crumbs.c`, `vk_fsr3.c`, `vk_fsr3fi.c`) against static `libvulkan_radeon.ps5.a` (`NAVI21`) and `libSceVideoOut`, achieving the first frame and a stable playable path with zero GPU hangs and a DMEM budget `<= 11,796 MiB`.

---

## 2. Static Vulkan Dispatch & Display (`dkb_vk_dispatch.c`, `dkb_display_ps5.c`)

1. **`ps5/dkb_vk_dispatch.c`:**
   - `runtime/vk_device.c` invokes global Vulkan symbols (`vkCreateInstance`, `vkEnumeratePhysicalDevices`, `vkCreateDevice`, etc.) and fetches extension pointers via `vkGetInstanceProcAddr` / `vkGetDeviceProcAddr`.
   - Because PS5 statically links `libvulkan_radeon.ps5.a` (`--whole-archive`) without Khronos `libvulkan.so`, `dkb_vk_dispatch.c` exports the `vk*` entry points consumed by the runtime and VMA, resolving them to the static RADV ICD and injecting the `libSceVideoOut` WSI.
   - Implements the Phase 0 decision for `VK_EXT_external_memory_host` (`vk_device.c:243`):
     - **Path A (zero-copy UMA):** enables `vkGetMemoryHostPointerPropertiesEXT` directly over DMEM (`DKB_SHADOW=0`).
     - **Path B (`shadow_on = 1`):** fallback to the `shadow_pool` path in `vk_memory.c:186,222` (`uma` classification) guarded under `#ifdef __PS5__`, preventing `missing_required()` failures.
2. **`ps5/dkb_display_ps5.c`:**
   - Implements `runtime/gfx_wsys.h` (`wsys_open`, `wsys_surface`, `wsys_client_size`, `wsys_minimized`, `wsys_resize`, `wsys_probe_*`), `runtime/vk.h:258-259` (`gfx_window_vk_extensions`, `gfx_window_vk_presentable`), and window helpers (`gfx_window_dpi`, `gfx_window_monitor_size`, `gfx_window_apply_settings`, `gfx_window_toggle_fullscreen`, `gfx_window_request_close`).
   - Configures `VK_KHR_display` / `libSceVideoOut` at `1920x1080` or `2560x1440` (`vk_present = fifo`), with permanent focus.

---

## 3. Offline Shader Pre-Translation (`shader-cache.pack` + `dkb_xlate.id`) & `nvn2_lower.cpp`

```mermaid
flowchart LR
    PC_DUMP["External user dump (PC)"] --> XLATE["dkb_xlate --serve with Phase 0 vk_caps"]
    XLATE --> PACK["shader-cache.pack (TKSPACK1) + dkb_xlate.id"]
    PACK -->|"Deploy to /data/dkb-ps5/shader-cache/"| PS5_SH["gfx_shader.c pack_open() + plat_file_pread()"]
    PS5_SH --> COMP["vk_pipeline.c -> RADV NAVI21"]
    COMP_N["nvn2_lower.cpp (-femulated-tls, DKC1)"] --> COMP
```

1. **Exact Key Matching (`runtime/gfx_shader.c:168-380`):**
   - `plat_child_start()` returns `NULL`/`ENOSYS` by default on PS5; there is no local subprocess translation on console.
   - The host offline packer (`tools/pack_shader_cache.py`) bundles `.spv`, `.res.json`, `.use`, and `in/*.in` into `shader-cache.pack` (magic `"TKSPACK1"`, `uint32_t count`, 48-byte `PackEnt` entries sorted by `(kind, name)` with `PACK_SPV=1..4`).
   - To prevent 100% cache invalidation, host generation **must lock** the exact `(float64, sbuf_align, subgroup[vs,fs,cs,gs], gather_bits)` tuple measured by `smoke/dkb_ps5_smoke.c` and copy `dkb_xlate.id` (64-char hex SHA-256) beside `/data/dkb-ps5/shader-cache/shader-cache.pack`.
2. **In-Process Compute Lowering (`runtime/nvn2_lower.cpp`):**
   - Cross-compiled natively for `x86_64-sie-ps5` with `libc++.a`, `-femulated-tls`, and `--defsym=__cxa_thread_atexit_impl=ps5___cxa_thread_atexit_impl` (`nvn2_lower`, `nvn2_origin`, `"DKC1"` layout at `NVN2_C0_LAYOUT = 0x860`, and `thread_local memo[256]`).

---

## 4. RADV `NAVI21` Mitigations, ASTC→BC & FSR 3.1 HUDLess

1. **`ps5/dkb_radv_fixes.h` + defaults in `/data/dkb-ps5/dkb.ini`:**
   - `DKB_GPL=0` (`gpl = 0`): forces `VK_EXT_graphics_pipeline_library` and `VK_KHR_pipeline_library` off on RADV (fixing `vk_caps.c:65`, which previously disabled them only on `!vk_caps.amd_sc`).
   - `DKB_FEEDBACK=restart` (`feedback = restart`): keeps `VK_EXT_attachment_feedback_loop_layout` + `VK_KHR_dynamic_rendering_local_read` off (`vk_device.c:549`).
   - `DKB_REPLAY_THREADS=0` (`replay_threads = 0`): disables parallel secondary command buffers and `ParSnap` (`1024`) snapshots.
   - `DKB_VK_SUBGROUP_PIN=1` (`vk_subgroup_pin = 1`): pins RDNA 2 native Wave32.
   - `MESA_SHADER_CACHE_DIR=/data/dkb-ps5/mesa-cache/` with a `2 GiB` cap.
2. **ASTC→BC Transcoding (`runtime/vk_astc_bc1.c` + `runtime/vk_texture.c`):**
   - `DKB_ASTC_BC=1`, `astc_bc = 1`, `astc_bc1 = 1`: `vk_astc_bc_remake()` transcodes ASTC textures to `VK_FORMAT_BC1_RGBA_UNORM_BLOCK` / `VK_FORMAT_BC1_RGBA_SRGB_BLOCK` or `VK_FORMAT_BC3_*_BLOCK`, keeping texture footprint within `2,400 – 3,200 MiB` DMEM (`tex_vram_pressure = 85`).
3. **FSR 3.1.4 Upscaling + HUDLess FI (`runtime/vk_fsr3.c`, `runtime/vk_fsr3fi.c`, `runtime/vk_framegen.c`):**
   - `vk_fsr3.c` runs embedded SPIR-V (`fsr3_*_spv.h`) + `vkCmdPushDescriptorSetKHR` with zero external DLL/SO dependencies.
   - `vk_fsr3fi.c` (17 embedded compute SPIR-V passes) integrates HUDLess capture via `vk_fsr3fi_note_picture()` before the UI pass (`hudless_img[2]` with `fg_hudless_spv.h` in `vk_framegen.c`), defaulting to `frame_gen = off` with opt-in `2x` (`frame_gen_by = fsr3`).
4. **GPU Hang Isolation (`DKB_SKIP_SHADER` + `vk_crumbs.c` + Watchdog):**
   - `runtime/vk_crumbs.c` enables `VK_AMD_buffer_marker` (`PFN_vkCmdWriteBufferMarkerAMD`) and the `BIND_RING` (`DKB_CRUMB_BIND=1` / `VK_CRUMB_BIND`) to log exact reached/completed markers into `/data/dkb-ps5/logs/dkb.log` on any `VK_ERROR_DEVICE_LOST`.
   - A GPU submission watchdog catches queue stalls before triggering a system panic and logs the active pipeline/shader.
   - `DKB_SKIP_SHADER` selectively skips a faulty shader identified via `vk_crumbs.c` during RADV `NAVI21` debugging.

---

## 5. Exit Gate

Phase 2 is verified when on real PS5 Fat/Slim hardware:
- First frame and title → playable level render cleanly on `libSceVideoOut` without texture corruption (`vk_astc_bc1.c`) or `shader-cache.pack` key mismatches (`dkb_xlate.id` matching).
- **15+ minutes** of continuous execution with `upscaler = fsr3`, `gpl = 0`, `replay_threads = 0`, `astc_bc = 1` with zero `VK_ERROR_DEVICE_LOST` and clean `vk_crumbs.c` + watchdog logs.
- Free DMEM permanently `>= 220 MiB` (`DKB_PS5_MEM_FLOOR_MB = 220`) and `vk_fsr3fi_note_picture` verified in HUDLess capture.

---

## 6. Checkpoint & Rollback Protocol

- **Git Tag:** `phase-2-verified`
- **Fault Isolation in Phase 2:** On any RADV hang, use `vk_crumbs.c` + `DKB_SKIP_SHADER` to isolate the culprit shader without reverting `dkb_vk_dispatch.c`. On upscaler regressions, toggle `upscaler` / `frame_gen = off` in `dkb.ini`.
- **Rollback from Phase 3:** On any regression in advanced peripherals, neural FG, or FSR 4.1.2 Lite in Phase 3, reverting to `phase-2-verified` immediately restores the stable playable PS5 baseline.

---

## 7. Empirical Compile, Link & Shader Verification Results (Phase 2)

| Artifact / Check | Empirical Result |
| --- | --- |
| **Vulkan/RADV Runtime (`scripts/build_runtime_ps5.py --mode vulkan --link-check`)** | **124 TUs** compiled (core + all `vk_*.c` + `vk_vma.cpp` + `gfx_window.c` + `ui/*.cpp` + `imgui/*.cpp` + `imgui_impl_vulkan.cpp` + `ps5/dkb_vk_dispatch.c` + `ps5/dkb_display_ps5.c` + PS5 platform/memory), **0 `/usr/include/` leaks** in depfiles |
| **Static Archive `build/libdkbrt_ps5.a`** | **10,282,366 bytes (9.81 MiB)** (`--link-check`) / **9.82 MiB** (`dkb458752`), **0 unresolved `U` symbols** outside `exported.txt` |
| **PS5 Compile Adjustments Without Touching Upstream** | `-Dvk_sync_finish=dkb_vk_sync_finish` (avoids symbol clash with internal Mesa RADV `vk_sync_finish` in `libvulkan_radeon.ps5.a`) and `-DIMGUI_DISABLE_DEFAULT_SHELL_FUNCTIONS=1` (removes `fork()`/`execvp()` in Dear ImGui) |
| **Locked Hardware Caps (`docs/ps5_vk_caps.json`)** | `float64 = 1`, `sbuf_align = 0`, `subgroup = [64, 32, 32, 64]`, `gather_bits = 8`, `ext_mem_host = UMA_ZERO_COPY_OK (shadow_on = 0)` |
| **Offline Shader Identity (`scripts/prepare_ps5_shaders.py --check-caps`)** | `base_xlate_id = f1ed00a965b0b03aaa2203f527a6fc8e4c1592e0ba18928bb19d10d93bcece4f` · `effective_ps5_xlate_id = 86ba76ef1050f7548de26c7d98245dd11aca9d2b98ce505a5585d81a62c6d68d` (exact `TKHO` + `TKHG` contract of `runtime/gfx_shader.c:353-380`) · `.NET SDK 10.0.114` detected on host |
| **Full Vulkan/RADV FSELF (`out/PPSA99200-vulkan/eboot.bin`)** | 275 lifted objects (`dkb458752`: `main` + `sdk` + `modules.o`) + `libdkbrt_ps5.a` + `libvulkan_radeon.ps5.a` + `libzstd.a` + `opus_*.o` + `libps5platform.a` → **0 unresolved `U` symbols** |
| **Size, Signature & Integrity of `out/PPSA99200-vulkan/eboot.bin`** | **231,151,314 bytes (220.44 MiB)** · SHA-256 `23f17519d6ac1ebcdb3b5e859745c1845f9aa9201402db837656209c05dd94e4` · `ps5-native-tool self --inspect`: `segments: 12`, `digest: 72ca15f9460fcbf89911756c546de9e671a8f709ae7504ce1e2e734cb5456b8b`, **`integrity: valid`** |
| **Staged Bundle `out/PPSA99200-vulkan/`** | `eboot.bin`, `dkb.ini` (`memory = import`, `gpl = 0`, `astc_bc = 1`, `astc_bc1 = 1`, `replay_threads = 0`, `feedback = restart`, `vk_subgroup_pin = 1`), `romfs-index.bin` (77,383 entries, 6,696,727 B), `aoc-0/aoc-index.bin` (608,827 B), `sce_module/libc.prx`, `sce_sys/param.json` (`PPSA99200`, `attribute3 = 0x140040`, `flexibleMemorySize = 754974720`), `sce_sys/icon0.png` |
| **Test Suite (`pytest -v`)** | **76 passed, 0 failed, 0 skipped** (including naming hygiene with zero legacy tokens and 0 edits to `dkb-pc-recomp`) |
