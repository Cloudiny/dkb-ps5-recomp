# `dkb-ps5-recomp`

[![License: GPL-3.0-or-later](https://img.shields.io/badge/License-GPL--3.0--or--later-blue.svg)](LICENSE)
[![Target: PlayStation 5 (RADV NAVI21)](https://img.shields.io/badge/Target-PS5%20Fat%2FSlim%20(RADV%20NAVI21)-00439C.svg)](docs/ARCHITECTURE.en.md)
[![1080p: 54.4-57.9 FPS](https://img.shields.io/badge/1080p%203D-54.4--57.9%20FPS-22c55e.svg)](docs/phases/PHASE_5_LIVE_CONSOLE_BRINGUP.md)
[![1440p: 50.5-56.0 FPS](https://img.shields.io/badge/1440p%203D-50.5--56.0%20FPS-f59e0b.svg)](docs/phases/PHASE_5_LIVE_CONSOLE_BRINGUP.md)

> **ES:** Port nativo para PlayStation 5 (Fat/Slim) de la recompilación estática de *Donkey Kong Bananza* basada en [`dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp) (`v0.5.2`, rama `bananza`, commit `06a12b7`). Verificado en hardware PS5 real a **1080p (`54.4–57.9 FPS`)** y **1440p (`50.5–56.0 FPS`)** con `0` shader misses offline y partidas guardadas independientes por usuario PS5.  
> **EN:** Native PlayStation 5 (Fat/Slim) port of the static *Donkey Kong Bananza* recompilation based on [`dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp) (`v0.5.2`, `bananza` branch, commit `06a12b7`). Verified on real PS5 hardware at **1080p (`54.4–57.9 FPS`)** and **1440p (`50.5–56.0 FPS`)** with `0` offline shader misses and per-user PS5 save isolation.

---

## Metadatos del Proyecto / Project Metadata

| Campo / Field | Valor / Value |
|---|---|
| **Title ID** | `PPSA99200` |
| **Target ABI / Toolchain** | `x86_64-sie-ps5` (`clang 23.1.5`, `-march=znver2`, `ld.lld`, `third_party/ps5-sdk/`) |
| **Memory Profile (`attribute3`)** | `attribute3 = 0x140040` — `12,016 MiB` DMEM + `720 MiB` FMEM (`has_swap = 0`, `DKB_PS5_MEM_FLOOR_MB = 220`, `DKB_SHADOW=0` zero-copy UMA) |
| **Graphics Stack** | Mesa RADV `NAVI21` static (`libvulkan_radeon.ps5.a`), Vulkan 1.4, AMD FSR 3.1 (`1280x720→1920x1080` & `1707x960→2560x1440`) |
| **Per-User Saves** | Isolated automatically per PS5 profile via `sceUserServiceGetInitialUser()` → `/data/dkb-ps5/saves/user_<uid_hex>/` |
| **License / Licencia** | **`GPL-3.0-or-later`** — see [LICENSE](LICENSE) & [CREDITS.md](CREDITS.md) |

---

## Aviso Legal / Legal Notice

- **ES:** Este repositorio contiene únicamente código fuente de adaptación, scripts de compilación y documentación técnica bajo licencia **`GPL-3.0-or-later`**. **Cero archivos del juego, volcados, claves criptográficas, binarios `eboot.bin` ni portadas/logos de terceros** forman parte del repositorio ni de los releases AppImage. El usuario debe aportar su propio volcado legítimo.
- **EN:** This repository contains only adaptation source code, build tooling, and technical documentation licensed under **`GPL-3.0-or-later`**. **Zero copyrighted game files, dumps, decryption keys, `eboot.bin` binaries, or third-party artwork** are included in this repository or its AppImage releases. Users must supply their own legitimate game dump.

---

## Arquitectura en 3 Capas / 3-Layer Architecture

`dkb-ps5-recomp` conserva intacto el núcleo de recompilación de `dkb-pc-recomp` y aísla toda la adaptación de PS5 en `ps5/` y la pila RADV `NAVI21` / preserves upstream `dkb-pc-recomp` unmodified and isolates all PS5 adaptation inside `ps5/`:

1. **Capa 1 / Layer 1 — Upstream Runtime (`dkb-pc-recomp v0.5.2 @ 06a12b7`):** Core (`kernel.c`, `memory.c`, `fs_host.c`, `romfs.c`), NVN2/Vulkan lowering & execution (`nvn2_lower.cpp`, `gfx_shader.c`, `vk_device.c`, `vk_memory.c`, `vk_exec*.c`), and upscaling/media (`vk_fsr3*.c`, `vk_fsr4.c`, `audio_mixer.c`, `input.c`, `ov_movie.c`).
2. **Capa 2 / Layer 2 — PS5 Native Adapter (`ps5/`):** Platform, per-user saves & demand-commit DMEM (`dkb_platform_ps5.c`, `dkb_mem_ps5.c`), Vulkan dispatch & direct HDMI display (`dkb_vk_dispatch.c`, `dkb_display_ps5.c`), DualSense 1P/2P + audio shims (`dkb_sdl_shim.c`, `dkb_input_ps5.c`, `dkb_audio_ps5.c`), VP9 video (`dkb_video_ps5.c`), and linker script (`ps5-dkb.ld`).
3. **Capa 3 / Layer 3 — RADV `NAVI21` Stack & Offline Cache:** `libvulkan_radeon.ps5.a`, RDNA 2 safety defaults (`dkb_radv_fixes.h`, `DKB_SHADOW=0`), Frame Gen & swapchain capture watchdog (`dkb_fg_bridge.c`), and pre-translated shader cache (`/data/dkb-ps5/shader-cache/`).

---

## Estado por Fases / Phase Status

| Fase / Phase | Alcance / Scope | Estado / Tag | Artefactos y Resultados Verificados / Verified Artifacts & Results |
|---|---|---|---|
| **Fase 0 / Phase 0** | PS5 Toolchain + `smoke/dkb_ps5_smoke.c` | `phase-0-verified` | `docs/ps5_vk_caps.json` (`UMA_ZERO_COPY_OK`, `shadow_on = 0`) |
| **Fase 1 / Phase 1** | PS5 Platform + DMEM/FMEM + headless `nnMain` | `phase-1-verified` | `build/libdkbrt_headless_ps5.a`, `out/PPSA99200-headless/eboot.bin` |
| **Fase 2 / Phase 2** | RADV `NAVI21` Shaders, `VK_KHR_display`, `dkb.ini`, ASTC→BC1/BC3, FSR 3.1 | `phase-2-verified` | `effective_ps5_xlate_id`, `dkb_vk_dispatch.c`, `dkb_display_ps5.c` |
| **Fase 3 / Phase 3** | DualSense 1P/2P + SixAxis, Audio `240↔256`, VP9, FG/FSR4, `PS5DkbBuilder` | `phase-3-verified` | `127` TUs, `eboot.bin` (`integrity: valid`, `0` unresolved `U`), `builder/` |
| **Fase 4 / Phase 4** | NativeAOT `dkb_xlate`, PS prompts, Linux x86_64 AppImage | `phase-4-verified` | `build/xlate/dkb_xlate`, `PS5DkbBuilder-v0.1.0-linux-x64.AppImage` |
| **Fase 5 / Phase 5** | Live PS5 3D Bring-Up (1080p & 1440p), UMA Zero-Copy, 0-Miss Offline Shaders, Obsidian & Gold GUI (Folder/File + Custom Artwork) | `phase-5-live-3d-verified` / `v0.1.0` | **1080p:** `54.4–57.9 FPS` (`6,031 MiB` DMEM free) · **1440p:** `50.5–56.0 FPS` (`GPU busy 5.38 ms`, `0.00 ms` waits, `5,726 MiB` DMEM free) · **`0` offline shader misses** · `112` tests passing |

---

## `PS5DkbBuilder` — Uso Rápido / Quickstart

1. **Verificar higiene y suite completa / Run hygiene & full test suite:**
   ```bash
   python3 -m pytest -q
   ```
2. **Construir y ejecutar el AppImage (soporta Carpeta O Archivo `.nup`/`.nx`/`.xci`/`.nsp`/`.zip`/`.7z`/`.tar*`) / Build & run AppImage (supports Folder OR File):**
   ```bash
   python3 scripts/make_appimage.py
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --gui --lang es
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --check --lang en
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --build --game-file /path/to/game.nup --res 1920x1080 --hz 60 --include-prompts
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --deploy-ftp <PS5_IP> --port 2121 --dry-run
   ```
3. **Uso directo desde Python / Direct Python CLI & GUI:**
   ```bash
   python3 -m builder.gui --lang es
   python3 -m builder.cli --build --game-dir /path/to/dump_or_archive --cover-image /path/to/cover.jpg --logo-image /path/to/logo.png
   python3 -m builder.cli --deploy-ftp <PS5_IP> --port 2121 --include-prompts
   ```

---

## Generación de Cuadros 2x (AMD FSR 3.1) en PS5 / PS5 Frame Generation 2x Design

- **ES — ¿Por qué PS5 necesita un modo especial sobre FIFO?**
  - El subsistema de pantalla directo de PS5 (`wsi_common_videoout` vía `VK_KHR_display`) **solo expone `VK_PRESENT_MODE_FIFO_KHR`** (VSync por hardware); no existe `MAILBOX` ni `IMMEDIATE` en PS5.
  - Aunque **AMD FSR 3.1 Frame Interpolation (`vk_fsr3fi.c`)** ya detecta y corre sobre RADV NAVI21 (copiando la escena limpia sin HUD con vectores de movimiento y profundidad), el runtime PC upstream (`dkb-pc-recomp/runtime/vk_framegen.c`) bloquea toda generación cuando el modo activo es `fifo` para evitar dividir a la mitad juegos limitados a 60 Hz en monitor de 60 Hz.
  - En **Donkey Kong Bananza**, los ~46–56 FPS reales en PS5 están acotados por CPU (por lo que bajar de 1440p a 1080p casi no sube FPS reales). Aplicando la misma arquitectura FIFO + *swapchain* extendido verificada en consolas:
    1. `scripts/build_runtime_ps5.py` (`stage_ps5_branded_source()`) aplica overrides limpios en *stage* sobre copias temporales de `vk_framegen.c` (habilitando el multiplicador `2x` con AMD FSR 3.1 sobre `fifo`, protegido por `fg_pace_over_refresh`) y `vk_present.c` (+1 imagen en el *swapchain* cuando `DKB_FRAME_GEN != off` para presentar el cuadro interpolado + el cuadro real sin bloqueos). El repositorio upstream `dkb-pc-recomp` permanece 100% sin modificar.
    2. **`60 Hz` (`fps_limit = 30`):** Fija el juego a `30 FPS` reales (`33.3 ms`) e intercala 1 cuadro FSR 3.1 por cada par (`2 × 16.67 ms`) → **60 FPS mostrados** suaves.
    3. **`120 Hz` (`119.88 Hz` HDMI, `dkb_display_ps5.c`):** Si el televisor soporta 120 Hz (`8.34 ms` por VBlank), `2` *flips* FIFO consumen `16.68 ms`, permitiendo interpolar `~46–56 FPS` reales a **`~92–112 FPS` mostrados** (hasta `60 → 120 FPS`).
- **EN — Why PS5 uses FIFO + Extra Swapchain Headroom for 2x Frame Generation:**
  - PS5's direct HDMI backend (`wsi_common_videoout` via `VK_KHR_display`) **only exposes `VK_PRESENT_MODE_FIFO_KHR`** (no `MAILBOX` or `IMMEDIATE`).
  - Upstream `dkb-pc-recomp/runtime/vk_framegen.c` disables Frame Generation whenever `pmode == "fifo"`, even though `vk_fsr3fi.c` (AMD FSR 3.1 interpolation with HUDless scene capture) already works on RADV NAVI21.
  - Because DKB's ~46–56 real FPS on PS5 are CPU-bound (`1080p` vs `1440p` shares the same CPU ceiling), **`scripts/build_runtime_ps5.py`** stages PS5-specific overrides at build time (leaving `dkb-pc-recomp` untouched):
    1. Unlocks `2x` (`mode == 2`, AMD FSR 3.1) over `fifo`, still guarded by `fg_pace_over_refresh(S.interval, hz)`.
    2. Allocates `+1` swapchain image (`caps.minImageCount + 2`) in staged `vk_present.c` while `DKB_FRAME_GEN != off`, preventing acquire stalls between interpolated and real FIFO flips over hardware VSync.
    3. Updates `ps5/dkb_display_ps5.c` to prefer `119.88 Hz` HDMI when `DKB_FRAME_GEN=2x` is active without a `30 FPS` lock, yielding either **`30 real → 60 shown FPS` @ 60 Hz** or **up to `60 → 120 shown FPS` @ 120 Hz**.

- **Disposición de Botones / Prompt Layout (`PS5DkbBuilder`):**
  - **`western` (`Estándar PS5`):** **`✕` Confirmar / `○` Cancelar**, con iconos PlayStation en `Font/Font*.bfarc.zs`.
  - **`nintendo` (`Estilo Nintendo`):** **`○` Confirmar / `✕` Cancelar**, manteniendo la posición original `A`/`B` con iconos DualSense `○`/`✕`.

- **Selector de Almacenamiento PS5 / Dynamic Storage Root (`/data`, `/mnt/ext1`, `/mnt/ext0`, `/mnt/usb0`):**
  - **ES:** `PS5DkbBuilder` permite elegir la unidad destino (o detectarla vía FTP con **Detectar en PS5...**), escribiendo `/app0/dkb_data_root.txt` junto a `eboot.bin` y ajustando `dkb.ini`, `shader-cache/`, `saves/`, `logs/`, `mesa-cache/` y datos del juego en `<storage>/dkb-ps5/` y `<storage>/homebrew/PPSA99200/`.
  - **EN:** `PS5DkbBuilder` lets you choose or FTP-probe the target PS5 storage drive (`/data` Internal SSD, `/mnt/ext1` M.2 NVMe SSD, `/mnt/ext0` Extended USB, `/mnt/usb0` USB), writing `/app0/dkb_data_root.txt` alongside `eboot.bin` and routing `dkb.ini`, `shader-cache/`, per-user `saves/`, `logs/`, `mesa-cache/`, and game data through `dkb_ps5_data_root()`.

---

## Documentación Bilingüe / Bilingual Documentation (`ES` & `EN`)

| Tema / Topic | Español | English |
|---|---|---|
| **Créditos y Licencias / Credits & Licenses** | [CREDITS.md](CREDITS.md) · [LICENSE](LICENSE) | [CREDITS.md](CREDITS.md) · [LICENSE](LICENSE) |
| **Arquitectura Maestra / Master Architecture** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | [docs/ARCHITECTURE.en.md](docs/ARCHITECTURE.en.md) |
| **Inventario del Port / Port Inventory** | [docs/PORT_INVENTORY.md](docs/PORT_INVENTORY.md) | [docs/PORT_INVENTORY.en.md](docs/PORT_INVENTORY.en.md) |
| **Regla de Oro Autonoma Switch→PS5 / Golden Rule Playbook** | [PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.es.md](docs/PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.es.md) | [PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.md](docs/PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.md) |
| **Fase 0 / Phase 0 — Toolchain & Hardware Smoke** | [PHASE_0_TOOLCHAIN_SMOKE.md](docs/phases/PHASE_0_TOOLCHAIN_SMOKE.md) | [PHASE_0_TOOLCHAIN_SMOKE.en.md](docs/phases/PHASE_0_TOOLCHAIN_SMOKE.en.md) |
| **Fase 1 / Phase 1 — Platform, Memory & Headless** | [PHASE_1_PLATFORM_HEADLESS.md](docs/phases/PHASE_1_PLATFORM_HEADLESS.md) | [PHASE_1_PLATFORM_HEADLESS.en.md](docs/phases/PHASE_1_PLATFORM_HEADLESS.en.md) |
| **Fase 2 / Phase 2 — Shaders & RADV Frame** | [PHASE_2_SHADERS_RADV_FRAME.md](docs/phases/PHASE_2_SHADERS_RADV_FRAME.md) | [PHASE_2_SHADERS_RADV_FRAME.en.md](docs/phases/PHASE_2_SHADERS_RADV_FRAME.en.md) |
| **Fase 3 / Phase 3 — DualSense, Audio/Video, FG & Builder** | [PHASE_3_DUALSENSE_FG_BUILDER.md](docs/phases/PHASE_3_DUALSENSE_FG_BUILDER.md) | [PHASE_3_DUALSENSE_FG_BUILDER.en.md](docs/phases/PHASE_3_DUALSENSE_FG_BUILDER.en.md) |
| **Fase 4 / Phase 4 — Production AppImage & Packaging** | [PHASE_4_PRODUCTION_PACKAGING.md](docs/phases/PHASE_4_PRODUCTION_PACKAGING.md) | [PHASE_4_PRODUCTION_PACKAGING.en.md](docs/phases/PHASE_4_PRODUCTION_PACKAGING.en.md) |
| **Fase 5 / Phase 5 — Live PS5 1080p/1440p Bring-Up** | [PHASE_5_LIVE_CONSOLE_BRINGUP.es.md](docs/phases/PHASE_5_LIVE_CONSOLE_BRINGUP.es.md) | [PHASE_5_LIVE_CONSOLE_BRINGUP.md](docs/phases/PHASE_5_LIVE_CONSOLE_BRINGUP.md) |

---

## Créditos y Licencia / Credits & License

- **Upstream Core:** Built on [`dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp) by **Lucas-blip-png** and contributors, [GRAnimated/DKBananza](https://github.com/GRAnimated/DKBananza), [Eglantine (Eden Emulator Project)](https://git.eden-emu.dev/Franseven/PokeDinner-a-Eglantine-Fork), [Ryujinx](https://github.com/Ryujinx/Ryujinx), [Mesa RADV / NAK](https://gitlab.freedesktop.org/mesa/mesa), [AMD FidelityFX FSR 3.1](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK), [FFmpeg / libvpx](https://ffmpeg.org/), [SciresM/hactool](https://github.com/SciresM/hactool), the **PS5 Homebrew / OpenOrbis** community, and [`orbit-play-ps5`](https://github.com/saawant12/orbit-play-ps5). See [CREDITS.md](CREDITS.md) for the complete table.
- **License:** Distributed under **[GNU GPL v3.0 or later](LICENSE)**. Independent, non-commercial fan project — not affiliated with Nintendo or Sony Interactive Entertainment.
