> 🌐 **Idioma / Language:** **Español** | [English](PORT_INVENTORY.en.md)

# Inventario Empírico del Port `dkb-pc-recomp` → PS5

- **Upstream:** `../dkb-pc-recomp`
- **Archivo RADV:** `third_party/ps5-sdk/kit/lib/libvulkan_radeon.ps5.a`
- **`vk_icdGetInstanceProcAddr` exportado:** `True`
- **Total APIs `plat_*` catalogadas:** `202`

## Extensiones Vulkan Obligatorias (`runtime/vk_device.c:k_required_ext[]`)

| Extensión | Presente en `libvulkan_radeon.ps5.a` |
|---|---|
| `VK_KHR_swapchain` | OK |
| `VK_KHR_push_descriptor` | OK |
| `VK_EXT_depth_clip_control` | OK |
| `VK_EXT_external_memory_host` | OK |

## Extensiones Clave Opcionales y Diagnóstico RADV

| Extensión | Presente en `libvulkan_radeon.ps5.a` |
|---|---|
| `VK_EXT_mesh_shader` | OK |
| `VK_KHR_display` | OK |
| `VK_EXT_descriptor_buffer` | OK |
| `VK_AMD_buffer_marker` | OK |
| `VK_EXT_external_memory_host` | OK |
| `VK_EXT_memory_budget` | OK |
| `VK_EXT_hdr_metadata` | OK |
| `VK_EXT_graphics_pipeline_library` | OK |
| `VK_KHR_compute_shader_derivatives` | OK |

## Catálogo de Grupos `runtime/platform/platform.h`

### `telemetry_child` (26)

`plat_child_read`, `plat_child_start`, `plat_child_stop`, `plat_child_write`, `plat_commit_info`, `plat_cpu_load`, `plat_gpu_load`, `plat_load_close`, `plat_load_open`, `plat_mem_avail`, `plat_mem_info`, `plat_mem_resident`, `plat_mem_trim`, `plat_mem_walk`, `plat_op_begin`, `plat_op_begin_`, `plat_op_end`, `plat_op_end_`, `plat_op_name`, `plat_op_overlap`, `plat_op_role`, `plat_op_role_name`, `plat_op_totals`, `plat_op_trace`, `plat_self_cpu_ns`, `plat_vm_stats`

### `threads` (18)

`plat_cpu_cores`, `plat_cpu_count`, `plat_cpu_usable`, `plat_pause`, `plat_process_affinity`, `plat_thread_affinity`, `plat_thread_cpu_ns`, `plat_thread_detach`, `plat_thread_id`, `plat_thread_join`, `plat_thread_join_ns`, `plat_thread_new`, `plat_thread_new_ex`, `plat_thread_priority`, `plat_thread_priority_get`, `plat_thread_set_priority`, `plat_thread_spawn`, `plat_yield`

### `intr` (5)

`plat_intr_free`, `plat_intr_resume`, `plat_intr_return`, `plat_intr_self`, `plat_intr_stop`

### `fibers` (5)

`plat_fiber_free`, `plat_fiber_new`, `plat_fiber_self`, `plat_fiber_switch`, `plat_fiber_unself`

### `time` (11)

`plat_console_hide`, `plat_counter`, `plat_counter_hz`, `plat_now_ms`, `plat_now_ns`, `plat_scale`, `plat_scaled`, `plat_sleep_ms`, `plat_sleep_ns`, `plat_timer_1ms`, `plat_wait_ns`

### `sync_atomics` (39)

`plat_add32`, `plat_add64`, `plat_cas32`, `plat_cas64`, `plat_casp`, `plat_cond_broadcast`, `plat_cond_init`, `plat_cond_signal`, `plat_cond_wait`, `plat_cond_wait_ms`, `plat_cond_wait_ns`, `plat_dec32`, `plat_dec64`, `plat_event_init`, `plat_event_reset`, `plat_event_set`, `plat_event_wait`, `plat_event_wait_ns`, `plat_inc32`, `plat_inc64`, `plat_mutex_init`, `plat_mutex_lock`, `plat_mutex_lock_shared`, `plat_mutex_trylock`, `plat_mutex_trylock_shared`, `plat_mutex_unlock`, `plat_mutex_unlock_shared`, `plat_once`, `plat_or64`, `plat_rmutex_lock`, `plat_rmutex_release`, `plat_rmutex_retake`, `plat_rmutex_trylock`, `plat_rmutex_unlock`, `plat_xadd32`, `plat_xadd64`, `plat_xchg32`, `plat_xchg64`, `plat_xchgp`

### `virtual_mem` (28)

`plat_aligned_alloc`, `plat_aligned_free`, `plat_crash_dump`, `plat_crash_hook`, `plat_mem_access_hook`, `plat_mem_alloc`, `plat_mem_commit`, `plat_mem_decommit`, `plat_mem_fault_hook`, `plat_mem_fault_ret_hook`, `plat_mem_lazy`, `plat_mem_lazy_chunk`, `plat_mem_lazy_commit_hook`, `plat_mem_lazy_failure`, `plat_mem_lazy_faults`, `plat_mem_lazy_mark`, `plat_mem_lazy_run`, `plat_mem_prewrite`, `plat_mem_probe_hooks`, `plat_mem_protect`, `plat_mem_read`, `plat_mem_readable`, `plat_mem_reserve`, `plat_mem_reserve_in`, `plat_mem_seal`, `plat_mem_state`, `plat_mem_written`, `plat_reexec`

### `process_random` (13)

`plat_exit`, `plat_gmtime`, `plat_local_time`, `plat_localtime`, `plat_process_cpu_ns`, `plat_process_id`, `plat_process_memory`, `plat_process_uptime_ns`, `plat_random`, `plat_run_self`, `plat_setenv`, `plat_tz_west`, `plat_unix_time_ns`

### `files_fs` (57)

`plat_append_open`, `plat_append_write`, `plat_clipboard_set`, `plat_dir_exists`, `plat_exe_base`, `plat_exe_path`, `plat_file_close`, `plat_file_delete`, `plat_file_exists`, `plat_file_flush`, `plat_file_fsync`, `plat_file_id`, `plat_file_list`, `plat_file_map`, `plat_file_mkdir_p`, `plat_file_open`, `plat_file_open_unbuffered`, `plat_file_pread`, `plat_file_pwrite`, `plat_file_read`, `plat_file_replace`, `plat_file_replace_cache`, `plat_file_set_readonly`, `plat_file_set_size`, `plat_file_size`, `plat_file_sync`, `plat_file_truncate`, `plat_file_write`, `plat_file_write_atomic`, `plat_file_write_cache`, `plat_font_path`, `plat_fs_busy_reason`, `plat_fs_create`, `plat_fs_kind`, `plat_fs_link`, `plat_fs_links`, `plat_fs_list`, `plat_fs_mkdir`, `plat_fs_open`, `plat_fs_rename`, `plat_fs_rmdir`, `plat_fs_sync_dir`, `plat_fs_unlink`, `plat_fseek64`, `plat_ftell64`, `plat_full_path`, `plat_getenv`, `plat_last_sep`, `plat_lib_open`, `plat_lib_sym`, `plat_module_of`, `plat_open_folder`, `plat_os_version`, `plat_stderr_path`, `plat_temp_dir`, `plat_ui_language`, `plat_user_locale`
