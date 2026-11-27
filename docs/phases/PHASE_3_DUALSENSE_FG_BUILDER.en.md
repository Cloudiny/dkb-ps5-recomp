> 🌐 **Language / Idioma:** **English** | [Español](PHASE_3_DUALSENSE_FG_BUILDER.md)

# Phase 3 — DualSense, Audio/Video, Frame Generation Bridge & `PS5DkbBuilder`

- **Checkpoint Tag:** `phase-3-verified`
- **Related Docs:** [ARCHITECTURE.en.md](../ARCHITECTURE.en.md) · [Prev: Phase 2](PHASE_2_SHADERS_RADV_FRAME.en.md) · [Next: Phase 4](PHASE_4_PRODUCTION_PACKAGING.en.md)

## Summary & Verified Outcomes

Phase 3 completed full interactive PS5 console peripherals, the full Vulkan runtime build (`127` translation units), and the bilingual `PS5DkbBuilder` CLI/GUI package:

- **DualSense & SDL3 Shim (`ps5/dkb_input_ps5.c`, `ps5/dkb_sdl_shim.c`):** 1P/2P DualSense input, SixAxis gyro/accelerometer, timed rumble expiry, and clean hotplug filtering.
- **Audio & VP9 Video (`ps5/dkb_audio_ps5.c`, `ps5/dkb_video_ps5.c`):** `libSceAudioOut` (`240↔256` frame resampling ring) and FFmpeg VP9 software decoding (`960x540 NV12`).
- **Frame Generation & Watchdog (`ps5/dkb_fg_bridge.c`):** FSR 3.1 / HUD-less FG telemetry, DMEM/FMEM floor monitoring (`floor_ok`), and graceful remote shutdown.
- **Builder Package (`builder/`):** Bilingual ES/EN CLI + PyQt6 GUI + procedural artwork generator + save-safe passive FTP deployer.

For the full Spanish implementation details, see [PHASE_3_DUALSENSE_FG_BUILDER.md](PHASE_3_DUALSENSE_FG_BUILDER.md).
