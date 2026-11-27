# `dkb-ps5-recomp`

> **ES:** Port nativo para PlayStation 5 (Fat/Slim) de la recompilación estática de *Donkey Kong Bananza* basada en `dkb-pc-recomp` (`v0.5.2`, rama `bananza`, commit `06a12b7`).  
> **EN:** Native PlayStation 5 (Fat/Slim) port of the static *Donkey Kong Bananza* recompilation based on `dkb-pc-recomp` (`v0.5.2`, `bananza` branch, commit `06a12b7`).

---

## Metadatos del Proyecto / Project Metadata

| Campo / Field | Valor / Value |
|---|---|
| **Title ID** | `PPSA99200` |
| **Target ABI / Toolchain** | `x86_64-sie-ps5` (`clang 23.1.5`, `-march=znver2`, `ld.lld`, `third_party/ps5-sdk/`) |
| **Memory Profile (`attribute3`)** | `attribute3 = 0x140040` — `12,016 MiB` DMEM + `720 MiB` FMEM (`has_swap = 0`, `DKB_PS5_MEM_FLOOR_MB = 220`) |
| **Graphics Stack** | Mesa RADV `NAVI21` static (`libvulkan_radeon.ps5.a`) |
| **License** | `GPL-3.0-or-later` (see [LICENSE](LICENSE)) |

---

## Aviso Legal / Legal Notice

- **ES:** Este repositorio contiene únicamente código fuente de adaptación, scripts de compilación y documentación técnica bajo licencia `GPL-3.0-or-later`. **Cero archivos del juego, volcados, activos con copyright o claves criptográficas** forman parte del repositorio ni se redistribuyen aquí. El usuario debe aportar su propio volcado legítimo en consola en `/data/dkb-ps5/game/`.
- **EN:** This repository contains only adaptation source code, build tooling, and technical documentation licensed under `GPL-3.0-or-later`. **Zero copyrighted game files, assets, dumps, or decryption keys** are included or redistributed here. Users must supply their own legitimate dump on console under `/data/dkb-ps5/game/`.

---

## Arquitectura en 3 Capas / 3-Layer Architecture

`dkb-ps5-recomp` conserva intacto el núcleo de recompilación de `dkb-pc-recomp` y aísla toda la adaptación de PS5 en `ps5/` y la pila RADV `NAVI21`:

1. **Capa 1 — Runtime Upstream (`dkb-pc-recomp v0.5.2 @ 06a12b7`):** Núcleo (`kernel.c`, `memory.c`, `fs_host.c`, `romfs.c`), traducción/ejecución gráfica (`nvn2_lower.cpp`, `gfx_shader.c`, `vk_device.c`, `vk_memory.c`, `vk_exec*.c`) y subsistemas multimedia/escalado (`vk_fsr3*.c`, `vk_fsr4.c`, `audio_mixer.c`, `input.c`, `ov_movie.c`).
2. **Capa 2 — Adaptador Nativo PS5 (`ps5/`):** Plataforma y memoria (`dkb_platform_ps5.c`, `dkb_mem_ps5.c`), despacho Vulkan y salida de vídeo (`dkb_vk_dispatch.c`, `dkb_display_ps5.c` vía `libSceVideoOut`), shims de entrada/audio (`dkb_sdl_shim.c`, `dkb_input_ps5.c`, `dkb_audio_ps5.c`), vídeo (`dkb_video_ps5.c`) y script de enlazado (`ps5-dkb.ld`).
3. **Capa 3 — Pila RADV `NAVI21` y Caché Offline:** `libvulkan_radeon.ps5.a`, mitigaciones RDNA 2 (`dkb_radv_fixes.h`, `vk_crumbs.c`, `vk_astc_bc1.c`), puente de Frame Generation / escalado (`dkb_fg_bridge.c`) y caché de shaders precompilados (`/data/dkb-ps5/shader-cache/shader-cache.pack`).

---

## Inicio Rápido — Fase 0 / Phase 0 Quickstart

1. **Verificar higiene de nombres y repositorio / Run naming & repository hygiene guard:**
   ```bash
   pytest tests/test_naming_hygiene.py -v
   ```
2. **Enlazar o copiar el SDK local en `third_party/ps5-sdk/` / Set up local PS5 SDK (`third_party/ps5-sdk/`):**
   ```bash
   python3 scripts/setup_ps5_sdk.py --sdk-src /path/to/ps5-sdk
   ```
3. **Auditar símbolos upstream de `dkb-pc-recomp` / Audit upstream `dkb-pc-recomp` symbols:**
   ```bash
   python3 scripts/audit_dkb_port.py
   ```
4. **Compilar el smoke binary `eboot.bin` (`smoke/dkb_ps5_smoke.c`, `PPSA99200`) / Build Phase 0 smoke binary:**
   ```bash
   python3 scripts/build_smoke_ps5.py
   ```
5. **Desplegar por FTP en PS5 para capturar `vk_caps` y `VK_EXT_external_memory_host` en `/data/dkb-ps5/logs/dkb.log` / Deploy via FTP to PS5:**
   ```bash
   python3 scripts/deploy_ftp.py --host <PS5_IP> --port 2121
   ```

---

## Documentación / Documentation

- [Arquitectura Maestra / Master Architecture](docs/ARCHITECTURE.md)
- [Fase 0 — Toolchain PS5 y Smoke Test / Phase 0 — PS5 Toolchain & Smoke Test](docs/phases/PHASE_0_TOOLCHAIN_SMOKE.md)
- [Fase 1 — Plataforma y Arranque Headless](docs/phases/PHASE_1_PLATFORM_HEADLESS.md)
- [Fase 2 — Shaders y Primer Frame RADV](docs/phases/PHASE_2_SHADERS_RADV_FRAME.md)
- [Fase 3 — DualSense, FG y Empaquetado](docs/phases/PHASE_3_DUALSENSE_FG_BUILDER.md)
