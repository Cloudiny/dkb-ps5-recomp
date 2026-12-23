# `dkb-ps5-recomp`

[![License: GPL-3.0-or-later](https://img.shields.io/badge/License-GPL--3.0--or--later-blue.svg)](LICENSE)
[![Target: PlayStation 5 (RADV NAVI21)](https://img.shields.io/badge/Target-PS5%20Fat%2FSlim%20(RADV%20NAVI21)-00439C.svg)](docs/ARCHITECTURE.en.md)
[![1440p FSR3 Quality: Locked 60 FPS](https://img.shields.io/badge/1440p%20FSR3%20Quality-Locked%2060%20FPS-22c55e.svg)](docs/ARCHITECTURE.en.md)
[![4K FSR3 Quality: ~55 FPS Native](https://img.shields.io/badge/4K%20FSR3%20Quality-~55%20FPS%20Native-eab308.svg)](docs/ARCHITECTURE.en.md)

> Native PlayStation 5 (Fat/Slim) port (`v0.6.0`) of the static *Donkey Kong Bananza* recompilation built on [`dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp) (`v0.7.2`, `bananza` branch, commit `a86b975f`). Verified on real PS5 hardware at **locked 60 FPS (`59.9` avg, Frame Gen OFF) in 1440p FSR 3.1 Quality** and **45–60 FPS (`~55` avg, Frame Gen OFF) in 4K FSR 3.1 Quality** with 4-thread Zen 2 CCX-pinned parallel RADV replay, AVX2 `memcmp` & global RDTSC monotonic clock, RADV 2 MiB slab cap & piecewise-DM heap guard, single-word `_umtx_op` RW lock, unlocked texture write-back copies, per-user PS5 save isolation, and single-file **ShadowMountPlus `.ffpkg` (UFS2)** packaging.

---

## Project Metadata

| Field | Value |
|---|---|
| **Title ID** | `PPSA99200` (`v0.6.0`) |
| **Target ABI / Toolchain** | `x86_64-sie-ps5` (`clang 23.1.5`, `-march=znver2`, `ld.lld`, `third_party/ps5-sdk/`) |
| **Memory Profile (`attribute3`)** | `attribute3 = 0x140040` — `12,016 MiB` DMEM + `720 MiB` FMEM (`has_swap = 0`, `DKB_PS5_MEM_FLOOR_MB = 220`, `DKB_SHADOW=0` zero-copy UMA) |
| **Graphics Stack** | Mesa RADV `NAVI21` static (`libvulkan_radeon.ps5.a`), Vulkan 1.4, AMD FSR 3.1 (`1707x960→2560x1440` locked 60 FPS & `2560x1440→3840x2160` ~55 FPS native, optional 2x FrameGen) |
| **Packaging Formats** | All-in-one ShadowMountPlus UFS2 `PPSA99200.ffpkg` (`/app0/` read-only) or loose-folder install (`<storage>/homebrew/PPSA99200/` + `<storage>/dkb-ps5/`) |
| **Per-User Saves** | Isolated automatically per PS5 profile via `sceUserServiceGetInitialUser()` → `<storage>/dkb-ps5/saves/user_<uid_hex>/` |
| **License** | **`GPL-3.0-or-later`** — see [LICENSE](LICENSE) & [CREDITS.md](CREDITS.md) |

---

## Legal Notice

This repository contains only adaptation source code, build tooling, and technical documentation licensed under **`GPL-3.0-or-later`**. **Zero copyrighted game files, dumps, decryption keys, `eboot.bin` binaries, `.ffpkg` images, or third-party artwork** are included in this repository or its AppImage releases. Users must supply their own legally obtained game dump and custom cover/logo artwork locally.

---

> [!TIP]
> ### 💙 Enjoying the port?
>
> If you've gotten some enjoyment out of this project, voluntary tips are always appreciated. Every bit helps support ongoing open-source PS5 homebrew and porting work — thank you!
>
> [![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-FFDD00?style=for-the-badge&logo=buy-me-a-coffee&logoColor=black)](https://buymeacoffee.com/Cloudiny)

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

- **Portable (`--bundle-sdk`) vs. Lightweight AppImage:** Without `--bundle-sdk`, `PS5DkbBuilder` locates `third_party/ps5-sdk/` in the cloned repository directory alongside `out/`. Passing **`--bundle-sdk`** embeds the entire PS5 SDK inside the `.AppImage` so the binary works standalone anywhere, even after deleting the source checkout (`[Bundled]` in the Builder UI).
- **Prebuilt Releases (`v0.6.0`):**
  - **Windows 10 / 11 (Universal Hub):** Download and launch **[`PS5RecompHub` (`Cloudiny/ps5-recomp-windows`)](https://github.com/Cloudiny/ps5-recomp-windows/releases)** — one shared offline WSL2 + `ps5-kit-v1` hub for all Cloudiny PS5 ports. Select **`PPSA99200` — Donkey Kong Bananza** and click **Launch →** (automatically downloads and SHA-256-verifies this repository's `.AppImage`).
  - **Linux (`x86_64`):** Download `PS5DkbBuilder-v0.6.0-linux-x64.AppImage` from the [Releases](https://github.com/Cloudiny/dkb-ps5-recomp/releases) page (or launch it through [`PS5RecompHub`](https://github.com/Cloudiny/ps5-recomp-windows/releases)).

---

### Object Cache (optional, `--obj-cache-dir`)

By default every build compiles all lifted chunks and runtime units from scratch. Passing
`--obj-cache-dir <dir>` (or setting `DKB_OBJ_CACHE_DIR`) links the chunk `obj/` directory into a
persistent per-target cache and switches both the chunk rule and the runtime to content-keyed
signatures: a build only recompiles units whose command, include-directory contents, compiler or
source bytes changed. A freshly extracted builder tree, a re-lift of the same dump, or a new
release that only changes the runtime/builder then reuse the unchanged objects
(measured on v0.4.1 with game 3.2.0, Linux x64, 8 cores: full build 19.5 min → 5 min 40 s with a
warm cache, 6 min 3 s on a fresh tree sharing the cache). Without the option the builder behaves
exactly as before.

## Install & Configure the PS5 Homebrew SDK (`ps5-kit`)

To compile native PS5 `eboot.bin` binaries (`x86_64-sie-ps5`), download the pre-assembled open-source **`ps5-kit-v1`** archive directly from this repository's own [`ps5-kit-v1` release](https://github.com/Cloudiny/dkb-ps5-recomp/releases/tag/ps5-kit-v1). **No proprietary Sony SDK is required or supported.**

The `ps5-kit-v1` toolchain is built exclusively from open-source community projects: [`ps5-payload-dev/sdk`](https://github.com/ps5-payload-dev/sdk), [`ps5-payload-dev/pacbrew-repo`](https://github.com/ps5-payload-dev/pacbrew-repo), [`mihawk-99/PS5_PayloadSDK`](https://github.com/mihawk-99/PS5_PayloadSDK), [`mihawk-99/PS5_Vulkan`](https://github.com/mihawk-99/PS5_Vulkan), [`mihawk-99/PS5_Mesa`](https://github.com/mihawk-99/PS5_Mesa), LLVM/Clang, FFmpeg, dav1d, libopus, and Zstandard.

### 1. Download, Verify SHA-256 & Extract

```bash
mkdir -p ~/ps5-kit
curl -L -o ps5-kit-v1.tar.zst \
  https://github.com/Cloudiny/dkb-ps5-recomp/releases/download/ps5-kit-v1/ps5-kit-v1.tar.zst
curl -L -o ps5-kit-v1.tar.zst.sha256 \
  https://github.com/Cloudiny/dkb-ps5-recomp/releases/download/ps5-kit-v1/ps5-kit-v1.tar.zst.sha256

sha256sum -c ps5-kit-v1.tar.zst.sha256
# Expected SHA-256: 57f1c2a98b915eae28435387452bb91979a6b14847ffc9cc42a94903a4596081

# Extract WITHOUT --strip-components=1 (kit/ and tools/ sit directly at the archive root)
tar --zstd -xf ps5-kit-v1.tar.zst -C ~/ps5-kit
ls ~/ps5-kit
```

Verify `ls ~/ps5-kit` shows `kit/` and `tools/`, matching this expected folder tree:

```text
~/ps5-kit/
├── kit/
│   ├── kit.json
│   ├── lib/
│   │   └── libvulkan_radeon.ps5.a
│   └── sdk/target/lib/
│       └── libps5platform.a
└── tools/
    └── bin/
        ├── clang
        ├── ld.lld
        ├── llvm-nm
        └── ps5-native-tool
```

> [!IMPORTANT]
> Do **not** pass `--strip-components=1` when extracting `ps5-kit-v1.tar.zst`. Stripping a path component removes `kit/` and `tools/` and breaks SDK detection.

### 2. Point `PS5DkbBuilder` / CLI to `~/ps5-kit` (3 Supported Paths)

1. **Desktop Builder GUI (`PS5DkbBuilder`):** On Page 1 (`1. Build & Shaders`), click **Browse...** next to **PS5 Homebrew SDK (`ps5-kit`)** and choose `~/ps5-kit` (`~/ps5-kit` is also auto-detected on startup; AppImage `--bundle-sdk` and offline Windows bundles show `[Bundled]`).
2. **Environment Variable:**
   ```bash
   export DKB_PS5_SDK_SRC=~/ps5-kit
   ```
3. **Git Checkout (`third_party/ps5-sdk`):**
   ```bash
   python3 scripts/setup_ps5_sdk.py --sdk-src ~/ps5-kit
   # Or download + verify + stage automatically into third_party/ps5-sdk/:
   python3 scripts/setup_ps5_sdk.py --download
   ```

### 3. Linux Host Prerequisites (Arch / Ubuntu / Fedora)

[`scripts/build_reproducible_appimage.sh`](scripts/build_reproducible_appimage.sh) automatically creates `.venv` (for `PyQt6`, `Pillow`, `pytest`, `zstandard`, `lz4`, `numpy`, `capstone`, `cryptography`) and fetches `appimagetool` if missing. Python **3.11+** is supported.

- **Recommended resources (host / VM):** at least **10 GB RAM** (use `--jobs 6` on 10–12 GB machines).
- **Arch Linux / CachyOS / EndeavourOS / SteamOS:**
  ```bash
  sudo pacman -S --needed base-devel git clang lld file python python-pip ninja zstd opus tar squashfs-tools curl vulkan-headers dotnet-sdk
  ```
- **Ubuntu 24.04+ / Debian / Linux Mint:**
  ```bash
  sudo apt update
  sudo apt install -y build-essential git clang-20 lld-20 file python3 python3-venv python3-pip ninja-build zstd libzstd-dev libopus-dev tar squashfs-tools curl libxcb-cursor0 libegl1 libxkbcommon-x11-0
  # .NET 10.0 SDK (required for dkb_xlate shader translator and bundled tools/ufs2tool/UFS2Tool.dll):
  curl -fsSL https://dot.net/v1/dotnet-install.sh | bash -s -- --channel 10.0
  export PATH="$HOME/.dotnet:$PATH"
  # Vulkan-Headers 1.4.x (Ubuntu 24.04's libvulkan-dev is too old; install into /usr/local/include or set DKB_VULKAN_INCLUDE_DIR):
  # git clone --depth 1 --branch v1.4.328 https://github.com/KhronosGroup/Vulkan-Headers.git /tmp/vk-hdrs
  # sudo cp -r /tmp/vk-hdrs/include/vulkan /tmp/vk-hdrs/include/vk_video /usr/local/include/
  ```
  *(Note: `prepare_ps5_shaders.py` automatically prefers `clang-21`/`clang-20`/`clang-19` over Ubuntu 24.04's default `clang-18` and provides its own `SDL3/SDL_clipboard.h` stub, so building SDL3 from source is not required.)*
- **Fedora:**
  ```bash
  sudo dnf install -y @development-tools git clang lld file python3 python3-pip ninja-build zstd libzstd-devel opus-devel tar squashfs-tools curl vulkan-headers dotnet-sdk-10.0
  ```

### 4. First-Run **Verify Kit** Checklist

Click **Verify Kit** in the bottom action bar (or run `python3 -m builder.cli --check --lang en`) and confirm:
- `[READY]` **PS5 SDK** (`kit/kit.json`, `clang`, `ld.lld`, `ps5-native-tool`)
- `[READY]` **Isolated PS5 headers** (`build/ps5-headers`)
- `[READY]` **Upstream `dkb-pc-recomp`** (`third_party/dkb-pc-recomp`)
- `[READY]` **Locked Vulkan caps** (`docs/ps5_vk_caps.json`)
- `[AVAILABLE]` **.NET SDK** & **PyQt6**
- Built artifacts (`libdkbrt_ps5.a`, `dkb_xlate`, `eboot.bin`) switch from `[NOT BUILT]` to `[BUILT]` after your first build.

---

## Disk Space Requirements

| Stage / Location | Estimated Size | Notes |
|---|---|---|
| Local Git clone (`dkb-ps5-recomp`) | ~40 MiB | Self-contained upstream core, PS5 adapter, and `UFS2Tool.dll` (SDK external unless `--bundle-sdk`) |
| External PS5 SDK (`third_party/ps5-sdk`) | ~1.8 GiB | Shared toolchain (`clang`, `ld.lld`, `ps5-native-tool`, static RADV libs) |
| Decrypted Game Dump (user-supplied) | ~8.8–11.5 GiB | Extracted `exefs/` + `romfs/` (plus optional update/DLC) |
| Build Output (`out/PPSA99200-vulkan/` + `.work/`) | ~12–15 GiB | Signed `eboot.bin`, `libdkbrt_ps5.a`, packed `romfs.bin` (~9 GiB), offline `shader-cache.pack` (~3 GiB), and `.work` objects |
| Optional All-in-One `.ffpkg` (`PPSA99200.ffpkg`) | ~12–13 GiB | Single-file UFS2 image for ShadowMountPlus (`eboot.bin`, `game/`, `shader-cache.pack`, DualSense prompts, `sce_sys/`) |
| PS5 Target Storage (`/mnt/ext1`, `/data`, `/mnt/ext0`, `/mnt/usb0`) | ~12–13 GiB | Identical footprint for `.ffpkg` or loose-folder install, plus per-user save data (`saves/user_<uid>/`) |

---

## 3-Layer Architecture

1. **Layer 1 — Upstream Runtime (`dkb-pc-recomp v0.7.2 @ a86b975f`):** Core (`kernel.c`, `memory.c`, `fs_host.c`, `romfs.c`, `ov_zstd.c` native `libzstd` streaming), NVN2/Vulkan lowering & execution (`nvn2_lower.cpp`, `gfx_shader.c`, `spirv_out_components.c` RADV stray-colour mask, `vk_device.c`, `vk_memory.c`, `vk_exec*.c` parallel sliced replay), and upscaling/media (`vk_fsr3*.c`, `vk_objmv*.c`, `vk_reactive.c`, `vk_gtao.c`, `fxaa_spv.h`, `draw_distance.c`, `dkb_hud.c`, `audio_mixer.c` music submix & polyphase resampler, `input.c`, `ov_nfp.c`, `ov_movie.c`). Includes upstream `v0.7.2` fixes: `59.94/119.88 Hz` display pacing, decoration draw-distance scaling (`50–100%`), 1-pass compute FXAA, Groove Layer flicker fix (`#744`), shader takeover guard (`#700`), live FOV (`70–140%`), co-op P2 gyro, 1% RomFS file-count tolerance, and `.ips`/`.ips32`/`.pchtxt` mod patches.
2. **Layer 2 — PS5 Native Adapter (`ps5/`):** Platform integration, `/app0/` read-only `.ffpkg` fallback with first-launch `dkb.ini` seeding, per-user saves & demand-commit DMEM (`dkb_platform_ps5.c`, `dkb_mem_ps5.c`), Vulkan dispatch & direct HDMI display (`dkb_vk_dispatch.c`, `dkb_display_ps5.c`), DualSense 1P/2P (with P2 gyro) + audio shims (`dkb_sdl_shim.c`, `dkb_input_ps5.c`, `dkb_audio_ps5.c`), VP9 video (`dkb_video_ps5.c`), and linker script (`ps5-dkb.ld`).
3. **Layer 3 — RADV `NAVI21` Stack & Offline Cache:** `libvulkan_radeon.ps5.a`, RDNA 2 performance & safety defaults (`dkb_radv_fixes.h`, `DKB_SHADOW=0`, `DKB_PAR_FB=1`, `DKB_FENCE_EARLY=1`, `replay_threads=3`, 1-worker async `vk_pipeline.c` + `pipe_sync=0`), Frame Gen & swapchain capture watchdog (`dkb_fg_bridge.c`), and pre-translated shader cache (`shader-cache.pack`).

---

## `PS5DkbBuilder` v0.5.0 — 3-Page GUI & CLI Quickstart

### Universal 3-Page Desktop GUI (`--gui`)

The `PS5DkbBuilder` desktop GUI follows the clean **3-Page PS5 Builder architecture** (with an Obsidian & Banana-Gold Crystal theme, bilingual **EN / ES** toggle, persistent bottom log console, overall + live current-operation detail progress bars, thread-safe **Cancel** button, and strict UI locking during active tasks):

- **Startup `PS5ConnectDialog`:** Prompts on launch to connect to your PS5 over `ftpsrv` (`Connect Now`) and auto-detects mounted PS5 storage drives (`/data`, `/mnt/ext1`, `/mnt/ext0`, `/mnt/usb0`), or lets you work offline (`Continue Offline`). Pass `--no-modal` (or set `DKB_GUI_NO_MODAL=1`) to skip the startup dialog.
- **Decrypted-Only GUI Policy:** The GUI accepts **only decrypted game inputs** (an extracted `exefs/` + `romfs/` folder or unencrypted `.nup` / `.nx` / archive) and intentionally provides **no `prod.keys` field** and **rejects encrypted `.xci`/`.nsp` files**. (CLI `--keys` remains available separately for `builder.cli` users.)
- **Page 1 — `1. Build & Shaders`:** Select your decrypted game source, **PS5 Homebrew SDK (`ps5-kit`)** folder, and output folder; configure resolution (`1920x1080` or `2560x1440`), refresh rate (`60 Hz` / `120 Hz`), optional **AMD FSR 3.1 2x Frame Generation**, DualSense button prompts + layout (`western` / `nintendo`), offline `shader-cache.pack`, and **All-in-One UFS2 `.ffpkg` for ShadowMountPlus** (enabled by default).
- **Page 2 — `2. PS5 Layout & Art`:** Supply your own local **Cover** image (or fetch a cover from URL) — automatically cropped and encoded to exact PS5 specs (`512x512` 24-bit RGB `icon0.png` + `4K DX10 BC7` `pic0.dds` / `pic1.dds`, with zero bundled artwork). Logo overlays are optional and controlled by opt-in checkboxes. Includes a live monospace **Exact PS5 Folder Structure** preview synced to `.ffpkg` vs. loose-folder mode.
- **Page 3 — `3. Deploy to PS5`:** Configure PS5 IP, FTP port (`2121`), detected PS5 storage target, Dry Run, and Force Re-upload. Includes auto-detection of existing `PPSA99200` installs, fast incremental updates (`eboot.bin`, `sce_sys/` artwork mirrored to `/user/appmeta/PPSA99200/`, `dkb.ini`), the **Save Game Manager** (Import/Export per-user saves with automatic local backup), and the **Built-in PS5 Log Extractor & GitHub Issue Helper** (100% read-only FTP log capture with automatic IP/username sanitization).

### Windows 10/11 Setup & Usage via Universal Hub (`PS5RecompHub`)

Per-game Windows builder ZIPs are deprecated in favor of the single shared offline hub **[`Cloudiny/ps5-recomp-windows`](https://github.com/Cloudiny/ps5-recomp-windows)** (`PS5RecompHub`). This port ships **one lightweight headless Linux `.AppImage`** (`~12 MB`, `has_gui: false` via `port_config.json`, no PyQt6 or standalone GUI required) that powers **both `PS5RecompHub` on Windows 10/11 and headless CLI builds on Linux** with 100% feature parity.

#### Prerequisites (Windows 10 2004+ or Windows 11 64-bit)
1. Enable **WSL2** (one-time setup — no Ubuntu Store app is required):
   - Open **PowerShell as Administrator** and run:
     ```powershell
     wsl --install --no-distribution
     ```
   - Reboot Windows if prompted.
   - Verify WSL2 is active by running `wsl --status` in PowerShell (Default Version should be `2`).
2. Make sure virtualization (Intel VT-x / AMD-V) is enabled in your PC BIOS/UEFI and you have **>= 30 GB** of free disk space on your local drive.

#### Step-by-Step Usage
1. Download and extract **[`PS5RecompHub`](https://github.com/Cloudiny/ps5-recomp-windows/releases)** once (bundles the shared `PS5RecompHub-v2` Ubuntu 24.04 WSL2 distro, verified `ps5-kit-v1` SDK, and embedded Windows Python/PyQt6).
2. Launch **`PS5RecompHub.exe`**, select **`PPSA99200` — Donkey Kong Bananza**, and click **Launch →**.
   - `PS5RecompHub` automatically downloads and SHA-256-verifies this repository's `PS5DkbBuilder-*-linux-x64.AppImage`, extracts it inside `PS5RecompHub-v2`, and opens the native `PS5DkbBuilder` GUI on Windows.
3. Select your **decrypted** *Donkey Kong Bananza* folder on **Page 1**, pick your **Cover** image on **Page 2**, and click **Build PS5** (or **Build + Deploy to PS5**).
   - All compilation, offline shader translation, 4K BC7 artwork conversion, and `.ffpkg` UFS2 packing run inside the isolated `PS5RecompHub-v2` WSL2 worker with live progress and a **Cancel** button, while FTP deployment runs natively on Windows. **It never modifies, exports, or touches any personal Ubuntu, Docker, or Podman WSL distributions.**

#### Windows Troubleshooting
- **WSL2 fails to start (`0x80370102` / virtualization error)**: Enable Intel VT-x / AMD-V in BIOS and run `wsl --update` in an Administrator PowerShell.
- **Hub issues & setup details**: See [`Cloudiny/ps5-recomp-windows`](https://github.com/Cloudiny/ps5-recomp-windows).

### Packaging Modes: All-in-One `.ffpkg` (Recommended) vs. Loose-Folder Install

- **All-in-One `.ffpkg` for ShadowMountPlus (`PPSA99200.ffpkg`):**
  - Generated via `builder/ffpkg.py` using the bundled BSD-2-Clause [`tools/ufs2tool/UFS2Tool.dll`](tools/ufs2tool/) (`newfs -O 2 -b 65536 -f 65536 -m 0 -S 4096 -i 262144`) and verified before completion with **`fsck_ufs -nf`** (both via `UFS2Tool.dll` and native `fsck_ufs` if installed).
  - Packs `eboot.bin`, `dkb_data_root.txt`, `sce_module/libc.prx`, `sce_sys/{param.json, icon0.png, pic0.dds, pic1.dds}`, seed `dkb.ini`, `romfs-index.bin`, `game/exefs/`, packed `game/romfs/romfs.bin`, optional `aoc-0/`, `shader-cache/shader-cache.pack`, and DualSense prompt overlays into one file deployed to `<storage>/homebrew/PPSA99200.ffpkg`.
  - On first boot, ShadowMountPlus mounts the image read-only at `/app0/`, and `ps5/dkb_platform_ps5.c` seeds `<data_root>/dkb.ini` cleanly while writing saves, logs, and Mesa caches to `<storage>/dkb-ps5/`. Existing `dkb.ini` and `saves/user_<uid>/` on the PS5 are never overwritten on updates.
- **Loose-Folder Install:**
  - Unchecking `.ffpkg` (or omitting `--ffpkg` on CLI) deploys `<storage>/homebrew/PPSA99200/` and `<storage>/dkb-ps5/` incrementally over passive FTP, skipping unchanged files larger than 64 KiB via FTP `SIZE` and uploading `param.json` strictly last.

### Commands

1. **Run hygiene & full test suite:**
   ```bash
   QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
   ```
2. **Build & run the AppImage:**
   ```bash
   ./out/PS5DkbBuilder-v0.5.0-linux-x64.AppImage --gui --lang en
   ./out/PS5DkbBuilder-v0.5.0-linux-x64.AppImage --check --lang en
   ./out/PS5DkbBuilder-v0.5.0-linux-x64.AppImage --build --ffpkg --game-dir /path/to/decrypted_dump --res 1920x1080 --hz 60 --cover-image /path/to/cover.jpg
   ./out/PS5DkbBuilder-v0.5.0-linux-x64.AppImage --ffpkg --deploy-ftp <PS5_IP> --port 2121 --storage /mnt/ext1 --dry-run
   ```
3. **Direct Python CLI & GUI:**
   ```bash
   python3 -m builder.gui --lang en
   python3 -m builder.cli --build --ffpkg --game-dir /path/to/decrypted_dump --cover-image /path/to/cover.jpg --logo-image /path/to/logo.png
   python3 -m builder.cli --ffpkg --deploy-ftp <PS5_IP> --port 2121 --storage /mnt/ext1
   ```
4. **Launching on PS5 (After Deploy):**
   - Make sure `ftpsrv` is running on your PS5 before FTP deployment (note: `ftpsrv` stops when the console enters rest mode or reboots; dropped transfers retry automatically).
   - Mount and launch **`PPSA99200`** using **ShadowMountPlus** or **Itemzflow**.
   - Press **`Options + Create`** (or **`Touchpad + Options`**) in-game to open the PS5 settings menu (resolution, Frame Gen, telemetry, DualSense layout).
   - **Upgrading from `v0.1.0`:** `v0.1.1+` isolates saves per PS5 profile (`saves/user_<uid>/`). To keep an existing `v0.1.0` save, move `saves/{account.uid,save,save-tx,save-backup}` into `saves/user_<uid>/`.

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
  - **Update-only dumps (`--no-include-prompts`):** If an update-only `.nup` omits base `Font/Font*.Nin_Ounce_NVN2.bfarc.zs` archives, uncheck PlayStation prompts in the GUI or pass `--no-include-prompts`; `PS5DkbBuilder` automatically writes `pad_layout = nintendo` under `[input]` in `dkb.ini` so Switch A/B/X/Y glyphs match physical button positions (also changeable live in **`Options + Create` → Controls**).

- **Dynamic PS5 Storage Root (`/data`, `/mnt/ext1`, `/mnt/ext0`, `/mnt/usb0`):**
  - `PS5DkbBuilder` lets you choose or FTP-probe the target PS5 storage drive (`/data` Internal SSD, `/mnt/ext1` M.2 NVMe SSD, `/mnt/ext0` Extended USB, `/mnt/usb0` USB), writing `dkb_data_root.txt` and routing `dkb.ini`, `shader-cache/`, per-user `saves/`, `logs/`, `mesa-cache/`, and game data through `dkb_ps5_data_root()`.

---

## Documentation

| Topic | Spanish | English |
|---|---|---|
| **Credits & Licenses** | [CREDITS.md](CREDITS.md) · [LICENSE](LICENSE) · [NOTICE](NOTICE) | [CREDITS.md](CREDITS.md) · [LICENSE](LICENSE) · [NOTICE](NOTICE) |
| **Master Architecture** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | [docs/ARCHITECTURE.en.md](docs/ARCHITECTURE.en.md) |
| **Port Inventory** | [docs/PORT_INVENTORY.md](docs/PORT_INVENTORY.md) | [docs/PORT_INVENTORY.en.md](docs/PORT_INVENTORY.en.md) |

---

## Credits & Acknowledgments

Full license details and third-party attributions are in [CREDITS.md](CREDITS.md):

- **Upstream Recompilation Core:** [`Lucas-blip-png / dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp) (`v0.6.0`, `bananza` branch), **valentderah**, [GRAnimated / DKBananza](https://github.com/GRAnimated/DKBananza), [Eglantine (Eden Emulator Project)](https://git.eden-emu.dev/Franseven/PokeDinner-a-Eglantine-Fork), [Ryujinx](https://github.com/Ryujinx/Ryujinx), [MacNativeGames](https://github.com/ly05010419/MacNativeGames), [LAS Recomp](https://github.com/peiikai/LASRecomp), [nxnative](https://github.com/seedds/nxnative), [SavageWindRecomp](https://github.com/Revivedx/SavageWindRecomp), and [deko3d (devkitPro)](https://github.com/devkitPro/deko3d).
- **PS5 Toolchain, Graphics & System Stack:** [`ps5-payload-dev / sdk`](https://github.com/ps5-payload-dev/sdk), [`ps5-payload-dev / pacbrew-repo`](https://github.com/ps5-payload-dev/pacbrew-repo), [`mihawk-99 / PS5_PayloadSDK`](https://github.com/mihawk-99/PS5_PayloadSDK), [`mihawk-99 / PS5_Vulkan`](https://github.com/mihawk-99/PS5_Vulkan), [`mihawk-99 / PS5_Mesa`](https://github.com/mihawk-99/PS5_Mesa), [Mesa RADV / NAK](https://gitlab.freedesktop.org/mesa/mesa), [LLVM / Clang](https://llvm.org/), [`ShadowMountPlus / UFS2Tool`](tools/ufs2tool/LICENSE), and [`saawant12 / orbit-play-ps5`](https://github.com/saawant12/orbit-play-ps5).
- **Upscaling, Media & Packaging:** [AMD FidelityFX FSR 3.1](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK), [FFmpeg](https://ffmpeg.org/), [dav1d](https://code.videolan.org/videolan/dav1d), [libopus](https://opus-codec.org/), [Zstandard](https://github.com/facebook/zstd), [libvpx](https://chromium.googlesource.com/webm/libvpx), [SciresM / hactool](https://github.com/SciresM/hactool), [fab918 / nxformat](https://github.com/fab918/nxformat), [PyQt6](https://riverbankcomputing.com/software/pyqt/), [Pillow](https://python-pillow.org/), and [Switchbrew](https://switchbrew.org/).
- **License & Attribution:** The PS5 platform layer, overlay UI, Builder GUI, and packaging scripts are distributed under **[GNU GPL v3.0 or later](LICENSE)** with **GPLv3 Section 7(b) Author Attribution** ([NOTICE](NOTICE)): the brief PS5 startup boot toast (`PS5 PORT // GITHUB.COM/CLOUDINY`), in-game PS5 menu credit (`github.com/Cloudiny`), and Builder repository attribution are designated as *Appropriate Legal Notices* and must be preserved in redistributed or modified builds. Independent, non-commercial fan project — not affiliated with, authorized by, or endorsed by Nintendo or Sony Interactive Entertainment.
