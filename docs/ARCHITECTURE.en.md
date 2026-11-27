> 🌐 **Language / Idioma:** **English** | [Español](ARCHITECTURE.md)

# Master Architecture: `dkb-ps5-recomp` (PS5 Fat/Slim)

- **Project:** `dkb-ps5-recomp` (Native *Donkey Kong Bananza* recompilation port on PS5 Fat/Slim)
- **Upstream Base:** `dkb-pc-recomp` v0.5.2 (`bananza` branch, commit `06a12b7`)
- **SDK & Compiler:** `third_party/ps5-sdk/`, `clang 23.1.5`, target `x86_64-sie-ps5`, `-march=znver2`, static Mesa RADV `NAVI21` (`libvulkan_radeon.ps5.a`)
- **Title ID:** `PPSA99200` · **License:** `GPL-3.0-or-later` · **Assets in Repo:** Zero copyrighted game files or keys
- **Formal Specification:** [2026-11-27-dkb-ps5-architecture-design.md](superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md)

---

## 1. 3-Layer Architecture Map

`dkb-ps5-recomp` preserves the upstream `dkb-pc-recomp` recompilation core untouched and isolates all PlayStation 5 adaptation inside `ps5/` and the RADV `NAVI21` graphics stack.

```mermaid
flowchart TD
    subgraph C1["Layer 1: Upstream Runtime (dkb-pc-recomp v0.5.2 @ 06a12b7)"]
        C1_CORE["kernel.c + memory.c + fs_host.c + romfs.c"]
        C1_GFX["nvn2_lower.cpp + gfx_shader.c + vk_device.c + vk_memory.c + vk_exec*.c"]
        C1_MEDIA["vk_fsr3.c + vk_fsr3fi.c + vk_fsr4.c + audio_mixer.c + input.c + ov_movie.c"]
    end

    subgraph C2["Layer 2: PS5 Native Adapter (dkb-ps5-recomp/ps5/)"]
        C2_PLAT["dkb_platform_ps5.c + dkb_mem_ps5.c (platform.h)"]
        C2_VK["dkb_vk_dispatch.c + dkb_display_ps5.c (gfx_wsys.h + libSceVideoOut)"]
        C2_SHIM["dkb_sdl_shim.c -> dkb_input_ps5.c + dkb_audio_ps5.c"]
        C2_VID["dkb_video_ps5.c + ps5-dkb.ld"]
    end

    subgraph C3["Layer 3: RADV NAVI21 Stack + PS5 Offline Cache"]
        C3_RADV["libvulkan_radeon.ps5.a + dkb_radv_fixes.h + vk_crumbs.c + vk_astc_bc1.c"]
        C3_FG["dkb_fg_bridge.c (FSR 3.1 HUDLess / FSR 4.1.2 Lite / neural FG eval)"]
        C3_PACK["/data/dkb-ps5/shader-cache/shader-cache.pack (TKSPACK1 + dkb_xlate.id)"]
    end

    C1_CORE --> C2_PLAT
    C1_GFX --> C2_VK
    C1_GFX --> C3_PACK
    C1_MEDIA --> C2_SHIM
    C1_MEDIA --> C2_VID
    C2_VK --> C3_RADV
    C2_VK --> C3_FG
```

### Phase Index & Living Documentation

| Phase | Core Scope | Status | Document | Rollback Checkpoint |
|---|---|---|---|---|
| **Phase 0** | `x86_64-sie-ps5` toolchain, `ps5-dkb.ld`, `param.json`, and `smoke/dkb_ps5_smoke.c` (`vk_caps` + `VK_EXT_external_memory_host`) | `phase-0-verified` | [PHASE_0_TOOLCHAIN_SMOKE.en.md](phases/PHASE_0_TOOLCHAIN_SMOKE.en.md) | `phase-0-verified` |
| **Phase 1** | `dkb_platform_ps5.c`, `dkb_mem_ps5.c` (DMEM/FMEM, 2-level sparse page table, `--wrap=malloc`, `16 KiB` protection) and headless `nnMain` boot | `phase-1-verified` | [PHASE_1_PLATFORM_HEADLESS.en.md](phases/PHASE_1_PLATFORM_HEADLESS.en.md) | `phase-1-verified` |
| **Phase 2** | `dkb_vk_dispatch.c`, `dkb_display_ps5.c`, `shader-cache.pack`, `dkb_radv_fixes.h`, `vk_astc_bc1.c`, `vk_fsr3*`, `DKB_SKIP_SHADER` + `vk_crumbs.c` | `phase-2-verified` | [PHASE_2_SHADERS_RADV_FRAME.en.md](phases/PHASE_2_SHADERS_RADV_FRAME.en.md) | `phase-2-verified` |
| **Phase 3** | `dkb_input_ps5.c`, `dkb_audio_ps5.c`, `dkb_video_ps5.c`, `dkb_fg_bridge.c` (neural FG 2x/3x + FSR 4.1.2 Lite) and `PS5DkbBuilder` (`builder/`) | `phase-3-verified` | [PHASE_3_DUALSENSE_FG_BUILDER.en.md](phases/PHASE_3_DUALSENSE_FG_BUILDER.en.md) | `phase-3-verified` |
| **Phase 4** | NativeAOT `dkb_xlate` (`.NET 10.0.114`), PS prompts (`western` + `nintendo`), `scripts/make_appimage.py`, and `PS5DkbBuilder-v0.1.0-linux-x64.AppImage` (`0` game files) | `phase-4-verified` | [PHASE_4_PRODUCTION_PACKAGING.en.md](phases/PHASE_4_PRODUCTION_PACKAGING.en.md) | `phase-4-verified` |
| **Phase 5** | Live PS5 1080p & 1440p 3D gameplay bring-up, `DKB_SHADOW=0` zero-copy UMA, 0-miss offline shaders, per-user saves, Obsidian & Gold GUI (Folder/File + 4K BC7 DDS cover) | `phase-5-live-3d-verified` | [PHASE_5_LIVE_CONSOLE_BRINGUP.md](phases/PHASE_5_LIVE_CONSOLE_BRINGUP.md) | `phase-5-live-3d-verified` |

---

## 2. PS5 Fat/Slim Memory Map (`attribute3 = 0x140040`)

Configured in `sce_sys/param.json` with `titleId: "PPSA99200"` and `attribute3: 0x140040`, with no swap file (`has_swap = 0`):

- **Direct Memory (DMEM):** `12,016 MiB` total · **Mandatory minimum floor:** `DKB_PS5_MEM_FLOOR_MB = 220` (`mem_avail_reserve_mb = 220`, `mem_commit_reserve_mb = 0`).
- **Flexible Memory (FMEM):** `720 MiB` total · **Operational target:** `<= 450 MiB` via capped stacks (`2 MiB` host / `4 MiB` guest), sparse 2-level page table in `2 MiB` blocks, and `--wrap=malloc/calloc/realloc/free/posix_memalign/aligned_alloc` routing allocations `>= 64 KiB` into DMEM.

| Consumer | Pool | Budget (MiB) | Control Mechanism |
|---|---|---:|---|
| System floor / RADV CB / swapchain | DMEM | **220** (fixed minimum) | `DKB_PS5_MEM_FLOOR_MB = 220` in `dkb_mem_ps5.c` |
| Committed guest virtual memory | DMEM | **4,200 – 5,000** | Demand commit (`plat_mem_commit`) |
| GPU textures (ASTC→BC1/BC3/BC7) | DMEM | **2,400 – 3,200** | `vk_astc_bc1.c`, `astc_bc = 1`, `tex_vram_pressure = 85` |
| Pool mirrors / GPU buffers / staging | DMEM | **1,536 – 2,048** | `mirror_budget = 1536` or zero-copy `VK_EXT_external_memory_host` (`DKB_SHADOW=0`) |
| RADV pipelines + `nvn2_lower` + SPIR-V cache | DMEM | **600 – 900** | `gpl = 0`, `replay_threads = 0`, `shader-cache.pack` |
| Temporal upscaler + FG | DMEM | **250 – 550** | `vk_fsr3*` / `dkb_fg_bridge.c` + `vk_fsr*_idle_release` |
| Dynamic free headroom (scene peaks) | DMEM | **>= 1,100** | Anti-OOM reserve across layer transitions |
| **Direct Memory Subtotal** | **DMEM** | **<= 11,796 / 12,016** | **Always free `>= 220 MiB`** |
| OS, libc, `2–4 MiB` stacks, `< 64 KiB` allocations | FMEM | **<= 450 / 720** | `--wrap=malloc` routes `>= 64 KiB` to DMEM |

### On-Console Directory Layout

```text
/data/homebrew/PPSA99200/              # Installable title (logically read-only)
├── eboot.bin                          # Signed native x86_64-sie-ps5 ELF/FSELF
├── sce_module/
│   └── libc.prx
└── sce_sys/
    ├── icon0.png                      # 512x512 (procedural default or user-supplied)
    ├── pic0.png / pic1.png            # 1920x1080 PNG previews
    ├── pic0.dds / pic1.dds            # 3840x2160 DX10 BC7_UNORM (8,294,548 B) PS5 Home Screen cover
    └── param.json                     # titleId: "PPSA99200", attribute3: 0x140040 (uploaded strictly last)

/data/dkb-ps5/                         # Persistent runtime state & caches
├── dkb.ini                            # Safe default PS5 profile
├── romfs-index.bin                    # Merged RomFS index (base + update)
├── aoc-0/
│   └── aoc-index.bin                  # DLC index
├── romfs-patches-ps/                  # PlayStation prompts, Western layout (Font*.Nin_Ounce_NVN2.bfarc.zs)
├── romfs-patches-ps-nintendo/         # PlayStation prompts, Nintendo layout (optional)
├── saves/                             # Per-user HOS save-data (/user_<uid_hex>/) — PROTECTED on FTP
├── shader-cache/
│   ├── shader-cache.pack              # Magic "TKSPACK1"
│   └── dkb_xlate.id                   # SHA-256 hex (64 chars)
├── mesa-cache/                        # MESA_SHADER_CACHE_DIR (2 GiB cap)
├── logs/
│   └── dkb.log                        # Telemetry and GPU breadcrumbs
└── game/                              # External read-only user dump (base + updates/458752 + dlc/040074a01bf13001)
```

`PS5DkbBuilder` commands (`builder/` and Linux AppImage):

```bash
python3 -m builder.cli --check
python3 -m builder.cli --show-layout
python3 -m builder.cli --deploy-ftp <PS5_IP> --port 2121 --dry-run
python3 scripts/make_appimage.py
./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --appimage-extract-and-run --check
```

---

## 3. RADV `NAVI21` (RDNA 2) Stability Matrix

| RADV `NAVI21` Risk | Upstream Symptom | Mandatory Mitigation (`dkb_radv_fixes.h` + `dkb.ini`) | Plan B / Isolation |
|---|---|---|---|
| `VK_EXT_graphics_pipeline_library` enabled on RADV (`vk_caps.c:65`) | `ring-gfx` hangs and excess VRAM usage | `DKB_GPL=0` (`gpl = 0`), force `VK_KHR_pipeline_library` and GPL OFF | Keep permanently `0` |
| `VK_EXT_attachment_feedback_loop_layout` / `local_read` | Invalid sync in dynamic render passes | `DKB_FEEDBACK=restart` (`feedback = restart`, `vk_device.c:549`) | Keep `restart` mode |
| Parallel replay passes (`REPLAY_THREADS > 0`) | 1024 `ParSnap` snapshots + secondary CB timeouts | `DKB_REPLAY_THREADS=0` (`replay_threads = 0`) | Deterministic single-thread replay |
| Variable subgroup sizes on RDNA 2 | Compute/reduction divergence | `DKB_VK_SUBGROUP_PIN=1` (`vk_subgroup_pin = 1`, Wave32) | Locked when capturing `vk_caps` |
| ASTC textures on AMD hardware | Overhead or missing native HW decode | `DKB_ASTC_BC=1`, `astc_bc = 1`, `astc_bc1 = 1` (`vk_astc_bc1.c`) | GPU BC1/BC3 transcoding |
| `VK_EXT_external_memory_host` absent or misaligned | Rejection at `vk_device.c:243` | Validated in `smoke/dkb_ps5_smoke.c` (Phase 0) | Fallback to `shadow_on = 1` (`shadow_pool` in `vk_memory.c:186,222`) |
| `VK_ERROR_DEVICE_LOST` in a specific shader | Untraceable GPU hang | `VK_AMD_buffer_marker` (`vk_crumbs.c`) + watchdog | `DKB_SKIP_SHADER` to isolate culprit shader |

---

## 4. Phased Rollback Protocol

Each phase terminates at an atomic checkpoint with an immutable git tag (`phase-<N>-verified`) plus compile-time/runtime toggles to roll back regressions without undoing earlier stable milestones.

1. **Isolation Rule:** No change in a higher phase may break public APIs of lower layers without first updating its phase doc and re-running the prior exit gate.
2. **Immediate Runtime Rollback (`dkb.ini`):**
   - Signal preemption issue (`plat_intr_stop`) → `async_preempt = 0`.
   - `16 KiB` write-watch overhead → switch `plat_mem_written()` to `UINT64_MAX` (safe untracked mode).
   - Regression in FSR 4.1.2 Lite / neural FG / HDR10 → `upscaler = fsr3`, `frame_gen = off`, `hdr = 0` (or compile flags `DKB_PS5_ENABLE_FSR4_LITE=0`, `DKB_PS5_ENABLE_NEURAL_FG=0`).
3. **Git Tag Rollback:**
   - Phase 1 regression → revert to `phase-0-verified` (toolchain + `smoke/dkb_ps5_smoke.c` intact).
   - Phase 2 regression → revert to `phase-1-verified` (headless `nnMain` + memory manager verified).
   - Phase 3 regression → revert to `phase-2-verified` (first frame and stable RADV playable path).
   - Phase 4 / AppImage regression → revert to `phase-3-verified`.
