> 🌐 **Language / Idioma:** **English** | [Español](PHASE_5_LIVE_CONSOLE_BRINGUP.es.md)

# Phase 5 — Live PS5 Console Bring-Up, Zero-Copy UMA, 0-Miss Offline Shaders & PS5DkbBuilder Custom Artwork

**Status:** 1080p Live 3D Gameplay Verified (`54.4–57.9 FPS`, 0 offline shader misses) · **1440p (`2560x1440`) Live 3D Gameplay Verified (`50.5–56.0 FPS`, `GPU busy 5.38 ms`, `0.00 ms` shader/pipeline waits, 0 offline shader misses)**  
**Target Hardware:** PlayStation 5 Fat/Slim (`RADV NAVI21`, Vulkan 1.4, `12,016 MiB` DMEM / `696 MiB` FMEM)  
**Title ID:** `PPSA99200` (Nintendo Switch 2 v3.2.0 / `dkb458752`)

---

## 1. Root Causes Diagnosed & Fixed on Live Hardware

### 1.1 Concurrent Demand-Commit Zeroing Race (`ps5/dkb_mem_ps5.c`)
- **Symptom:** Intermittent stage-load null-pointer faults in guest `0x3b5bxxxxx` heap pages (`main+0x432d0` and `sdk+0x147510` `nn::os::LockMutex(0x198)`).
- **Root Cause:** `ensure_unit_backed_locked()` previously mapped a newly allocated 64 KiB physical DMEM unit at the shared guest VA `unit_addr` with `DKB_HW_PROT_RW` *before* calling `memset(unit_addr, 0, 64K)`. Concurrent guest worker threads observed non-zeroed pages or transient RW permissions during demand-commit.
- **Fix:** Map the new 64 KiB physical DMEM unit at a private temporary VA (`tmp = NULL`), zero it (`memset(tmp, 0, 64K)`), unmap `tmp`, and only then map it at the shared guest VA `unit_addr` with exact computed 16 KiB hardware protections.
- **Verification:** Eliminated both stage-load faults completely (0 crashes across 9,500+ live 3D frames at 1080p and 11,600+ frames in 1440p DK Artist).

### 1.2 Zero-Copy UMA Activation (`DKB_SHADOW=0` in `ps5/dkb_platform_ps5.c`)
- **Symptom:** Sluggish 3D cavern gameplay (~`9.6 FPS`, `replay ~250 ms/frame`, ~69 GB copied per 20 s, `dmem_free ~2.8 GiB`).
- **Root Cause:** Upstream `vk_memory.c` defaulted `shadow_on = 1` on non-Windows/macOS platforms, duplicating CPU-visible GPU pools and copying tens of GiB/s in `vk_mem_shadow_sync()` despite PS5 RADV NAVI21 supporting `VK_EXT_external_memory_host` zero-copy UMA (`UMA_ZERO_COPY_OK`).
- **Fix:** Default `setenv("DKB_SHADOW", "0", 0);` inside `dkb_ps5_init_platform()` (overridable via environment/config).
- **Verification (1080p Ingot Isle 3D Cavern):**
  - Performance jumped from **`9.6 FPS` → `54.4–57.9 FPS`** (`1% low 49.4 FPS`).
  - Recovered **`+3.22 GiB` DMEM** (`6,031 MiB` free in Ingot Isle 3D cavern; `9,642 MiB` free on title screen).

### 1.3 Live Shader Variant Discovery → 100% Offline 0-Miss Verification
- **Symptom:** Missing UI/font/minimap shaders on initial live runs because offline `seed-nvn2.bin` pre-translation only covers default 2D texture bindings, while runtime UI/font/2D-array/3D shaders vary dynamically.
- **Fix:** Added a strictly file-gated `tcp://<host>:<port>` transport inside `plat_child_*()` (`ps5/dkb_platform_ps5.c`, with FreeBSD `sa.sin_len = sizeof(sa)`) active only when `/data/dkb-ps5/dkb_xlate` starts with `tcp://`. Translated all 72 runtime shader misses live into `/data/dkb-ps5/shader-cache/`, stopped the host bridge, **deleted `/data/dkb-ps5/dkb_xlate` from PS5**, and relaunched 100% offline.
- **Verification:** **`0` shader misses** offline across title, menus, Ingot Isle 3D cavern, voxel destruction, pause menu, port overlay, and FFmpeg VP9 tutorial video (`960x540 NV12`), with crisp Spanish text and PlayStation DualSense prompts (`△`, `✕`, `○`, `□`, `≡`).

### 1.4 Autonomous Testing Harness (Zero Overhead When Trigger Files Absent)
- **Live Input Injection (`ps5/dkb_input_ps5.c`, `ps5/dkb_sdl_shim.c`):** File-gated `/data/dkb-ps5/cmd_input.txt` supporting buttons (`CROSS`, `CIRCLE`, `SQUARE`, `TRIANGLE`, `UP/DOWN/LEFT/RIGHT`, `OPTIONS`, `CREATE`, `TOUCHPAD`, `L1..R3`, hex masks) and analog sticks (`STICK_L`/`STICK_R x y ms`), with a 15-second virtual-pad keepalive in `dkb_pad_slot_connected()` so automated tests run reliably even when physical DualSense controllers are asleep. `SDL_GetGamepads()` filters disconnected slots cleanly.
- **Live Swapchain Capture (`ps5/dkb_fg_bridge.c`):** File-gated `/data/dkb-ps5/snap.flag` polled every 100 ms in the watchdog captures the live Vulkan swapchain (`vk_present_capture`) and saves `/data/dkb-ps5/logs/snap.png` via `rt_write_png()`.
- **Reusable Playbook:** Documented the full autonomous FTP + Orbit Play Helper + input + screenshot workflow in [PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.md](../PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.md).

### 1.5 Native PS5 Port Overlay Branding (`scripts/build_runtime_ps5.py`)
- Added `stage_ps5_branded_source()` to stage PS5-branded copies of `ui/menu.cpp` and `ui_text.c` into `build/<mode>/ps5_ui/` at build time without modifying upstream `dkb-pc-recomp`.
- Verified live on PS5 hardware: port overlay displays `DONKEY KONG BANANZA · PS5 RECOMP`, `DKB PS5 Recomp 0.1.0-ps5`, and `for PlayStation 5.`.

### 1.6 User-Supplied PS5 Home Screen Artwork, Obsidian & Gold GUI & Folder/File Support (`builder/`)
- **Unified Folder or File Input (`builder/game_source.py`):** Supports both extracted game folders (`exefs/` + `romfs/`) and single containers/archives (`.nup`, `.nx`, `.xci`, `.nsp`, `.zip`, `.7z`, `.tar*`) with path-traversal guards and stamp caching.
- **Per-User PS5 Save Isolation (`ps5/dkb_platform_ps5.c`):** Queries `sceUserServiceGetInitialUser()` at startup and isolates saves per PS5 profile under `/data/dkb-ps5/saves/user_<uid_hex>/` via `DKB_PROFILE_DIR`.
- **Obsidian & Gold PyQt6 UI (`builder/gui.py`):** Bilingual ES/EN tabbed interface with optional Cover/Logo upload & framing (`icon0.png` 512×512, `pic0.png` 1920×1080, `pic1.png` 1920×1080) and guaranteed writable default output path in AppImage mode.
- **Strict Copyright Hygiene:** Zero third-party cover or logo assets are tracked in Git or bundled into `PS5DkbBuilder-v0.1.0-linux-x64.AppImage` (verified: only procedural `PS5DkbBuilder.png` icon exists inside the AppImage squashfs).

---

## 2. Live PS5 Hardware Benchmark Summary

| Resolution & Mode | Scene | Mean FPS | 1% Low | DMEM Free | FMEM Free | Shader Misses (Offline) | Stability |
|---|---|---:|---:|---:|---:|---:|---|
| `1920x1080 @ 60Hz` (FSR 3.1 `1280x720→1920x1080`) | Title Screen | `60.0` | `58.0` | `9,642 MiB` | `183 MiB` | `0` | Verified (`floor_ok=1`) |
| `1920x1080 @ 60Hz` (FSR 3.1 `1280x720→1920x1080`) | Ingot Isle 3D Cavern + Voxel Smash + VP9 | `54.4–57.9` | `49.4` | `6,031 MiB` | `87–107 MiB` | `0` | Verified (9,500+ frames, 0 crashes) |
| `2560x1440 @ 60Hz` (FSR 3.1 `1707x960→2560x1440`) | Title Screen | `60.0` | `58.0` | `9,299 MiB` | `183 MiB` | `0` | Verified (`floor_ok=1`) |
| `2560x1440 @ 60Hz` (FSR 3.1 `1707x960→2560x1440`) | DK Artist 3D Voxel Sculpting | `59.9` | `57.1` | `7,809 MiB` | `107 MiB` | `2` (new mode) | Verified (11,619 frames, 0 crashes) |
| `2560x1440 @ 60Hz` (FSR 3.1 `1707x960→2560x1440`) | Ingot Isle 3D Cavern + Voxel Smash | `50.5–56.0` | `36.4` (incl. load) | `5,726 MiB` | `105 MiB` | `0` | Verified (8,963+ frames, `GPU busy 5.38 ms`, `0.00 ms` waits, 0 crashes) |

---

## 3. Verification & Hygiene Gate

- Host automated test suite: `pytest -q` (`104 passed`, including `tests/test_custom_artwork.py` and `tests/test_naming_hygiene.py`).
- AppImage packaging: `out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage` (`7,354,872 B`, 118 files total, 0 copyrighted assets/keys/game binaries/shaders bundled).
- Upstream `dkb-pc-recomp`: 100% unmodified (`git status` clean).
