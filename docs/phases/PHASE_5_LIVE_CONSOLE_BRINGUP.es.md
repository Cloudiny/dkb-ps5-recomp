> 🌐 **Idioma / Language:** **Español** | [English](PHASE_5_LIVE_CONSOLE_BRINGUP.md)

# Fase 5 — Bring-Up en Consola PS5 Real, UMA Zero-Copy, 0 Misses Offline y Arte Personalizable en PS5DkbBuilder

**Estado:** Gameplay 3D a 1080p verificado (`54.4–57.9 FPS`, 0 shader misses offline) · **Gameplay 3D a 1440p (`2560x1440`) verificado (`50.5–56.0 FPS`, `GPU busy 5.38 ms`, `0.00 ms` esperas de shaders/pipelines, 0 shader misses offline)**  
**Hardware Objetivo:** PlayStation 5 Fat/Slim (`RADV NAVI21`, Vulkan 1.4, `12,016 MiB` DMEM / `696 MiB` FMEM)  
**Title ID:** `PPSA99200` (Nintendo Switch 2 v3.2.0 / `dkb458752`)

---

## 1. Causas Raíz Diagnosticadas y Corregidas en Hardware Real

### 1.1 Carrera de Zeroing en Demand-Commit Concurrente (`ps5/dkb_mem_ps5.c`)
- **Síntoma:** Fallos intermitentes de puntero nulo al cargar escenarios en páginas guest `0x3b5bxxxxx` (`main+0x432d0` y `sdk+0x147510` `nn::os::LockMutex(0x198)`).
- **Causa Raíz:** `ensure_unit_backed_locked()` mapeaba una unidad física nueva de 64 KiB de DMEM directamente en la VA compartida `unit_addr` con `DKB_HW_PROT_RW` *antes* de llamar a `memset(unit_addr, 0, 64K)`, exponiendo páginas sin limpiar a otros hilos guest concurrentes.
- **Solución:** Mapear la nueva unidad de 64 KiB en una VA temporal privada (`tmp = NULL`), limpiarla con `memset(tmp, 0, 64K)`, desmapear `tmp` y solo entonces mapearla en `unit_addr` con la protección exacta de 16 KiB.
- **Verificación:** Eliminó por completo ambos fallos (0 crashes en >9,500 cuadros 3D a 1080p y >11,600 cuadros en DK Artist 1440p).

### 1.2 Activación de UMA Zero-Copy (`DKB_SHADOW=0` en `ps5/dkb_platform_ps5.c`)
- **Síntoma:** Gameplay 3D lento (~`9.6 FPS`, `replay ~250 ms/cuadro`, ~69 GB copiados cada 20 s, `dmem_free ~2.8 GiB`).
- **Causa Raíz:** `vk_memory.c` dejaba `shadow_on = 1` por defecto fuera de Windows/macOS, duplicando pools visibles para CPU y copiando decenas de GiB/s pese a que RADV NAVI21 en PS5 soporta `VK_EXT_external_memory_host` (`UMA_ZERO_COPY_OK`).
- **Solución:** Fijar `setenv("DKB_SHADOW", "0", 0);` en `dkb_ps5_init_platform()`.
- **Verificación (Ingot Isle 3D a 1080p):**
  - El rendimiento saltó de **`9.6 FPS` → `54.4–57.9 FPS`** (`1% low 49.4 FPS`).
  - Se recuperaron **`+3.22 GiB` de DMEM** (`6,031 MiB` libres en caverna 3D; `9,642 MiB` libres en título).

### 1.3 Descubrimiento de Shaders en Vivo → Verificación 100% Offline sin Misses
- **Síntoma:** Faltaban shaders de UI, fuentes y minimapa en las primeras corridas porque `seed-nvn2.bin` solo pre-traduce enlaces de texturas 2D por defecto.
- **Solución:** Puente TCP opcional y controlado por archivo (`/data/dkb-ps5/dkb_xlate` con `tcp://<host>:<port>`) en `plat_child_*()` (`ps5/dkb_platform_ps5.c`, con `sa.sin_len = sizeof(sa)` para FreeBSD). Se tradujeron los 72 shaders faltantes directamente a `/data/dkb-ps5/shader-cache/`, se apagó el servidor en PC, se **borró `/data/dkb-ps5/dkb_xlate` de la PS5** y se relanzó 100% offline.
- **Verificación:** **`0` shader misses** offline en título, menús, Ingot Isle 3D, destrucción de vóxeles, menú de pausa, overlay del port y decodificación de video VP9 por FFmpeg (`960x540 NV12`), con fuentes nítidas en español y prompts PlayStation (`△`, `✕`, `○`, `□`, `≡`).

### 1.4 Arnés Autónomo de Pruebas (Cero Sobrecarga sin Archivos Disparadores)
- **Inyección de Controles (`ps5/dkb_input_ps5.c`, `ps5/dkb_sdl_shim.c`):** `/data/dkb-ps5/cmd_input.txt` con botones, sticks analógicos y keepalive virtual de 15 s cuando el DualSense físico está dormido.
- **Captura del Swapchain (`ps5/dkb_fg_bridge.c`):** `/data/dkb-ps5/snap.flag` captura `snap.png` en vivo desde Vulkan.
- **Playbook Reutilizable:** Documentado en [PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.es.md](../PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.es.md) y [PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.md](../PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.md).

### 1.5 Branding Nativo PS5 del Menú Overlay (`scripts/build_runtime_ps5.py`)
- `stage_ps5_branded_source()` prepara copias con branding PS5 de `ui/menu.cpp` y `ui_text.c` en `build/<mode>/ps5_ui/` al compilar, manteniendo el repositorio upstream `dkb-pc-recomp` 100% intacto.
- Verificado visualmente en PS5 real: muestra `DONKEY KONG BANANZA · PS5 RECOMP`, `DKB PS5 Recomp 0.1.0-ps5` y `for PlayStation 5.`.

### 1.6 Arte Personalizable, Tema Obsidian & Gold y Soporte Carpeta/Archivo en `PS5DkbBuilder`
- **Origen dual (Carpeta o Archivo):** `builder/game_source.py` acepta tanto carpetas descomprimidas (`exefs/` + `romfs/`) como contenedores/archivos únicos (`.nup`, `.nx`, `.xci`, `.nsp`, `.zip`, `.7z`, `.tar*`) con protección contra path traversal y caché por sello.
- **Partidas Guardadas Independientes por Usuario PS5 (`ps5/dkb_platform_ps5.c`):** Consulta `sceUserServiceGetInitialUser()` al arranque y aísla automáticamente las partidas por perfil de PS5 en `/data/dkb-ps5/saves/user_<uid_hex>/` vía `DKB_PROFILE_DIR`.
- **Interfaz PyQt6 Obsidian & Gold (`builder/gui.py`):** Diseño bilingüe ES/EN con tipografía elegante y pestañas en tema Obsidian & Gold, controles de portada y logo (`icon0.png`, `pic0.png`, `pic1.png`) y ruta de salida escribible garantizada en modo AppImage.
- **Higiene Legal Estricta:** Cero archivos con derechos de autor (juegos, claves, shaders, `eboot.bin`, portadas ni logos de terceros) en Git ni dentro del AppImage.

---

## 2. Resumen de Benchmarks en PS5 Real

| Resolución y Modo | Escena | FPS Promedio | 1% Low | DMEM Libre | FMEM Libre | Misses Offline | Estabilidad |
|---|---|---:|---:|---:|---:|---:|---|
| `1920x1080 @ 60Hz` (FSR 3.1 `1280x720→1920x1080`) | Pantalla de Título | `60.0` | `58.0` | `9,642 MiB` | `183 MiB` | `0` | Verificado (`floor_ok=1`) |
| `1920x1080 @ 60Hz` (FSR 3.1 `1280x720→1920x1080`) | Ingot Isle 3D + Vóxeles + VP9 | `54.4–57.9` | `49.4` | `6,031 MiB` | `87–107 MiB` | `0` | Verificado (>9,500 cuadros, 0 crashes) |
| `2560x1440 @ 60Hz` (FSR 3.1 `1707x960→2560x1440`) | Pantalla de Título | `60.0` | `58.0` | `9,299 MiB` | `183 MiB` | `0` | Verificado (`floor_ok=1`) |
| `2560x1440 @ 60Hz` (FSR 3.1 `1707x960→2560x1440`) | DK Artist 3D (Esculpido Vóxel) | `59.9` | `57.1` | `7,809 MiB` | `107 MiB` | `2` (modo nuevo) | Verificado (11,619 cuadros, 0 crashes) |
| `2560x1440 @ 60Hz` (FSR 3.1 `1707x960→2560x1440`) | Ingot Isle 3D + Destrucción Vóxel | `50.5–56.0` | `36.4` (incl. carga) | `5,726 MiB` | `105 MiB` | `0` | Verificado (8,963+ cuadros, `GPU busy 5.38 ms`, `0.00 ms` esperas, 0 crashes) |
