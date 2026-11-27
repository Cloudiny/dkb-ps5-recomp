# Especificación de Arquitectura Técnica: `dkb-ps5-recomp` (*Donkey Kong Bananza* para PS5 Fat/Slim)

- **Proyecto:** `dkb-ps5-recomp`
- **Base upstream auditada:** `/home/saul/Projects/dkb-pc-recomp` (v0.5.2, rama `bananza`, commit `06a12b7`)
- **SDK y toolchain objetivo:** `third_party/ps5-sdk/`, `clang 23.1.5`, target `x86_64-sie-ps5`, `-march=znver2`, Mesa RADV `NAVI21` estático (`libvulkan_radeon.ps5.a`)
- **Title ID:** `PPSA99200`
- **Parámetro de memoria (`param.json`):** `attribute3 = 0x140040` (`12,016 MiB` DMEM + `720 MiB` FMEM, `has_swap = 0`)
- **Licencia:** `GPL-3.0-or-later` (`SPDX-License-Identifier: GPL-3.0-or-later`)
- **Documentos vinculados:**
  - [Mapa maestro y protocolo de rollback](../../ARCHITECTURE.md)
  - [Fase 0 — Toolchain y Smoke Test](../../phases/PHASE_0_TOOLCHAIN_SMOKE.md)
  - [Fase 1 — Plataforma PS5 y Arranque Headless](../../phases/PHASE_1_PLATFORM_HEADLESS.md)
  - [Fase 2 — Shaders, RADV y Primer Frame](../../phases/PHASE_2_SHADERS_RADV_FRAME.md)
  - [Fase 3 — DualSense, FG y PS5DkbBuilder](../../phases/PHASE_3_DUALSENSE_FG_BUILDER.md)

---

## 1. Visión General y Separación en 3 Capas

El diseño evita bifurcar el runtime de escritorio mediante una frontera estricta en tres capas. La Capa 1 permanece inmutable frente a `dkb-pc-recomp` salvo guardas aisladas bajo `#ifdef __PS5__` cuando una capacidad del SO anfitrión no existe en consola.

```mermaid
flowchart TD
    L1["Capa 1: Runtime Upstream dkb-pc-recomp (v0.5.2 @ 06a12b7)"]
    L1A["Guest AArch64->x86_64, kernel.c, memory.c, fs_host.c, romfs.c"]
    L1B["NVN/NVN2 (nvn2_lower.cpp, gfx_shader.c) + Vulkan (vk_device.c, vk_memory.c, vk_exec*.c, vk_present.c)"]
    L1C["Escalado/FG (vk_fsr3.c, vk_fsr3fi.c, vk_fsr4.c, vk_framegen.c) + Media (audio_mixer.c, input.c, ov_movie.c)"]

    L2["Capa 2: Adaptador Nativo PS5 (dkb-ps5-recomp/ps5/)"]
    L2A["dkb_platform_ps5.c + dkb_mem_ps5.c (platform.h, DMEM/FMEM, --wrap=malloc)"]
    L2B["dkb_vk_dispatch.c + dkb_display_ps5.c (gfx_wsys.h, WSI libSceVideoOut)"]
    L2C["dkb_sdl_shim.c -> dkb_input_ps5.c (libScePad) + dkb_audio_ps5.c (libSceAudioOut)"]
    L2D["dkb_video_ps5.c (libvpx / libavcodec.a + libdav1d.a) + ps5-dkb.ld"]

    L3["Capa 3: Pila Gráfica RADV NAVI21 y Activos PS5 Fat/Slim"]
    L3A["libvulkan_radeon.ps5.a + dkb_radv_fixes.h (gpl=0, replay_threads=0, vk_subgroup_pin=1)"]
    L3B["dkb_fg_bridge.c (FSR 3.1 HUDLess, eval FSR 4.1.2 Lite / FG neural)"]
    L3C["/data/dkb-ps5/shader-cache/shader-cache.pack (magia TKSPACK1 + dkb_xlate.id)"]

    L1 --> L1A
    L1 --> L1B
    L1 --> L1C
    L1A --> L2A
    L1B --> L2B
    L1C --> L2C
    L1C --> L2D
    L2 --> L2A
    L2 --> L2B
    L2 --> L2C
    L2 --> L2D
    L2B --> L3A
    L2B --> L3B
    L1B --> L3C
```

### 1.1 Reglas de Frontera entre Capas
1. **Capa 1 (`dkb-pc-recomp`):** Toda llamada al sistema operativo se canaliza por `runtime/platform/platform.h`, `runtime/gfx_wsys.h`, `runtime/input_wsys.h`, `<vulkan/vulkan.h>`, `<SDL3/SDL.h>` y `<vpx/vpx_decoder.h>`.
2. **Capa 2 (`dkb-ps5-recomp/ps5/`):** Implementa en C/C++ nativo los contratos verificados de la Capa 1 sin requerir `dlopen` de `.so` de Linux ni `posix_spawn`.
3. **Capa 3 (`third_party/ps5-sdk/` + configuración PS5):** Encapsula las mitigaciones deterministas de Mesa RADV `NAVI21`, la caché offline de shaders emparejada por `dkb_xlate.id` y el puente de interpolación/escalado.

---

## 2. Contratos de Símbolos Verificados en `dkb-pc-recomp`

Todos los archivos, rangos de línea y símbolos enumerados en esta sección han sido verificados contra `/home/saul/Projects/dkb-pc-recomp` (v0.5.2, `06a12b7`).

### 2.1 `runtime/platform/platform.h` (559 líneas — 9 grupos de API)

Implementado íntegramente por `ps5/dkb_platform_ps5.c` y `ps5/dkb_mem_ps5.c`:

1. **Hilos y afinidad CPU (líneas 17–43, 82–98):**
   - Constante upstream crítica: `PLAT_STACK_DEFAULT (16u << 20)` (mitigada por topes PS5, ver §4.1).
   - Funciones: `plat_thread_new`, `plat_thread_new_ex`, `plat_thread_spawn`, `plat_thread_join`, `plat_thread_join_ns`, `plat_thread_detach`, `plat_thread_affinity`, `plat_cpu_count`, `plat_cpu_usable`, `plat_thread_cpu_ns`, `plat_cpu_cores`, `plat_process_affinity`.
   - Prioridades y pausa: `PLAT_PRIO_IDLE`..`PLAT_PRIO_TIME_CRITICAL`, `plat_thread_priority`, `plat_thread_set_priority`, `plat_thread_priority_get`, `plat_yield`, `plat_pause` (`_mm_pause()` inline en `x86_64`).
2. **Interrupción asíncrona de hilos / Preemption (`kernel.c`, líneas 44–60):**
   - Tipos/funciones: `PlatIntr`, `plat_intr_self`, `plat_intr_free`, `plat_intr_stop(PlatIntr *t, uint64_t *rip, uint64_t *rsp)`, `plat_intr_resume(PlatIntr *t, uint64_t to)`.
   - Estados: `PLAT_INTR_IN_EXCEPTION = 2`, `PLAT_INTR_IN_SERVICE`, `PLAT_INTR_UNREPORTED`.
3. **Fibras cooperativas (líneas 73–81):**
   - `PlatFiber`, `plat_fiber_self`, `plat_fiber_unself`, `plat_fiber_new`, `plat_fiber_switch`, `plat_fiber_free`.
   - `plat_fiber_swap` en `runtime/platform/linux.c:281-300` utiliza ensamblador x86_64 System V (`rbp`, `rbx`, `r12`–`r15`, `mxcsr`, `x87 cw`), compatible sin alteraciones con el ABI System V AMD64 de `x86_64-sie-ps5`.
4. **Tiempo y temporizadores (líneas 100–126):**
   - `plat_now_ns`, `plat_counter`, `plat_counter_hz`, `plat_timer_1ms`, `plat_console_hide`, `plat_sleep_ns`, `plat_wait_ns` (`PLAT_WAIT_LATE_NS = 60000u` off-Windows), `plat_sleep_ms`.
5. **Sincronización y atómicos (líneas 128–202):**
   - `PlatMutex` (`PLAT_MUTEX_INIT`, semántica RW no recursiva): `plat_mutex_init`, `plat_mutex_lock`, `plat_mutex_trylock`, `plat_mutex_unlock`, `plat_mutex_lock_shared`, `plat_mutex_trylock_shared`, `plat_mutex_unlock_shared`.
   - `PlatCond` (`PLAT_COND_INIT`): `plat_cond_init`, `plat_cond_wait`, `plat_cond_wait_ns`, `plat_cond_signal`, `plat_cond_broadcast`.
   - `PlatRMutex`: `plat_rmutex_lock`, `plat_rmutex_trylock`, `plat_rmutex_unlock`, `plat_rmutex_release`, `plat_rmutex_retake`.
   - `PlatOnce`: `plat_once`.
   - `PlatEvent`: `plat_event_init`, `plat_event_set`, `plat_event_reset`, `plat_event_wait`, `plat_event_wait_ns`.
   - Atómicos inline (`__atomic_*`, `PLAT_SC = __ATOMIC_SEQ_CST`, líneas 178–202): compatibles directamente con `clang 23.1.5`.
6. **Memoria virtual, commit bajo demanda y fallos (líneas 204–298):**
   - Constantes: `PLAT_PROT_NONE`, `PLAT_PROT_READ`, `PLAT_PROT_RW`, `PLAT_MEM_FREE = -2`, `PLAT_MEM_RESERVED = -1`.
   - Reserva/commit bajo `2^39`: `plat_mem_reserve`, `plat_mem_reserve_in`, `plat_mem_alloc`, `plat_mem_commit`, `plat_mem_decommit`, `plat_mem_protect`, `plat_mem_state`.
   - Write-watch y sellado: `plat_mem_written`, `plat_mem_prewrite`, `plat_mem_seal`, `plat_mem_access_hook`, `plat_mem_fault_hook`.
   - Hooks exclusivos de Windows (no-ops en PS5): `plat_mem_lazy_commit_hook`, `plat_mem_lazy`, `plat_mem_lazy_chunk`, `plat_mem_lazy_run`, `plat_mem_lazy_mark`, `plat_mem_lazy_faults`, `plat_mem_probe_hooks`, `plat_mem_fault_ret_hook`, `plat_mem_lazy_failure`.
   - Diagnóstico y asignación alineada: `plat_crash_hook`, `plat_crash_dump`, `plat_mem_read`, `plat_mem_readable`, `plat_aligned_alloc`, `plat_aligned_free`, `plat_reexec`.
7. **Proceso, calendario, entropía y entorno (líneas 299–319):**
   - `plat_exit`, `plat_setenv`, `plat_process_id`, `plat_process_cpu_ns`, `plat_process_uptime_ns`, `plat_unix_time_ns`, `plat_local_time`, `plat_localtime`, `plat_gmtime`, `plat_tz_west`, `plat_run_self`, `plat_random`.
8. **Sistema de archivos y guardado HOS (líneas 320–444):**
   - Generales: `plat_file_exists`, `plat_dir_exists`, `plat_full_path`, `plat_file_mkdir_p`, `plat_file_read`, `plat_file_write`, `plat_file_replace`, `plat_file_write_atomic`, `plat_file_write_cache`, `plat_file_replace_cache`, `plat_file_flush`, `plat_file_sync`, `plat_file_delete`, `plat_file_truncate`, `plat_file_size`, `plat_file_set_readonly`, `plat_append_open`, `plat_append_write`, `plat_file_list`.
   - Lectura posicional multi-hilo (`PlatFile`, usada por `shader-cache.pack` y RomFS): `plat_file_open`, `plat_file_open_unbuffered`, `plat_file_close`, `plat_file_pread`, `plat_file_id` (`PlatFileId`), `plat_file_map`.
   - Save-data (`fs_host.c`): `plat_fs_kind`, `plat_fs_mkdir`, `plat_fs_rmdir`, `plat_fs_unlink`, `plat_fs_rename`, `plat_fs_link`, `plat_fs_links`, `plat_fs_sync_dir`, `plat_fs_busy_reason`, `plat_fs_list`, `plat_fs_open`, `plat_fs_create`, `plat_file_pwrite`, `plat_file_set_size`, `plat_file_fsync`.
   - Rutas/locale/sistema: `plat_temp_dir`, `plat_exe_path`, `plat_exe_base`, `plat_module_of`, `plat_getenv`, `plat_ui_language`, `plat_user_locale`, `plat_thread_id`, `plat_font_path`, `plat_os_version`, `plat_stderr_path`, `plat_clipboard_set` (stub `0`), `plat_open_folder` (stub `0`), `plat_lib_open`, `plat_lib_sym`.
9. **Telemetría, presión de memoria y procesos hijo (líneas 445–559):**
   - Carga/memoria: `plat_load_open`, `plat_load_close`, `plat_cpu_load`, `plat_gpu_load`, `plat_mem_info`, `plat_mem_avail` (crítica para `vk_mem_pressure.c`), `plat_mem_trim`, `plat_commit_info`, `plat_process_memory`, `plat_mem_walk`, `plat_mem_resident`, `plat_vm_stats`, `plat_self_cpu_ns`.
   - Trazado `PLAT_OP_*`: `plat_op_on`, `plat_op_trace`, `plat_op_role`, `plat_op_name`, `plat_op_role_name`, `plat_op_begin_`, `plat_op_end_`, `plat_op_overlap`, `plat_op_totals`.
   - Procesos hijo (`gfx_shader.c`): `PlatChild`, `plat_child_start`, `plat_child_stop`, `plat_child_write`, `plat_child_read`. En PS5, `plat_child_start` retorna `NULL` con `*err = ENOSYS`.

### 2.2 `runtime/gfx_wsys.h` y Superficie de Ventana (`runtime/vk.h`, `runtime/gfx_window_sdl.c`)

Implementado en `ps5/dkb_display_ps5.c`:
```c
// runtime/gfx_wsys.h
int          wsys_open(void);
VkSurfaceKHR wsys_surface(VkInstance inst);
void         wsys_client_size(int *w, int *h);
int          wsys_minimized(void);
void         wsys_resize(int w, int h);
void         wsys_probe_focus(int in);
void         wsys_probe_escape(void);
int          wsys_probe_click(int where);

// runtime/vk.h (258-259)
int          gfx_window_vk_extensions(const char **out, int max);
int          gfx_window_vk_presentable(VkInstance inst, VkPhysicalDevice pd, uint32_t family);

// Consumidos por gfx_window.c / vk_present.c / ui/menu.cpp (ver gfx_window_sdl.c)
unsigned     gfx_window_dpi(void);
int          gfx_window_monitor_size(int *w, int *h);
void         gfx_window_apply_settings(void);
void         gfx_window_toggle_fullscreen(void);
void         gfx_window_request_close(void);
```
Callbacks upstream invocables desde `gfx_window.c`: `gfx_window_mark_dirty`, `gfx_window_focus_changed`, `gfx_window_closed`, `gfx_window_set_refresh`, `gfx_cfg_window_mode`, `gfx_cfg_fullscreen`, `gfx_cfg_window_size`.

### 2.3 `runtime/input_wsys.h` y Superficie SDL3 de `runtime/input.c`

Implementado en `ps5/dkb_input_ps5.c` y `ps5/dkb_sdl_shim.c`:
```c
// runtime/input_wsys.h
int  ikb_foreground(void);
int  ikb_down(int key);
int  ikb_escape(void);
int  ikb_captured(void);
void ikb_mouse_take(int32_t *dx, int32_t *dy);
void ikb_cursor_update(void);
void ikb_menu_closed(void);

// Auxiliares (ver runtime/input_sdl.c)
uint32_t input_key_char(int key);
int      input_flight_key(void);
void     input_cursor_suspend(int on);
int      input_cursor_released(void);
```
`runtime/input.c:14` consume directamente la API Gamepad de SDL3 (`SDL_Gamepad`, `SDL_GAMEPAD_BUTTON_SOUTH/EAST/WEST/NORTH`, `SDL_GAMEPAD_BUTTON_TOUCHPAD`, sticks analógicos, gatillos, `SDL_RumbleGamepad`, `SDL_GetGamepadSensorData` para IMU de 6 ejes y segundo mando para `COOP=1`). `dkb_sdl_shim.c` traduce estos símbolos hacia `dkb_input_ps5.c` sobre `libScePad`.

### 2.4 `runtime/vk_device.c`, `runtime/vk_caps.c`, `runtime/vk_crumbs.c` y `runtime/vk_astc_bc1.c`

- **Despacho estático Vulkan:** `vk_device.c` no llama a `dlopen` para cargar Vulkan; enlaza directamente los símbolos C globales (`vkCreateInstance`, `vkEnumeratePhysicalDevices`, `vkCreateDevice`, etc.) y solo solicita vía `vkGetInstanceProcAddr` / `vkGetDeviceProcAddr` los entry points de extensión (`vkCreateDebugUtilsMessengerEXT`, `vkGetDeviceFaultInfoEXT`, `vkGetMemoryHostPointerPropertiesEXT`, `vkCmdPushDescriptorSetKHR`). `ps5/dkb_vk_dispatch.c` exporta todos estos símbolos estáticamente resolviéndolos hacia `libvulkan_radeon.ps5.a` (`--whole-archive`) e inyectando el WSI de `libSceVideoOut` y las guardas de `ps5/dkb_radv_fixes.h`.
- **Extensiones de dispositivo OBLIGATORIAS en `k_required_ext[]` (`vk_device.c:241-243`):**
  1. `VK_KHR_swapchain`
  2. `VK_KHR_push_descriptor`
  3. `VK_EXT_depth_clip_control`
  4. `VK_EXT_external_memory_host` (punto de auditoría dual, ver §4.2)
- **Features Vulkan 1.3 OBLIGATORIAS (`vk_device.c:521-533`):**
  - `timelineSemaphore`, `dynamicRendering`, `synchronization2`, `shaderStorageImageWriteWithoutFormat`, `depthClipControl`, `shaderInt64`, `samplerAnisotropy`, `independentBlend`, `geometryShader`, `textureCompressionBC`.
- **Extensiones OPCIONALES (`OPTIONAL_EXT` y condicionales en `vk_device.c:394-485`):**
  - `VK_EXT_custom_border_color`, `VK_EXT_extended_dynamic_state{,2,3}`, `VK_EXT_vertex_input_dynamic_state`, `VK_EXT_conditional_rendering`, `VK_EXT_transform_feedback`, `VK_EXT_provoking_vertex`, `VK_EXT_robustness2`, `VK_EXT_device_fault`, `VK_EXT_fragment_shader_interlock`, `VK_EXT_primitive_topology_list_restart`, `VK_EXT_attachment_feedback_loop_layout` + `VK_KHR_dynamic_rendering_local_read` (desactivado en RADV por `vk_device.c:549`), `VK_EXT_descriptor_buffer` + `VK_KHR_compute_shader_derivatives` (requerido solo si FSR 4 se activa), `VK_EXT_memory_budget`, `VK_EXT_hdr_metadata`, `VK_AMD_buffer_marker`, `VK_AMD_anti_lag`, `VK_KHR_pipeline_library` + `VK_EXT_graphics_pipeline_library` (**forzar OFF en PS5 `NAVI21`**).
- **Breadcrumbs GPU (`runtime/vk_crumbs.c`):** Utiliza `VK_AMD_buffer_marker` (`PFN_vkCmdWriteBufferMarkerAMD`) escribiendo marcas `TOP_OF_PIPE` y `BOTTOM_OF_PIPE` en un buffer host-coherent (incluyendo anillo `BIND_RING` bajo `DKB_CRUMB_BIND=1` / `VK_CRUMB_BIND`) para localizar exactamente el envío, carga ASTC o pipeline responsable ante un `VK_ERROR_DEVICE_LOST`.
- **Transcodificación ASTC→BC (`runtime/vk_astc_bc1.c`):** Implementa `vk_astc_bc_remake` (`DKB_ASTC_BC`) para reempaquetar texturas ASTC a `VK_FORMAT_BC1_RGBA_UNORM_BLOCK` / `VK_FORMAT_BC1_RGBA_SRGB_BLOCK` o `VK_FORMAT_BC3_UNORM_BLOCK` / `VK_FORMAT_BC3_SRGB_BLOCK` en VRAM RDNA 2.

### 2.5 `runtime/gfx_shader.c` y `runtime/nvn2_lower.cpp`

- **`gfx_shader.c` sin `posix_spawn`:**
  - En escritorio, `child_start()` (`gfx_shader.c:390-412`) lanza `dkb_xlate --serve` con `plat_child_start()`. En PS5 `plat_child_start()` retorna `NULL`/`ENOSYS`, por lo que el runtime consume el caché empaquetado de solo lectura.
  - **Formato `shader-cache.pack` (`gfx_shader.c:168-248`):** `pack_open()` abre `<cache_dir>/shader-cache.pack` con cabecera de 8 bytes `"TKSPACK1"`, `uint32_t count` y entradas `PackEnt` de 48 bytes ordenadas por `(kind, name)` (`PACK_SPV=1`, `PACK_RES=2`, `PACK_USE=3`, `PACK_IN=4`), leyendo mediante búsqueda binaria + `plat_file_pread()` multi-hilo sin bloqueo.
  - **Identidad de clave (`xlate_identity()`, `gfx_shader_set_host()`, `gfx_shader_set_geometry_host()`, líneas 286–380):** Combina `DKB_XLATE_ID` (leído desde `dkb_xlate.id`) con `float64`, `sbuf_align`, `subgroup[vs,fs,cs]`, `gather_bits` y `geometry_subgroup` mediante SHA-256 (`"TKHO ..."`, `"TKHG"`, `"TKSI"`, `"TKSK"`, `"TKSP"`, `"TKSU"`).
  - **Contrato obligatorio:** El generador offline en PC debe fijar exactamente la tupla `vk_caps` medida en hardware PS5 durante la Fase 0 (`smoke/dkb_ps5_smoke.c`) y el mismo `dkb_xlate.id`.
- **Bajada Ampere→Maxwell in-process (`runtime/nvn2_lower.cpp`):**
  - Exporta `nvn2_lower(control, code, &out_control, &out_code)` y `nvn2_origin(code)` sobre Eglantine (`Shader::Ampere::ProgramCaptureState`, `LowerToMaxwell`), escribiendo el layout `"DKC1"` en `control + 0x860` (`NVN2_C0_LAYOUT`) y memorizando orígenes en `static thread_local memo[256]`.
  - Se compila nativamente para `x86_64-sie-ps5` con `libc++.a`, `-femulated-tls` y `--defsym=__cxa_thread_atexit_impl=ps5___cxa_thread_atexit_impl`.

### 2.6 Escalado y Generación de Fotogramas (`vk_fsr3.c`, `vk_fsr3fi.c`, `vk_fsr4.c`, `vk_framegen.c`)

- **`vk_fsr3.c` (FSR 3.1.4):** 100% SPIR-V embebido (`fsr3_*_spv.h`) + `vkCmdPushDescriptorSetKHR`. Entry points: `vk_fsr3_wanted`, `vk_fsr3_camera_factors`, `vk_fsr3_io_init`, `vk_fsr3_io_out`, `vk_fsr3_record`, `vk_fsr3_holding`, `vk_fsr3_idle_release`, `vk_fsr3_release`.
- **`vk_fsr3fi.c` (FSR 3.1.4 Optical Flow + Frame Interpolation 2x HUDLess):** 17 pases compute SPIR-V embebidos (`fsr3_of_*_spv.h`, `fsr3_fi_*_spv.h`). Entry points: `vk_fsr3fi_wanted`, `vk_fsr3fi_note`, `vk_fsr3fi_note_picture` (captura el frame escalado antes de dibujar el HUD; `vk_framegen.c` mantiene `hudless_img[2]` con `fg_hudless_spv.h`), `vk_fsr3fi_take`, `vk_fsr3fi_generate`, `vk_fsr3fi_release`.
- **`vk_framegen.c`:** Entry points `vk_fg_record`, `vk_fg_show`, `vk_fg_release`.
- **`vk_fsr4.c` + `ps5/dkb_fg_bridge.c`:** En Linux `vk_fsr4.c:220` intenta `dlopen("amd_fidelityfx_upscaler_vk.so")` y `vk_device.c:424,570` condiciona `VK_KHR_compute_shader_derivatives` a `#if defined(__linux__)`. En PS5, `dkb_fg_bridge.c` deshabilita `dlopen`, enlaza estáticamente el proveedor opcional FSR 4.1.2 Lite / FG neural 2x/3x del SDK si `NAVI21` expone `VK_EXT_descriptor_buffer` + `computeDerivativeGroupLinear`, y degrada de forma determinista a `vk_fsr3.c` + `vk_fsr3fi.c` cuando el hardware o el presupuesto de memoria lo impiden.

### 2.7 Audio y Video (`runtime/audio_mixer.c`, `runtime/ov_movie.c`)

- **`audio_mixer.c`:** Anillo SPSC lock-free (`RING_FRAMES = 16384`, `OUT_MAX = 6`, F32 48 kHz) consumido vía `SDL_OpenAudioDeviceStream`, `SDL_PutAudioStreamData`, `SDL_GetAudioDeviceFormat`, `SDL_ResumeAudioStreamDevice`. `ps5/dkb_audio_ps5.c` abre `libSceAudioOut`/`libSceAudioOut2` con un adaptador de anillo `240↔256` muestras que reporta periodo múltiple de `240` (`480` frames) para evitar la reapertura forzada de `audio_mixer.c:238-252`. Para Opus (`nn::codec`), enlaza los objetos `libopus` del SDK PS5.
- **`ov_movie.c`:** Reemplaza los 20 símbolos mangled de `movie::Decoder` (`movie_symbols[MOVIE_ENTRIES]`) decodificando VP9 a NV12 (conversión I420→NV12 con SSE2 `_mm_unpacklo_epi8`/`_mm_unpackhi_epi8` en líneas 208–214, válida bajo `-march=znver2`). `ps5/dkb_video_ps5.c` respalda la decodificación VP9 estática con `libvpx` (`VPX_THREADS = 4`) y/o `libavcodec.a` + `libdav1d.a` del SDK PS5, además de una ruta evaluativa hacia `libSceVideodec2`.

---

## 3. Propiedad de Archivos en `dkb-ps5-recomp/ps5/`

| Archivo | Responsabilidad exacta | Contratos consumidos / implementados |
|---|---|---|
| `ps5/ps5-dkb.ld` | Script `ld.lld` ELF PIE para `x86_64-sie-ps5` preservando `.eh_frame`/`.gcc_except_table` (C++ en `nvn2_lower.cpp`/VMA), alineación de segmentos y reserva VA guest `< 2^39`. | `ld.lld` + `third_party/ps5-sdk/` |
| `ps5/smoke/dkb_ps5_smoke.c` | Binario autónomo de verificación en hardware PS5 real: `attribute3 = 0x140040`, DMEM/FMEM, `plat_fiber_swap`, `plat_intr_stop`, `vk_init()`, probing de `VK_EXT_external_memory_host`, `VK_EXT_descriptor_buffer`, `computeDerivativeGroupLinear`, `VK_AMD_buffer_marker`, volcado JSON/log de `vk_caps`, frame `libSceVideoOut`, tono 48 kHz `libSceAudioOut` y lectura `libScePad`. | Módulos base `ps5/dkb_*.c` (sin activos del juego) |
| `ps5/dkb_platform_ps5.c` | Hilos `scePthread` (pilas host `2 MiB`, guest `4 MiB`), afinidad Zen 2, mutex RW/condvar, `plat_intr_*` (`mc_rip`/`mc_rsp` con fallback `async_preempt = 0`), `plat_fiber_*`, relojes `sceKernelClockGettime`, POSIX FS/save-data, `plat_child_start`→`ENOSYS`, locale `sceSystemServiceParamGetInt`. | `runtime/platform/platform.h` |
| `ps5/dkb_mem_ps5.c` | Gestor unificado DMEM (`12,016 MiB`) + FMEM (`720 MiB`), `--wrap=malloc/calloc/realloc/free/posix_memalign/aligned_alloc` (`>= 64 KiB` a DMEM), tabla dispersa de páginas de 2 niveles por bloques de `2 MiB`, emulación lógica `4 KiB` sobre páginas `16 KiB` (`0x4000`), `DKB_WB_LAZY=0`, write-watch `16 KiB` con fallback `UINT64_MAX`, `plat_mem_avail()` con `DKB_PS5_MEM_FLOOR_MB = 220`. | `runtime/platform/platform.h`, `runtime/vk_mem_pressure.c` |
| `ps5/dkb_vk_dispatch.c` | Trampolín estático Vulkan sobre `libvulkan_radeon.ps5.a`, WSI `VK_KHR_swapchain`→`libSceVideoOut`, puente `VK_EXT_external_memory_host` o activación `shadow_on = 1` (`shadow_pool`), `VK_EXT_memory_budget`. | `<vulkan/vulkan.h>`, `vk_device.c`, `vk_memory.c`, VMA |
| `ps5/dkb_display_ps5.c` | `libSceVideoOut` (1080p/1440p/4K SDR y HDR10 PQ), `VkSurfaceKHR`, tasa de refresco y estado de foco permanente. | `runtime/gfx_wsys.h`, `gfx_window_vk_*` en `runtime/vk.h` |
| `ps5/dkb_radv_fixes.h` | Mitigaciones compilación/ejecución RADV `NAVI21`: `DKB_GPL=0`, `DKB_FEEDBACK=restart`, `DKB_REPLAY_THREADS=0`, `DKB_ASTC_BC=1`, `DKB_VK_SUBGROUP_PIN=1`, `MESA_SHADER_CACHE_DIR`, guardas de barreras/descriptores. | `dkb_vk_dispatch.c`, `dkb_fg_bridge.c` |
| `ps5/dkb_input_ps5.c` | Lectura DualSense vía `libScePad` (1P + 2P `COOP=1`, botones, sticks, L2/R2, `PAD_TOUCHPAD`, háptica/rumble, SixAxis 6 ejes, prompts PlayStation), stubs `ikb_*`. | `runtime/input_wsys.h`, backend de `dkb_sdl_shim.c` |
| `ps5/dkb_audio_ps5.c` | PCM F32 48 kHz sobre `libSceAudioOut`/`libSceAudioOut2`, hilo de drenaje con anillo puente `240↔256` muestras (periodo `480`) y enlace a `libopus` del SDK. | Backend de `dkb_sdl_shim.c` para `runtime/audio_mixer.c` |
| `ps5/dkb_video_ps5.c` | Decodificación VP9 estática para `x86_64-sie-ps5` (`libvpx` `-march=znver2` y soporte estático `libavcodec.a`/`libdav1d.a`), afinidad `VPX_THREADS = 4` y ruta evaluativa `libSceVideodec2`. | `runtime/ov_movie.c` |
| `ps5/dkb_sdl_shim.c` | Shim ABI SDL3 mínimo para `SDL_Init*`, Audio Streams (`dkb_audio_ps5.c`) y Gamepad/Sensors/Rumble (`dkb_input_ps5.c`). | `<SDL3/SDL.h>` en `audio_mixer.c` e `input.c` |
| `ps5/dkb_fg_bridge.c` | Puente FSR 3.1 HUDLess (`vk_fsr3fi_note_picture`), evaluación estática de FG neural 2x/3x y FSR 4.1.2 Lite del SDK con fallback determinista a `vk_fsr3.c`/`vk_fsr3fi.c`. | `vk_fsr3.c`, `vk_fsr3fi.c`, `vk_fsr4.c`, `vk_framegen.c` |

---

## 4. Auditoría Adversarial y Mitigaciones Obligatorias PS5 Fat/Slim

### 4.1 Agotamiento de Flexible Memory (`720 MiB`) y `PLAT_STACK_DEFAULT = 16 MiB`
- **Problema:** `platform.h:25` define pilas de `16 MiB` (25–30 hilos agotarían `~480 MiB` de FMEM) y `linux.c:863` reserva `128 MiB` planos para `pstate` (`PS_LIMIT / 4096`).
- **Solución:**
  1. `dkb_platform_ps5.c` limita pilas host a `2 MiB` y pilas guest a `4 MiB` (o asigna pilas mayores explícitamente en DMEM vía `scePthreadAttrSetstack`).
  2. `dkb_mem_ps5.c` intercepta `--wrap=malloc/calloc/realloc/free/posix_memalign/aligned_alloc` para redirigir asignaciones `>= 64 KiB` a DMEM.
  3. Se reemplaza `pstate` plano de `128 MiB` por una tabla dispersa de 2 niveles indexada por bloques de `2 MiB`.

### 4.2 `VK_EXT_external_memory_host` en `vk_device.c:243`
- **Problema:** `vk_device.c:241-243` aborta si falta `VK_EXT_external_memory_host` y `vk_memory.c:221-322` usa `vkGetMemoryHostPointerPropertiesEXT`.
- **Solución dual (decisión cerrada en Fase 0):**
  - **Camino A (zero-copy UMA):** Si `dkb_ps5_smoke.c` confirma `VK_EXT_external_memory_host` sobre DMEM respetando `minImportedHostPointerAlignment`, los pools CPU-visibles operan zero-copy sobre GDDR6 unificada.
  - **Camino B (`shadow_on = 1`):** Si el ICD estático de RADV PS5 no la expone, `dkb_vk_dispatch.c` + un guarda mínimo `#ifdef __PS5__` en `vk_device.c` activan el camino existente `shadow_pool` en `vk_memory.c:186,222` (clasificación `uma`), evitando el rechazo en `missing_required()`.

### 4.3 Granularidad Hardware de `16 KiB` (`0x4000`) vs `4 KiB` (`0x1000`)
- **Problema:** `sceKernelMprotect` y `sceKernelMapDirectMemory2` operan en páginas de `16 KiB`, y PS5 carece de `userfaultfd` y `PAGEMAP_SCAN`.
- **Solución:**
  1. Las regiones `mem_freeze` de `memory.c` son de `2 MiB` (múltiplo exacto de `16 KiB`) y operan nativamente.
  2. Para `plat_mem_protect` sub-`16 KiB`, `dkb_mem_ps5.c` registra el permiso lógico por cada subpágina de `4 KiB` y aplica en hardware la unión más permisiva de las 4 subpáginas del bloque de `16 KiB`.
  3. `plat_mem_access_hook()` retorna `0` (`DKB_WB_LAZY=0`) para eliminar falsos compartidos `4 KiB↔16 KiB`.
  4. `plat_mem_written()` inicia con seguimiento write-protect de `16 KiB` y conmutador inmediato a `UINT64_MAX` (modo untracked seguro) ante sobrecosto de fallos.

### 4.4 Estabilidad de Mesa RADV `NAVI21` (RDNA 2)
- **Problema:** `vk_caps.c:65` solo desactiva `VK_EXT_graphics_pipeline_library` cuando `!vk_caps.amd_sc` (dejándolo activo en RADV), causando cuelgues en ring-gfx sobre `NAVI21`. Los pases paralelos (`REPLAY_THREADS > 0`) consumen `ParSnap` (`1024` snapshots) y command buffers secundarios inestables en RADV.
- **Solución (`ps5/dkb_radv_fixes.h` + `dkb.ini`):**
  - `gpl = 0`, `feedback = restart`, `replay_threads = 0`, `vk_subgroup_pin = 1` (Wave32), `astc_bc = 1`, `astc_bc1 = 1`.
  - Diagnóstico determinista con `vk_crumbs.c` (`VK_AMD_buffer_marker`), aislamiento `DKB_SKIP_SHADER` por identificador de shader y watchdog de envíos GPU.

### 4.5 Claves `shader-cache.pack`, `wchar_t` UTF-16, `plat_intr_*` y Ausencia de `.so`/`posix_spawn`
- **Caché de shaders:** La tupla `(float64, sbuf_align, subgroup[vs,fs,cs,gs], gather_bits)` y `dkb_xlate.id` deben coincidir bit a bit entre el binario de PC que empaqueta `shader-cache.pack` (`"TKSPACK1"`) y el hardware PS5.
- **`wchar_t` de 2 bytes:** `x86_64-sie-ps5` usa UTF-16 (`sizeof(wchar_t) == 2`); prohibido pasar `wchar_t*` a APIs que asuman UTF-32.
- **Preemption `plat_intr_stop`:** En PS5 las señales entregan `ucontext_t->uc_mcontext.mc_rip` / `mc_rsp` (no `gregs[REG_RIP]`). Se valida en Fase 0 con fallback `async_preempt = 0` en `dkb.ini`.

---

## 5. Disposición en Consola, Presupuesto de Memoria y Perfil `dkb.ini`

```text
/data/homebrew/PPSA99200/              # Paquete instalable (solo lectura lógica)
├── eboot.bin                          # Binario ELF/FSELF nativo (dkb-ps5-recomp)
└── sce_sys/
    ├── param.json                     # titleId: "PPSA99200", attribute3: 0x140040
    └── icon0.png

/data/dkb-ps5/                         # Datos mutables, caché y configuración
├── dkb.ini                            # Perfil PS5 seguro por defecto
├── saves/                             # Save-data persistente de HOS (fs_host.c)
├── shader-cache/
│   ├── shader-cache.pack              # Caché offline ("TKSPACK1")
│   └── dkb_xlate.id                   # SHA-256 hex (64 caracteres) del traductor
├── mesa-cache/                        # MESA_SHADER_CACHE_DIR (tope 2 GiB)
├── logs/
│   └── dkb.log                        # Logs y breadcrumbs GPU
└── game/                              # Ruta externa de solo lectura (nunca en el repo):
    ├── base/                          # Juego base
    ├── updates/458752/                # Actualización
    └── dlc/040074a01bf13001/          # DLC
```

### 5.1 Presupuesto de Memoria PS5 Fat/Slim (`12,016 MiB` DMEM + `720 MiB` FMEM)

| Partición / Consumidor | Pool | Presupuesto (MiB) | Parámetro de control |
|---|---:|---:|---|
| Suelo reservado sistema / RADV CB / swapchain | DMEM | **220** (mínimo fijo) | `DKB_PS5_MEM_FLOOR_MB = 220` |
| Memoria virtual guest comprometida (heap + código) | DMEM | **4,200 – 5,000** | Commit bajo demanda en `dkb_mem_ps5.c` |
| Texturas GPU (transcodificadas ASTC→BC1/BC3/BC7) | DMEM | **2,400 – 3,200** | `astc_bc = 1`, `astc_bc1 = 1`, `tex_vram_pressure = 85` |
| Pool mirrors / buffers GPU / staging (`vk_memory.c`) | DMEM | **1,536 – 2,048** | `mirror_budget = 1536` (o zero-copy DMEM) |
| Pipelines RADV + `nvn2_lower` + SPIR-V en RAM | DMEM | **600 – 900** | `gpl = 0`, `replay_threads = 0`, `shader-cache.pack` |
| Escalador temporal + FG (FSR 3.1 + FI / FSR 4.1.2 Lite) | DMEM | **250 – 550** | `vk_fsr*_idle_release`, 1080p–1440p con FG |
| Margen dinámico libre (picos de escena) | DMEM | **>= 1,100** | Absorbe arenas temporales sin OOM |
| **Subtotal Direct Memory** | **DMEM** | **<= 11,796 / 12,016** | **Siempre `>= 220 MiB` libres (`has_swap = 0`)** |
| SO, libc, pilas reducidas (`2–4 MiB`), objetos `< 64 KiB` | FMEM | **<= 450 / 720** | `--wrap=malloc` deriva `>= 64 KiB` a DMEM |

### 5.2 Perfil Base `/data/dkb-ps5/dkb.ini`

```ini
[display]
output_res = 1920x1080
upscaler = fsr3
frame_gen = off
frame_gen_by = fsr3
vk_present = fifo

[input]
pad_prompts = playstation
coop = 1

[performance]
astc_bc = 1
astc_bc1 = 1
gpl = 0
feedback = restart
replay_threads = 0
mirror_budget = 1536
tex_vram_pressure = 85
mem_avail_reserve_mb = 220
mem_commit_reserve_mb = 0
vk_subgroup_pin = 1
```

---

## 6. Arquitectura de Flujo de Datos y Manejo de Errores

```mermaid
flowchart LR
    G["Dump externo (/data/dkb-ps5/game/)"] --> FS["fs_host.c / romfs.c + dkb_platform_ps5.c"]
    FS --> CPU["Guest x86_64 + kernel.c"]
    CPU --> MEM["dkb_mem_ps5.c (DMEM 12016 MiB / FMEM 720 MiB)"]
    CPU --> NVN["nvn2_lower.cpp + gfx_shader.c (shader-cache.pack)"]
    NVN --> VK["vk_exec*.c -> dkb_vk_dispatch.c + dkb_radv_fixes.h"]
    VK --> RADV["libvulkan_radeon.ps5.a (NAVI21)"]
    RADV --> FG["dkb_fg_bridge.c (FSR 3.1 / FI HUDLess / eval FSR 4.1.2 Lite)"]
    FG --> DISP["dkb_display_ps5.c -> libSceVideoOut"]
    CPU --> AUD["audio_mixer.c -> dkb_audio_ps5.c (240<->256) -> libSceAudioOut"]
    CPU --> VID["ov_movie.c -> dkb_video_ps5.c (VP9) -> NV12"]
    PAD["libScePad (DualSense 1P/2P/IMU)"] --> INP["dkb_input_ps5.c -> dkb_sdl_shim.c -> input.c"]
    INP --> CPU
```

### 6.1 Manejo Determinista de Errores
- **Presión de memoria (`plat_mem_avail() < 220 MiB`):** `vk_mem_pressure.c` dispara purga de texturas según `tex_vram_pressure = 85`, libera recursos ociosos (`vk_fsr3_idle_release` / `vk_fsr3fi_release`) y llama a `plat_mem_trim()`.
- **`VK_ERROR_DEVICE_LOST` / Cuelgue GPU:** `vk_crumbs.c` registra el último marcador `TOP_OF_PIPE`/`BOTTOM_OF_PIPE` vía `VK_AMD_buffer_marker` y el anillo `VK_CRUMB_BIND` en `/data/dkb-ps5/logs/dkb.log`; el watchdog detecta stalls de envío antes del pánico del kernel y `DKB_SKIP_SHADER` permite aislar el shader culpable en Fase 2.
- **Fallos de capacidades opcionales:** Ausencia de `VK_EXT_external_memory_host` activa `shadow_on = 1`; fallo de `plat_intr_stop` activa `async_preempt = 0`; ausencia de `VK_EXT_descriptor_buffer` o `computeDerivativeGroupLinear` fuerza fallback de `dkb_fg_bridge.c` hacia `vk_fsr3.c`/`vk_fsr3fi.c`.

---

## 7. Plan de Ejecución en 4 Fases, Verificación y Puntos de Rollback

```mermaid
flowchart LR
    P0["Fase 0: Toolchain + smoke/dkb_ps5_smoke.c (phase-0-verified)"]
    P1["Fase 1: dkb_platform_ps5.c + dkb_mem_ps5.c + nnMain headless (phase-1-verified)"]
    P2["Fase 2: dkb_vk_dispatch.c + shader-cache.pack + RADV 1er frame (phase-2-verified)"]
    P3["Fase 3: DualSense 1P/2P + Audio/VP9 + FG avanzado + PS5DkbBuilder (phase-3-verified)"]

    P0 -->|"vk_caps congelados + ext_mem_host decidido"| P1
    P1 -->|"nnMain headless + saves/ + suelo 220 MiB OK"| P2
    P2 -->|"15+ min sin DEVICE_LOST + HUDLess OK"| P3
```

1. **Fase 0 — Toolchain y Smoke Test (`phase-0-verified`):** Esqueleto `dkb-ps5-recomp/`, `ps5-dkb.ld`, `param.json` (`PPSA99200`, `0x140040`), script de higiene de nombres y ejecución de `smoke/dkb_ps5_smoke.c` en PS5 real capturando la tupla `vk_caps` y el soporte real de `VK_EXT_external_memory_host`.
2. **Fase 1 — Plataforma, Memoria y Arranque Headless `nnMain` (`phase-1-verified`):** Implementación completa de `dkb_platform_ps5.c` y `dkb_mem_ps5.c` (pilas `2/4 MiB`, tabla dispersa de 2 niveles, `--wrap=malloc`, `16 KiB`, suelo `220 MiB`) y arranque headless de `nnMain` montando `base + updates/458752 + dlc/040074a01bf13001` con guardado en `/data/dkb-ps5/saves/`.
3. **Fase 2 — Shaders, RADV `NAVI21` y Primer Frame Jugable (`phase-2-verified`):** `dkb_vk_dispatch.c`, `dkb_display_ps5.c`, `dkb_radv_fixes.h`, `shader-cache.pack` offline alineado a `dkb_xlate.id` y `vk_caps`, `vk_astc_bc1.c`, `vk_fsr3.c`/`vk_fsr3fi.c` HUDLess y diagnóstico `DKB_SKIP_SHADER` + `vk_crumbs.c` + watchdog.
4. **Fase 3 — DualSense, Audio/Video, FG Avanzado y `PS5DkbBuilder` (`phase-3-verified`):** `dkb_input_ps5.c` (1P/2P + SixAxis + prompts PlayStation), `dkb_audio_ps5.c` (anillo `240↔256` + `libopus`), `dkb_video_ps5.c` (`libvpx` / `libavcodec.a` + `libdav1d.a` / eval `libSceVideodec2`), `dkb_fg_bridge.c` (eval FG neural 2x/3x + FSR 4.1.2 Lite + HDR10 PQ) y `PS5DkbBuilder` AppImage + FTP seguro.

---

## 8. Higiene de Nombres y Restricciones Legales

- Cero apariciones de identificadores heredados de otros proyectos o Title IDs ajenos en código, scripts, configuración o documentación.
- Cero activos con copyright (juegos, RomFS, ExeFS, claves, shaders propietarios) dentro de `dkb-ps5-recomp`.
- Licencia uniforme `GPL-3.0-or-later` compatible con `dkb-pc-recomp`.
