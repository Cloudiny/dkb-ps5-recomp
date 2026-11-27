# Fase 3 — DualSense, Audio/Video, Frame Generation Avanzado y `PS5DkbBuilder`

- **Criterio de entrada:** Fase 2 en verde (`phase-2-verified`) con línea base jugable estable, telemetría de frametime y DMEM `>= 220 MiB` libres.
- **Documentos relacionados:** [ARCHITECTURE.md](../ARCHITECTURE.md) · [Especificación formal](../superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md) · [Anterior: Fase 2](PHASE_2_SHADERS_RADV_FRAME.md)
- **Checkpoint de rollback:** `phase-3-verified`

---

## 1. Objetivo y Alcance de Fase 3

Completar la experiencia nativa en PS5 Fat/Slim con entrada DualSense 1P/2P y SixAxis, salida de audio 48 kHz sin chasquidos + decodificación Opus, reproducción de video VP9, evaluación controlada de Frame Generation neural 2x/3x + FSR 4.1.2 Lite + HDR10 PQ, y la herramienta de usuario en PC `PS5DkbBuilder` (AppImage + despliegue FTP seguro).

---

## 2. Entrada DualSense 1P/2P, SixAxis y Prompts PlayStation (`dkb_input_ps5.c`, `dkb_sdl_shim.c`)

- **`ps5/dkb_input_ps5.c`:**
  - Implementa `runtime/input_wsys.h` (`ikb_foreground`, `ikb_down`, `ikb_escape`, `ikb_captured`, `ikb_mouse_take`, `ikb_cursor_update`, `ikb_menu_closed`, más auxiliares `input_key_char`, `input_flight_key`, `input_cursor_suspend`, `input_cursor_released`).
  - Lee mandos DualSense mediante `libScePad`:
    - **1P y 2P (`coop = 1`):** mapeo completo de botones (`SOUTH/EAST/WEST/NORTH`), sticks analógicos, gatillos adaptativos/analógicos L2/R2 y `PAD_TOUCHPAD`.
    - **SixAxis (IMU 6 ejes):** giroscopio y acelerómetro entregados a `SDL_GetGamepadSensorData` (`runtime/input.c:14`).
    - **Vibración / háptica:** traduce `SDL_RumbleGamepad` a motores de vibración DualSense.
    - **Prompts PlayStation:** `pad_prompts = playstation` en `/data/dkb-ps5/dkb.ini`.
- **`ps5/dkb_sdl_shim.c`:**
  - Shim mínimo de ABI `<SDL3/SDL.h>` que enruta `SDL_Init*` y Gamepad/Sensors/Rumble hacia `dkb_input_ps5.c` y Audio Streams hacia `dkb_audio_ps5.c`, sin modificar `runtime/input.c` ni `runtime/audio_mixer.c`.

---

## 3. Audio 48 kHz + Opus y Video VP9 (`dkb_audio_ps5.c`, `dkb_video_ps5.c`)

1. **`ps5/dkb_audio_ps5.c` (para `runtime/audio_mixer.c` y `audren.c`):**
   - `audio_mixer.c` produce PCM F32 a `48 kHz` (estéreo / 5.1, anillo SPSC lock-free `RING_FRAMES = 16384`, `OUT_MAX = 6`) vía `SDL_OpenAudioDeviceStream`, `SDL_PutAudioStreamData`, `SDL_GetAudioDeviceFormat`, `SDL_ResumeAudioStreamDevice`.
   - `dkb_audio_ps5.c` abre `libSceAudioOut`/`libSceAudioOut2` (paquetes hardware de `256` muestras) mediante un **anillo puente `240↔256`** con hilo dedicado de drenaje que reporta periodo múltiplo de `240` (`480` frames) hacia `audio_mixer.c:238-252`, evitando reaperturas forzadas del stream y eliminando chasquidos en bordes de bloque.
   - Para decodificación Opus (`nn::codec`), enlaza estáticamente los objetos `libopus` incluidos en `third_party/ps5-sdk/`.
2. **`ps5/dkb_video_ps5.c` (para `runtime/ov_movie.c`):**
   - `ov_movie.c` reemplaza los 20 símbolos mangled de `movie::Decoder` (`movie_symbols[MOVIE_ENTRIES]`) y convierte I420→NV12 mediante SSE2 (`_mm_unpacklo_epi8`/`_mm_unpackhi_epi8` en líneas 208–214, compatible con `-march=znver2`).
   - El backend VP9 estático para `x86_64-sie-ps5` soporta enlace con `libvpx` (`vpx_codec_dec_init`, `vpx_codec_vp9_dx()`, `VP9D_SET_ROW_MT`, `VPX_THREADS = 4`) y/o las librerías estáticas `libavcodec.a` + `libdav1d.a` disponibles en el toolchain PS5.
   - Incluye gancho evaluativo opcional hacia decodificación hardware `libSceVideodec2`.

---

## 4. Frame Generation Avanzado y HDR10 PQ (`ps5/dkb_fg_bridge.c`)

```mermaid
flowchart TD
    IN["Imagen renderizada + HUDLess (vk_fsr3fi_note_picture)"] --> CHK{"NAVI21 soporta descriptor_buffer + computeDerivativeGroupLinear y DMEM ok?"}
    CHK -->|"No o desactivado en dkb.ini"| FSR3["Ruta estable: vk_fsr3.c + vk_fsr3fi.c (2x HUDLess)"]
    CHK -->|"Si y flags habilitados"| EVAL["Evaluacion SDK: FSR 4.1.2 Lite + FG neural 2x/3x"]
    EVAL -->|"Estable sin artefactos"| OUT["libSceVideoOut (SDR / HDR10 PQ)"]
    FSR3 --> OUT
```

1. **Evaluación de FSR 4.1.2 Lite (`vk_fsr4.c` + `dkb_fg_bridge.c`):**
   - Elimina cualquier `dlopen("amd_fidelityfx_upscaler_vk.so")` (`vk_fsr4.c:220`).
   - Enlaza estáticamente el proveedor FSR 4.1.2 Lite del SDK únicamente si `NAVI21` expone `VK_EXT_descriptor_buffer` y `VK_KHR_compute_shader_derivatives` (`computeDerivativeGroupLinear`), respetando el presupuesto de `250 – 550 MiB` DMEM en `1080p–1440p`.
2. **Evaluación de FG neural 2x/3x:**
   - Integrado como backend opcional en `dkb_fg_bridge.c` aprovechando la captura HUDLess (`vk_fsr3fi_note_picture` / `hudless_img[2]`) para evitar distorsión en elementos de interfaz en modos `2x` y `3x`.
3. **HDR10 PQ:**
   - Ajuste de metadatos y espacio de color entre `vk_hdr.c` (`VK_EXT_hdr_metadata`) y `libSceVideoOut` bajo `dkb_display_ps5.c`.
4. **Conmutación y degradación determinista:**
   - Si alguna prueba A/B muestra sobrecosto de DMEM (`< 220 MiB` libres), artefactos en HUD o inestabilidad en `NAVI21`, se desactiva por configuración (`upscaler = fsr3`, `frame_gen = off`, `hdr = 0`) o en tiempo de compilación (`DKB_PS5_ENABLE_FSR4_LITE=0`, `DKB_PS5_ENABLE_NEURAL_FG=0`).

---

## 5. Herramienta de Empaquetado y Despliegue: `PS5DkbBuilder` (AppImage + FTP Seguro)

Para mantener `dkb-ps5-recomp` libre de activos con copyright (`GPL-3.0-or-later`), el usuario final utiliza `PS5DkbBuilder` (AppImage autónomo en PC Linux):

1. **Entradas externas de solo lectura:** apunta al dump legal del usuario (`base + updates/458752 + dlc/040074a01bf13001`).
2. **Pretraducción offline verificada:** ejecuta el traductor fijando exactamente la tupla `vk_caps` de PS5 (Fase 0) y verifica/empaqueta `shader-cache.pack` (`"TKSPACK1"`) junto con `dkb_xlate.id` (64 hex chars).
3. **Generación de payload:** ensambla localmente `/data/homebrew/PPSA99200/` (`eboot.bin`, `sce_sys/param.json` con `attribute3 = 0x140040`, `icon0.png`) y la estructura inicial de `/data/dkb-ps5/` (`dkb.ini`, `shader-cache/`, `saves/`, `mesa-cache/`, `logs/`).
4. **Despliegue FTP seguro:** transfiere a la PS5 mediante escritura atómica por archivo temporal + renombrado y verificación de tamaño/checksum, sin sobrescribir `/data/dkb-ps5/saves/` existentes ni `dkb.ini` personalizado salvo petición explícita.

---

## 6. Puerta de Verificación (Exit Gate)

Fase 3 se considera completada cuando:
- Sesiones prolongadas (**> 60 min**) en PS5 Fat/Slim con DualSense 1P/2P, SixAxis y audio 48 kHz sin underruns continuos ni desincronización de video VP9.
- Comparativa A/B documentada frente a `phase-2-verified` (frametime, latencia de entrada, consumo térmico/DMEM con suelo `>= 220 MiB`, ausencia de ghosting en HUD con FG 2x/3x o FSR 4.1.2 Lite).
- Despliegue limpio de extremo a extremo desde `PS5DkbBuilder` AppImage vía FTP seguro en una consola sin configuración previa, conservando `0` activos con copyright en el repositorio git.

---

## 7. Checkpoint y Protocolo de Rollback

- **Etiqueta git:** `phase-3-verified`
- **Rollback granular en runtime (`dkb.ini`):**
  - Desactivar HDR10 PQ → `hdr = 0`.
  - Desactivar FG avanzado / FSR 4.1.2 Lite → `frame_gen = off`, `upscaler = fsr3`.
- **Rollback en compilación:** `DKB_PS5_ENABLE_FSR4_LITE=0`, `DKB_PS5_ENABLE_NEURAL_FG=0`.
- **Rollback de fase:** volver a `phase-2-verified` restablece la línea base jugable anterior manteniendo intactos shaders, memoria y plataforma.
