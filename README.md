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

## Estado por Fases / Phase Status

| Fase / Phase | Alcance / Scope | Estado / Status | Artefactos Verificados / Verified Artifacts |
|---|---|---|---|
| **Fase 0 / Phase 0** | Toolchain PS5 + `smoke/dkb_ps5_smoke.c` | `phase-0-verified` | `docs/ps5_vk_caps.json` (`UMA_ZERO_COPY_OK`, `shadow_on = 0`) |
| **Fase 1 / Phase 1** | Plataforma PS5 + memoria DMEM/FMEM + arranque headless | `phase-1-verified` | `build/libdkbrt_headless_ps5.a`, `out/PPSA99200-headless/eboot.bin` |
| **Fase 2 / Phase 2** | Shaders RADV `NAVI21`, `VK_KHR_display`, `dkb.ini`, ASTC→BC1/BC3, FSR 3.1 | `phase-2-verified` | `effective_ps5_xlate_id`, `dkb_vk_dispatch.c`, `dkb_display_ps5.c` |
| **Fase 3 / Phase 3** | DualSense 1P/2P + SixAxis, Audio `240↔256`, VP9, FG/FSR4, `PS5DkbBuilder` | `phase-3-verified` | `127` TUs (`build/libdkbrt_ps5.a` `9.89 MiB`), `out/PPSA99200-vulkan/eboot.bin` (`224.22 MiB`, `integrity: valid`, `0` unresolved `U`), `builder/` |
| **Fase 4 / Phase 4** | Traductor NativeAOT `dkb_xlate`, prompts PS, AppImage Linux x86_64 | `phase-4-verified` | `build/xlate/dkb_xlate` (`3.39 MiB`, `.NET 10.0.114`), `out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage` (`6.99 MiB`, `0` game files) |

---

## `PS5DkbBuilder` — Uso Rápido / Quickstart (Fases 0–4)

1. **Verificar higiene de nombres y suite completa / Run naming hygiene & full test suite:**
   ```bash
   pytest -v
   ```
2. **Construir y verificar el AppImage compacto en Linux / Build & verify compact Linux AppImage (`~7 MiB`):**
   > **ES:** El AppImage compacto (`~7 MiB`, sin archivos del juego) utiliza el `python3` del sistema anfitrión (solo biblioteca estándar para la CLI; `PyQt6` del sistema para la GUI). En modo AppImage, las rutas mutables por defecto (`--title-dir`, `--prompts-dir`, `--shaders-dir`) se anclan al directorio de trabajo actual (`$PWD`) en lugar del montaje de solo lectura, y `--build` requiere `DKB_PS5_SDK_SRC` y `DKB_UPSTREAM_SRC` apuntando al SDK de PS5 y a `dkb-pc-recomp` (añade `--appimage-extract-and-run` si FUSE no está disponible):
   >
   > **EN:** The compact `~7 MiB` game-free AppImage uses the host `python3` interpreter (stdlib-only for CLI; host `PyQt6` for GUI). In AppImage mode, mutable default paths (`--title-dir`, `--prompts-dir`, `--shaders-dir`) anchor to the current working directory (`$PWD`) instead of the read-only mount, and `--build` uses external `DKB_PS5_SDK_SRC` and `DKB_UPSTREAM_SRC` (add `--appimage-extract-and-run` when FUSE is unavailable):
   ```bash
   python3 scripts/make_appimage.py
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --check --lang en
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --show-layout
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --gui --lang es
   DKB_PS5_SDK_SRC=/path/to/ps5-sdk DKB_UPSTREAM_SRC=/path/to/dkb-pc-recomp \
     ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --build --game-dir /path/to/dkb-dump --res 1920x1080 --hz 60 --frame-gen off --include-prompts
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --deploy-ftp <PS5_IP> --port 2121 --dry-run
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --deploy-ftp <PS5_IP> --port 2121 --include-prompts --include-shaders
   ```
3. **Verificar entorno, SDK y artefactos con `PS5DkbBuilder` / Check readiness:**
   ```bash
   python3 -m builder.cli --check --lang en
   python3 -m builder.cli --check --lang es
   python3 -m builder.cli --show-layout
   ```
4. **Compilar paquete completo PS5 + `dkb.ini` + arte + prompts / Build full PS5 package:**
   ```bash
   python3 -m builder.cli --build --game-dir /path/to/dkb-dump --res 1920x1080 --hz 60 --frame-gen off --include-prompts
   ```
5. **Desplegar por FTP seguro (sin tocar `/data/dkb-ps5/saves/`, `param.json` al final) / Safe FTP deploy:**
   ```bash
   python3 -m builder.cli --deploy-ftp <PS5_IP> --port 2121 --dry-run
   python3 -m builder.cli --deploy-ftp <PS5_IP> --port 2121 --include-prompts
   ```
6. **Interfaz gráfica bilingüe ES/EN (PyQt6) / Launch bilingual ES/EN GUI:**
   ```bash
   python3 -m builder.gui --lang es
   ```
7. **Herramientas base de Fase 0 / Phase 0 setup & smoke tools:**
   ```bash
   python3 scripts/setup_ps5_sdk.py --sdk-src /path/to/ps5-sdk
   python3 scripts/audit_dkb_port.py
   python3 scripts/build_smoke_ps5.py
   python3 scripts/deploy_ftp.py --host <PS5_IP> --port 2121 --dry-run
   ```

---

## Documentación / Documentation

- [Arquitectura Maestra / Master Architecture](docs/ARCHITECTURE.md)
- [Fase 0 — Toolchain PS5 y Smoke Test / Phase 0 — PS5 Toolchain & Smoke Test](docs/phases/PHASE_0_TOOLCHAIN_SMOKE.md)
- [Fase 1 — Plataforma y Arranque Headless](docs/phases/PHASE_1_PLATFORM_HEADLESS.md)
- [Fase 2 — Shaders y Primer Frame RADV](docs/phases/PHASE_2_SHADERS_RADV_FRAME.md)
- [Fase 3 — DualSense, FG y Empaquetado](docs/phases/PHASE_3_DUALSENSE_FG_BUILDER.md)
- [Fase 4 — Empaquetado de Producción (AppImage y Despliegue)](docs/phases/PHASE_4_PRODUCTION_PACKAGING.md)
