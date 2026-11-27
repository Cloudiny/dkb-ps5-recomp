> 🌐 **Language / Idioma:** **English** | [Español](PHASE_4_PRODUCTION_PACKAGING.md)

# Phase 4 — Production Packaging (`PS5DkbBuilder` AppImage), NativeAOT `dkb_xlate` & PS Prompts

- **Checkpoint Tag:** `phase-4-verified`
- **Related Docs:** [ARCHITECTURE.en.md](../ARCHITECTURE.en.md) · [Prev: Phase 3](PHASE_3_DUALSENSE_FG_BUILDER.en.md) · [Next: Phase 5](PHASE_5_LIVE_CONSOLE_BRINGUP.md)

## Summary & Verified Outcomes

Phase 4 built the host-side shader translator, PlayStation button prompt generator, and compact Linux x86_64 AppImage with strict copyright/hygiene enforcement:

- **Host NativeAOT `dkb_xlate`:** Built with `.NET 10` (`3.39 MiB`) locked to PS5 `vk_caps` for offline `shader-cache.pack` pre-translation.
- **PlayStation Button Prompts (`scripts/gen_ps_prompts.py`):** Generates Western (`✕` confirm) and Nintendo (`○` confirm) DualSense button icon overlays (`romfs-patches-ps/`).
- **Game-Free Linux AppImage (`scripts/make_appimage.py`):** Compact `~7 MiB` `PS5DkbBuilder-v0.1.0-linux-x64.AppImage` with automated hygiene checks rejecting any game files, decryption keys, `eboot.bin`, or legacy tokens.

For the full Spanish packaging guide, see [PHASE_4_PRODUCTION_PACKAGING.md](PHASE_4_PRODUCTION_PACKAGING.md).
