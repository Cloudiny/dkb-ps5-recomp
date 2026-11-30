# `dkb-ps5-recomp`

[![License: GPL-3.0-or-later](https://img.shields.io/badge/License-GPL--3.0--or--later-blue.svg)](LICENSE)
[![Target: PlayStation 5 (RADV NAVI21)](https://img.shields.io/badge/Target-PS5%20Fat%2FSlim%20(RADV%20NAVI21)-00439C.svg)](docs/ARCHITECTURE.en.md)
[![1080p: 54.4-57.9 FPS](https://img.shields.io/badge/1080p%203D-54.4--57.9%20FPS-22c55e.svg)](docs/phases/PHASE_5_LIVE_CONSOLE_BRINGUP.md)
[![1440p: 50.5-56.0 FPS](https://img.shields.io/badge/1440p%203D-50.5--56.0%20FPS-f59e0b.svg)](docs/phases/PHASE_5_LIVE_CONSOLE_BRINGUP.md)

> Native PlayStation 5 (Fat/Slim) port of the static *Donkey Kong Bananza* recompilation built on [`dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp) (`v0.5.2`, `bananza` branch, commit `06a12b7`). Verified on real PS5 hardware at **1080p (`54.4–57.9 FPS`)** and **1440p (`50.5–56.0 FPS`)** with `0` offline shader misses and per-user PS5 save isolation.

---

## Project Metadata

| Field | Value |
|---|---|
| **Title ID** | `PPSA99200` |
| **Target ABI / Toolchain** | `x86_64-sie-ps5` (`clang 23.1.5`, `-march=znver2`, `ld.lld`, `third_party/ps5-sdk/`) |
| **Memory Profile (`attribute3`)** | `attribute3 = 0x140040` — `12,016 MiB` DMEM + `720 MiB` FMEM (`has_swap = 0`, `DKB_PS5_MEM_FLOOR_MB = 220`, `DKB_SHADOW=0` zero-copy UMA) |
| **Graphics Stack** | Mesa RADV `NAVI21` static (`libvulkan_radeon.ps5.a`), Vulkan 1.4, AMD FSR 3.1 (`1280x720→1920x1080` & `1707x960→2560x1440`) |
| **Per-User Saves** | Isolated automatically per PS5 profile via `sceUserServiceGetInitialUser()` → `<storage>/dkb-ps5/saves/user_<uid_hex>/` |
| **License** | **`GPL-3.0-or-later`** — see [LICENSE](LICENSE) & [CREDITS.md](CREDITS.md) |

---

## Legal Notice

This repository contains only adaptation source code, build tooling, and technical documentation licensed under **`GPL-3.0-or-later`**. **Zero copyrighted game files, dumps, decryption keys, `eboot.bin` binaries, or third-party artwork** are included in this repository or its AppImage releases. Users must supply their own legally obtained game dump.

---

## Reproducible Build from Scratch (`git clone` → `.AppImage`)

[`third_party/dkb-pc-recomp/`](third_party/dkb-pc-recomp/) vendors the full `dkb-pc-recomp` recompilation core (`recomp/`, `runtime/`, `tools/`) along with its original [`LICENSE`](third_party/dkb-pc-recomp/LICENSE), [`LICENSE-MIT`](third_party/dkb-pc-recomp/LICENSE-MIT), and [`THIRD_PARTY_NOTICES.md`](third_party/dkb-pc-recomp/THIRD_PARTY_NOTICES.md), so cloning requires zero external game repositories.

```bash
git clone https://github.com/Cloudiny/dkb-ps5-recomp.git && cd dkb-ps5-recomp

# Option A: Lightweight AppImage (~11 MiB); resolves third_party/ps5-sdk/ alongside out/
./scripts/build_reproducible_appimage.sh

# Option B (Recommended if moving the AppImage or deleting the cloned folder afterwards):
# Bundles third_party/ps5-sdk/ inside the AppImage for a 100% self-contained portable binary
./scripts/build_reproducible_appimage.sh --bundle-sdk
```

- **Portable (`--bundle-sdk`) vs. Lightweight AppImage:** Without `--bundle-sdk`, `PS5DkbBuilder` locates `third_party/ps5-sdk/` in the cloned repository directory alongside `out/`. Passing **`--bundle-sdk`** embeds the entire PS5 SDK inside the `.AppImage` so the binary works standalone anywhere, even after deleting the source checkout.
- **PS5 SDK (`third_party/ps5-sdk/`):** [`scripts/setup_ps5_sdk.py`](scripts/setup_ps5_sdk.py) automatically downloads and SHA-256 verifies `ps5-kit-v1.tar.zst` from the [`ps5-kit-v1` release](https://github.com/Cloudiny/dkb-ps5-recomp/releases/tag/ps5-kit-v1) (overridable via `--url` or `DKB_PS5_SDK_URL`). The kit is assembled exclusively from official upstream open-source projects: [`ps5-payload-dev/sdk`](https://github.com/ps5-payload-dev/sdk), [`ps5-payload-dev/pacbrew-repo`](https://github.com/ps5-payload-dev/pacbrew-repo), [`mihawk-99/PS5_PayloadSDK`](https://github.com/mihawk-99/PS5_PayloadSDK), [`mihawk-99/PS5_Vulkan`](https://github.com/mihawk-99/PS5_Vulkan), [`mihawk-99/PS5_Mesa`](https://github.com/mihawk-99/PS5_Mesa), LLVM/Clang, FFmpeg, dav1d, libopus, and Zstandard.

### Linux Host Prerequisites (Arch / Ubuntu)

[`scripts/build_reproducible_appimage.sh`](scripts/build_reproducible_appimage.sh) automatically creates `.venv` (for `PyQt6`, `Pillow`, `pytest`) and fetches `appimagetool` if missing. Install the OS toolchain packages below beforehand:

- **Arch Linux / EndeavourOS / SteamOS:**
  ```bash
  sudo pacman -S --needed base-devel git python python-pip ninja zstd opus tar squashfs-tools curl vulkan-headers dotnet-sdk
  ```
- **Ubuntu 24.04+ / Debian / Linux Mint:**
  ```bash
  sudo apt update
  sudo apt install -y build-essential git python3 python3-venv python3-pip ninja-build zstd libzstd-dev libopus-dev tar squashfs-tools curl libvulkan-dev libxcb-cursor0 libegl1 libxkbcommon-x11-0
  # .NET SDK (8.0 or 10.0) required to build host dkb_xlate:
  sudo apt install -y dotnet-sdk-8.0 || true
  # On Ubuntu 22.04 or to install .NET 10.0 directly:
  # curl -fsSL https://dot.net/v1/dotnet-install.sh | bash -s -- --channel 10.0
  ```

---

## 3-Layer Architecture

1. **Layer 1 — Upstream Runtime (`dkb-pc-recomp v0.5.2 @ 06a12b7`):** Core (`kernel.c`, `memory.c`, `fs_host.c`, `romfs.c`), NVN2/Vulkan lowering & execution (`nvn2_lower.cpp`, `gfx_shader.c`, `vk_device.c`, `vk_memory.c`, `vk_exec*.c`), and upscaling/media (`vk_fsr3*.c`, `vk_fsr4.c`, `audio_mixer.c`, `input.c`, `ov_movie.c`).
2. **Layer 2 — PS5 Native Adapter (`ps5/`):** Platform integration, per-user saves & demand-commit DMEM (`dkb_platform_ps5.c`, `dkb_mem_ps5.c`), Vulkan dispatch & direct HDMI display (`dkb_vk_dispatch.c`, `dkb_display_ps5.c`), DualSense 1P/2P + audio shims (`dkb_sdl_shim.c`, `dkb_input_ps5.c`, `dkb_audio_ps5.c`), VP9 video (`dkb_video_ps5.c`), and linker script (`ps5-dkb.ld`).
3. **Layer 3 — RADV `NAVI21` Stack & Offline Cache:** `libvulkan_radeon.ps5.a`, RDNA 2 safety defaults (`dkb_radv_fixes.h`, `DKB_SHADOW=0`), Frame Gen & swapchain capture watchdog (`dkb_fg_bridge.c`), and pre-translated shader cache (`<storage>/dkb-ps5/shader-cache/`).

---

## Phase Status

| Phase | Scope | Tag | Verified Artifacts & Results |
|---|---|---|---|
| **Phase 0** | PS5 Toolchain + `smoke/dkb_ps5_smoke.c` | `phase-0-verified` | `docs/ps5_vk_caps.json` (`UMA_ZERO_COPY_OK`, `shadow_on = 0`) |
| **Phase 1** | PS5 Platform + DMEM/FMEM + headless `nnMain` | `phase-1-verified` | `build/libdkbrt_headless_ps5.a`, `out/PPSA99200-headless/eboot.bin` |
| **Phase 2** | RADV `NAVI21` Shaders, `VK_KHR_display`, `dkb.ini`, ASTC→BC1/BC3, FSR 3.1 | `phase-2-verified` | `effective_ps5_xlate_id`, `dkb_vk_dispatch.c`, `dkb_display_ps5.c` |
| **Phase 3** | DualSense 1P/2P + SixAxis, Audio `240↔256`, VP9, FG/FSR4, `PS5DkbBuilder` | `phase-3-verified` | `127` TUs, `eboot.bin` (`integrity: valid`, `0` unresolved `U`), `builder/` |
| **Phase 4** | NativeAOT `dkb_xlate`, PS prompts, Linux x86_64 AppImage | `phase-4-verified` | `build/xlate/dkb_xlate`, `PS5DkbBuilder-v0.1.0-linux-x64.AppImage` |
| **Phase 5** | Live PS5 3D Bring-Up (1080p & 1440p), UMA Zero-Copy, 0-Miss Offline Shaders, Obsidian & Gold GUI, Dynamic Storage | `phase-5-live-3d-verified` / `v0.1.0` | **1080p:** `54.4–57.9 FPS` (`6,031 MiB` DMEM free) · **1440p:** `50.5–56.0 FPS` (`GPU busy 5.38 ms`, `0.00 ms` waits, `5,726 MiB` DMEM free) · **`0` offline shader misses** |

---

## `PS5DkbBuilder` — Quickstart

1. **Run hygiene & full test suite:**
   ```bash
   python3 -m pytest -q
   ```
2. **Build & run the AppImage (supports extracted Folder OR `.nup`/`.nx`/`.xci`/`.nsp`/`.zip`/`.7z`/`.tar*`):**
   ```bash
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --gui --lang en
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --check --lang en
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --build --game-file /path/to/game.nup --res 1920x1080 --hz 60 --include-prompts
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --deploy-ftp <PS5_IP> --port 2121 --dry-run
   ```
3. **Direct Python CLI & GUI:**
   ```bash
   python3 -m builder.gui --lang en
   python3 -m builder.cli --build --game-dir /path/to/dump_or_archive --cover-image /path/to/cover.jpg --logo-image /path/to/logo.png
   python3 -m builder.cli --deploy-ftp <PS5_IP> --port 2121 --include-prompts
   ```

---

## PS5 Frame Generation 2x (AMD FSR 3.1 over FIFO) & Storage Selection

- **Why PS5 uses FIFO + Extra Swapchain Headroom for 2x Frame Generation:**
  - PS5's direct HDMI backend (`wsi_common_videoout` via `VK_KHR_display`) **only exposes `VK_PRESENT_MODE_FIFO_KHR`** (no `MAILBOX` or `IMMEDIATE`).
  - Upstream `dkb-pc-recomp/runtime/vk_framegen.c` disables Frame Generation whenever `pmode == "fifo"`, even though `vk_fsr3fi.c` (AMD FSR 3.1 interpolation with HUDless scene capture) already works on RADV `NAVI21`.
  - Because *Donkey Kong Bananza*'s ~46–56 real FPS on PS5 are CPU-bound (`1080p` vs. `1440p` shares the same CPU ceiling), **`scripts/build_runtime_ps5.py`** stages PS5-specific overrides at build time (leaving upstream `dkb-pc-recomp` untouched):
    1. Unlocks `2x` (`mode == 2`, AMD FSR 3.1) over `fifo`, guarded by `fg_pace_over_refresh(S.interval, hz)`.
    2. Allocates `+1` swapchain image (`caps.minImageCount + 2`) in staged `vk_present.c` while `DKB_FRAME_GEN != off`, preventing acquire stalls between interpolated and real FIFO flips over hardware VSync.
    3. Updates `ps5/dkb_display_ps5.c` to prefer `119.88 Hz` HDMI when `DKB_FRAME_GEN=2x` is active without a `30 FPS` cap, yielding **`30 real → 60 shown FPS` @ 60 Hz** or **up to `60 → 120 shown FPS` @ 120 Hz**.

- **Button Prompt Layouts (`PS5DkbBuilder`):**
  - **`western` (PS5 Standard):** **`✕` Confirm / `○` Cancel**, with PlayStation icons packed into `Font/Font*.bfarc.zs`.
  - **`nintendo` (Nintendo Layout):** **`○` Confirm / `✕` Cancel**, preserving Nintendo A/B placement with PlayStation `○`/`✕` glyphs.

- **Dynamic PS5 Storage Root (`/data`, `/mnt/ext1`, `/mnt/ext0`, `/mnt/usb0`):**
  - `PS5DkbBuilder` lets you choose or FTP-probe the target PS5 storage drive (`/data` Internal SSD, `/mnt/ext1` M.2 NVMe SSD, `/mnt/ext0` Extended USB, `/mnt/usb0` USB), writing `/app0/dkb_data_root.txt` alongside `eboot.bin` and routing `dkb.ini`, `shader-cache/`, per-user `saves/`, `logs/`, `mesa-cache/`, and game data through `dkb_ps5_data_root()`.

---

## Documentation

| Topic | Español | English |
|---|---|---|
| **Credits & Licenses** | [CREDITS.md](CREDITS.md) · [LICENSE](LICENSE) | [CREDITS.md](CREDITS.md) · [LICENSE](LICENSE) |
| **Master Architecture** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | [docs/ARCHITECTURE.en.md](docs/ARCHITECTURE.en.md) |
| **Port Inventory** | [docs/PORT_INVENTORY.md](docs/PORT_INVENTORY.md) | [docs/PORT_INVENTORY.en.md](docs/PORT_INVENTORY.en.md) |
| **Switch → PS5 Golden Rule Playbook** | [PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.es.md](docs/PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.es.md) | [PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.md](docs/PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.md) |
| **Phase 0 — Toolchain & Hardware Smoke** | [PHASE_0_TOOLCHAIN_SMOKE.md](docs/phases/PHASE_0_TOOLCHAIN_SMOKE.md) | [PHASE_0_TOOLCHAIN_SMOKE.en.md](docs/phases/PHASE_0_TOOLCHAIN_SMOKE.en.md) |
| **Phase 1 — Platform, Memory & Headless** | [PHASE_1_PLATFORM_HEADLESS.md](docs/phases/PHASE_1_PLATFORM_HEADLESS.md) | [PHASE_1_PLATFORM_HEADLESS.en.md](docs/phases/PHASE_1_PLATFORM_HEADLESS.en.md) |
| **Phase 2 — Shaders & RADV Frame** | [PHASE_2_SHADERS_RADV_FRAME.md](docs/phases/PHASE_2_SHADERS_RADV_FRAME.md) | [PHASE_2_SHADERS_RADV_FRAME.en.md](docs/phases/PHASE_2_SHADERS_RADV_FRAME.en.md) |
| **Phase 3 — DualSense, Audio/Video, FG & Builder** | [PHASE_3_DUALSENSE_FG_BUILDER.md](docs/phases/PHASE_3_DUALSENSE_FG_BUILDER.md) | [PHASE_3_DUALSENSE_FG_BUILDER.en.md](docs/phases/PHASE_3_DUALSENSE_FG_BUILDER.en.md) |
| **Phase 4 — Production AppImage & Packaging** | [PHASE_4_PRODUCTION_PACKAGING.md](docs/phases/PHASE_4_PRODUCTION_PACKAGING.md) | [PHASE_4_PRODUCTION_PACKAGING.en.md](docs/phases/PHASE_4_PRODUCTION_PACKAGING.en.md) |
| **Phase 5 — Live PS5 1080p/1440p Bring-Up** | [PHASE_5_LIVE_CONSOLE_BRINGUP.es.md](docs/phases/PHASE_5_LIVE_CONSOLE_BRINGUP.es.md) | [PHASE_5_LIVE_CONSOLE_BRINGUP.md](docs/phases/PHASE_5_LIVE_CONSOLE_BRINGUP.md) |

---

## Credits & Acknowledgments

Full license details and third-party attributions are in [CREDITS.md](CREDITS.md):

- **Upstream Recompilation Core:** [`Lucas-blip-png / dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp) (`v0.5.2`, `bananza` branch), **valentderah**, [GRAnimated / DKBananza](https://github.com/GRAnimated/DKBananza), [Eglantine (Eden Emulator Project)](https://git.eden-emu.dev/Franseven/PokeDinner-a-Eglantine-Fork), [Ryujinx](https://github.com/Ryujinx/Ryujinx), [MacNativeGames](https://github.com/ly05010419/MacNativeGames), [LAS Recomp](https://github.com/peiikai/LASRecomp), [nxnative](https://github.com/seedds/nxnative), [SavageWindRecomp](https://github.com/Revivedx/SavageWindRecomp), and [deko3d (devkitPro)](https://github.com/devkitPro/deko3d).
- **PS5 Toolchain, Graphics & System Stack:** [`ps5-payload-dev / sdk`](https://github.com/ps5-payload-dev/sdk), [`ps5-payload-dev / pacbrew-repo`](https://github.com/ps5-payload-dev/pacbrew-repo), [`mihawk-99 / PS5_PayloadSDK`](https://github.com/mihawk-99/PS5_PayloadSDK), [`mihawk-99 / PS5_Vulkan`](https://github.com/mihawk-99/PS5_Vulkan), [`mihawk-99 / PS5_Mesa`](https://github.com/mihawk-99/PS5_Mesa), [Mesa RADV / NAK](https://gitlab.freedesktop.org/mesa/mesa), [LLVM / Clang](https://llvm.org/), and [`saawant12 / orbit-play-ps5`](https://github.com/saawant12/orbit-play-ps5).
- **Upscaling, Media & Packaging:** [AMD FidelityFX FSR 3.1](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK), [FFmpeg](https://ffmpeg.org/), [dav1d](https://code.videolan.org/videolan/dav1d), [libopus](https://opus-codec.org/), [Zstandard](https://github.com/facebook/zstd), [libvpx](https://chromium.googlesource.com/webm/libvpx), [SciresM / hactool](https://github.com/SciresM/hactool), [fab918 / nxformat](https://github.com/fab918/nxformat), [PyQt6](https://riverbankcomputing.com/software/pyqt/), [Pillow](https://python-pillow.org/), and [Switchbrew](https://switchbrew.org/).
- **License:** Distributed under **[GNU GPL v3.0 or later](LICENSE)**. Independent, non-commercial fan project — not affiliated with, authorized by, or endorsed by Nintendo or Sony Interactive Entertainment.
