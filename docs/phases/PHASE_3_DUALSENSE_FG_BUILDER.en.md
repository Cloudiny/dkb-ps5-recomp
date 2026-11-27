> 🌐 **Language / Idioma:** **English** | [Español](PHASE_3_DUALSENSE_FG_BUILDER.md)

# Phase 3 — DualSense, Audio/Video, Advanced Frame Generation & `PS5DkbBuilder`

- **Entry Criteria:** Phase 2 passing (`phase-2-verified`) with a stable playable baseline, frametime telemetry, and free DMEM `>= 220 MiB`.
- **Related Docs:** [ARCHITECTURE.en.md](../ARCHITECTURE.en.md) · [Formal Specification](../superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md) · [Prev: Phase 2](PHASE_2_SHADERS_RADV_FRAME.en.md) · [Next: Phase 4](PHASE_4_PRODUCTION_PACKAGING.en.md)
- **Rollback Checkpoint:** `phase-3-verified`

---

## 1. Objective & Scope of Phase 3

Complete the native PS5 Fat/Slim console experience with 1P/2P DualSense input and SixAxis motion, glitch-free 48 kHz audio + Opus decoding, VP9 video playback, controlled evaluation of neural 2x/3x Frame Generation + FSR 4.1.2 Lite + HDR10 PQ, and the Linux desktop packager/deployer `PS5DkbBuilder` (AppImage + save-safe FTP).

---

## 2. DualSense 1P/2P Input, SixAxis & PlayStation Prompts (`dkb_input_ps5.c`, `dkb_sdl_shim.c`)

- **`ps5/dkb_input_ps5.c`:**
  - Implements `runtime/input_wsys.h` (`ikb_foreground`, `ikb_down`, `ikb_escape`, `ikb_captured`, `ikb_mouse_take`, `ikb_cursor_update`, `ikb_menu_closed`, plus helpers `input_key_char`, `input_flight_key`, `input_cursor_suspend`, `input_cursor_released`).
  - Polls DualSense controllers via `libScePad`:
    - **1P & 2P (`coop = 1`):** full button mapping (`SOUTH/EAST/WEST/NORTH`), analog sticks, L2/R2 analog triggers, and `PAD_TOUCHPAD`.
    - **SixAxis (6-axis IMU):** gyroscope and accelerometer delivered to `SDL_GetGamepadSensorData` (`runtime/input.c:14`).
    - **Rumble / Haptics:** translates `SDL_RumbleGamepad` into DualSense vibration motors with monotonic timed expiry (`dkb_pad_set_rumble_timed`).
    - **PlayStation Prompts:** `pad_prompts = playstation` in `/data/dkb-ps5/dkb.ini`.
- **`ps5/dkb_sdl_shim.c`:**
  - Minimal `<SDL3/SDL.h>` ABI shim routing `SDL_Init*` and Gamepad/Sensors/Rumble to `dkb_input_ps5.c` and Audio Streams to `dkb_audio_ps5.c` without touching `runtime/input.c` or `runtime/audio_mixer.c`.

---

## 3. 48 kHz Audio + Opus & VP9 Video (`dkb_audio_ps5.c`, `dkb_video_ps5.c`)

1. **`ps5/dkb_audio_ps5.c` (for `runtime/audio_mixer.c` and `audren.c`):**
   - `audio_mixer.c` outputs `48 kHz` F32 PCM (stereo / 5.1, lock-free SPSC ring `RING_FRAMES = 16384`, `OUT_MAX = 6`) via `SDL_OpenAudioDeviceStream`, `SDL_PutAudioStreamData`, `SDL_GetAudioDeviceFormat`, `SDL_ResumeAudioStreamDevice`.
   - `dkb_audio_ps5.c` opens `libSceAudioOut`/`libSceAudioOut2` (`256`-sample hardware packets) via a **`240↔256` bridge ring** with a dedicated drain thread reporting multiples of `240` (`480` frames) back to `audio_mixer.c:238-252`, preventing forced stream reopens and eliminating block-boundary pops.
   - Statically links `libopus` objects from `third_party/ps5-sdk/` for `nn::codec` Opus decoding.
2. **`ps5/dkb_video_ps5.c` (for `runtime/ov_movie.c`):**
   - `ov_movie.c` replaces all 20 mangled `movie::Decoder` symbols (`movie_symbols[MOVIE_ENTRIES]`) and converts I420→NV12 using SSE2 (`_mm_unpacklo_epi8`/`_mm_unpackhi_epi8` at lines 208–214, compatible with `-march=znver2`).
   - Static VP9 backend for `x86_64-sie-ps5` links against static `libavcodec.a` + `libdav1d.a` + `libavutil.a` from the PS5 toolchain (exposing `vpx_codec_*` ABI with double-buffered `frame`/`next_frame` and zero UAF).
   - Includes optional evaluation hook for `libSceVideodec2` hardware decoding.

---

## 4. Advanced Frame Generation & HDR10 PQ (`ps5/dkb_fg_bridge.c`)

```mermaid
flowchart TD
    IN["Rendered frame + HUDLess (vk_fsr3fi_note_picture)"] --> CHK{"NAVI21 supports descriptor_buffer + computeDerivativeGroupLinear and DMEM ok?"}
    CHK -->|"No or disabled in dkb.ini"| FSR3["Stable path: vk_fsr3.c + vk_fsr3fi.c (2x HUDLess)"]
    CHK -->|"Yes and flags enabled"| EVAL["SDK Eval: FSR 4.1.2 Lite + neural FG 2x/3x"]
    EVAL -->|"Stable without artifacts"| OUT["libSceVideoOut (SDR / HDR10 PQ)"]
    FSR3 --> OUT
```

1. **FSR 4.1.2 Lite Evaluation (`vk_fsr4.c` + `dkb_fg_bridge.c`):**
   - Removes `dlopen("amd_fidelityfx_upscaler_vk.so")` (`vk_fsr4.c:220`).
   - Statically binds the SDK FSR 4.1.2 Lite provider only if `NAVI21` exposes `VK_EXT_descriptor_buffer` and `VK_KHR_compute_shader_derivatives` (`computeDerivativeGroupLinear`), respecting the `250 – 550 MiB` DMEM budget at `1080p–1440p`.
2. **Neural FG 2x/3x Evaluation:**
   - Integrated as an opt-in backend in `dkb_fg_bridge.c` leveraging HUDLess capture (`vk_fsr3fi_note_picture` / `hudless_img[2]`) to prevent UI distortion at `2x` and `3x`.
3. **HDR10 PQ:**
   - Aligns metadata and color space between `vk_hdr.c` (`VK_EXT_hdr_metadata`) and `libSceVideoOut` inside `dkb_display_ps5.c`.
4. **Deterministic Fallback:**
   - If any A/B test exceeds DMEM budget (`< 220 MiB` free), shows HUD artifacts, or destabilizes `NAVI21`, disable via config (`upscaler = fsr3`, `frame_gen = off`, `hdr = 0`) or compile flags (`DKB_PS5_ENABLE_FSR4_LITE=0`, `DKB_PS5_ENABLE_NEURAL_FG=0`).

---

## 5. Packager & Safe Deployer: `PS5DkbBuilder` (AppImage + Save-Safe FTP)

To keep `dkb-ps5-recomp` 100% free of copyrighted assets (`GPL-3.0-or-later`), end users run `PS5DkbBuilder` (standalone Linux AppImage):

1. **External Read-Only Inputs:** accepts either an unpacked game dump folder (`base + updates/458752 + dlc/040074a01bf13001`) or a single container/archive file (`.nup`, `.nx`, `.xci`, `.nsp`, `.zip`, `.7z`, `.tar*`).
2. **Verified Offline Pre-Translation:** runs `dkb_xlate` locked to the exact PS5 `vk_caps` tuple (Phase 0) and validates/packs `shader-cache.pack` (`"TKSPACK1"`) + `dkb_xlate.id` (64 hex chars).
3. **Bundle & 4K BC7 Cover Generation:** assembles `/data/homebrew/PPSA99200/` (`eboot.bin`, `sce_sys/param.json` with `attribute3 = 0x140040`, `icon0.png`, `pic0.dds` & `pic1.dds` 4K `DX10 BC7_UNORM`) and `/data/dkb-ps5/` (`dkb.ini`, `shader-cache/`, `saves/`, `mesa-cache/`, `logs/`).
4. **Save-Safe Passive FTP Deploy:** uploads via `DELE` + `STOR` + `SITE CHMOD 777`, skipping unchanged large binaries (`> 64 KiB`) by `SIZE` (always re-uploading small/mutable files such as `dkb_xlate.id`, `dkb.ini`, `param.json`, and `manifest.tsv`), uploading `sce_sys/param.json` strictly last, and strictly blocking any write or deletion under `/data/dkb-ps5/saves/`.

---

## 6. Exit Gate

Phase 3 is complete when:
- Extended sessions (**> 60 min**) on PS5 Fat/Slim run with 1P/2P DualSense, SixAxis, and 48 kHz audio without sustained underruns or VP9 A/V desync.
- Documented A/B comparison against `phase-2-verified` (frametime, input latency, thermal/DMEM floor `>= 220 MiB`, clean HUD under FG 2x/3x or FSR 4.1.2 Lite).
- End-to-end clean deploy from `PS5DkbBuilder` AppImage via save-safe FTP to a fresh console with `0` copyrighted assets in git.

---

## 7. Checkpoint & Rollback Protocol

- **Git Tag:** `phase-3-verified`
- **Granular Runtime Rollback (`dkb.ini`):**
  - Disable HDR10 PQ → `hdr = 0`.
  - Disable advanced FG / FSR 4.1.2 Lite → `frame_gen = off`, `upscaler = fsr3`.
- **Compile-Time Rollback:** `DKB_PS5_ENABLE_FSR4_LITE=0`, `DKB_PS5_ENABLE_NEURAL_FG=0`.
- **Phase Rollback:** revert to `phase-2-verified` to restore the prior playable baseline while keeping shaders, memory, and platform intact.

---

## 8. Empirical Compile, Peripheral & `PS5DkbBuilder` Results (Phase 3)

| Artifact / Check | Empirical Result |
| --- | --- |
| **Vulkan/RADV Runtime + Peripherals (`scripts/build_runtime_ps5.py --mode vulkan`)** | **127 TUs** compiled (`build/vulkan/runtime_manifest.json`: `127 compiled`, `34 skipped`, `0 failed`), including `ps5/dkb_input_ps5.c`, `ps5/dkb_audio_ps5.c`, `ps5/dkb_video_ps5.c`, `ps5/dkb_sdl_shim.c`, and `ps5/dkb_fg_bridge.c`, **0 `/usr/include/` leaks** |
| **Static Archive `build/libdkbrt_ps5.a`** | **10,366,096 bytes (9.89 MiB)**, **0 unresolved `U` symbols** outside `exported.txt`; strong symbols (`SDL_*`, `vpx_codec_*`, `dkb_pad_poll`, `dkb_pad_set_rumble_timed`, `dkb_watchdog_start`, `dkb_fg_bridge_note_frame`) linked in `link_check.elf` |
| **Full Phase 3 FSELF (`out/PPSA99200-vulkan/eboot.bin`)** | **235,116,701 bytes (224.22 MiB)** · SHA-256 `fe4299472a21ae50733ab39ccd907dbc98262dda8aae532e0a36c39c65b67413` · `ps5-native-tool self --inspect`: `segments: 12`, `digest: fcc2a115f85f4bb45bbca662d487c265295801e0bc1e9dc0a97b5307ff444cfb`, **`integrity: valid`**, **0 unresolved `U` symbols** |
| **DualSense 1P/2P + SixAxis (`ps5/dkb_input_ps5.c`)** | `_Static_assert` verified on `DkbPs5PadData` (`sizeof == 120`, `orientation @ 0x0C`, `acceleration @ 0x1C`, `angular_velocity @ 0x28`, `touch_data @ 0x34`, `connected @ 0x4C`, `timestamp_us @ 0x50`) + `dkb_pad_set_rumble_timed` with monotonic `duration_ms` expiry and full mapping in `ps5/dkb_sdl_shim.c` |
| **Audio `libSceAudioOut` `240↔256` Ring (`ps5/dkb_audio_ps5.c`)** | Bit-exact host test passed (`push=240 iters=50 total=12000 grains=46 rem=224` and `push=480 iters=50 total=24000 grains=93 rem=192` + PCM F32→S16 clamping with NaN guard and `_Alignas(64)`) |
| **VP9 Video (`ps5/dkb_video_ps5.c`)** | Static decoder linked against `libavcodec.a` + `libdav1d.a` + `libavutil.a` (`third_party/ps5-sdk/kit/lib/`), double-buffered `frame`/`next_frame` with zero UAF in `vpx_codec_get_frame` + `AVPacket`/`AVFrame` ABI `_Static_assert`s |
| **FG/FSR4 Bridge + Watchdog (`ps5/dkb_fg_bridge.c`)** | Deterministic selection (`DKB_PS5_FG_FSR3_HUDLESS`, `DKB_PS5_ENABLE_FSR4_LITE`, `DKB_PS5_ENABLE_NEURAL_FG`) and watchdog hooked into `wsys_open()` (`dkb_watchdog_start`) and `vkQueuePresentKHR` (`dkb_fg_bridge_note_frame`) |
| **PlayStation Prompts (`scripts/gen_ps_prompts.py`)** | Generated **5 font archives** (`Font.Nin_Ounce_NVN2.bfarc.zs`, `Font_CNzh`, `Font_KRko`, `Font_THth`, `Font_TWzh`) + `manifest.tsv` under `build/romfs-patches-ps/` (`build/romfs-patches-ps-nintendo/` for Nintendo layout, aligned with `romfs.c:500-525`) |
| **`PS5DkbBuilder` (`builder/`)** | Complete bilingual ES/EN package (`builder/__init__.py`, `artwork.py`, `bc7_dds.py` 4K `DX10 BC7_UNORM` covers, `game_source.py` folder/file resolver, `ftp_deploy.py` confined to `/data/homebrew/PPSA99200` and `/data/dkb-ps5` with strict protection of `/data/dkb-ps5/saves/`, `cli.py`, and Obsidian & Gold `gui.py`) |
| **Test Suite (`pytest -v`)** | **91 passed, 0 failed, 0 skipped** at Phase 3 completion (expanded to **112+ passed** in Phase 5, zero legacy tokens, 0 edits to `dkb-pc-recomp`) |
