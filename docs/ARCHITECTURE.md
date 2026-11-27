> 🌐 **Idioma / Language:** **Español** | [English](ARCHITECTURE.en.md)

# Arquitectura Maestra: `dkb-ps5-recomp` (PS5 Fat/Slim)

- **Proyecto:** `dkb-ps5-recomp` (*Donkey Kong Bananza* nativo en PS5 Fat/Slim)
- **Base upstream:** `dkb-pc-recomp` v0.5.2 (rama `bananza`, commit `06a12b7`)
- **SDK y compilador:** `third_party/ps5-sdk/`, `clang 23.1.5`, target `x86_64-sie-ps5`, `-march=znver2`, Mesa RADV `NAVI21` estático (`libvulkan_radeon.ps5.a`)
- **Title ID:** `PPSA99200` · **Licencia:** `GPL-3.0-or-later` · **Activos en repo:** Cero archivos o claves del juego
- **Especificación formal:** [2026-11-27-dkb-ps5-architecture-design.md](superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md)

---

## 1. Mapa de Arquitectura en 3 Capas

`dkb-ps5-recomp` mantiene intacto el núcleo de recompilación de `dkb-pc-recomp` y aísla toda la adaptación a PlayStation 5 en `ps5/` y en la pila gráfica RADV `NAVI21`.

```mermaid
flowchart TD
    subgraph C1["Capa 1: Runtime Upstream (dkb-pc-recomp v0.5.2 @ 06a12b7)"]
        C1_CORE["kernel.c + memory.c + fs_host.c + romfs.c"]
        C1_GFX["nvn2_lower.cpp + gfx_shader.c + vk_device.c + vk_memory.c + vk_exec*.c"]
        C1_MEDIA["vk_fsr3.c + vk_fsr3fi.c + vk_fsr4.c + audio_mixer.c + input.c + ov_movie.c"]
    end

    subgraph C2["Capa 2: Adaptador Nativo PS5 (dkb-ps5-recomp/ps5/)"]
        C2_PLAT["dkb_platform_ps5.c + dkb_mem_ps5.c (platform.h)"]
        C2_VK["dkb_vk_dispatch.c + dkb_display_ps5.c (gfx_wsys.h + libSceVideoOut)"]
        C2_SHIM["dkb_sdl_shim.c -> dkb_input_ps5.c + dkb_audio_ps5.c"]
        C2_VID["dkb_video_ps5.c + ps5-dkb.ld"]
    end

    subgraph C3["Capa 3: Pila RADV NAVI21 + Caché Offline PS5"]
        C3_RADV["libvulkan_radeon.ps5.a + dkb_radv_fixes.h + vk_crumbs.c + vk_astc_bc1.c"]
        C3_FG["dkb_fg_bridge.c (FSR 3.1 HUDLess / eval FSR 4.1.2 Lite / FG neural)"]
        C3_PACK["/data/dkb-ps5/shader-cache/shader-cache.pack (TKSPACK1 + dkb_xlate.id)"]
    end

    C1_CORE --> C2_PLAT
    C1_GFX --> C2_VK
    C1_GFX --> C3_PACK
    C1_MEDIA --> C2_SHIM
    C1_MEDIA --> C2_VID
    C2_VK --> C3_RADV
    C2_VK --> C3_FG
```

### Índice de Fases y Documentación Viva

| Fase | Alcance principal | Estado | Documento | Checkpoint de Rollback |
|---|---|---|---|---|
| **Fase 0** | Toolchain `x86_64-sie-ps5`, `ps5-dkb.ld`, `param.json` y `smoke/dkb_ps5_smoke.c` (`vk_caps` + `VK_EXT_external_memory_host`) | `phase-0-verified` | [PHASE_0_TOOLCHAIN_SMOKE.md](phases/PHASE_0_TOOLCHAIN_SMOKE.md) | `phase-0-verified` |
| **Fase 1** | `dkb_platform_ps5.c`, `dkb_mem_ps5.c` (DMEM/FMEM, tabla 2 niveles, `--wrap=malloc`, `16 KiB`) y arranque headless `nnMain` | `phase-1-verified` | [PHASE_1_PLATFORM_HEADLESS.md](phases/PHASE_1_PLATFORM_HEADLESS.md) | `phase-1-verified` |
| **Fase 2** | `dkb_vk_dispatch.c`, `dkb_display_ps5.c`, `shader-cache.pack`, `dkb_radv_fixes.h`, `vk_astc_bc1.c`, `vk_fsr3*`, `DKB_SKIP_SHADER` + `vk_crumbs.c` | `phase-2-verified` | [PHASE_2_SHADERS_RADV_FRAME.md](phases/PHASE_2_SHADERS_RADV_FRAME.md) | `phase-2-verified` |
| **Fase 3** | `dkb_input_ps5.c`, `dkb_audio_ps5.c`, `dkb_video_ps5.c`, `dkb_fg_bridge.c` (FG neural 2x/3x + FSR 4.1.2 Lite) y `PS5DkbBuilder` (`builder/`) | `phase-3-verified` | [PHASE_3_DUALSENSE_FG_BUILDER.md](phases/PHASE_3_DUALSENSE_FG_BUILDER.md) | `phase-3-verified` |
| **Fase 4** | Traductor NativeAOT `dkb_xlate` (`.NET 10.0.114`), prompts PS (`western` + `nintendo`), `scripts/make_appimage.py` y `PS5DkbBuilder-v0.1.0-linux-x64.AppImage` (`0` archivos del juego) | `phase-4-verified` | [PHASE_4_PRODUCTION_PACKAGING.md](phases/PHASE_4_PRODUCTION_PACKAGING.md) | `phase-4-verified` |

---

## 2. Mapa de Memoria PS5 Fat/Slim (`attribute3 = 0x140040`)

Configurado en `sce_sys/param.json` con `titleId: "PPSA99200"` y `attribute3: 0x140040`, sin archivo de intercambio (`has_swap = 0`):

- **Direct Memory (DMEM):** `12,016 MiB` totales · **Suelo mínimo obligatorio:** `DKB_PS5_MEM_FLOOR_MB = 220` (`mem_avail_reserve_mb = 220`, `mem_commit_reserve_mb = 0`).
- **Flexible Memory (FMEM):** `720 MiB` totales · **Objetivo operativo:** `<= 450 MiB` mediante pilas acotadas (`2 MiB` host / `4 MiB` guest), tabla dispersa de páginas de 2 niveles por bloques de `2 MiB` y `--wrap=malloc/calloc/realloc/free/posix_memalign/aligned_alloc` desviando asignaciones `>= 64 KiB` a DMEM.

| Consumidor | Pool | Presupuesto (MiB) | Mecanismo de control |
|---|---|---:|---|
| Suelo sistema / RADV CB / swapchain | DMEM | **220** (fijo mínimo) | `DKB_PS5_MEM_FLOOR_MB = 220` en `dkb_mem_ps5.c` |
| Memoria virtual guest comprometida | DMEM | **4,200 – 5,000** | Commit bajo demanda (`plat_mem_commit`) |
| Texturas GPU (ASTC→BC1/BC3/BC7) | DMEM | **2,400 – 3,200** | `vk_astc_bc1.c`, `astc_bc = 1`, `tex_vram_pressure = 85` |
| Pool mirrors / buffers GPU / staging | DMEM | **1,536 – 2,048** | `mirror_budget = 1536` o zero-copy `VK_EXT_external_memory_host` |
| Pipelines RADV + `nvn2_lower` + caché SPIR-V | DMEM | **600 – 900** | `gpl = 0`, `replay_threads = 0`, `shader-cache.pack` |
| Escalador temporal + FG | DMEM | **250 – 550** | `vk_fsr3*` / `dkb_fg_bridge.c` + `vk_fsr*_idle_release` |
| Margen dinámico libre (picos de escena) | DMEM | **>= 1,100** | Reserva anti-OOM en transiciones de capa |
| **Subtotal Direct Memory** | **DMEM** | **<= 11,796 / 12,016** | **Libre siempre `>= 220 MiB`** |
| SO, libc, pilas `2–4 MiB`, asignaciones `< 64 KiB` | FMEM | **<= 450 / 720** | `--wrap=malloc` desvía `>= 64 KiB` a DMEM |

### Disposición de Rutas en Consola

```text
/data/homebrew/PPSA99200/              # Aplicación instalable (solo lectura lógica)
├── eboot.bin                          # ELF/FSELF nativo x86_64-sie-ps5
├── sce_module/
│   └── libc.prx
└── sce_sys/
    ├── icon0.png                      # 512x512 (procedural sin activos externos)
    ├── pic0.png                       # 1920x1080
    ├── pic1.png                       # 1920x1080
    └── param.json                     # titleId: "PPSA99200", attribute3: 0x140040 (subido al final)

/data/dkb-ps5/                         # Estado persistente y caché
├── dkb.ini                            # Perfil seguro por defecto
├── romfs-index.bin                    # Índice RomFS fusionado (base + update)
├── aoc-0/
│   └── aoc-index.bin                  # Índice DLC
├── romfs-patches-ps/                  # Prompts PlayStation layout occidental (Font*.Nin_Ounce_NVN2.bfarc.zs)
├── romfs-patches-ps-nintendo/         # Prompts PlayStation layout Nintendo (opcional)
├── saves/                             # Save-data HOS (fs_host.c) — PROTEGIDO en FTP
├── shader-cache/
│   ├── shader-cache.pack              # Magia "TKSPACK1"
│   └── dkb_xlate.id                   # SHA-256 hex (64 caracteres)
├── mesa-cache/                        # MESA_SHADER_CACHE_DIR (tope 2 GiB)
├── logs/
│   └── dkb.log                        # Telemetría y breadcrumbs GPU
└── game/                              # Dump externo de solo lectura (base + updates/458752 + dlc/040074a01bf13001)
```

Comandos `PS5DkbBuilder` (`builder/` y Linux AppImage):

```bash
python3 -m builder.cli --check
python3 -m builder.cli --show-layout
python3 -m builder.cli --deploy-ftp <PS5_IP> --port 2121 --dry-run
python3 scripts/make_appimage.py
./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --appimage-extract-and-run --check
```

---

## 3. Matriz de Estabilidad RADV `NAVI21` (RDNA 2)

| Riesgo RADV `NAVI21` | Síntoma upstream | Mitigación obligatoria (`dkb_radv_fixes.h` + `dkb.ini`) | Plan B / Aislamiento |
|---|---|---|---|
| `VK_EXT_graphics_pipeline_library` activo en RADV (`vk_caps.c:65`) | Cuelgues de ring-gfx y exceso de VRAM | `DKB_GPL=0` (`gpl = 0`), forzar `VK_KHR_pipeline_library` y GPL OFF | Irreversible ON; mantener siempre `0` |
| `VK_EXT_attachment_feedback_loop_layout` / `local_read` | Sincronización inválida en render passes dinámicos | `DKB_FEEDBACK=restart` (`feedback = restart`, `vk_device.c:549`) | Mantener modo `restart` |
| Pases paralelos (`REPLAY_THREADS > 0`) | 1024 snapshots `ParSnap` + timeouts en CB secundarios | `DKB_REPLAY_THREADS=0` (`replay_threads = 0`) | Single-thread replay determinista |
| Subgroups variables en RDNA 2 | Divergencia en reducción/compute | `DKB_VK_SUBGROUP_PIN=1` (`vk_subgroup_pin = 1`, Wave32) | Fijado al capturar `vk_caps` |
| Texturas ASTC en hardware AMD | Sobrecoste o falta de soporte nativo | `DKB_ASTC_BC=1`, `astc_bc = 1`, `astc_bc1 = 1` (`vk_astc_bc1.c`) | Transcodificación BC1/BC3 en GPU |
| `VK_EXT_external_memory_host` ausente o desalineado | Rechazo en `vk_device.c:243` | Validar en `smoke/dkb_ps5_smoke.c` (Fase 0) | Activar `shadow_on = 1` (`shadow_pool` en `vk_memory.c:186,222`) |
| `VK_ERROR_DEVICE_LOST` en shader específico | Cuelgue GPU sin rastro | `VK_AMD_buffer_marker` (`vk_crumbs.c`) + watchdog | `DKB_SKIP_SHADER` para aislar el shader culpable |

---

## 4. Protocolo de Rollback por Fases

Cada fase culmina en un punto de verificación atómico con etiqueta git inmutable (`phase-<N>-verified`) y conmutadores en tiempo de compilación/ejecución para revertir regresiones sin deshacer la base estable anterior.

1. **Regla de aislamiento:** Ningún cambio de una fase superior puede alterar la API pública de las capas inferiores sin actualizar primero su documento de fase y repetir la puerta de verificación previa.
2. **Reversión inmediata en runtime (`dkb.ini`):**
   - Fallo de preemption de señales (`plat_intr_stop`) → `async_preempt = 0`.
   - Sobrecosto de write-watch `16 KiB` → `plat_mem_written()` conmuta a `UINT64_MAX` (modo untracked).
   - Regresión en FSR 4.1.2 Lite / FG neural / HDR10 → `upscaler = fsr3`, `frame_gen = off`, `hdr = 0` (o flags de compilación `DKB_PS5_ENABLE_FSR4_LITE=0`, `DKB_PS5_ENABLE_NEURAL_FG=0`).
3. **Reversión por etiqueta git:**
   - Regresión en Fase 1 → volver a `phase-0-verified` (toolchain + `smoke/dkb_ps5_smoke.c` íntegros).
   - Regresión en Fase 2 → volver a `phase-1-verified` (`nnMain` headless + memoria verificados).
   - Regresión en Fase 3 → volver a `phase-2-verified` (primer frame y ruta jugable RADV estables).
   - Regresión en Fase 4 / empaquetado AppImage → volver a `phase-3-verified`.
