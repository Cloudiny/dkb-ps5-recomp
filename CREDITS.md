> 🌐 **Language / Idioma:** **English & Español (Bilingual)**

# Credits, Third-Party Licenses & Legal Notice / Créditos, Licencias de Terceros y Aviso Legal

---

## License / Licencia

- **EN:** `dkb-ps5-recomp` is distributed under the **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** — see [LICENSE](LICENSE). This matches the upstream license of [`dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp), which incorporates GPL-3.0-or-later Ampere shader lowering from Eglantine (Eden Emulator Project). All third-party components retain their respective original licenses. This license grants **no rights** to any copyrighted game data, executable code, artwork, or trademarks belonging to Nintendo or Sony Interactive Entertainment.
- **ES:** `dkb-ps5-recomp` se distribuye bajo la licencia **GNU General Public License v3.0 o posterior (`GPL-3.0-or-later`)** — consulta [LICENSE](LICENSE). Esta licencia coincide con el proyecto upstream [`dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp), que integra el lowering de shaders Ampere bajo GPL-3.0-or-later de Eglantine (Eden Emulator Project). Todos los componentes de terceros conservan sus licencias originales. Esta licencia **no otorga ningún derecho** sobre archivos del juego, ejecutables, arte o marcas registradas de Nintendo o Sony Interactive Entertainment.

---

## Upstream & Open-Source Credits / Créditos Upstream y de Código Abierto

| Project / Author | Role / Contribution (EN) | Rol / Contribución (ES) | License |
|---|---|---|---|
| **[Lucas-blip-png / `dkb-pc-recomp`](https://github.com/Lucas-blip-png/dkb-pc-recomp)** | Upstream static recompilation core, Horizon OS host, NVN2/Vulkan runtime, FSR 3.1/4 integration, and build tooling (`v0.5.2`, `bananza` branch) | Núcleo de recompilación estática upstream, host Horizon OS, runtime NVN2/Vulkan, integración FSR 3.1/4 y herramientas de compilación (`v0.5.2`, rama `bananza`) | `GPL-3.0-or-later` / `MIT` |
| **valentderah & upstream Switch recompilation contributors** | Foundational Horizon OS static-recompilation architecture and translator pipeline | Arquitectura base de recompilación estática de Horizon OS y pipeline de traducción | `MIT` |
| **[GRAnimated / DKBananza](https://github.com/GRAnimated/DKBananza)** | Game symbols and reverse-engineering research | Símbolos del juego e investigación de ingeniería inversa | Open Research |
| **[Eglantine (Eden Emulator Project)](https://git.eden-emu.dev/Franseven/PokeDinner-a-Eglantine-Fork)** | Ampere-to-Maxwell shader lowering and Switch 2 technical documentation | Lowering de shaders Ampere a Maxwell y documentación técnica de Switch 2 | `GPL-3.0-or-later` |
| **[Ryujinx](https://github.com/Ryujinx/Ryujinx)** | Shader translation core (`dkb_xlate`) | Núcleo de traducción de shaders (`dkb_xlate`) | `MIT` |
| **[MacNativeGames](https://github.com/ly05010419/MacNativeGames), [LAS Recomp](https://github.com/peiikai/LASRecomp), [nxnative](https://github.com/seedds/nxnative), [SavageWindRecomp](https://github.com/Revivedx/SavageWindRecomp), [deko3d (devkitPro)](https://github.com/devkitPro/deko3d)** | Foundational static-recompilation, extraction, and NVN reference work | Trabajo base de recompilación estática, extracción y referencia NVN | `MIT` / `Zlib` |
| **[Mesa RADV & NAK](https://gitlab.freedesktop.org/mesa/mesa)** | Open-source AMD RDNA 2 (`NAVI21`) Vulkan driver (`libvulkan_radeon.ps5.a`) and SM70+ shader encodings | Driver Vulkan abierto AMD RDNA 2 (`NAVI21`) (`libvulkan_radeon.ps5.a`) y codificación de shaders SM70+ | `MIT` |
| **PS5 Homebrew Community, OpenOrbis & `ftpsrv`** | PS5 Homebrew SDK, `x86_64-sie-ps5` toolchain, `ps5-native-tool`, and FTP deployment server | PS5 Homebrew SDK, toolchain `x86_64-sie-ps5`, `ps5-native-tool` y servidor FTP de despliegue | Open Source |
| **[saawant12 / `orbit-play-ps5`](https://github.com/saawant12/orbit-play-ps5)** | Orbit Play Helper used for autonomous on-console title launching during hardware bring-up | Orbit Play Helper usado para el lanzamiento autónomo en consola durante las pruebas | Open Source |
| **[AMD FidelityFX FSR 3.1](https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK)** | Temporal upscaling and frame interpolation compute shaders | Shaders de cómputo para reescalado temporal e interpolación de cuadros | `MIT` |
| **[FFmpeg](https://ffmpeg.org/) & [libvpx](https://chromium.googlesource.com/webm/libvpx)** | VP9 software video decoding for in-game tutorial movies | Decodificación de video VP9 por software para videos tutoriales del juego | `LGPL` / `BSD-3-Clause` |
| **[SciresM / `hactool`](https://github.com/SciresM/hactool) & [fab918 / `nxformat`](https://github.com/fab918/nxformat)** | Optional local container unpacking support (`.xci`/`.nsp`/`.nx`) | Soporte opcional de desempaquetado local de contenedores (`.xci`/`.nsp`/`.nx`) | `ISC` / `MIT` |
| **[Switchbrew](https://switchbrew.org/)** | Horizon OS & Switch 2 system interface documentation | Documentación de interfaces del sistema Horizon OS y Switch 2 | Community |
| **[PyQt6](https://riverbankcomputing.com/software/pyqt/) & [Pillow](https://python-pillow.org/)** | Desktop GUI and procedural/user-supplied PS5 Home Screen artwork tooling (`PS5DkbBuilder`) | Interfaz gráfica de escritorio y generación de arte PS5 (`PS5DkbBuilder`) | `GPL-3.0` / `MIT-CMU` |

---

## Trademark & Non-Affiliation Disclaimer / Aviso de Marcas y No Afiliación

- **EN:** `dkb-ps5-recomp` is an independent, non-commercial fan engineering project and is **not affiliated with, authorized by, or endorsed by Nintendo or Sony Interactive Entertainment**. *Donkey Kong Bananza* and *Nintendo Switch 2* are trademarks of Nintendo Co., Ltd. *PlayStation 5* and *DualSense* are trademarks of Sony Interactive Entertainment Inc. No copyrighted game assets, ROM dumps, encryption keys, or third-party artwork are distributed in this repository or its AppImage releases.
- **ES:** `dkb-ps5-recomp` es un proyecto independiente y sin fines de lucro; **no está afiliado, autorizado ni respaldado por Nintendo ni por Sony Interactive Entertainment**. *Donkey Kong Bananza* y *Nintendo Switch 2* son marcas registradas de Nintendo Co., Ltd. *PlayStation 5* y *DualSense* son marcas registradas de Sony Interactive Entertainment Inc. Ningún activo del juego, volcado, clave criptográfica ni arte de terceros con derechos de autor se distribuye en este repositorio ni en los releases AppImage.
