> 🌐 **Idioma / Language:** **Español** | [English](PHASE_0_TOOLCHAIN_SMOKE.en.md)

# Fase 0 — Toolchain PS5 y Smoke Test de Hardware (`smoke/dkb_ps5_smoke.c`)

- **Estado de referencia:** Primer hito ejecutable en consola PS5 Fat/Slim real (cero código del juego ni activos con copyright).
- **Documentos relacionados:** [ARCHITECTURE.md](../ARCHITECTURE.md) · [Especificación formal](../superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md) · [Siguiente: Fase 1](PHASE_1_PLATFORM_HEADLESS.md)
- **Checkpoint de rollback:** `phase-0-verified`

---

## 1. Criterios de Entrada y Objetivo

- SDK local `third_party/ps5-sdk/` disponible con `clang 23.1.5`, `ld.lld`, `libc++.a` y `libvulkan_radeon.ps5.a`.
- Acceso de solo lectura al árbol upstream `../dkb-pc-recomp` (v0.5.2, rama `bananza`, commit `06a12b7`).
- Objetivo: establecer el sistema de compilación `x86_64-sie-ps5`, el script de enlazado ELF PIE y ejecutar `smoke/dkb_ps5_smoke.c` en hardware PS5 real para congelar los parámetros de hardware (`vk_caps` y `VK_EXT_external_memory_host`) antes de enlazar el runtime completo.

---

## 2. Entregables Exactos de Fase 0

1. **Estructura del repositorio `dkb-ps5-recomp/`:**
   - Sistema de compilación (`CMakeLists.txt` / `Makefile` / `build_ps5.py`), licencia `GPL-3.0-or-later`, directorios `ps5/`, `smoke/`, `sce_sys/`.
   - `sce_sys/param.json` configurado con `titleId: "PPSA99200"` y `attribute3: 0x140040` (`12,016 MiB` DMEM + `720 MiB` FMEM, `has_swap = 0`).
   - Script automatizado de higiene de nombres (grep que rechaza identificadores heredados ajenos a *Donkey Kong Bananza* o rutas/claves propietarias).
2. **Contrato de compilación y enlazado (`ps5/ps5-dkb.ld`):**
   - Flags obligatorios de compilación:
     `-target x86_64-sie-ps5 -march=znver2 -femulated-tls -fno-plt -fno-stack-protector -fdenormal-fp-math=ieee -ffp-contract=off`
   - Enlazado PIE con `ld.lld` preservando `.eh_frame` y `.gcc_except_table` (necesarios para C++ en `nvn2_lower.cpp` y VMA), `--defsym=__cxa_thread_atexit_impl=ps5___cxa_thread_atexit_impl`, `--whole-archive` para `libvulkan_radeon.ps5.a` y reserva del espacio VA guest `< 2^39`.
3. **Binario autónomo de diagnóstico `smoke/dkb_ps5_smoke.c`:**
   - Compila en `eboot.bin` (`PPSA99200`) e inicializa subsistemas mínimos de consola sin depender de `dkb-pc-recomp` completo ni del dump del juego.

---

## 3. Contrato de Telemetría de `smoke/dkb_ps5_smoke.c`

Al ejecutarse en PS5 Fat/Slim, `dkb_ps5_smoke.c` debe emitir un registro estructurado en `/data/dkb-ps5/logs/dkb.log` (y salida estándar/consola) cubriendo los 6 bloques obligatorios:

```mermaid
flowchart TD
    S1["1. Sondeo DMEM (12016 MiB) / FMEM (720 MiB) + attribute3=0x140040"] --> S2["2. Primitivas CPU: plat_fiber_swap + plat_intr_stop (mc_rip/mc_rsp)"]
    S2 --> S3["3. Arranque RADV NAVI21: vkCreateInstance -> pick_device -> vkCreateDevice"]
    S3 --> S4["4. Prueba VK_EXT_external_memory_host sobre DMEM + minImportedHostPointerAlignment"]
    S4 --> S5["5. Volcado exacto de extensiones y tupla vk_caps (JSON/log)"]
    S5 --> S6["6. I/O HW: triangulo libSceVideoOut + tono 48 kHz libSceAudioOut + lectura libScePad"]
```

### Campos Obligatorios del Registro de Telemetría

1. **Memoria y parámetros de título:**
   - Confirmación de `attribute3 = 0x140040`, tamaño total y libre de DMEM (`12,016 MiB`) y FMEM (`720 MiB`), ausencia de swap (`has_swap = 0`) y validación del umbral `DKB_PS5_MEM_FLOOR_MB = 220`.
2. **Primitivas de ejecución (`x86_64-sie-ps5`):**
   - Cambio de contexto cooperativo (`plat_fiber_swap`, preservando `rbp`, `rbx`, `r12`–`r15`, `mxcsr`, `x87 cw`).
   - Interrupción asíncrona (`plat_intr_stop` / `plat_intr_resume` leyendo `ucontext_t->uc_mcontext.mc_rip` y `mc_rsp`). Si falla en consola real, queda registrado para activar `async_preempt = 0` en Fase 1.
   - Reserva virtual bajo `2^39` en bloques de `16 KiB` (`0x4000`) y `2 MiB`, más lectura posicional `plat_file_pread`.
3. **Capacidades Vulkan RADV `NAVI21` (`vk_caps`):**
   - Tupla exacta requerida por `runtime/gfx_shader.c:286-380` para el empaquetado offline de `shader-cache.pack`:
     - `float64`
     - `sbuf_align`
     - `subgroup` por etapa: `vs`, `fs`, `cs`, `gs` (`geometry_subgroup`)
     - `gather_bits`
   - Disponibilidad de extensiones críticas:
     - Obligatorias de `vk_device.c:241-243`: `VK_KHR_swapchain`, `VK_KHR_push_descriptor`, `VK_EXT_depth_clip_control`, `VK_EXT_external_memory_host`.
     - Diagnóstico y escalado: `VK_AMD_buffer_marker`, `VK_EXT_memory_budget`, `VK_EXT_descriptor_buffer`, `VK_KHR_compute_shader_derivatives` (`computeDerivativeGroupLinear`), `VK_EXT_hdr_metadata`, `VK_EXT_graphics_pipeline_library`.
4. **Prueba específica de `VK_EXT_external_memory_host`:**
   - Si la extensión está presente: asignar bloque de prueba en DMEM, invocar `vkGetMemoryHostPointerPropertiesEXT`, comprobar alineación `minImportedHostPointerAlignment` (4 KiB o 16 KiB) y confirmar importación `VkDeviceMemory` zero-copy sin error Vulkan.
   - Si falta o falla sobre DMEM: registrar `ext_mem_host = 0` para cerrar la decisión de activar `shadow_on = 1` (`shadow_pool` en `vk_memory.c:186,222`) desde Fase 2.
5. **Periféricos reales:**
   - Presentación de triángulo de prueba en `libSceVideoOut` vía swapchain WSI.
   - Emisión de tono de prueba `48 kHz` F32 en `libSceAudioOut`.
   - Lectura de botones, sticks e IMU 6 ejes de DualSense en `libScePad`.

---

## 4. Puerta de Verificación (Exit Gate)

Fase 0 se considera superada únicamente cuando se cumplen **todas** las condiciones:
- Compilación limpia de `eboot.bin` (`PPSA99200`) con `clang 23.1.5` + `ld.lld` contra `third_party/ps5-sdk/`, cero advertencias críticas de ABI (`wchar_t` 2 bytes, TLS emulado).
- Script de higiene de nombres devuelve `0` coincidencias prohibidas.
- Log completo de `smoke/dkb_ps5_smoke.c` capturado desde PS5 Fat/Slim real sin crashes ni `VK_ERROR_DEVICE_LOST`.
- Tupla `vk_caps` congelada en archivo de perfil del SDK/PC para la generación offline de shaders en Fase 2.
- Decisión binaria cerrada y documentada: `VK_EXT_external_memory_host` nativo vs `shadow_on = 1`.

---

## 5. Resultados Empíricos Verificados en Consola Real (PS5 Fat/Slim)

- **Fecha de verificación:** `2026-11-27` · **Estado:** **`PHASE 0 SMOKE PASS`** (log `/data/dkb-ps5/logs/dkb.log`, `1,971` bytes)
- **Firmware PS5:** `13.590.001` (`0x13590001`) · **ABI:** `sizeof(wchar_t) == 2` (UTF-16)
- **Memoria real (`attribute3 = 0x140040`, `swap = 0`):**
  - Direct Memory: `12,016 MiB` total · `12,010 MiB` libres en `1` bloque contiguo (`largest = 12,010 MiB`, `floor_220MiB = OK`)
  - Flexible Memory: `696 MiB` libres
- **GPU & Driver:** `PlayStation 5 GPU (RADV NAVI21)` (`vendor = 0x1002`, `Vulkan 1.4.354`, `221` extensiones de dispositivo, `VK_KHR_display count = 1`)
- **Tupla `vk_caps` congelada** (guardada en [docs/ps5_vk_caps.json](../ps5_vk_caps.json) para `dkb_xlate.id` en Fase 2):
  ```json
  {"float64": 1, "sbuf_align": 0, "subgroup": [64, 32, 32, 64], "gather_bits": 8}
  ```
- **Extensiones verificadas en hardware:**
  - Obligatorias (`4/4`): `VK_KHR_swapchain`, `VK_KHR_push_descriptor`, `VK_EXT_depth_clip_control`, `VK_EXT_external_memory_host` — todas **`OK`**
  - Diagnóstico y escalado (`7/7`): `VK_EXT_mesh_shader`, `VK_AMD_buffer_marker`, `VK_EXT_descriptor_buffer`, `VK_EXT_memory_budget`, `VK_KHR_compute_shader_derivatives`, `VK_EXT_hdr_metadata`, `VK_EXT_graphics_pipeline_library` *(desactivada por `gpl = 0`)* — todas **`OK`**
- **Decisión binaria cerrada (`VK_EXT_external_memory_host`):**
  - **`UMA_ZERO_COPY_OK`** (`ptr = 0x201608000`, `align = 16384`, `mtype = 5`, `typeBits = 0x20`) — importación zero-copy directa sobre DMEM confirmada (`shadow_on = 0`), ahorrando `~1.5–2.0 GiB` de DMEM en PS5 Fat/Slim.

---

## 6. Checkpoint y Protocolo de Rollback

- **Etiqueta git:** `phase-0-verified`
- **Alcance del rollback:** En este punto no existe ningún cambio sobre el código del runtime de `dkb-pc-recomp`. Cualquier fallo en fases posteriores puede regresar a `phase-0-verified` conservando intactos el toolchain, `ps5/ps5-dkb.ld`, `param.json`, la tupla congelada `docs/ps5_vk_caps.json` y el binario de diagnóstico `smoke/dkb_ps5_smoke.c` para aislar regresiones de hardware/SDK.
