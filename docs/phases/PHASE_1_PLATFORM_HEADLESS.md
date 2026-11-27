# Fase 1 — Capa Plataforma PS5, Gestor de Memoria y Arranque Headless de `nnMain`

- **Criterio de entrada:** Fase 0 en verde (`phase-0-verified`) con la tupla `vk_caps` capturada y `plat_intr_stop` validado en consola real.
- **Documentos relacionados:** [ARCHITECTURE.md](../ARCHITECTURE.md) · [Especificación formal](../superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md) · [Anterior: Fase 0](PHASE_0_TOOLCHAIN_SMOKE.md) · [Siguiente: Fase 2](PHASE_2_SHADERS_RADV_FRAME.md)
- **Checkpoint de rollback:** `phase-1-verified`

---

## 1. Objetivo y Alcance de Fase 1

Implementar de forma completa la capa de abstracción de sistema operativo y memoria virtual (`ps5/dkb_platform_ps5.c` y `ps5/dkb_mem_ps5.c`) para los 9 grupos de API definidos en `runtime/platform/platform.h` (559 líneas), permitiendo enlazar el núcleo CPU/kernel/FS de `dkb-pc-recomp` (`kernel.c`, `memory.c`, `fs_host.c`, `romfs.c`) y ejecutar el arranque headless de `nnMain` en PS5 Fat/Slim antes de habilitar el renderizado Vulkan completo.

---

## 2. Arquitectura de `ps5/dkb_platform_ps5.c`

Implementa íntegramente `runtime/platform/platform.h`:

1. **Hilos, afinidad Zen 2 y topes de pila (líneas 17–43, 82–98):**
   - `platform.h:25` declara `PLAT_STACK_DEFAULT (16u << 20)`. En PS5, donde las pilas `scePthread` consumen Flexible Memory (`720 MiB` totales), 25–30 hilos agotarían `~480 MiB` de FMEM antes de cargar la primera escena.
   - **Regla obligatoria:** `dkb_platform_ps5.c` limita las pilas de hilos trabajadores host a **`2 MiB`** y las pilas de hilos guest levantados a **`4 MiB`**; cualquier pila solicitada `> 2 MiB` por encima del tope se asigna explícitamente sobre Direct Memory mediante `scePthreadAttrSetstack`.
   - Implementa `plat_thread_new`, `plat_thread_new_ex`, `plat_thread_spawn`, `plat_thread_join`, `plat_thread_join_ns`, `plat_thread_detach`, `plat_thread_affinity`, `plat_cpu_count`, `plat_cpu_usable`, `plat_thread_cpu_ns`, `plat_cpu_cores`, `plat_process_affinity`, `plat_thread_priority*`, `plat_yield` y `plat_pause` (`_mm_pause()`).
2. **Preemption asíncrona (`plat_intr_*`, líneas 44–60):**
   - `plat_intr_self`, `plat_intr_free`, `plat_intr_stop(PlatIntr *t, uint64_t *rip, uint64_t *rsp)`, `plat_intr_resume(PlatIntr *t, uint64_t to)`.
   - En PS5, el manejador de señal extrae `ucontext_t->uc_mcontext.mc_rip` y `mc_rsp` (no `gregs[REG_RIP]` de `linux.c:208`).
   - Conmutador de seguridad: si el entorno de consola restringe la entrega de señales entre núcleos, `async_preempt = 0` en `/data/dkb-ps5/dkb.ini` desactiva la interrupción asíncrona de forma segura.
3. **Fibras cooperativas (líneas 73–81):**
   - `plat_fiber_self`, `plat_fiber_unself`, `plat_fiber_new`, `plat_fiber_switch`, `plat_fiber_free` reutilizando la secuencia x86_64 System V (`plat_fiber_swap` en `runtime/platform/linux.c:281-300`, guardando `rbp`, `rbx`, `r12`–`r15`, `mxcsr`, `x87 cw`).
4. **Tiempo, sincronización y atómicos (líneas 100–202):**
   - Relojes de alta resolución sobre `sceKernelClockGettime` (`plat_now_ns`, `plat_counter`, `plat_counter_hz`, `plat_timer_1ms`, `plat_sleep_ns`, `plat_wait_ns` con `PLAT_WAIT_LATE_NS = 60000u`, `plat_sleep_ms`).
   - Primitivas `PlatMutex` (`PLAT_MUTEX_INIT`, semántica RW no recursiva), `PlatCond` (`PLAT_COND_INIT`), `PlatRMutex`, `PlatOnce`, `PlatEvent` y atómicos `__atomic_*` (`PLAT_SC = __ATOMIC_SEQ_CST`).
5. **Sistema de archivos, save-data, locale y procesos hijo (líneas 299–559):**
   - Implementa `plat_file_*`, lectura posicional multi-hilo `PlatFile` (`plat_file_open`, `plat_file_open_unbuffered`, `plat_file_pread`, `plat_file_map`) y capa save-data `plat_fs_*` para `fs_host.c` apuntando a `/data/dkb-ps5/saves/`.
   - Idioma/región vía `sceSystemServiceParamGetInt` (`plat_ui_language`, `plat_user_locale`).
   - `plat_child_start()` retorna siempre `NULL` con `*err = ENOSYS` (PS5 carece de `posix_spawn`).
   - Stubs limpios: `plat_clipboard_set` → `0`, `plat_open_folder` → `0`.

---

## 3. Arquitectura de `ps5/dkb_mem_ps5.c`

```mermaid
flowchart TD
    REQ["Peticion de memoria (malloc / plat_mem_reserve / plat_mem_commit)"] --> CHECK{"Tamano >= 64 KiB o reserva guest < 2^39?"}
    CHECK -->|"No (< 64 KiB)"| FMEM["Flexible Memory (720 MiB totales, <= 450 MiB objetivo)"]
    CHECK -->|"Si (>= 64 KiB o VA guest)"| DMEM["Direct Memory (12,016 MiB totales)"]
    DMEM --> PT["Tabla dispersa de 2 niveles por bloques de 2 MiB"]
    PT --> GRAN["Permiso logico por 4 KiB -> union permisiva en HW 16 KiB (0x4000)"]
    DMEM --> FLOOR{"DMEM libre < 220 MiB?"}
    FLOOR -->|"Si"| TRIM["plat_mem_avail() dispara vk_mem_pressure.c + plat_mem_trim()"]
    FLOOR -->|"No"| OK["Commit/mapa concedido"]
```

### Reglas Estrictas del Subsistema de Memoria
1. **Redirección `--wrap` a Direct Memory:**
   - El enlazador envuelve `malloc`, `calloc`, `realloc`, `free`, `posix_memalign` y `aligned_alloc`.
   - Toda asignación `>= 64 KiB` se atiende desde un asignador de arenas respaldado por Direct Memory (`12,016 MiB`), preservando los `720 MiB` de FMEM para el SO, `libc`, pilas `2–4 MiB` y metadatos pequeños.
2. **Tabla dispersa de páginas de 2 niveles (eliminación de tabla plana `128 MiB`):**
   - `linux.c:863` reserva `128 MiB` planos para `pstate` (`PS_LIMIT / 4096`), lo que desperdicia ~18% de FMEM.
   - `dkb_mem_ps5.c` sustituye `pstate` por un índice de 2 niveles por bloques de `2 MiB`, comprometiendo descriptores únicamente para regiones reservadas activas bajo `2^39`.
3. **Granularidad hardware de `16 KiB` (`0x4000`) vs `4 KiB` (`0x1000`):**
   - `sceKernelMprotect` y `sceKernelMapDirectMemory2` operan en páginas de `16 KiB`, y PS5 carece de `userfaultfd` y `PAGEMAP_SCAN`.
   - Las regiones `mem_freeze` de `memory.c` (`2 MiB`) son múltiplos exactos de `16 KiB` y se sellan directamente.
   - Para `plat_mem_protect` sobre rangos sub-`16 KiB`, `dkb_mem_ps5.c` conserva el estado lógico de cada una de las 4 subpáginas de `4 KiB` y aplica en hardware la unión más permisiva del bloque de `16 KiB` (jamás revoca acceso a una subpágina vecina viva).
   - `plat_mem_access_hook()` retorna `0` (`DKB_WB_LAZY=0`) y los 9 hooks exclusivos de Windows (`plat_mem_lazy*`, `plat_mem_probe_hooks`, `plat_mem_fault_ret_hook`) son no-ops.
   - `plat_mem_written()` usa inicialmente seguimiento write-protect de `16 KiB`, con conmutador de rollback inmediato a `UINT64_MAX` (modo untracked seguro) si provoca tormentas de fallos.
4. **Suelo de seguridad obligatorio (`DKB_PS5_MEM_FLOOR_MB = 220`):**
   - `plat_mem_avail()` descuenta `220 MiB` de reserva fija (`mem_avail_reserve_mb = 220`, `mem_commit_reserve_mb = 0`, `has_swap = 0`) para garantizar holgura frente a command buffers RADV y swapchain sin provocar OOM del kernel PS5.

---

## 4. Arranque Headless de `nnMain` (Base + Update + DLC)

En Fase 1 se enlaza el núcleo guest recompilado, HOS (`kernel.c`, `memory.c`, `fs_host.c`, `romfs.c`) y los stubs gráficos mínimos necesarios para que el hilo principal llegue a `nnMain` y complete el montaje de contenido sin depender aún del pipeline RADV completo:

- **Estructura externa de solo lectura bajo `/data/dkb-ps5/game/`:**
  - `base/` — contenido base del usuario.
  - `updates/458752/` — actualización montada sobre el sistema de archivos virtual HOS.
  - `dlc/040074a01bf13001/` — paquete DLC montado en RomFS/AOC.
- **Persistencia:** escritura y lectura verificada de metadatos y ranuras de guardado en `/data/dkb-ps5/saves/`.
- **Nota legal:** ningún archivo de `base/`, `updates/458752/` ni `dlc/040074a01bf13001/` forma parte del repositorio `dkb-ps5-recomp`.

---

## 5. Puerta de Verificación (Exit Gate)

Fase 1 supera la puerta de verificación únicamente cuando en hardware PS5 Fat/Slim real:
- `nnMain` arranca en modo headless montando `base + updates/458752 + dlc/040074a01bf13001` sin abortos de memoria virtual ni violaciones de protección `16 KiB`.
- El consumo de FMEM se mantiene `<= 450 MiB / 720 MiB` con todos los hilos de kernel/FS activos y pilas acotadas a `2 MiB` / `4 MiB`.
- La prueba de estrés verifica que `plat_mem_avail()` respeta `DKB_PS5_MEM_FLOOR_MB = 220` y dispara `plat_mem_trim()` sin OOM.
- Los hilos cooperativos (`plat_fiber_*`), mutex RW, condvars y guardado HOS en `/data/dkb-ps5/saves/` superan validación tras reinicio de la aplicación.

---

## 6. Checkpoint y Protocolo de Rollback

- **Etiqueta git:** `phase-1-verified`
- **Conmutadores de mitigación sin revertir código:**
  - Fallos en `plat_intr_stop` durante ejecución multi-hilo → fijar `async_preempt = 0` en `/data/dkb-ps5/dkb.ini`.
  - Sobrecosto en seguimiento de escritura `16 KiB` → conmutar `plat_mem_written()` a `UINT64_MAX`.
- **Rollback total de Fase 2 hacia Fase 1:** ante cualquier regresión de Vulkan/RADV en Fase 2, volver a `phase-1-verified` mantiene intacta toda la capa `platform.h`, el asignador DMEM/FMEM y el arranque headless de `nnMain`.
