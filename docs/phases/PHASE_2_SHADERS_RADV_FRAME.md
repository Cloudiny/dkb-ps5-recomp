> 🌐 **Idioma / Language:** **Español** | [English](PHASE_2_SHADERS_RADV_FRAME.en.md)

# Fase 2 — Shaders Pretraducidos, RADV `NAVI21` y Primer Frame Jugable

- **Criterio de entrada:** Fase 1 en verde (`phase-1-verified`) + tupla `vk_caps` congelada en Fase 0 (`phase-0-verified`).
- **Documentos relacionados:** [ARCHITECTURE.md](../ARCHITECTURE.md) · [Especificación formal](../superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md) · [Anterior: Fase 1](PHASE_1_PLATFORM_HEADLESS.md) · [Siguiente: Fase 3](PHASE_3_DUALSENSE_FG_BUILDER.md)
- **Checkpoint de rollback:** `phase-2-verified`

---

## 1. Objetivo y Alcance de Fase 2

Conectar la pila gráfica completa de `dkb-pc-recomp` (`nvn2_lower.cpp`, `gfx_shader.c`, `vk_device.c`, `vk_memory.c`, `vk_texture.c`, `vk_astc_bc1.c`, `vk_pipeline.c`, `vk_exec*.c`, `vk_present.c`, `vk_crumbs.c`, `vk_fsr3.c`, `vk_fsr3fi.c`) contra `libvulkan_radeon.ps5.a` (`NAVI21`) y `libSceVideoOut`, logrando el primer frame y una ruta jugable estable con 0 bloqueos de GPU y presupuesto DMEM `<= 11,796 MiB`.

---

## 2. Despacho Estático Vulkan y Pantalla (`dkb_vk_dispatch.c`, `dkb_display_ps5.c`)

1. **`ps5/dkb_vk_dispatch.c`:**
   - `runtime/vk_device.c` invoca directamente símbolos globales `vkCreateInstance`, `vkEnumeratePhysicalDevices`, `vkCreateDevice`, etc., y obtiene punteros de extensión vía `vkGetInstanceProcAddr` / `vkGetDeviceProcAddr`.
   - Debido a que PS5 enlaza estáticamente `libvulkan_radeon.ps5.a` (`--whole-archive`) sin `libvulkan.so` de Khronos, `dkb_vk_dispatch.c` exporta los símbolos `vk*` consumidos por el runtime y VMA, resolviéndolos hacia el ICD estático de RADV e inyectando el WSI `libSceVideoOut`.
   - Implementa la decisión cerrada en Fase 0 para `VK_EXT_external_memory_host` (`vk_device.c:243`):
     - **Camino A (zero-copy UMA):** habilita `vkGetMemoryHostPointerPropertiesEXT` sobre DMEM.
     - **Camino B (`shadow_on = 1`):** activa la ruta `shadow_pool` ya presente en `vk_memory.c:186,222` (clasificación `uma`) mediante guarda mínima `#ifdef __PS5__`, evitando fallo en `missing_required()`.
2. **`ps5/dkb_display_ps5.c`:**
   - Implementa `runtime/gfx_wsys.h` (`wsys_open`, `wsys_surface`, `wsys_client_size`, `wsys_minimized`, `wsys_resize`, `wsys_probe_*`), `runtime/vk.h:258-259` (`gfx_window_vk_extensions`, `gfx_window_vk_presentable`) y las utilidades de ventana (`gfx_window_dpi`, `gfx_window_monitor_size`, `gfx_window_apply_settings`, `gfx_window_toggle_fullscreen`, `gfx_window_request_close`).
   - Configura `libSceVideoOut` inicialmente en `1920x1080` (`vk_present = fifo`), con foco permanente.

---

## 3. Pretraducción Offline de Shaders (`shader-cache.pack` + `dkb_xlate.id`) y `nvn2_lower.cpp`

```mermaid
flowchart LR
    PC_DUMP["Dump externo del usuario (PC)"] --> XLATE["dkb_xlate --serve con vk_caps de Fase 0"]
    XLATE --> PACK["shader-cache.pack (TKSPACK1) + dkb_xlate.id"]
    PACK -->|"Despliegue en /data/dkb-ps5/shader-cache/"| PS5_SH["gfx_shader.c pack_open() + plat_file_pread()"]
    PS5_SH --> COMP["vk_pipeline.c -> RADV NAVI21"]
    COMP_N["nvn2_lower.cpp (-femulated-tls, DKC1)"] --> COMP
```

1. **Emparejamiento exacto de clave (`runtime/gfx_shader.c:168-380`):**
   - `plat_child_start()` retorna `NULL`/`ENOSYS` en PS5; no existe traducción por subproceso en consola.
   - El generador offline en PC (`tools/pack_shader_cache.py`) empaqueta `.spv`, `.res.json`, `.use` e `in/*.in` en `shader-cache.pack` (cabecera `"TKSPACK1"`, `uint32_t count`, entradas `PackEnt` de 48 bytes ordenadas por `(kind, name)` con `PACK_SPV=1..4`).
   - Para evitar una invalidación del 100% del pack, la generación en PC **debe fijar exactamente** la tupla `(float64, sbuf_align, subgroup[vs,fs,cs,gs], gather_bits)` medida por `smoke/dkb_ps5_smoke.c` y copiar el archivo `dkb_xlate.id` (SHA-256 hex de 64 caracteres) junto a `/data/dkb-ps5/shader-cache/shader-cache.pack`.
2. **Bajada de cómputo en proceso (`runtime/nvn2_lower.cpp`):**
   - Compilado nativamente para `x86_64-sie-ps5` con `libc++.a`, `-femulated-tls` y `--defsym=__cxa_thread_atexit_impl=ps5___cxa_thread_atexit_impl` (`nvn2_lower`, `nvn2_origin`, layout `"DKC1"` en `NVN2_C0_LAYOUT = 0x860` y `thread_local memo[256]`).

---

## 4. Mitigaciones RADV `NAVI21`, ASTC→BC y FSR 3.1 HUDLess

1. **`ps5/dkb_radv_fixes.h` + valores por defecto en `/data/dkb-ps5/dkb.ini`:**
   - `DKB_GPL=0` (`gpl = 0`): fuerza `VK_EXT_graphics_pipeline_library` y `VK_KHR_pipeline_library` desactivados en RADV (corrigiendo `vk_caps.c:65`, que solo los desactivaba en `!vk_caps.amd_sc`).
   - `DKB_FEEDBACK=restart` (`feedback = restart`): mantiene desactivado `VK_EXT_attachment_feedback_loop_layout` + `VK_KHR_dynamic_rendering_local_read` (`vk_device.c:549`).
   - `DKB_REPLAY_THREADS=0` (`replay_threads = 0`): desactiva command buffers secundarios paralelos y snapshots `ParSnap` (`1024`).
   - `DKB_VK_SUBGROUP_PIN=1` (`vk_subgroup_pin = 1`): fija Wave32 nativo RDNA 2.
   - `MESA_SHADER_CACHE_DIR=/data/dkb-ps5/mesa-cache/` con límite de `2 GiB`.
2. **Transcodificación ASTC→BC (`runtime/vk_astc_bc1.c` + `runtime/vk_texture.c`):**
   - `DKB_ASTC_BC=1`, `astc_bc = 1`, `astc_bc1 = 1`: `vk_astc_bc_remake()` convierte texturas ASTC a `VK_FORMAT_BC1_RGBA_UNORM_BLOCK` / `VK_FORMAT_BC1_RGBA_SRGB_BLOCK` o `VK_FORMAT_BC3_*_BLOCK` manteniendo la huella de texturas dentro de `2,400 – 3,200 MiB` DMEM (`tex_vram_pressure = 85`).
3. **Escalado FSR 3.1.4 + FI HUDLess (`runtime/vk_fsr3.c`, `runtime/vk_fsr3fi.c`, `runtime/vk_framegen.c`):**
   - `vk_fsr3.c` opera con SPIR-V embebido (`fsr3_*_spv.h`) + `vkCmdPushDescriptorSetKHR`, sin dependencias externas.
   - `vk_fsr3fi.c` (17 pases compute SPIR-V embebidos) integra la ruta HUDLess mediante `vk_fsr3fi_note_picture()` antes del pase de interfaz de usuario (`hudless_img[2]` con `fg_hudless_spv.h` en `vk_framegen.c`), validada en Fase 2 como línea base estable con `frame_gen = off` por defecto y prueba de activación `2x` (`frame_gen_by = fsr3`).
4. **Aislamiento de cuelgues GPU (`DKB_SKIP_SHADER` + `vk_crumbs.c` + watchdog):**
   - `runtime/vk_crumbs.c` habilita `VK_AMD_buffer_marker` (`PFN_vkCmdWriteBufferMarkerAMD`) y el anillo `BIND_RING` (`DKB_CRUMB_BIND=1` / `VK_CRUMB_BIND`) para registrar en `/data/dkb-ps5/logs/dkb.log` el marcador exacto alcanzado y completado ante cualquier `VK_ERROR_DEVICE_LOST`.
   - Un watchdog de envíos GPU detecta bloqueos prolongados de cola antes de provocar pánico del sistema y registra el pipeline/shader activo.
   - `DKB_SKIP_SHADER` permite omitir de forma selectiva un shader problemático identificado por `vk_crumbs.c` durante la depuración de RADV `NAVI21`.

---

## 5. Puerta de Verificación (Exit Gate)

Fase 2 se declara verificada cuando en PS5 Fat/Slim real:
- Primer frame y secuencia título → primer nivel jugable renderizados en `libSceVideoOut` sin corrupción de texturas (`vk_astc_bc1.c`) ni errores de clave en `shader-cache.pack` (`dkb_xlate.id` coincidente).
- **15+ minutos** de ejecución continua con `upscaler = fsr3`, `gpl = 0`, `replay_threads = 0`, `astc_bc = 1` sin `VK_ERROR_DEVICE_LOST` y con breadcrumbs `vk_crumbs.c` + watchdog limpios.
- DMEM libre permanentemente `>= 220 MiB` (`DKB_PS5_MEM_FLOOR_MB = 220`) y `vk_fsr3fi_note_picture` verificado en captura HUDLess.

---

## 6. Checkpoint y Protocolo de Rollback

- **Etiqueta git:** `phase-2-verified`
- **Aislamiento de fallos en Fase 2:** si aparece un cuelgue RADV, usar `vk_crumbs.c` + `DKB_SKIP_SHADER` para aislar el shader culpable sin deshacer `dkb_vk_dispatch.c`. Si falla el escalado, conmutar `upscaler` / `frame_gen = off` en `dkb.ini`.
- **Rollback desde Fase 3:** ante cualquier regresión introducida en periféricos avanzados, FG neural o FSR 4.1.2 Lite en Fase 3, revertir a `phase-2-verified` restablece de inmediato el estado jugable base en PS5.

---

## 7. Resultados Empíricos de Compilación, Enlace y Shaders (Fase 2)

| Artefacto / Verificación | Resultado Empírico |
| --- | --- |
| **Runtime Vulkan/RADV (`scripts/build_runtime_ps5.py --mode vulkan --link-check`)** | **124 TUs** compiladas (núcleo + todos los `vk_*.c` + `vk_vma.cpp` + `gfx_window.c` + `ui/*.cpp` + `imgui/*.cpp` + `imgui_impl_vulkan.cpp` + `ps5/dkb_vk_dispatch.c` + `ps5/dkb_display_ps5.c` + plataforma/memoria PS5), **0 fugas `/usr/include/`** en depfiles |
| **Archivo estático `build/libdkbrt_ps5.a`** | **10,282,366 bytes (9.81 MiB)** (`--link-check`) / **9.82 MiB** (`dkb458752`), **0 símbolos `U` sin resolver** fuera de `exported.txt` |
| **Ajustes de compilación PS5 sin tocar upstream** | `-Dvk_sync_finish=dkb_vk_sync_finish` (evita colisión con `vk_sync_finish` interno de Mesa RADV en `libvulkan_radeon.ps5.a`) y `-DIMGUI_DISABLE_DEFAULT_SHELL_FUNCTIONS=1` (elimina `fork()`/`execvp()` en Dear ImGui) |
| **Capacidades hardware bloqueadas (`docs/ps5_vk_caps.json`)** | `float64 = 1`, `sbuf_align = 0`, `subgroup = [64, 32, 32, 64]`, `gather_bits = 8`, `ext_mem_host = UMA_ZERO_COPY_OK (shadow_on = 0)` |
| **Identidad offline de shaders (`scripts/prepare_ps5_shaders.py --check-caps`)** | `base_xlate_id = f1ed00a965b0b03aaa2203f527a6fc8e4c1592e0ba18928bb19d10d93bcece4f` · `effective_ps5_xlate_id = 86ba76ef1050f7548de26c7d98245dd11aca9d2b98ce505a5585d81a62c6d68d` (contrato exacto `TKHO` + `TKHG` de `runtime/gfx_shader.c:353-380`) · `.NET SDK 10.0.114` detectado en host |
| **FSELF completo Vulkan/RADV (`out/PPSA99200-vulkan/eboot.bin`)** | 275 objetos levantados (`dkb458752`: `main` + `sdk` + `modules.o`) + `libdkbrt_ps5.a` + `libvulkan_radeon.ps5.a` + `libzstd.a` + `opus_*.o` + `libps5platform.a` -> **0 símbolos `U` sin resolver** |
| **Tamaño, firma e integridad de `out/PPSA99200-vulkan/eboot.bin`** | **231,151,314 bytes (220.44 MiB)** · SHA-256 `23f17519d6ac1ebcdb3b5e859745c1845f9aa9201402db837656209c05dd94e4` · `ps5-native-tool self --inspect`: `segments: 12`, `digest: 72ca15f9460fcbf89911756c546de9e671a8f709ae7504ce1e2e734cb5456b8b`, **`integrity: valid`** |
| **Paquete `out/PPSA99200-vulkan/`** | `eboot.bin`, `dkb.ini` (`memory = import`, `gpl = 0`, `astc_bc = 1`, `astc_bc1 = 1`, `replay_threads = 0`, `feedback = restart`, `vk_subgroup_pin = 1`), `romfs-index.bin` (77,383 entradas, 6,696,727 B), `aoc-0/aoc-index.bin` (608,827 B), `sce_module/libc.prx`, `sce_sys/param.json` (`PPSA99200`, `attribute3 = 0x140040`, `flexibleMemorySize = 754974720`), `sce_sys/icon0.png` |
| **Suite de pruebas (`pytest -v`)** | **76 passed, 0 failed, 0 skipped** (incluyendo higiene de nombres sin tokens heredados y 0 modificaciones en `dkb-pc-recomp`) |
