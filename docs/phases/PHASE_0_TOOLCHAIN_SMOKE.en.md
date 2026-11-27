> 🌐 **Language / Idioma:** **English** | [Español](PHASE_0_TOOLCHAIN_SMOKE.md)

# Phase 0 — PS5 Toolchain & Hardware Smoke Test (`smoke/dkb_ps5_smoke.c`)

- **Checkpoint Tag:** `phase-0-verified`
- **Related Docs:** [ARCHITECTURE.en.md](../ARCHITECTURE.en.md) · [Next: Phase 1](PHASE_1_PLATFORM_HEADLESS.en.md)

## Summary & Verified Outcomes

Phase 0 validated the end-to-end PlayStation 5 Fat/Slim cross-compilation toolchain (`x86_64-sie-ps5`, `clang 23.1.5`, `-march=znver2`, `ld.lld`, `ps5-native-tool`) and captured real hardware Vulkan & memory capabilities via `smoke/dkb_ps5_smoke.c` (zero game code or copyrighted assets):

- **Captured Vulkan Caps (`docs/ps5_vk_caps.json`):** `PlayStation 5 GPU (RADV NAVI21)`, Vulkan `1.4.354`, `VK_EXT_external_memory_host` verified as `UMA_ZERO_COPY_OK` (`shadow_on = 0`, alignment `16384` B), `f64=1, sbuf=0, sg=64,32,32,64, gather=8`.
- **Memory Profile (`attribute3 = 0x140040`):** `12,016 MiB` DMEM + `720 MiB` FMEM (`696 MiB` free at idle), `has_swap = 0`.
- **Signed FSELF & Safe FTP Deploy:** `ps5-native-tool self --inspect` → `integrity: valid`, `0` unresolved `U` imports; `scripts/deploy_ftp.py` verified safe (never modifies `/data/dkb-ps5/saves/`).

For the full Spanish step-by-step log and checklists, see [PHASE_0_TOOLCHAIN_SMOKE.md](PHASE_0_TOOLCHAIN_SMOKE.md).
