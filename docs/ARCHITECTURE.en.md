> 🌐 **Language / Idioma:** **English** | [Español](ARCHITECTURE.md)

# Master Architecture: `dkb-ps5-recomp` (PS5 Fat/Slim)

- **Project:** `dkb-ps5-recomp` (Native *Donkey Kong Bananza* recompilation port for PS5 Fat/Slim)
- **Upstream Base:** [`dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp) `v0.5.2` (`bananza` branch, commit `06a12b7`, kept 100% unmodified)
- **Toolchain & Graphics Stack:** `third_party/ps5-sdk/`, `clang 23.1.5`, target `x86_64-sie-ps5`, `-march=znver2`, static Mesa RADV `NAVI21` (`libvulkan_radeon.ps5.a`, Vulkan 1.4)
- **License:** `GPL-3.0-or-later` (see [LICENSE](../LICENSE) and [CREDITS.md](../CREDITS.md))

---

## 1. Three-Layer Isolation Architecture

1. **Layer 1 — Upstream Recompilation Runtime (`dkb-pc-recomp`):**
   - Horizon OS host kernel, memory map, RomFS/host filesystem (`kernel.c`, `memory.c`, `fs_host.c`, `romfs.c`)
   - NVN2 lowering & Vulkan execution (`nvn2_lower.cpp`, `gfx_shader.c`, `vk_device.c`, `vk_memory.c`, `vk_exec*.c`)
   - Temporal upscaling, audio mixing, controller mapping, and movie playback (`vk_fsr3*.c`, `vk_fsr4.c`, `audio_mixer.c`, `input.c`, `ov_movie.c`)
2. **Layer 2 — PS5 Native Platform Adapter (`ps5/`):**
   - Platform bootstrap, TSC timing, CPU topology, per-user PS5 save isolation (`sceUserServiceGetInitialUser()` → `/data/dkb-ps5/saves/user_<uid_hex>/`), and `DKB_SHADOW=0` zero-copy UMA default (`ps5/dkb_platform_ps5.c`)
   - Sparse 2-level page table (512 GiB guest VA) backed by 64 KiB PS5 Direct Memory (`DMEM`) units with private temp-VA zeroing prior to shared guest VA mapping (`ps5/dkb_mem_ps5.c`)
   - Static Vulkan RADV dispatch (`ps5/dkb_vk_dispatch.c`) and direct `VK_KHR_display` HDMI output (`ps5/dkb_display_ps5.c`)
   - DualSense 1P/2P + SixAxis motion + timed rumble + SDL3 shim (`ps5/dkb_input_ps5.c`, `ps5/dkb_sdl_shim.c`), AudioOut 240↔256 resampling (`ps5/dkb_audio_ps5.c`), VP9 software video decode (`ps5/dkb_video_ps5.c`), and Frame Gen / watchdog / swapchain capture bridge (`ps5/dkb_fg_bridge.c`)
3. **Layer 3 — RADV `NAVI21` Safety & Offline Shaders:**
   - RDNA 2 safety profile (`gpl = 0`, `replay_threads = 0`, `async_preempt = 0`, `astc_bc = 1`, `astc_bc1 = 1`, `vk_subgroup_pin = 1`, `memory = import`)
   - Pre-translated offline shader cache (`/data/dkb-ps5/shader-cache/`) locked to real PS5 Vulkan caps (`docs/ps5_vk_caps.json`)

---

## 2. PS5 Memory Budget & Console Layout

- **Hardware Pool (`attribute3 = 0x140040`):** `12,016 MiB` DMEM + `720 MiB` FMEM (`has_swap = 0`, safety floor `220 MiB`).
- **On-Console Directories:**
  - `/data/homebrew/PPSA99200/` — signed `eboot.bin` + `sce_sys/{param.json, icon0.png, pic0.png, pic1.png}`
  - `/data/dkb-ps5/dkb.ini` — display, performance, and upscaler configuration
  - `/data/dkb-ps5/game/` — user-supplied game dump (`exefs/` + `romfs/romfs.bin`)
  - `/data/dkb-ps5/shader-cache/` — offline PS5 SPIR-V cache (`0` runtime misses)
  - `/data/dkb-ps5/mods/` — PlayStation button prompt overlays (`romfs-patches-ps/`)
  - `/data/dkb-ps5/saves/user_<uid_hex>/` — protected per-user PS5 save files (never overwritten by FTP deploy)
  - `/data/dkb-ps5/logs/` — `dkb.log`, `dkb_ps5.log`, and optional `snap.png`

For the full Spanish architectural specification and memory tables, see [docs/ARCHITECTURE.md](ARCHITECTURE.md).
