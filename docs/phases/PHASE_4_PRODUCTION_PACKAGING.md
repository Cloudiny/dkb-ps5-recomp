> 🌐 **Idioma / Language:** **Español** | [English](PHASE_4_PRODUCTION_PACKAGING.en.md)

# Fase 4 — Empaquetado de Producción (`PS5DkbBuilder` AppImage), Shaders y Despliegue PS5 Fat/Slim

- **Criterio de entrada:** Fase 3 en verde (`phase-3-verified`) con runtime Vulkan/RADV completo (`127` TUs), periféricos DualSense/Audio/VP9, puente FG/FSR4 y paquete `builder/` verificados.
- **Documentos relacionados:** [ARCHITECTURE.md](../ARCHITECTURE.md) · [Especificación formal](../superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md) · [Anterior: Fase 3](PHASE_3_DUALSENSE_FG_BUILDER.md)
- **Checkpoint de rollback:** `phase-4-verified`

---

## 1. Objetivo y Alcance de Fase 4

Consolidar el empaquetado de producción libre de archivos del juego (`GPL-3.0-or-later`) mediante:

1. Verificación en host del traductor NativeAOT `dkb_xlate` (`.NET 10.0.114`) y generación determinista del manifiesto de caché de shaders PS5 (`build/shader-cache/ps5_shader_manifest.json`).
2. Generación de ambas variantes de parches de botones PlayStation (`build/romfs-patches-ps/` para disposición occidental y `build/romfs-patches-ps-nintendo/` para disposición Nintendo).
3. Empaquetado autónomo de `PS5DkbBuilder` en formato Linux x86_64 AppImage (`out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage` + `.sha256`) mediante `scripts/make_appimage.py`, con verificación estricta de higiene antes y después de empaquetar (`assert_appdir_clean` + `unsquashfs -l`).
4. Guía completa de instalación y despliegue seguro por FTP en PS5 Fat/Slim (`PPSA99200`).

---

## 2. Traductor NativeAOT `dkb_xlate` y Caché de Shaders PS5

`scripts/prepare_ps5_shaders.py` fija la tupla de capacidades Vulkan de PS5 (`docs/ps5_vk_caps.json`) y valida el traductor host compilado con `.NET 10.0.114`:

- **Binario NativeAOT:** `build/xlate/dkb_xlate` (`3,550,824 bytes`, `3.39 MiB`).
- **Identificador base (`dkb_xlate.id`):** `f1ed00a965b0b03aaa2203f527a6fc8e4c1592e0ba18928bb19d10d93bcece4f` (`65 bytes` con salto de línea).
- **Sonda NVN2:** `probe-nvn2-c0: passed (6 checks)` (`probe_returncode = 0`, `serve_eof_returncode = 0`, `verified = true`).
- **Effective PS5 `xlate_id`:** `86ba76ef1050f7548de26c7d98245dd11aca9d2b98ce505a5585d81a62c6d68d` (registrado en `build/shader-cache/ps5_shader_manifest.json`, `1,173 bytes`).
- **Variables fijadas para RADV `NAVI21`:** `DKB_VK_NO_FLOAT64=0`, `DKB_VK_SSBO_ALIGN=0`, `DKB_VK_SUBGROUP_PIN=1`, `DKB_VK_SUBGROUP=32`, `DKB_GATHER_BIAS=8`, `DKB_GPL=0`, `DKB_FEEDBACK=restart`.

---

## 3. Parches de Prompts PlayStation (`romfs-patches-ps` y `romfs-patches-ps-nintendo`)

Generados mediante `scripts/gen_ps_prompts.py` desde los archivos de fuentes originales externos del usuario sin incluir ningún `.bfarc.zs` en el repositorio git:

| Directorio de salida | Disposición | Archivos generados | Manifiesto |
|---|---|---|---|
| `build/romfs-patches-ps/` | Occidental (`Cruz = A/Sur`) | `5` fuentes (`Font`, `Font_CNzh`, `Font_KRko`, `Font_THth`, `Font_TWzh` `.Nin_Ounce_NVN2.bfarc.zs`) | `manifest.tsv` (`955 bytes`) |
| `build/romfs-patches-ps-nintendo/` | Nintendo (`Círculo = A/Este`) | `5` fuentes (`Font`, `Font_CNzh`, `Font_KRko`, `Font_THth`, `Font_TWzh` `.Nin_Ounce_NVN2.bfarc.zs`) | `manifest.tsv` (`959 bytes`) |

---

## 4. Empaquetador AppImage (`scripts/make_appimage.py`)

`scripts/make_appimage.py` (`SPDX-License-Identifier: GPL-3.0-or-later`) prepara `build/AppDir/` y construye `out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage` con `appimagetool` (`ARCH=x86_64`, `--no-appstream` y respaldo automático `--appimage-extract-and-run` cuando FUSE no está disponible):

1. **Contenido empaquetado (`usr/share/dkb-ps5-recomp/`):**
   - Código fuente limpio: `builder/`, `scripts/`, `ps5/`, `docs/ps5_vk_caps.json`, `LICENSE`, `README.md` (sin `__pycache__` ni `*.pyc`).
   - Artefactos precompilados libres de activos del juego: `build/libdkbrt_ps5.a` (`10,346,760 bytes`), cabeceras aisladas dereferenciadas `build/ps5-headers/` (`vulkan`, `vk_video`, `opus`, `zstd.h`, `zstd_errors.h`, `vma`), `build/xlate/dkb_xlate` + `build/xlate/dkb_xlate.id`, y opcionalmente `third_party/ps5-sdk/` con `--bundle-sdk`.
2. **Metadatos y lanzador XDG:**
   - `PS5DkbBuilder.png` (`512x512`, generado proceduralmente por `builder.artwork.generate_dkb_artwork`) + `.DirIcon`.
   - `PS5DkbBuilder.desktop` (`Type=Application`, `Name=PS5DkbBuilder`, `Exec=AppRun`, `Icon=PS5DkbBuilder`).
   - `AppRun`: exporta `PYTHONPATH`, `PYTHONSAFEPATH=1`, `PYTHONDONTWRITEBYTECODE=1`, `DKB_APPIMAGE_ROOT` y `DKB_PS5_SDK_SRC` (si el SDK está incluido), ejecutando `python3 -m builder.gui "$@"` sin argumentos o con `--gui`, y `python3 -m builder.cli "$@"` para los demás subcomandos.
   - **Dependencia de entorno anfitrión (`~7 MiB`):** el AppImage compacto no empaqueta un intérprete CPython propio; utiliza el `python3` del sistema anfitrión (solo biblioteca estándar para toda la CLI, y `PyQt6` del sistema cuando se abre la interfaz gráfica).
3. **Barrera doble de higiene (`0` archivos del juego):**
   - Pre-empaquetado: `assert_appdir_clean(appdir)` aborta inmediatamente si detecta `.xci`, `.nsp`, `.nup`, `.keys`, `prod.keys`, `title.keys`, `romfs`, `exefs`, `eboot.bin`, `romfs-index.bin`, `aoc-index.bin`, `*.bfarc.zs`, `__pycache__`, `*.pyc`, `*.pyo` o tokens heredados.
   - Post-empaquetado: `list_appimage_squashfs()` ejecuta `unsquashfs -o <offset> -l` sobre el binario final confirmando `0` archivos prohibidos, `__pycache__`, `*.pyc` ni `*.pyo` dentro del SquashFS.

---

## 5. Guía de Instalación en PS5 Fat/Slim mediante `PS5DkbBuilder` AppImage

1. **Verificación previa y GUI en Linux:**
   ```bash
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --appimage-extract-and-run --check
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --appimage-extract-and-run --show-layout
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --appimage-extract-and-run --gui --lang es
   ```
   *(Si FUSE está habilitado en el sistema, se puede omitir `--appimage-extract-and-run`; sin argumentos ni `--gui`, el AppImage abre la GUI PyQt6 del sistema.)*
2. **Compilación local del paquete PS5 (`PPSA99200`) desde un volcado externo de solo lectura:**
   En modo AppImage, las rutas mutables por defecto (`--title-dir`, `--prompts-dir`, `--shaders-dir`) se anclan al directorio de trabajo actual (`$PWD`) en lugar del montaje de solo lectura, y `--build` requiere indicar el SDK y el repositorio base si no están embebidos ni en el directorio actual:
   ```bash
   DKB_PS5_SDK_SRC=/ruta/a/ps5-sdk DKB_UPSTREAM_SRC=/ruta/a/dkb-pc-recomp \
     ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --build \
       --game-dir /ruta/a/tu-volcado-legitimo \
       --res 1920x1080 --hz 60 --frame-gen off --include-prompts
   ```
3. **Simulación segura (`--dry-run`) y despliegue FTP a PS5 Fat/Slim (`ftpsrv` puerto `2121`):**
   ```bash
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --deploy-ftp <PS5_IP> --port 2121 --dry-run
   ./out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage --deploy-ftp <PS5_IP> --port 2121 --include-prompts --include-shaders
   ```
   *(También acepta `--title-dir <ruta>`, `--prompts-dir <ruta>` y `--shaders-dir <ruta>` para sobrescribir las rutas por defecto bajo `$PWD`.)*
   - El desplegador crea y escribe únicamente bajo `/data/homebrew/PPSA99200/` y `/data/dkb-ps5/`.
   - `/data/dkb-ps5/saves/` permanece protegido contra escritura y borrado.
   - `sce_sys/param.json` (`titleId: "PPSA99200"`, `attribute3: 0x140040`) se sube estrictamente al final para evitar registros incompletos en la consola.
4. **Copia del volcado del juego en consola:**
   - El usuario coloca su volcado legítimo de solo lectura bajo `/data/dkb-ps5/game/` (`base`, `updates/458752`, `dlc/040074a01bf13001`).

---

## 6. Resultados Empíricos Verificados (Fase 4)

| Artefacto / Verificación | Resultado Empírico |
| --- | --- |
| **Traductor NativeAOT `build/xlate/dkb_xlate`** | `.NET 10.0.114`, **`3,550,824 bytes` (`3.39 MiB`)**, `dkb_xlate.id` = `f1ed00a965b0b03aaa2203f527a6fc8e4c1592e0ba18928bb19d10d93bcece4f`, `probe-nvn2-c0: passed (6 checks)` |
| **Manifiesto de shaders PS5 (`build/shader-cache/ps5_shader_manifest.json`)** | `effective_ps5_xlate_id` = `86ba76ef1050f7548de26c7d98245dd11aca9d2b98ce505a5585d81a62c6d68d`, `defined_float_minmax = false`, `verified = true` |
| **Prompts PlayStation** | `build/romfs-patches-ps/` (`5` archivos `.bfarc.zs` + `manifest.tsv`) y `build/romfs-patches-ps-nintendo/` (`5` archivos `.bfarc.zs` + `manifest.tsv`) |
| **Runtime estático y FSELF** | `build/libdkbrt_ps5.a` = `10,346,760 bytes` (`9.87 MiB`); `out/PPSA99200-vulkan/eboot.bin` = `235,116,701 bytes` (`224.22 MiB`) |
| **AppImage `out/PS5DkbBuilder-v0.1.0-linux-x64.AppImage`** | **`7,334,392 bytes` (`6.99 MiB`)** · SHA-256: `3f1b82dcb780665a34e20a62ea04830dd05532a49b46a4956dcf63a70ddd7556` (`.sha256` verificada) |
| **Higiene SquashFS (`unsquashfs -o 944632 -l`)** | **`137` entradas** en `squashfs-root/`, **`0` archivos del juego/claves/dumps**, `0` `__pycache__`/`*.pyc`/`*.pyo`, `0` tokens heredados |
| **Ejecución en vivo del AppImage** | `--appimage-extract-and-run --check` (`exit 0`), `--show-layout` (`exit 0`) y `--gui --help` (`exit 0`) |
| **Upstream `dkb-pc-recomp`** | `0` modificaciones (`git status` limpio) |

---

## 7. Checkpoint y Protocolo de Rollback

- **Etiqueta git:** `phase-4-verified`
- **Reversión de empaquetado:** volver a `phase-3-verified` restablece la compilación nativa PS5 y el paquete `builder/` previos sin afectar `ps5/`, `scripts/` base ni `dkb-pc-recomp`.
