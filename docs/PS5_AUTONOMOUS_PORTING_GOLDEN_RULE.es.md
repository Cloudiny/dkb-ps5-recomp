> 🌐 **Idioma / Language:** **Español** | [English](PS5_AUTONOMOUS_PORTING_GOLDEN_RULE.md)

# Regla de Oro para Ports Autónomos de Switch 1 y Switch 2 a PS5

**Ámbito:** Playbook estándar y reutilizable para todos los ports nativos de recompilación estática de Nintendo Switch 1 / Switch 2 a PlayStation 5 (Fat/Slim/Pro) usando PS5 Homebrew SDK + Vulkan RADV NAVI21.  
**Probado en hardware real:** *Donkey Kong Bananza* (`PPSA99200`, Switch 2 v3.2.0 / `dkb458752`) en PS5 Fat/Slim — 1080p 3D a `54.4–57.9 FPS`, `0` shader misses offline, `6,031 MiB` DMEM libre y `0` crashes tras más de 9,500 cuadros.

---

## 1. Higiene Legal, de Credenciales y de Upstream (No Negociable)

1. **Cero Archivos con Derechos de Autor en Git o AppImages:** Nunca commitear ni empaquetar volcados de juego (`exefs/`, `romfs/`, `.xci`, `.nsp`, `.nup`, `.nx`), claves (`prod.keys`, `title.keys`), cachés de shaders compilados (`*.spv`, `*.pack`), binarios `eboot.bin` con código del juego, ni portadas/logos de terceros.
2. **Repositorio Upstream 100% Limpio:** Nunca modificar el repositorio upstream de PC (`dkb-pc-recomp`). Aplicar branding PS5 o overrides únicamente mediante archivos en staging en tiempo de compilación (ej. `build/<mode>/ps5_ui/`).
3. **Arte Personalizado Opcional por el Usuario:** Los builders/AppImages entregan arte geométrico procedural por defecto y exponen controles opcionales de portada y logo (`icon0.png` 512×512, `pic0.png` 1920×1080, `pic1.png` 1920×1080) que se aplican localmente o directo a `/data/homebrew/<TITLE_ID>/sce_sys/` en la PS5.
4. **Nunca Guardar Secretos en Git:** Mantener tokens de FTP / Orbit Play / APIs estrictamente fuera del repositorio (ej. `~/.orbit-play-token.json`, `chmod 600`) y jamás imprimir credenciales en logs o archivos Markdown.
5. **Despliegue Seguro de Partidas Guardadas:** Nunca tocar ni borrar `/data/<port>/saves/` en la PS5. Nunca modificar el `NP Environment` de la consola.

---

## 2. Invariantes de Hardware y Runtime PS5 (Fat/Slim — RADV NAVI21)

1. **UMA Zero-Copy (`DKB_SHADOW=0`):** La PS5 comparte memoria unificada CPU/GPU con `VK_EXT_external_memory_host` (`UMA_ZERO_COPY_OK`). Fijar `setenv("DKB_SHADOW", "0", 0);` al inicio de la plataforma; de lo contrario, el sombreado/copiado de pools de PC desperdicia ~3 GiB de DMEM y decenas de GiB/s por segundo (bajando el rendimiento de ~57 FPS a ~9 FPS).
2. **Demand-Commit Libre de Races (Zeroing en VA Privada Temporal):** Al respaldar nuevas unidades físicas de 64 KiB en DMEM para el espacio virtual guest, mapear primero el DMEM en una VA temporal privada (`tmp = NULL`), ejecutar `memset(tmp, 0, 64K)`, llamar `sceKernelMunmap(tmp, 64K)` y **solo después** mapearla en la VA compartida `unit_addr` con las protecciones exactas de 16 KiB (`RW`/`RO`/`NONE`). Así se eliminan por completo los crashes por páginas sin limpiar en hilos concurrentes.
3. **Configuración Segura de RADV NAVI21:** `gpl = 0`, `replay_threads = 0`, `async_preempt = 0`, `astc_bc = 1`, `astc_bc1 = 1`, `vk_subgroup_pin = 1`, `memory = import`.
4. **Higiene de Mando DualSense en Reposo:** Filtrar los slots desconectados en `SDL_GetGamepads()` mediante `dkb_pad_slot_connected()` y mantener un keepalive de mando virtual de 15 segundos durante la inyección autónoma de botones/sticks para que el juego responda incluso con el DualSense físico apagado.

---

## 3. Bucle Autónomo de Despliegue, Lanzamiento y Pruebas en PS5

Todo port Switch 1 / Switch 2 → PS5 debe incluir estos 5 hooks ligeros activados únicamente por archivo (cero sobrecarga cuando los archivos disparadores no existen en `/data/<port>/`):

| Mecanismo | Archivo Disparador / Endpoint | Propósito |
|---|---|---|
| **1. Despliegue FTP y Logs** | `ftpsrv` en `<PS5_IP>:2121` | Subir `eboot.bin` firmado, `dkb.ini`, arte `sce_sys/`, `romfs.bin`, `shader-cache.pack`; descargar `logs/*.log` y `snap.png`. |
| **2. Cierre Remoto Limpio** | `/data/<port>/exit.flag` | El hilo watchdog revisa cada 100 ms; borra la bandera (`unlink`) y llama `_exit(0)`. Esperar **5 segundos** a que ShellUI desregistre el título antes de relanzar (evita `409 game_failed`). |
| **3. Lanzamiento Autónomo** | Orbit Play Helper `http://<PS5_IP>:34179` | Autenticado con la trust `key` persistente (`~/.orbit-play-token.json`, `0600`). Seguir siempre el protocolo de 4 pasos para nunca recibir `409 busy`. |
| **4. Inyección de Botones y Sticks** | `/data/<port>/cmd_input.txt` | Consultado cada 150 ms en `pad_poll()`, borrado inmediatamente. Soporta `<BTN> <hold_ms>` (`CROSS`, `CIRCLE`, `SQUARE`, `TRIANGLE`, `UP/DOWN/LEFT/RIGHT`, `OPTIONS`, `CREATE`, `L1..R3`, o máscara hex `0x100008`) y `STICK_L <x> <y> <hold_ms>` / `STICK_R <x> <y> <hold_ms>` (`-32767..32767`). |
| **5. Captura del Swapchain en Vivo** | `/data/<port>/snap.flag` | El watchdog llama `vk_present_capture(1)`, espera hasta 500 ms por `vk_present_captured()`, convierte BGRA→RGBA, guarda `/data/<port>/logs/snap.png` con `rt_write_png()` y desactiva la captura. Descargar por FTP e inspeccionar visualmente cada pantalla. |

### 3.1 Protocolo de Lanzamiento con Orbit Play Helper (Cero `409 busy` / Sin Re-Emparejar tras Reinicios)
Enviar siempre las cabeceras `X-Orbit-Play-Client: 1` y `Authorization: Bearer <key>`, con cuerpo POST vacío `b""` (nunca `{}`):
- **Trust Key Persistente:** Usar `tok["key"]` de `~/.orbit-play-token.json` (`0600`) como credencial Bearer (NO el `token` efímero de sesión). La trust `key` sobrevive a reinicios completos de la PS5 sin pedir de nuevo código de 6 dígitos.
1. `GET /v1/session` → extraer `proof` (reintentar 1 s si responde `409 busy` mientras expira un lease previo).
2. `POST /v1/session` con cabecera `X-Orbit-Play-Review: <proof>` → `200 {"state": "active"}`.
3. `POST /v1/games/<TITLE_ID>/launch` con cabecera `X-Orbit-Play-Review: <proof>` → `200 {"state": "started"}`.
4. **Llamar inmediatamente `POST /v1/session/end`** con cabecera `X-Orbit-Play-Review: <proof>` → `200 {"state": "released"}` para que reinicios posteriores adquieran sesión en 0 ms.

### 3.2 Ciclo Estándar de Prueba Autónoma y Reglas de Reposo / Panic
```text
1. Subir /data/<port>/exit.flag por FTP -> esperar 5 s
2. Borrar banderas viejas + subir nuevo eboot.bin / dkb.ini por FTP (~100 MiB/s)
3. Lanzar <TITLE_ID> vía Orbit Play Helper (GET session -> POST session -> POST launch -> POST session/end)
4. Esperar arranque -> subir snap.flag -> bajar snap.png e inspeccionar visualmente título/UI/fuentes
5. Si el DualSense está dormido, enviar pulso inocuo de despertar (ej. `R3 50`) + esperar 0.7 s para que el keepalive virtual de 15 s registre el mando antes de enviar `CROSS`/`STICK_L`/`TRIANGLE`/`0x100008`
6. Subir snap.flag tras cada transición -> inspeccionar cada PNG + logs/frametime/dmem_free/fmem_free
7. Regla Post-Panic: Si la PS5 sufre un kernel panic y reinicia, descargar SIEMPRE `/data/<port>/logs/*.log` por FTP ANTES de relanzar el juego para conservar el log previo al fallo.
```

---

## 4. Protocolo de Caché de Shaders (0 Misses Offline)

Dado que la PS5 no puede lanzar subprocesos locales de traducción (`fork`/`exec`), seguir siempre este flujo en dos etapas:

1. **Etapa 1 — Pre-Traducción Offline de Semilla (PC Host):**
   - Extraer todos los shaders NVN/NVN2 del volcado local (`seed-nvn2.bin`).
   - Ejecutar la preparación bloqueada a las capacidades reales de PS5 (`docs/ps5_vk_caps.json`: `f64=1, sbuf=0, sg=64,32,32,64, gather=8`).
   - Empaquetar en `shader-cache.pack` + `shader-prepared.bin`, subir a `/data/<port>/shader-cache/` y fijar `xlate_id` en `dkb.ini`.
2. **Etapa 2 — Descubrimiento Remoto en Vivo (Solo Desarrollo) → Bloqueo 100% Offline:**
   - Las semillas asumen texturas `2D` por defecto; fuentes UI, arreglos `2D-array`, texturas 3D/cube y variantes dinámicas faltarán la primera vez en ejecución.
   - Habilitar en `plat_child_start()` un transporte TCP controlado por archivo (`/data/<port>/dkb_xlate` con contenido `tcp://<host>:<port>`) usando un puerto LAN ya abierto (nunca debilitar el firewall del host) hacia `dkb_xlate --serve` en PC; cada `.spv` + `.res.json` devuelto se guarda permanentemente en `/data/<port>/shader-cache/`.
   - Recorrer de forma autónoma arranque → menús → título → gameplay 3D → pausa → menú overlay → mapa.
   - **Compuerta de Verificación Offline:** Detener el servidor en PC, **borrar `/data/<port>/dkb_xlate` de la PS5**, relanzar, jugar el recorrido completo y exigir:
     ```bash
     grep -c "translation failed\|translator unavailable" dkb.log  # DEBE SER 0
     ```

---

## 5. Compuerta Multi-Resolución y Pre-Commit

Antes de etiquetar o publicar cualquier hito:
1. **Prueba en Consola Real 1080p (`1920x1080 @ 60Hz`):** `0` shader misses offline, `0` crashes, verificación visual de título + menús + gameplay 3D + menú overlay (`PS5 RECOMP`) + prompts PlayStation, registrando `mean fps`, `1% low`, `dmem_free` y `fmem_free` (`floor_ok=1`).
2. **Prueba en Consola Real 1440p (`2560x1440 @ 60Hz`):** Verificar modo nativo `VK_KHR_display 2560x1440`, captura PNG completa y telemetría de memoria/FPS.
3. **Suite Automatizada e Higiene Legal:**
   - `pytest -q` → **100% PASS**.
   - Auditoría de nombres y copyright → cero tokens ajenos, cero archivos de juego/claves/portadas en Git o AppImage.
   - Repo upstream `git status` → **100% limpio**.
   - `ps5-native-tool self --inspect` → `integrity: valid`, `0` símbolos `U` sin resolver.
   - Sincronización dual limpia (`git push all main --tags`).

---

## 6. Portada 4K en Menú PS5 (`shadowmount`), Saves por Usuario y Estándar del AppImage

1. **Fondo 4K del Menú PS5 (`shadowmount` — Esquema Exacto de 4 Archivos):**
   - `shadowmount` copia `/data/homebrew/<TITLE_ID>/sce_sys/` → `/user/appmeta/<TITLE_ID>/`.
   - PS5 ShellUI muestra el fondo 4K completo **solo** cuando `sce_sys/` incluye `pic0.dds` y `pic1.dds` en **`3840x2160` `DX10` `DXGI_FORMAT_BC7_UNORM` (`dxgi_fmt=98`, `8,294,548` bytes exactos)** junto con `icon0.png` (`512x512`) y `param.json` (sin dejar `pic0.png`/`pic1.png` en conflicto en `appmeta`). Reutilizar `builder/bc7_dds.py` directamente.
2. **Partidas Guardadas Independientes por Usuario PS5:**
   - Consultar `sceUserServiceGetInitialUser(&uid)` al arrancar y aislar las partidas en `/data/<port>/saves/user_<uid_hex>/` para que cada perfil de PS5 tenga sus propios saves.
3. **Disciplina de `FMEM` (`720 MiB`):**
   - Registrar siempre tanto `dmem_free` como `fmem_free` en el watchdog. Vigilar que `fmem_free` mantenga margen (`>= 100 MiB`) en transiciones entre modos y pruebas a 1440p.
4. **Estándar del Builder AppImage e Higiene del Repositorio:**
   - Reutilizar la base de `dkb-ps5-recomp/builder/`: interfaz PyQt6 Obsidian & Gold (bilingüe ES/EN), soporte unificado de **Carpeta O Archivo** (`.nup`/`.nx`/`.xci`/`.nsp`/`.zip`/`.7z`/`.tar*`), generador 4K `BC7_UNORM` integrado (`builder/bc7_dds.py`), ruta de salida escribible en modo AppImage (nunca `/tmp/.mount_*`), despliegue FTP save-safe, documentación **100% bilingüe ES + EN** (`README.md`, `CREDITS.md`, `LICENSE`, `docs/`) y **cero rutas personales hardcodeadas ni archivos con derechos de autor** (compuerta `git grep` + `pytest` antes de cada push/release).
