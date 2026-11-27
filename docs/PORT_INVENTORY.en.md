> 🌐 **Language / Idioma:** **English** | [Español](PORT_INVENTORY.md)

# Empirical Port Inventory: `dkb-pc-recomp` → PS5 (`PPSA99200`)

- **Upstream Reference:** `dkb-pc-recomp` (`v0.5.2`, `bananza` branch, `06a12b7`)
- **Static RADV Archive:** `third_party/ps5-sdk/kit/lib/libvulkan_radeon.ps5.a`
- **`vk_icdGetInstanceProcAddr` Exported:** `True`
- **Machine-Readable Inventory:** [docs/port_inventory.json](port_inventory.json) · **Locked Vulkan Caps:** [docs/ps5_vk_caps.json](ps5_vk_caps.json)

---

## Key Verified Capabilities (PS5 Fat/Slim — RADV `NAVI21`)

| Subsystem | Verified Status | Notes |
|---|---|---|
| **CPU / ABI** | Verified (`x86_64-sie-ps5`, `-march=znver2`) | 100% static LLVM/Clang 23.1.5 compilation (`0` unresolved `U` symbols) |
| **Memory (DMEM / FMEM)** | Verified (`12,016 MiB` DMEM / `720 MiB` FMEM) | `VK_EXT_external_memory_host` `UMA_ZERO_COPY_OK` (`DKB_SHADOW=0`) |
| **Vulkan / RADV** | Verified (Vulkan `1.4.354`) | `VK_KHR_display` (`1920x1080` & `2560x1440 @ 60Hz`), `f64=1, sbuf=0, sg=64,32,32,64, gather=8` |
| **Upscaler** | Verified (AMD FSR 3.1 compute) | `1280x720→1920x1080` (`54.4–57.9 FPS`) and `1707x960→2560x1440` (`50.5–56.0 FPS`, `GPU busy 5.38 ms`) |
| **Audio / Input / Video** | Verified on live PS5 | DualSense 1P/2P + SixAxis + rumble, `libSceAudioOut` (`240↔256`), FFmpeg VP9 (`960x540 NV12`) |
| **Per-User Saves** | Verified on live PS5 | `sceUserServiceGetInitialUser()` → `/data/dkb-ps5/saves/user_<uid_hex>/` |

For the complete Spanish translation-unit audit table, see [docs/PORT_INVENTORY.md](PORT_INVENTORY.md).
