> 🌐 **Language / Idioma:** **English** | [Español](PHASE_0_TOOLCHAIN_SMOKE.md)

# Phase 0 — PS5 Toolchain & Hardware Smoke Test (`smoke/dkb_ps5_smoke.c`)

- **Reference Milestone:** First executable milestone on real PS5 Fat/Slim hardware (zero game code or copyrighted assets).
- **Related Docs:** [ARCHITECTURE.en.md](../ARCHITECTURE.en.md) · [Formal Specification](../superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md) · [Next: Phase 1](PHASE_1_PLATFORM_HEADLESS.en.md)
- **Rollback Checkpoint:** `phase-0-verified`

---

## 1. Entry Criteria & Objective

- Local SDK `third_party/ps5-sdk/` available with `clang 23.1.5`, `ld.lld`, `libc++.a`, and `libvulkan_radeon.ps5.a`.
- Read-only access to the upstream tree `../dkb-pc-recomp` (v0.5.2, `bananza` branch, commit `06a12b7`).
- Objective: establish the `x86_64-sie-ps5` cross-build system, PIE ELF linker script, and run `smoke/dkb_ps5_smoke.c` on real PS5 hardware to freeze hardware parameters (`vk_caps` and `VK_EXT_external_memory_host`) before linking the full runtime.

---

## 2. Exact Phase 0 Deliverables

1. **Repository Structure (`dkb-ps5-recomp/`):**
   - Build system scripts, `GPL-3.0-or-later` license, `ps5/`, `smoke/`, and `sce_sys/` directories.
   - `sce_sys/param.json` configured with `titleId: "PPSA99200"` and `attribute3: 0x140040` (`12,016 MiB` DMEM + `720 MiB` FMEM, `has_swap = 0`).
   - Automated naming hygiene check rejecting foreign legacy tokens or proprietary game paths/keys.
2. **Compile & Link Contract (`ps5/ps5-dkb.ld`):**
   - Required compiler flags:
     `-target x86_64-sie-ps5 -march=znver2 -femulated-tls -fno-plt -fno-stack-protector -fdenormal-fp-math=ieee -ffp-contract=off`
   - PIE linking via `ld.lld` preserving `.eh_frame` and `.gcc_except_table` (required for C++ in `nvn2_lower.cpp` and VMA), `--defsym=__cxa_thread_atexit_impl=ps5___cxa_thread_atexit_impl`, `--whole-archive` for `libvulkan_radeon.ps5.a`, and guest VA space reservation `< 2^39`.
3. **Standalone Hardware Diagnostic Binary (`smoke/dkb_ps5_smoke.c`):**
   - Compiles into `eboot.bin` (`PPSA99200`) and initializes minimal console subsystems without depending on full `dkb-pc-recomp` or any game dump.

---

## 3. Telemetry Contract of `smoke/dkb_ps5_smoke.c`

When executed on PS5 Fat/Slim, `dkb_ps5_smoke.c` emits a structured log into `/data/dkb-ps5/logs/dkb.log` (and stdout/console) covering all 6 mandatory blocks:

```mermaid
flowchart TD
    S1["1. Probe DMEM (12016 MiB) / FMEM (720 MiB) + attribute3=0x140040"] --> S2["2. CPU Primitives: plat_fiber_swap + plat_intr_stop (mc_rip/mc_rsp)"]
    S2 --> S3["3. RADV NAVI21 Boot: vkCreateInstance -> pick_device -> vkCreateDevice"]
    S3 --> S4["4. Test VK_EXT_external_memory_host over DMEM + minImportedHostPointerAlignment"]
    S4 --> S5["5. Exact dump of Vulkan extensions & vk_caps tuple (JSON/log)"]
    S5 --> S6["6. HW I/O: libSceVideoOut test triangle + 48 kHz libSceAudioOut tone + libScePad poll"]
```

### Mandatory Telemetry Fields

1. **Memory & Title Parameters:**
   - Confirmation of `attribute3 = 0x140040`, total and free DMEM (`12,016 MiB`) and FMEM (`720 MiB`), no swap (`has_swap = 0`), and validation of `DKB_PS5_MEM_FLOOR_MB = 220`.
2. **Execution Primitives (`x86_64-sie-ps5`):**
   - Cooperative fiber switch (`plat_fiber_swap`, preserving `rbp`, `rbx`, `r12`–`r15`, `mxcsr`, `x87 cw`).
   - Asynchronous preemption (`plat_intr_stop` / `plat_intr_resume` reading `ucontext_t->uc_mcontext.mc_rip` and `mc_rsp`). If restricted on console, recorded to set `async_preempt = 0` in Phase 1.
   - Virtual reservation below `2^39` in `16 KiB` (`0x4000`) and `2 MiB` blocks, plus positional reads via `plat_file_pread`.
3. **Vulkan RADV `NAVI21` Capabilities (`vk_caps`):**
   - Exact tuple required by `runtime/gfx_shader.c:286-380` for offline `shader-cache.pack` packaging:
     - `float64`
     - `sbuf_align`
     - `subgroup` per stage: `vs`, `fs`, `cs`, `gs` (`geometry_subgroup`)
     - `gather_bits`
   - Critical extension availability:
     - Required by `vk_device.c:241-243`: `VK_KHR_swapchain`, `VK_KHR_push_descriptor`, `VK_EXT_depth_clip_control`, `VK_EXT_external_memory_host`.
     - Diagnostic & upscaling: `VK_AMD_buffer_marker`, `VK_EXT_memory_budget`, `VK_EXT_descriptor_buffer`, `VK_KHR_compute_shader_derivatives` (`computeDerivativeGroupLinear`), `VK_EXT_hdr_metadata`, `VK_EXT_graphics_pipeline_library`.
4. **Dedicated `VK_EXT_external_memory_host` Probe:**
   - If present: allocate a test block in DMEM, call `vkGetMemoryHostPointerPropertiesEXT`, verify `minImportedHostPointerAlignment` (4 KiB or 16 KiB), and confirm zero-copy `VkDeviceMemory` import without Vulkan errors.
   - If missing or failing on DMEM: record `ext_mem_host = 0` to lock the fallback `shadow_on = 1` (`shadow_pool` in `vk_memory.c:186,222`) from Phase 2 onward.
5. **Live Console Peripherals:**
   - Test triangle presentation on `libSceVideoOut` via WSI swapchain.
   - `48 kHz` F32 test tone output on `libSceAudioOut`.
   - DualSense buttons, analog sticks, and 6-axis IMU read via `libScePad`.

---

## 4. Exit Gate

Phase 0 passes only when **all** of the following hold:
- Clean `eboot.bin` (`PPSA99200`) build with `clang 23.1.5` + `ld.lld` against `third_party/ps5-sdk/`, zero critical ABI warnings (`wchar_t` 2 bytes, emulated TLS).
- Naming hygiene test returns `0` forbidden matches.
- Complete `smoke/dkb_ps5_smoke.c` log captured from real PS5 Fat/Slim hardware with no crashes or `VK_ERROR_DEVICE_LOST`.
- `vk_caps` tuple frozen into `docs/ps5_vk_caps.json` for Phase 2 offline shader preparation.
- Binary decision closed and documented: native `VK_EXT_external_memory_host` vs `shadow_on = 1`.

---

## 5. Empirical Results Verified on Real Hardware (PS5 Fat/Slim)

- **Verification Date:** `2026-11-27` · **Result:** **`PHASE 0 SMOKE PASS`** (log `/data/dkb-ps5/logs/dkb.log`, `1,971` bytes)
- **PS5 Firmware:** `13.590.001` (`0x13590001`) · **ABI:** `sizeof(wchar_t) == 2` (UTF-16)
- **Live Hardware Memory (`attribute3 = 0x140040`, `swap = 0`):**
  - Direct Memory: `12,016 MiB` total · `12,010 MiB` free in `1` contiguous block (`largest = 12,010 MiB`, `floor_220MiB = OK`)
  - Flexible Memory: `696 MiB` free
- **GPU & Driver:** `PlayStation 5 GPU (RADV NAVI21)` (`vendor = 0x1002`, `Vulkan 1.4.354`, `221` device extensions, `VK_KHR_display count = 1`)
- **Frozen `vk_caps` Tuple** (saved in [docs/ps5_vk_caps.json](../ps5_vk_caps.json) for `dkb_xlate.id` in Phase 2):
  ```json
  {"float64": 1, "sbuf_align": 0, "subgroup": [64, 32, 32, 64], "gather_bits": 8}
  ```
- **Hardware-Verified Extensions:**
  - Mandatory (`4/4`): `VK_KHR_swapchain`, `VK_KHR_push_descriptor`, `VK_EXT_depth_clip_control`, `VK_EXT_external_memory_host` — all **`OK`**
  - Diagnostic & upscaling (`7/7`): `VK_EXT_mesh_shader`, `VK_AMD_buffer_marker`, `VK_EXT_descriptor_buffer`, `VK_EXT_memory_budget`, `VK_KHR_compute_shader_derivatives`, `VK_EXT_hdr_metadata`, `VK_EXT_graphics_pipeline_library` *(kept disabled via `gpl = 0`)* — all **`OK`**
- **Closed Binary Decision (`VK_EXT_external_memory_host`):**
  - **`UMA_ZERO_COPY_OK`** (`ptr = 0x201608000`, `align = 16384`, `mtype = 5`, `typeBits = 0x20`) — direct zero-copy DMEM host import confirmed (`shadow_on = 0`), saving `~1.5–2.0 GiB` of DMEM on PS5 Fat/Slim.

---

## 6. Checkpoint & Rollback Protocol

- **Git Tag:** `phase-0-verified`
- **Rollback Scope:** Zero modifications exist to upstream `dkb-pc-recomp`. Any regression in later phases can revert to `phase-0-verified` keeping the toolchain, `ps5/ps5-dkb.ld`, `param.json`, frozen `docs/ps5_vk_caps.json`, and `smoke/dkb_ps5_smoke.c` completely intact to isolate hardware/SDK regressions.
