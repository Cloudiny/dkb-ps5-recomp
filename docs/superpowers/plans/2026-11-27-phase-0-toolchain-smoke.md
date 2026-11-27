# Phase 0 Toolchain & Smoke Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establecer el repositorio limpio `dkb-ps5-recomp`, el bootstrap del SDK PS5 (`x86_64-sie-ps5`), la auditoría empírica de `dkb-pc-recomp`, el scaffolding inicial en `ps5/`, el binario firmado `out/PPSA99200/eboot.bin` (`smoke/dkb_ps5_smoke.c`) para capturar `vk_caps` y probar `VK_EXT_external_memory_host` en PS5 real, y el desplegador FTP seguro.

**Architecture:** Se sigue estrictamente la separación en 3 capas definida en la especificación técnica sin modificar todavía ningún archivo de `dkb-pc-recomp`. Todo el scaffolding de Fase 0 vive aislado bajo `ps5/`, `smoke/`, `scripts/` y `tests/`, enlazando estáticamente `libvulkan_radeon.ps5.a` (`NAVI21`) y `libps5platform.a` mediante `ps5/ps5-dkb.ld` y `clang` / `ld.lld` / `ps5-native-tool` para empaquetar el título `PPSA99200` (`attribute3 = 0x140040`).

**Architecture Diagram:**

```mermaid
flowchart TD
    G["Guardia de Higiene & Legal (tests/test_naming_hygiene.py + README.md)"] --> SDK["Bootstrap SDK PS5 (scripts/setup_ps5_sdk.py -> third_party/ps5-sdk/)"]
    SDK --> AUD["Auditoria Upstream (scripts/audit_dkb_port.py -> docs/PORT_INVENTORY.md)"]
    SDK --> SCAF["Scaffolding PS5 & Linker (ps5/ps5-dkb.ld + ps5/dkb_*.{h,c})"]
    AUD --> SMOKE["Smoke FSELF (smoke/dkb_ps5_smoke.c + scripts/build_smoke_ps5.py)"]
    SCAF --> SMOKE
    SMOKE -->|"out/PPSA99200/eboot.bin + libc.prx + param.json"| FTP["Despliegue FTP Seguro (scripts/deploy_ftp.py)"]
    FTP -->|"PS5 Fat/Slim real -> vk_caps + ext_mem_host"| TAG["Checkpoint git: phase-0-verified"]
```

**Tech Stack:** Python 3.10+, `pytest`, `clang` (`x86_64-sie-ps5`, `-march=znver2`), `ld.lld`, `llvm-nm`, `ps5-native-tool`, Mesa RADV `NAVI21` estático (`libvulkan_radeon.ps5.a`), `libps5platform.a`, `ftplib` (FTP pasivo PS5).

**Spec:** [2026-11-27-dkb-ps5-architecture-design.md](file:///home/saul/Projects/dkb-ps5-recomp/docs/superpowers/specs/2026-11-27-dkb-ps5-architecture-design.md) · [PHASE_0_TOOLCHAIN_SMOKE.md](file:///home/saul/Projects/dkb-ps5-recomp/docs/phases/PHASE_0_TOOLCHAIN_SMOKE.md) · [ARCHITECTURE.md](file:///home/saul/Projects/dkb-ps5-recomp/docs/ARCHITECTURE.md)

**Tier:** Tier 2 Coupled

## Global Constraints

- **Title ID único:** `PPSA99200` (`conceptId = "99200"`, `contentId = "UP9000-PPSA99200_00-PS5DKBRECOMP0001"`).
- **Licencia uniforme:** `GPL-3.0-or-later` (`SPDX-License-Identifier: GPL-3.0-or-later`).
- **Cero activos con copyright:** Ningún binario del juego, clave o dump (`.xci`, `.nsp`, `.nup`, `.keys`, `romfs/`, `exefs/`) puede existir ni rastrearse dentro de `/home/saul/Projects/dkb-ps5-recomp`.
- **Higiene estricta de nombres:** Cero coincidencias por límite de palabra (`\b...\b`) de identificadores heredados ajenos a *Donkey Kong Bananza* en todo archivo rastreado (en `tests/test_naming_hygiene.py`, las cadenas prohibidas se ensamblan por concatenación literal para evitar falsos positivos en `grep`).
- **Parámetros de memoria PS5 Fat/Slim:** `attribute3 = 0x140040` (`1310784`), `flexibleMemorySize = 754974720` (`720 MiB`), `DKB_PS5_DMEM_TOTAL_MB = 12016`, `DKB_PS5_MEM_FLOOR_MB = 220`, `DKB_PS5_FMEM_BUDGET_MB = 450`, `has_swap = 0`.
- **ABI `x86_64-sie-ps5`:** `sizeof(wchar_t) == 2` (UTF-16), `-femulated-tls`, `-fno-plt`, `-fno-stack-protector`, `-fdenormal-fp-math=ieee`, `-ffp-contract=off`, páginas kernel de `16 KiB` (`0x4000`), espacio VA guest `< 2^39`.
- **Mitigaciones RADV `NAVI21` por defecto:** `gpl = 0`, `feedback = restart`, `replay_threads = 0`, `astc_bc = 1`, `astc_bc1 = 1`, `vk_subgroup_pin = 1`.
- **Escritura remota FTP restringida:** Únicamente `/data/homebrew/PPSA99200` y `/data/dkb-ps5`, rechazando cualquier path traversal o ruta externa antes de abrir comandos FTP.

---

### Task 1: Guardia Automatizada de Higiene de Nombres, Restricciones Legales y `README.md`

**Files:**
- Create: `/home/saul/Projects/dkb-ps5-recomp/tests/test_naming_hygiene.py`
- Create: `/home/saul/Projects/dkb-ps5-recomp/README.md`
- Reference (read-only): `/home/saul/Projects/dkb-ps5-recomp/.gitignore`

**Interfaces:**
- Consumes: Salida de `git ls-files -co --exclude-standard` en `/home/saul/Projects/dkb-ps5-recomp`.
- Produces: `scan_repo_hygiene(root: Path) -> list[str]`, `LEGACY_TOKENS`, `FORBIDDEN_EXTENSIONS`, `FORBIDDEN_DIRS`, suite `pytest` en `tests/test_naming_hygiene.py`, y documentación raíz `README.md`.

- [ ] **Step 1: Escribir el test fallido en `tests/test_naming_hygiene.py`**

Crear `/home/saul/Projects/dkb-ps5-recomp/tests/test_naming_hygiene.py`:

```python
from __future__ import annotations

import re
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Ensamblados por concatenacion para que ninguna busqueda literal dispare falsos positivos.
LEGACY_TOKENS: tuple[str, ...] = (
    "o" "ot",
    "l" "ongshot",
    "t" "otk",
    "hy" "rule",
    "PPSA" "99198",
    "PPSA" "99199",
)

LEGACY_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(tok) for tok in LEGACY_TOKENS) + r")\b",
    re.IGNORECASE,
)

FORBIDDEN_EXTENSIONS: tuple[str, ...] = (".xci", ".nsp", ".nup", ".keys")
FORBIDDEN_DIRS: tuple[str, ...] = ("romfs", "exefs")
EXCLUDED_FILENAMES: tuple[str, ...] = ("eboot.bin",)
SKIP_DIR_PARTS: frozenset[str] = frozenset(
    {".git", "third_party", "build", "out", ".pytest_cache", "__pycache__", ".venv"}
)


def _iter_repo_files(root: Path) -> list[Path]:
    git_dir = root / ".git"
    if git_dir.exists():
        res = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-co", "--exclude-standard"],
            capture_output=True,
            text=True,
            check=True,
        )
        paths: list[Path] = []
        for rel in res.stdout.splitlines():
            p = root / rel
            if p.is_file():
                paths.append(p)
        return paths

    return [
        p
        for p in root.rglob("*")
        if p.is_file() and not any(part in SKIP_DIR_PARTS for part in p.relative_to(root).parts)
    ]


def scan_repo_hygiene(root: Path) -> list[str]:
    violations: list[str] = []
    for path in _iter_repo_files(root):
        rel = path.relative_to(root)
        rel_posix = rel.as_posix()

        if rel.name.lower() in EXCLUDED_FILENAMES:
            continue

        lower_parts = [part.lower() for part in rel.parts[:-1]]
        for forbidden_dir in FORBIDDEN_DIRS:
            if forbidden_dir in lower_parts:
                violations.append(f"forbidden directory '{forbidden_dir}/' in {rel_posix}")

        if path.suffix.lower() in FORBIDDEN_EXTENSIONS or rel.name.lower() in (
            "prod.keys",
            "title.keys",
        ):
            violations.append(f"forbidden game dump/key artifact: {rel_posix}")

        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        for lineno, line in enumerate(text.splitlines(), start=1):
            match = LEGACY_PATTERN.search(line)
            if match:
                violations.append(
                    f"legacy token '{match.group(0)}' at {rel_posix}:{lineno}"
                )
    return violations


def test_detector_catches_forbidden_tokens_and_dumps(tmp_path: Path) -> None:
    (tmp_path / "clean.txt").write_text("dkb-ps5-recomp PPSA99200\n", encoding="utf-8")
    (tmp_path / "eboot.bin").write_bytes(b"\x00\x01ELF")
    assert scan_repo_hygiene(tmp_path) == []

    bad_src = tmp_path / "src" / "bad.c"
    bad_src.parent.mkdir(parents=True)
    bad_src.write_text(f"// legacy {LEGACY_TOKENS[0]} id {LEGACY_TOKENS[5]}\n", encoding="utf-8")

    bad_dump = tmp_path / "romfs" / "test.nsp"
    bad_dump.parent.mkdir(parents=True)
    bad_dump.write_bytes(b"dump")

    bad_keys = tmp_path / "prod.keys"
    bad_keys.write_text("key=00", encoding="utf-8")

    issues = scan_repo_hygiene(tmp_path)
    assert any("bad.c:1" in msg for msg in issues)
    assert any("romfs/" in msg for msg in issues)
    assert any("test.nsp" in msg for msg in issues)
    assert any("prod.keys" in msg for msg in issues)


def test_repo_has_zero_hygiene_violations() -> None:
    violations = scan_repo_hygiene(PROJECT_ROOT)
    assert violations == [], "Hygiene violations found:\n" + "\n".join(violations)


def test_readme_exists_with_title_id_and_license() -> None:
    readme = PROJECT_ROOT / "README.md"
    assert readme.is_file(), "README.md is missing"
    content = readme.read_text(encoding="utf-8")
    assert "dkb-ps5-recomp" in content
    assert "PPSA99200" in content
    assert "GPL-3.0-or-later" in content
    assert "Donkey Kong Bananza" in content
```

- [ ] **Step 2: Ejecutar pytest para confirmar el fallo esperado (RED)**

Run: `pytest tests/test_naming_hygiene.py -v`
Expected: FAIL en `test_readme_exists_with_title_id_and_license` con `AssertionError: README.md is missing`.

- [ ] **Step 3: Crear `README.md` limpio y bilingüe para `dkb-ps5-recomp`**

Crear `/home/saul/Projects/dkb-ps5-recomp/README.md`:

```markdown
# dkb-ps5-recomp

Recompilación estática nativa de *Donkey Kong Bananza* para **PlayStation 5 (Fat/Slim)** basada en la arquitectura de [dkb-pc-recomp](https://github.com/Lucas-blip-png/dkb-pc-recomp) (`v0.5.2`), compilada con `clang` (`x86_64-sie-ps5`, `-march=znver2`) y Mesa RADV `NAVI21` estático (`libvulkan_radeon.ps5.a`).

- **Title ID:** `PPSA99200` (`attribute3 = 0x140040` — `12,016 MiB` DMEM + `720 MiB` FMEM, `has_swap = 0`)
- **Licencia:** `GPL-3.0-or-later` ([LICENSE](LICENSE))
- **Idioma / Language:** Español & English

> [!IMPORTANT]
> **Cero archivos del juego / Zero game files included.**
> Este repositorio contiene exclusivamente código fuente, scripts de compilación, pruebas y documentación técnica. No incluye ni distribuirá volcados, claves criptográficas (`.xci`, `.nsp`, `.nup`, `.keys`), `romfs/` ni `exefs/`. Cada usuario debe aportar su propia copia legal en ruta externa (`/data/dkb-ps5/game/`).

## Arquitectura en 3 Capas / 3-Layer Architecture

1. **Capa 1 (`dkb-pc-recomp` upstream):** Núcleo guest AArch64→x86_64, kernel HOS, sistema de archivos, bajada NVN2→Vulkan (`nvn2_lower.cpp`, `gfx_shader.c`, `vk_*.c`), audio y video.
2. **Capa 2 (`ps5/`):** Adaptador nativo PS5 (`dkb_platform_ps5.c`, `dkb_mem_ps5.c`, `dkb_vk_dispatch.c`, `dkb_display_ps5.c`, `dkb_input_ps5.c`, `dkb_audio_ps5.c`, `dkb_video_ps5.c`, `ps5-dkb.ld`).
3. **Capa 3 (`third_party/ps5-sdk/` + RADV `NAVI21`):** Mitigaciones deterministas RDNA 2 (`dkb_radv_fixes.h`), caché offline `shader-cache.pack` (`dkb_xlate.id`) y puente FSR 3.1 / FG.

## Inicio Rápido Fase 0 / Phase 0 Quickstart

```bash
# 1. Validar higiene legal y de nombres
pytest tests/test_naming_hygiene.py -v

# 2. Enlazar el SDK PS5 local en third_party/ps5-sdk/
python3 scripts/setup_ps5_sdk.py --sdk-src /ruta/al/ps5-sdk

# 3. Auditar extensiones Vulkan y contratos upstream
python3 scripts/audit_dkb_port.py

# 4. Compilar y firmar el binario smoke PPSA99200
python3 scripts/build_smoke_ps5.py

# 5. Desplegar por FTP seguro a PS5 (solo /data/homebrew/PPSA99200 y /data/dkb-ps5)
python3 scripts/deploy_ftp.py --host <PS5_IP> --port 2121
```
```

- [ ] **Step 4: Ejecutar pytest para verificar que todas las pruebas de higiene pasan (GREEN)**

Run: `pytest tests/test_naming_hygiene.py -v`
Expected: PASS (3 passed: `test_detector_catches_forbidden_tokens_and_dumps`, `test_repo_has_zero_hygiene_violations`, `test_readme_exists_with_title_id_and_license`).

- [ ] **Step 5: Commit atómico**

```bash
git add tests/test_naming_hygiene.py README.md
git commit -m "chore: add naming hygiene guard and dkb-ps5-recomp README"
```

---

### Task 2: Bootstrap del SDK PS5 (`scripts/setup_ps5_sdk.py` + `tests/test_ps5_sdk.py`)

**Files:**
- Create: `/home/saul/Projects/dkb-ps5-recomp/scripts/setup_ps5_sdk.py`
- Create: `/home/saul/Projects/dkb-ps5-recomp/tests/test_ps5_sdk.py`

**Interfaces:**
- Consumes: Argumento CLI `--sdk-src` o variable de entorno `DKB_PS5_SDK_SRC` apuntando a un árbol SDK precompilado con `tools/bin/` y `kit/`.
- Produces: Enlace simbólico o copia limpia en `/home/saul/Projects/dkb-ps5-recomp/third_party/ps5-sdk/`, más funciones Python `resolve_sdk_source(sdk_src: Path | None, dest: Path) -> Path`, `stage_ps5_sdk(src: Path, dest: Path, mode: str = "symlink", force: bool = False) -> Path`, `verify_ps5_sdk(sdk_root: Path) -> dict[str, str]`.

- [ ] **Step 1: Escribir los tests fallidos en `tests/test_ps5_sdk.py`**

Crear `/home/saul/Projects/dkb-ps5-recomp/tests/test_ps5_sdk.py`:

```python
from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import setup_ps5_sdk  # noqa: E402


def _make_mock_sdk(root: Path, clang_version: str = "23.1.5") -> Path:
    tools_bin = root / "tools" / "bin"
    tools_bin.mkdir(parents=True, exist_ok=True)
    tool_outputs = {
        "clang": f"clang version {clang_version} (PS5 SIE target)",
        "ld.lld": "LLD 23.1.5 (compatible with GNU linkers)",
        "llvm-nm": "LLVM version 23.1.5",
        "ps5-native-tool": "ps5-native-tool usage: link | self",
    }
    for name, banner in tool_outputs.items():
        exe = tools_bin / name
        exe.write_text(f"#!/bin/sh\necho '{banner}'\n", encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

    kit = root / "kit"
    rel_files = [
        "kit.json",
        "lib/libvulkan_radeon.ps5.a",
        "lib/stubs/libSceAgc.so",
        "lib/stubs/libSceAgcDriver.so",
        "link/exported.txt",
        "link/native/ps5-pie.ld",
        "link/native/app-symbols.map",
        "link/radv-platform-local.map",
        "title/sce_module/libc.prx",
        "title/sce_sys/param.json",
        "sdk/target/lib/libps5platform.a",
        "obj/app_crt.o",
    ]
    for rel in rel_files:
        target = kit / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if rel == "kit.json":
            target.write_text(
                json.dumps({"target_flags": ["-target", "x86_64-sie-ps5"], "link": {"script": [], "flags": [], "inputs": []}}),
                encoding="utf-8",
            )
        elif rel == "title/sce_sys/param.json":
            target.write_text('{"titleId": "PPSA00000"}\n', encoding="utf-8")
        else:
            target.write_bytes(b"MOCK")
    return root


def test_stage_symlink_and_verify_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = _make_mock_sdk(tmp_path / "upstream-sdk")
    dest = tmp_path / "repo" / "third_party" / "ps5-sdk"
    monkeypatch.setenv("DKB_PS5_SDK_SRC", str(src))

    resolved = setup_ps5_sdk.resolve_sdk_source(None, dest)
    assert resolved == src

    staged = setup_ps5_sdk.stage_ps5_sdk(resolved, dest, mode="symlink")
    assert staged.is_symlink()
    assert staged.resolve() == src.resolve()

    info = setup_ps5_sdk.verify_ps5_sdk(staged)
    assert "23.1.5" in info["clang"]
    assert "LLD" in info["ld.lld"]
    assert "LLVM" in info["llvm-nm"]
    assert "ps5-native-tool" in info["ps5-native-tool"]


def test_stage_copy_and_detect_missing_radeon_archive(tmp_path: Path) -> None:
    src = _make_mock_sdk(tmp_path / "upstream-sdk")
    dest = tmp_path / "repo" / "third_party" / "ps5-sdk"

    staged = setup_ps5_sdk.stage_ps5_sdk(src, dest, mode="copy")
    assert not staged.is_symlink()
    assert (staged / "kit" / "lib" / "libvulkan_radeon.ps5.a").is_file()

    (staged / "kit" / "lib" / "libvulkan_radeon.ps5.a").unlink()
    with pytest.raises(FileNotFoundError, match="libvulkan_radeon.ps5.a"):
        setup_ps5_sdk.verify_ps5_sdk(staged)


def test_resolve_fails_without_source_when_dest_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DKB_PS5_SDK_SRC", raising=False)
    dest = tmp_path / "missing" / "third_party" / "ps5-sdk"
    with pytest.raises(ValueError, match="DKB_PS5_SDK_SRC"):
        setup_ps5_sdk.resolve_sdk_source(None, dest)
```

- [ ] **Step 2: Ejecutar pytest para verificar que falla (RED)**

Run: `pytest tests/test_ps5_sdk.py -v`
Expected: FAIL con `ModuleNotFoundError: No module named 'setup_ps5_sdk'`.

- [ ] **Step 3: Implementar `scripts/setup_ps5_sdk.py`**

Crear `/home/saul/Projects/dkb-ps5-recomp/scripts/setup_ps5_sdk.py`:

```python
#!/usr/bin/env python3
"""Stage and verify the local PS5 clang/lld/RADV SDK under third_party/ps5-sdk/."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEST = PROJECT_ROOT / "third_party" / "ps5-sdk"

REQUIRED_SDK_FILES: tuple[str, ...] = (
    "tools/bin/clang",
    "tools/bin/ld.lld",
    "tools/bin/llvm-nm",
    "tools/bin/ps5-native-tool",
    "kit/kit.json",
    "kit/lib/libvulkan_radeon.ps5.a",
    "kit/lib/stubs/libSceAgc.so",
    "kit/lib/stubs/libSceAgcDriver.so",
    "kit/link/exported.txt",
    "kit/link/native/ps5-pie.ld",
    "kit/link/native/app-symbols.map",
    "kit/link/radv-platform-local.map",
    "kit/title/sce_module/libc.prx",
    "kit/sdk/target/lib/libps5platform.a",
    "kit/obj/app_crt.o",
)


def resolve_sdk_source(sdk_src: Path | None, dest: Path) -> Path:
    if sdk_src is not None:
        return sdk_src.expanduser().resolve()
    env_src = os.environ.get("DKB_PS5_SDK_SRC", "").strip()
    if env_src:
        return Path(env_src).expanduser().resolve()
    if (dest / "kit" / "kit.json").is_file():
        return dest.resolve()
    raise ValueError(
        "PS5 SDK source not specified. Pass --sdk-src <path> or set DKB_PS5_SDK_SRC."
    )


def stage_ps5_sdk(
    src: Path,
    dest: Path = DEFAULT_DEST,
    mode: str = "symlink",
    force: bool = False,
) -> Path:
    if not src.is_dir():
        raise FileNotFoundError(f"PS5 SDK source directory not found: {src}")

    if src.resolve() == dest.resolve() and dest.exists():
        verify_ps5_sdk(dest)
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_symlink() or dest.exists():
        if not force:
            if dest.is_symlink() and dest.resolve() == src.resolve():
                verify_ps5_sdk(dest)
                return dest
            if (dest / "kit" / "kit.json").is_file() and mode == "copy":
                verify_ps5_sdk(dest)
                return dest
        if dest.is_symlink() or dest.is_file():
            dest.unlink()
        else:
            shutil.rmtree(dest)

    if mode == "symlink":
        dest.symlink_to(src, target_is_directory=True)
    elif mode == "copy":
        shutil.copytree(src, dest, symlinks=True)
    else:
        raise ValueError(f"Unsupported staging mode: {mode}")

    verify_ps5_sdk(dest)
    return dest


def verify_ps5_sdk(sdk_root: Path) -> dict[str, str]:
    missing = [rel for rel in REQUIRED_SDK_FILES if not (sdk_root / rel).exists()]
    if missing:
        raise FileNotFoundError(
            "Missing required PS5 SDK file(s):\n  " + "\n  ".join(missing)
        )

    kit_cfg = json.loads((sdk_root / "kit" / "kit.json").read_text(encoding="utf-8"))
    for key in ("target_flags", "link"):
        if key not in kit_cfg:
            raise ValueError(f"kit.json missing required key: {key}")

    versions: dict[str, str] = {}
    tool_checks = (
        ("clang", ["--version"]),
        ("ld.lld", ["--version"]),
        ("llvm-nm", ["--version"]),
        ("ps5-native-tool", ["--help"]),
    )
    for name, args in tool_checks:
        tool_path = sdk_root / "tools" / "bin" / name
        res = subprocess.run([str(tool_path), *args], capture_output=True, text=True)
        output = (res.stdout or res.stderr).strip()
        if res.returncode != 0 or not output:
            raise RuntimeError(f"Tool verification failed for {tool_path} (rc={res.returncode})")
        first_line = output.splitlines()[0]
        if name == "clang" and "clang" not in first_line.lower():
            raise RuntimeError(f"Unexpected clang --version banner: {first_line}")
        versions[name] = first_line
        print(f"[sdk] {name}: {first_line}")

    return versions


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage and verify third_party/ps5-sdk/")
    parser.add_argument("--sdk-src", type=Path, default=None, help="Path to precompiled PS5 SDK root")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="Destination inside repo")
    parser.add_argument("--copy", action="store_true", help="Copy instead of creating a symlink")
    parser.add_argument("--force", action="store_true", help="Replace existing third_party/ps5-sdk/")
    args = parser.parse_args()

    src = resolve_sdk_source(args.sdk_src, args.dest)
    mode = "copy" if args.copy else "symlink"
    staged = stage_ps5_sdk(src, args.dest, mode=mode, force=args.force)
    print(f"[ok] PS5 SDK ready at {staged}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Ejecutar pytest y preparar `third_party/ps5-sdk/` real (GREEN)**

Run:
```bash
pytest tests/test_ps5_sdk.py -v
```
Expected: PASS (3 passed).

Luego enlazar el SDK local real (fuera de git, pasando la ruta local del SDK PS5 precompilado):
```bash
python3 scripts/setup_ps5_sdk.py --sdk-src <RUTA_LOCAL_SDK_PS5>
```
Expected: `[ok] PS5 SDK ready at /home/saul/Projects/dkb-ps5-recomp/third_party/ps5-sdk` con verificación de `clang`, `ld.lld`, `llvm-nm`, `ps5-native-tool`, `kit.json`, `libvulkan_radeon.ps5.a`, `exported.txt` y `libc.prx`.

- [ ] **Step 5: Commit atómico**

```bash
git add scripts/setup_ps5_sdk.py tests/test_ps5_sdk.py
git commit -m "build: add PS5 SDK staging and verification script"
```

---

### Task 3: Auditoría Empírica del Upstream (`scripts/audit_dkb_port.py` + `tests/test_dkb_audit.py`)

**Files:**
- Create: `/home/saul/Projects/dkb-ps5-recomp/scripts/audit_dkb_port.py`
- Create: `/home/saul/Projects/dkb-ps5-recomp/tests/test_dkb_audit.py`
- Generated artifact: `/home/saul/Projects/dkb-ps5-recomp/docs/PORT_INVENTORY.md`
- Generated artifact: `/home/saul/Projects/dkb-ps5-recomp/docs/port_inventory.json`

**Interfaces:**
- Consumes: `/home/saul/Projects/dkb-pc-recomp` (`DKB_UPSTREAM_SRC` o `../dkb-pc-recomp`), `third_party/ps5-sdk/kit/lib/libvulkan_radeon.ps5.a`, `third_party/ps5-sdk/tools/bin/llvm-nm`.
- Produces: `parse_required_vk_extensions(vk_device_text: str) -> list[str]`, `probe_archive_extensions(archive_path: Path, candidates: list[str]) -> dict[str, bool]`, `catalog_platform_apis(platform_h_text: str) -> dict[str, list[str]]`, `audit_upstream(...) -> dict`, `write_inventory(...) -> None`, más `docs/PORT_INVENTORY.md` y `docs/port_inventory.json`.

- [ ] **Step 1: Escribir los tests fallidos en `tests/test_dkb_audit.py`**

Crear `/home/saul/Projects/dkb-ps5-recomp/tests/test_dkb_audit.py`:

```python
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import audit_dkb_port  # noqa: E402


def test_audit_parses_required_optional_and_platform_apis(tmp_path: Path) -> None:
    upstream = tmp_path / "dkb-pc-recomp"
    (upstream / "runtime" / "platform").mkdir(parents=True)

    (upstream / "runtime" / "vk_device.c").write_text(
        """
        static const char *const k_required_ext[] = {
            VK_KHR_SWAPCHAIN_EXTENSION_NAME,
            VK_KHR_PUSH_DESCRIPTOR_EXTENSION_NAME,
            VK_EXT_DEPTH_CLIP_CONTROL_EXTENSION_NAME,
            VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME
        };
        """,
        encoding="utf-8",
    )
    (upstream / "runtime" / "platform" / "platform.h").write_text(
        """
        PlatThread *plat_thread_new(PlatThreadFn fn, void *arg, const char *name);
        int plat_intr_stop(PlatIntr *t, uint64_t *rip, uint64_t *rsp);
        void plat_fiber_switch(PlatFiber *to);
        uint64_t plat_now_ns(void);
        void plat_mutex_lock(PlatMutex *m);
        int plat_mem_reserve(uint64_t addr, uint64_t n, int watch);
        _Noreturn void plat_exit(int code);
        int plat_file_exists(const char *path);
        int plat_mem_avail(uint64_t *avail, uint64_t *swap_free, uint64_t *total, int *has_swap);
        PlatChild *plat_child_start(const char *exe, const char *arg, uint32_t *err);
        """,
        encoding="utf-8",
    )

    radeon_a = tmp_path / "libvulkan_radeon.ps5.a"
    radeon_a.write_bytes(
        b"\x00".join(
            [
                b"vk_icdGetInstanceProcAddr",
                b"VK_KHR_swapchain",
                b"VK_KHR_push_descriptor",
                b"VK_EXT_depth_clip_control",
                b"VK_EXT_external_memory_host",
                b"VK_KHR_display",
                b"VK_EXT_mesh_shader",
                b"VK_AMD_buffer_marker",
            ]
        )
    )

    report = audit_dkb_port.audit_upstream(upstream, radeon_a)
    assert report["required_ext_missing"] == []
    assert report["required_extensions"]["VK_KHR_swapchain"] is True
    assert report["required_extensions"]["VK_EXT_external_memory_host"] is True
    assert report["optional_extensions"]["VK_EXT_mesh_shader"] is True
    assert report["optional_extensions"]["VK_EXT_descriptor_buffer"] is False
    assert "plat_mem_avail" in report["platform_apis"]["telemetry_child"]
    assert "plat_mem_reserve" in report["platform_apis"]["virtual_mem"]

    md_out = tmp_path / "PORT_INVENTORY.md"
    json_out = tmp_path / "port_inventory.json"
    audit_dkb_port.write_inventory(report, md_out, json_out)
    assert "VK_KHR_swapchain" in md_out.read_text(encoding="utf-8")
    loaded = json.loads(json_out.read_text(encoding="utf-8"))
    assert loaded["required_ext_missing"] == []


def test_audit_flags_missing_required_extension(tmp_path: Path) -> None:
    upstream = tmp_path / "dkb-pc-recomp"
    (upstream / "runtime" / "platform").mkdir(parents=True)
    (upstream / "runtime" / "vk_device.c").write_text(
        "static const char *const k_required_ext[] = { VK_KHR_SWAPCHAIN_EXTENSION_NAME, VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME };",
        encoding="utf-8",
    )
    (upstream / "runtime" / "platform" / "platform.h").write_text("", encoding="utf-8")
    radeon_a = tmp_path / "libvulkan_radeon.ps5.a"
    radeon_a.write_bytes(b"VK_KHR_swapchain\x00")

    report = audit_dkb_port.audit_upstream(upstream, radeon_a)
    assert report["required_ext_missing"] == ["VK_EXT_external_memory_host"]


def test_real_upstream_audit_if_present() -> None:
    upstream = audit_dkb_port.resolve_upstream_root(None)
    if not upstream.is_dir():
        pytest.skip(f"Upstream repo not available at {upstream}")
    vk_dev = (upstream / "runtime" / "vk_device.c").read_text(encoding="utf-8")
    req = audit_dkb_port.parse_required_vk_extensions(vk_dev)
    assert req == [
        "VK_KHR_swapchain",
        "VK_KHR_push_descriptor",
        "VK_EXT_depth_clip_control",
        "VK_EXT_external_memory_host",
    ]
    plat_h = (upstream / "runtime" / "platform" / "platform.h").read_text(encoding="utf-8")
    groups = audit_dkb_port.catalog_platform_apis(plat_h)
    assert sum(len(v) for v in groups.values()) >= 80
```

- [ ] **Step 2: Ejecutar pytest para confirmar el fallo esperado (RED)**

Run: `pytest tests/test_dkb_audit.py -v`
Expected: FAIL con `ModuleNotFoundError: No module named 'audit_dkb_port'`.

- [ ] **Step 3: Implementar `scripts/audit_dkb_port.py`**

Crear `/home/saul/Projects/dkb-ps5-recomp/scripts/audit_dkb_port.py`:

```python
#!/usr/bin/env python3
"""Empirical audit of dkb-pc-recomp contracts against PS5 RADV libvulkan_radeon.ps5.a."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RADEON_A = PROJECT_ROOT / "third_party" / "ps5-sdk" / "kit" / "lib" / "libvulkan_radeon.ps5.a"
DEFAULT_LLVM_NM = PROJECT_ROOT / "third_party" / "ps5-sdk" / "tools" / "bin" / "llvm-nm"
DEFAULT_MD_OUT = PROJECT_ROOT / "docs" / "PORT_INVENTORY.md"
DEFAULT_JSON_OUT = PROJECT_ROOT / "docs" / "port_inventory.json"

MACRO_TO_VK_EXT: dict[str, str] = {
    "VK_KHR_SWAPCHAIN_EXTENSION_NAME": "VK_KHR_swapchain",
    "VK_KHR_PUSH_DESCRIPTOR_EXTENSION_NAME": "VK_KHR_push_descriptor",
    "VK_EXT_DEPTH_CLIP_CONTROL_EXTENSION_NAME": "VK_EXT_depth_clip_control",
    "VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME": "VK_EXT_external_memory_host",
}

KEY_OPTIONAL_EXTS: tuple[str, ...] = (
    "VK_EXT_mesh_shader",
    "VK_KHR_display",
    "VK_EXT_descriptor_buffer",
    "VK_AMD_buffer_marker",
    "VK_EXT_external_memory_host",
    "VK_EXT_memory_budget",
    "VK_EXT_hdr_metadata",
    "VK_EXT_graphics_pipeline_library",
    "VK_KHR_compute_shader_derivatives",
)

API_GROUP_PREFIXES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("threads", ("plat_thread_", "plat_cpu_", "plat_process_affinity", "plat_yield", "plat_pause")),
    ("intr", ("plat_intr_",)),
    ("fibers", ("plat_fiber_",)),
    ("time", ("plat_now_", "plat_counter", "plat_timer_", "plat_console_hide", "plat_sleep_", "plat_wait_", "plat_scale")),
    ("sync_atomics", ("plat_mutex_", "plat_cond_", "plat_rmutex_", "plat_once", "plat_event_", "plat_inc", "plat_dec", "plat_add", "plat_xadd", "plat_xchg", "plat_cas", "plat_or64")),
    ("virtual_mem", ("plat_mem_reserve", "plat_mem_alloc", "plat_mem_commit", "plat_mem_decommit", "plat_mem_protect", "plat_mem_state", "plat_mem_written", "plat_mem_prewrite", "plat_mem_seal", "plat_mem_access_hook", "plat_mem_fault_", "plat_mem_lazy", "plat_mem_probe_hooks", "plat_mem_read", "plat_mem_readable", "plat_aligned_", "plat_crash_", "plat_reexec")),
    ("process_random", ("plat_exit", "plat_setenv", "plat_process_", "plat_unix_", "plat_local", "plat_gmtime", "plat_tz_", "plat_run_self", "plat_random")),
    ("files_fs", ("plat_file_", "plat_full_path", "plat_append_", "plat_fs_", "plat_fseek64", "plat_ftell64", "plat_temp_dir", "plat_exe_", "plat_module_of", "plat_last_sep", "plat_getenv", "plat_ui_language", "plat_user_locale", "plat_font_path", "plat_os_version", "plat_stderr_path", "plat_clipboard_set", "plat_open_folder", "plat_lib_")),
    ("telemetry_child", ("plat_load_", "plat_cpu_load", "plat_gpu_load", "plat_mem_info", "plat_mem_avail", "plat_mem_trim", "plat_commit_info", "plat_mem_walk", "plat_mem_resident", "plat_vm_stats", "plat_self_cpu_ns", "plat_op_", "plat_child_")),
)


def resolve_upstream_root(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit.expanduser().resolve()
    env_val = os.environ.get("DKB_UPSTREAM_SRC", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    return (PROJECT_ROOT.parent / "dkb-pc-recomp").resolve()


def parse_required_vk_extensions(vk_device_text: str) -> list[str]:
    match = re.search(
        r"k_required_ext\s*\[\s*\]\s*=\s*\{([^}]*)\}",
        vk_device_text,
        re.DOTALL,
    )
    if not match:
        raise ValueError("Could not locate k_required_ext[] in runtime/vk_device.c")
    body = match.group(1)
    tokens = re.findall(r'"([^"]+)"|\b(VK_[A-Z0-9_]+_EXTENSION_NAME)\b', body)
    result: list[str] = []
    for literal, macro in tokens:
        if literal:
            result.append(literal)
        elif macro:
            result.append(MACRO_TO_VK_EXT.get(macro, macro))
    return result


def probe_archive_extensions(archive_path: Path, candidates: list[str]) -> dict[str, bool]:
    if not archive_path.is_file():
        raise FileNotFoundError(f"RADV archive not found: {archive_path}")
    blob = archive_path.read_bytes()
    return {name: (name.encode("ascii") in blob) for name in candidates}


def check_icd_symbol(archive_path: Path, llvm_nm: Path | None) -> bool:
    if llvm_nm is not None and llvm_nm.is_file():
        res = subprocess.run(
            [str(llvm_nm), "--defined-only", "-g", str(archive_path)],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0:
            return "vk_icdGetInstanceProcAddr" in res.stdout
    return b"vk_icdGetInstanceProcAddr" in archive_path.read_bytes()


def catalog_platform_apis(platform_h_text: str) -> dict[str, list[str]]:
    found = sorted(set(re.findall(r"\b(plat_[a-z0-9_]+)\s*\(", platform_h_text)))
    grouped: dict[str, list[str]] = {group: [] for group, _ in API_GROUP_PREFIXES}
    grouped["other"] = []
    for sym in found:
        placed = False
        for group, prefixes in API_GROUP_PREFIXES:
            if any(sym.startswith(pref) for pref in prefixes):
                grouped[group].append(sym)
                placed = True
                break
        if not placed:
            grouped["other"].append(sym)
    if not grouped["other"]:
        grouped.pop("other")
    return grouped


def audit_upstream(
    upstream_root: Path,
    radeon_archive: Path,
    llvm_nm: Path | None = None,
) -> dict:
    vk_device_path = upstream_root / "runtime" / "vk_device.c"
    platform_h_path = upstream_root / "runtime" / "platform" / "platform.h"
    if not vk_device_path.is_file() or not platform_h_path.is_file():
        raise FileNotFoundError(f"Expected runtime files missing under {upstream_root}")

    required_list = parse_required_vk_extensions(vk_device_path.read_text(encoding="utf-8"))
    required_map = probe_archive_extensions(radeon_archive, required_list)
    optional_map = probe_archive_extensions(radeon_archive, list(KEY_OPTIONAL_EXTS))
    platform_groups = catalog_platform_apis(platform_h_path.read_text(encoding="utf-8"))

    return {
        "upstream_root": str(upstream_root),
        "radeon_archive": str(radeon_archive),
        "has_vk_icdGetInstanceProcAddr": check_icd_symbol(radeon_archive, llvm_nm),
        "required_extensions": required_map,
        "required_ext_missing": [ext for ext, ok in required_map.items() if not ok],
        "optional_extensions": optional_map,
        "platform_api_count": sum(len(v) for v in platform_groups.values()),
        "platform_apis": platform_groups,
    }


def write_inventory(report: dict, md_path: Path, json_path: Path) -> None:
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# Inventario Empírico del Port `dkb-pc-recomp` → PS5",
        "",
        f"- **Upstream:** `{report['upstream_root']}`",
        f"- **Archivo RADV:** `{report['radeon_archive']}`",
        f"- **`vk_icdGetInstanceProcAddr` exportado:** `{report['has_vk_icdGetInstanceProcAddr']}`",
        f"- **Total APIs `plat_*` catalogadas:** `{report['platform_api_count']}`",
        "",
        "## Extensiones Vulkan Obligatorias (`runtime/vk_device.c:k_required_ext[]`)",
        "",
        "| Extensión | Presente en `libvulkan_radeon.ps5.a` |",
        "|---|---|",
    ]
    for ext, present in report["required_extensions"].items():
        lines.append(f"| `{ext}` | {'OK' if present else 'MISSING'} |")

    lines.extend([
        "",
        "## Extensiones Clave Opcionales y Diagnóstico RADV",
        "",
        "| Extensión | Presente en `libvulkan_radeon.ps5.a` |",
        "|---|---|",
    ])
    for ext, present in report["optional_extensions"].items():
        lines.append(f"| `{ext}` | {'OK' if present else 'no-detectada'} |")

    lines.extend(["", "## Catálogo de Grupos `runtime/platform/platform.h`", ""])
    for group, syms in report["platform_apis"].items():
        lines.append(f"### `{group}` ({len(syms)})")
        lines.append("")
        lines.append(", ".join(f"`{s}`" for s in syms))
        lines.append("")

    md_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit dkb-pc-recomp against PS5 RADV SDK")
    parser.add_argument("--upstream", type=Path, default=None)
    parser.add_argument("--radeon-a", type=Path, default=DEFAULT_RADEON_A)
    parser.add_argument("--llvm-nm", type=Path, default=DEFAULT_LLVM_NM)
    parser.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT)
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT)
    args = parser.parse_args()

    upstream = resolve_upstream_root(args.upstream)
    report = audit_upstream(upstream, args.radeon_a, args.llvm_nm)
    write_inventory(report, args.md_out, args.json_out)
    print(f"[ok] Wrote {args.md_out} and {args.json_out}")
    if report["required_ext_missing"]:
        print(
            f"[warn] Missing required extension strings in archive: {report['required_ext_missing']}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Ejecutar pytest y generar `docs/PORT_INVENTORY.md` + `docs/port_inventory.json` (GREEN)**

Run:
```bash
pytest tests/test_dkb_audit.py -v
python3 scripts/audit_dkb_port.py
```
Expected: `pytest` PASS (3 passed), y generación de `docs/PORT_INVENTORY.md` y `docs/port_inventory.json` con `required_ext_missing == []`.

- [ ] **Step 5: Commit atómico**

```bash
git add scripts/audit_dkb_port.py tests/test_dkb_audit.py docs/PORT_INVENTORY.md docs/port_inventory.json
git commit -m "audit: verify dkb-pc-recomp Vulkan and platform contracts against PS5 RADV"
```

---

### Task 4: Scaffolding PS5 Fase 0 + Linker Script (`ps5/ps5-dkb.ld`, `ps5/dkb_*.{h,c}` + `tests/test_ps5_compile.py`)

**Files:**
- Create: `/home/saul/Projects/dkb-ps5-recomp/ps5/ps5-dkb.ld`
- Create: `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_plat_ps5.h`
- Create: `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_radv_fixes.h`
- Create: `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_mem_ps5.c`
- Create: `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_display_ps5.c`
- Create: `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_input_ps5.c`
- Create: `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_audio_ps5.c`
- Create: `/home/saul/Projects/dkb-ps5-recomp/tests/test_ps5_compile.py`

**Interfaces:**
- Consumes: `third_party/ps5-sdk/kit/kit.json`, `third_party/ps5-sdk/kit/link/native/ps5-pie.ld`, `<ps5platform/memory.h>`, `<ps5platform/kernel.h>`.
- Produces: Script PIE `ps5/ps5-dkb.ld` (preservando `.eh_frame`/`.gcc_except_table` y límites `__eh_frame_start`/`__eh_frame_end`), tipos `DkbPs5Arena` y `DkbRadvConfig`, y 4 unidades `.c` compilables sin warnings bajo `-target x86_64-sie-ps5 -march=znver2 -Wall -Wextra -Werror`.

- [ ] **Step 1: Escribir el test fallido en `tests/test_ps5_compile.py`**

Crear `/home/saul/Projects/dkb-ps5-recomp/tests/test_ps5_compile.py`:

```python
from __future__ import annotations

import json
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SDK_ROOT = PROJECT_ROOT / "third_party" / "ps5-sdk"
PS5_DIR = PROJECT_ROOT / "ps5"

EXPECTED_PS5_FILES: tuple[str, ...] = (
    "ps5-dkb.ld",
    "dkb_plat_ps5.h",
    "dkb_radv_fixes.h",
    "dkb_mem_ps5.c",
    "dkb_display_ps5.c",
    "dkb_input_ps5.c",
    "dkb_audio_ps5.c",
)


def test_ps5_scaffolding_files_and_linker_script_exist() -> None:
    missing = [name for name in EXPECTED_PS5_FILES if not (PS5_DIR / name).is_file()]
    assert missing == [], f"Missing ps5/ scaffolding files: {missing}"

    ld_text = (PS5_DIR / "ps5-dkb.ld").read_text(encoding="utf-8")
    assert "INCLUDE ps5-pie.ld" in ld_text
    assert "__eh_frame_start" in ld_text
    assert "__eh_frame_end" in ld_text

    plat_h = (PS5_DIR / "dkb_plat_ps5.h").read_text(encoding="utf-8")
    assert "DKB_PS5_MEM_FLOOR_MB" in plat_h
    assert "DKB_PS5_DMEM_TOTAL_MB" in plat_h
    assert "DKB_PS5_FMEM_BUDGET_MB" in plat_h
    assert "DkbPs5Arena" in plat_h

    radv_h = (PS5_DIR / "dkb_radv_fixes.h").read_text(encoding="utf-8")
    assert "DKB_RADV_GPL" in radv_h
    assert "DKB_RADV_REPLAY_THREADS" in radv_h
    assert "DKB_RADV_ASTC_BC" in radv_h
    assert "DKB_RADV_VK_SUBGROUP_PIN" in radv_h


def test_cross_compile_all_ps5_c_modules_with_werror(tmp_path: Path) -> None:
    kit = SDK_ROOT / "kit"
    clang = SDK_ROOT / "tools" / "bin" / "clang"
    kit_json = kit / "kit.json"
    assert kit_json.is_file(), f"Run scripts/setup_ps5_sdk.py first ({kit_json} missing)"
    assert clang.is_file(), f"clang missing at {clang}"

    info = json.loads(kit_json.read_text(encoding="utf-8"))
    target_flags = [f.replace("{kit}", str(kit)) for f in info["target_flags"]]

    c_files = sorted(PS5_DIR.glob("*.c"))
    assert len(c_files) >= 4

    for src in c_files:
        obj = tmp_path / f"{src.stem}.o"
        cmd = [
            str(clang),
            *target_flags,
            "-march=znver2",
            "-ffp-contract=off",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{PS5_DIR}",
            "-c",
            str(src),
            "-o",
            str(obj),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        assert res.returncode == 0, (
            f"Cross-compile failed for {src.name}:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
        assert obj.is_file() and obj.stat().st_size > 0
```

- [ ] **Step 2: Ejecutar pytest para confirmar que falla (RED)**

Run: `pytest tests/test_ps5_compile.py -v`
Expected: FAIL con `AssertionError: Missing ps5/ scaffolding files: ['ps5-dkb.ld', ...]`.

- [ ] **Step 3: Implementar `ps5/ps5-dkb.ld`, cabeceras `dkb_*.h` y módulos `ps5/dkb_*.c`**

Crear `/home/saul/Projects/dkb-ps5-recomp/ps5/ps5-dkb.ld`:

```ld
/*
 * dkb-ps5-recomp - PIE linker script for x86_64-sie-ps5.
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Preserves .eh_frame / .gcc_except_table unwind metadata (nvn2_lower.cpp + VMA)
 * and documents the 2^39 guest VA reservation ceiling.
 */

INCLUDE ps5-pie.ld

PROVIDE(__eh_frame_start = ADDR(.eh_frame));
PROVIDE(__eh_frame_end = ADDR(.eh_frame) + SIZEOF(.eh_frame));
PROVIDE(__eh_frame_hdr_start = ADDR(.eh_frame_hdr));
PROVIDE(__eh_frame_hdr_end = ADDR(.eh_frame_hdr) + SIZEOF(.eh_frame_hdr));
PROVIDE(__dkb_guest_va_limit = 0x8000000000);
```

Crear `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_plat_ps5.h`:

```c
/*
 * dkb-ps5-recomp - Phase 0 PS5 platform & memory arena contracts.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef DKB_PLAT_PS5_H
#define DKB_PLAT_PS5_H

#include <stdint.h>
#include <wchar.h>

#ifdef __cplusplus
extern "C" {
#endif

_Static_assert(sizeof(wchar_t) == 2, "x86_64-sie-ps5 requires 2-byte UTF-16 wchar_t");

#define DKB_PS5_TITLE_ID        "PPSA99200"
#define DKB_PS5_PARAM_ATTR3     0x140040u
#define DKB_PS5_HAS_SWAP        0

#define DKB_PS5_MEM_FLOOR_MB    220u
#define DKB_PS5_DMEM_TOTAL_MB   12016u
#define DKB_PS5_FMEM_TOTAL_MB   720u
#define DKB_PS5_FMEM_BUDGET_MB  450u

#define DKB_PS5_PAGE_SIZE       0x4000u
#define DKB_PS5_GUEST_VA_LIMIT  (1ULL << 39)
#define DKB_PS5_HOST_STACK_B    (2u << 20)
#define DKB_PS5_GUEST_STACK_B   (4u << 20)

typedef struct DkbPs5Arena {
    uint64_t dmem_total_bytes;
    uint64_t dmem_free_bytes;
    uint64_t dmem_largest_bytes;
    uint64_t fmem_free_bytes;
    uint32_t free_ranges;
    uint32_t floor_mb;
    int      floor_ok;
} DkbPs5Arena;

int dkb_mem_query_arena(DkbPs5Arena *out);
int dkb_mem_avail_floor_ok(const DkbPs5Arena *arena);

int dkb_display_probe_init(void);
int dkb_input_probe_init(void);
int dkb_audio_probe_init(void);

#ifdef __cplusplus
}
#endif

#endif /* DKB_PLAT_PS5_H */
```

Crear `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_radv_fixes.h`:

```c
/*
 * dkb-ps5-recomp - Deterministic Mesa RADV NAVI21 stability defaults.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#ifndef DKB_RADV_FIXES_H
#define DKB_RADV_FIXES_H

#ifdef __cplusplus
extern "C" {
#endif

#define DKB_RADV_GPL             0
#define DKB_RADV_FEEDBACK_MODE   "restart"
#define DKB_RADV_REPLAY_THREADS  0
#define DKB_RADV_ASTC_BC         1
#define DKB_RADV_ASTC_BC1        1
#define DKB_RADV_VK_SUBGROUP_PIN 1
#define DKB_RADV_WAVE_SIZE       32u
#define DKB_RADV_CACHE_DIR       "/data/dkb-ps5/mesa-cache"

typedef struct DkbRadvConfig {
    int         gpl;
    const char *feedback;
    int         replay_threads;
    int         astc_bc;
    int         astc_bc1;
    int         vk_subgroup_pin;
} DkbRadvConfig;

static inline DkbRadvConfig dkb_radv_default_config(void) {
    DkbRadvConfig cfg = {
        .gpl = DKB_RADV_GPL,
        .feedback = DKB_RADV_FEEDBACK_MODE,
        .replay_threads = DKB_RADV_REPLAY_THREADS,
        .astc_bc = DKB_RADV_ASTC_BC,
        .astc_bc1 = DKB_RADV_ASTC_BC1,
        .vk_subgroup_pin = DKB_RADV_VK_SUBGROUP_PIN,
    };
    return cfg;
}

#ifdef __cplusplus
}
#endif

#endif /* DKB_RADV_FIXES_H */
```

Crear `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_mem_ps5.c`:

```c
/*
 * dkb-ps5-recomp - Phase 0 PS5 DMEM/FMEM arena telemetry & safety floor checks.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "dkb_plat_ps5.h"

#include <ps5platform/memory.h>
#include <string.h>

int dkb_mem_query_arena(DkbPs5Arena *out) {
    if (!out) {
        return 0;
    }
    memset(out, 0, sizeof(*out));
    out->floor_mb = DKB_PS5_MEM_FLOOR_MB;

    struct ps5_memory_stats stats;
    memset(&stats, 0, sizeof(stats));
    if (!ps5_memory_query(&stats)) {
        return 0;
    }

    out->dmem_total_bytes = stats.total_bytes;
    out->dmem_free_bytes = stats.free_bytes;
    out->dmem_largest_bytes = stats.largest_bytes;
    out->fmem_free_bytes = stats.flexible_bytes;
    out->free_ranges = stats.free_ranges;
    out->floor_ok = ((stats.free_bytes >> 20) >= (uint64_t)DKB_PS5_MEM_FLOOR_MB) ? 1 : 0;
    return 1;
}

int dkb_mem_avail_floor_ok(const DkbPs5Arena *arena) {
    if (!arena) {
        return 0;
    }
    return ((arena->dmem_free_bytes >> 20) >= (uint64_t)arena->floor_mb) ? 1 : 0;
}
```

Crear `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_display_ps5.c`:

```c
/*
 * dkb-ps5-recomp - Phase 0 display probe scaffolding (WSI wired in Phase 2).
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "dkb_plat_ps5.h"
#include "dkb_radv_fixes.h"

int dkb_display_probe_init(void) {
    DkbRadvConfig cfg = dkb_radv_default_config();
    return (cfg.gpl == 0 && cfg.replay_threads == 0) ? 1 : 0;
}
```

Crear `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_input_ps5.c`:

```c
/*
 * dkb-ps5-recomp - Phase 0 DualSense probe scaffolding (libScePad wired in Phase 3).
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "dkb_plat_ps5.h"

int dkb_input_probe_init(void) {
    return (DKB_PS5_HOST_STACK_B == (2u << 20)) ? 1 : 0;
}
```

Crear `/home/saul/Projects/dkb-ps5-recomp/ps5/dkb_audio_ps5.c`:

```c
/*
 * dkb-ps5-recomp - Phase 0 audio 240<->256 bridge scaffolding (libSceAudioOut wired in Phase 3).
 * SPDX-License-Identifier: GPL-3.0-or-later
 */
#include "dkb_plat_ps5.h"

int dkb_audio_probe_init(void) {
    return (DKB_PS5_PAGE_SIZE == 0x4000u) ? 1 : 0;
}
```

- [ ] **Step 4: Ejecutar pytest para verificar la compilación cruzada sin warnings (GREEN)**

Run: `pytest tests/test_ps5_compile.py -v`
Expected: PASS (2 passed, todos los `ps5/*.c` compilados con `clang -target x86_64-sie-ps5 -march=znver2 -Wall -Wextra -Werror`).

- [ ] **Step 5: Commit atómico**

```bash
git add ps5/ps5-dkb.ld ps5/dkb_plat_ps5.h ps5/dkb_radv_fixes.h ps5/dkb_mem_ps5.c ps5/dkb_display_ps5.c ps5/dkb_input_ps5.c ps5/dkb_audio_ps5.c tests/test_ps5_compile.py
git commit -m "feat(ps5): add Phase 0 linker script and C scaffolding modules"
```

---

### Task 5: Smoke FSELF RADV / Memoria / `vk_caps` Fase 0 (`smoke/dkb_ps5_smoke.c`, `scripts/build_smoke_ps5.py`, `tests/test_smoke_build.py`)

**Files:**
- Create: `/home/saul/Projects/dkb-ps5-recomp/smoke/dkb_ps5_smoke.c`
- Create: `/home/saul/Projects/dkb-ps5-recomp/scripts/build_smoke_ps5.py`
- Create: `/home/saul/Projects/dkb-ps5-recomp/tests/test_smoke_build.py`

**Interfaces:**
- Consumes: `ps5/ps5-dkb.ld`, `ps5/dkb_plat_ps5.h`, `ps5/dkb_radv_fixes.h`, `ps5/dkb_*.c`, `third_party/ps5-sdk/kit/kit.json`, `third_party/ps5-sdk/kit/link/exported.txt`, `third_party/ps5-sdk/kit/title/sce_module/libc.prx`.
- Produces: `build_smoke() -> Path` en `scripts/build_smoke_ps5.py`, binario firmado `out/PPSA99200/eboot.bin` (`0x1D3D154F`), `out/PPSA99200/sce_module/libc.prx`, `out/PPSA99200/sce_sys/param.json` (`titleId = "PPSA99200"`, `attribute3 = 0x140040`, `flexibleMemorySize = 754974720`).

- [ ] **Step 1: Escribir el test fallido en `tests/test_smoke_build.py`**

Crear `/home/saul/Projects/dkb-ps5-recomp/tests/test_smoke_build.py`:

```python
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SDK_ROOT = PROJECT_ROOT / "third_party" / "ps5-sdk"


def test_build_and_inspect_phase0_smoke_fself() -> None:
    script = PROJECT_ROOT / "scripts" / "build_smoke_ps5.py"
    assert script.is_file(), f"Missing build script: {script}"

    res = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, (
        f"build_smoke_ps5.py failed (rc={res.returncode}):\n{res.stdout}\n{res.stderr}"
    )

    out_dir = PROJECT_ROOT / "out" / "PPSA99200"
    eboot = out_dir / "eboot.bin"
    libc_prx = out_dir / "sce_module" / "libc.prx"
    param_json = out_dir / "sce_sys" / "param.json"

    assert eboot.is_file() and eboot.stat().st_size > 1_000_000
    assert libc_prx.is_file() and libc_prx.stat().st_size > 0
    assert param_json.is_file()

    param = json.loads(param_json.read_text(encoding="utf-8"))
    assert param["titleId"] == "PPSA99200"
    assert param["conceptId"] == "99200"
    assert param["contentId"] == "UP9000-PPSA99200_00-PS5DKBRECOMP0001"
    assert param["attribute3"] == 0x140040
    assert param["kernel"]["flexibleMemorySize"] == 754974720
    assert "Donkey Kong Bananza" in param["localizedParameters"]["en-US"]["titleName"]

    native_tool = SDK_ROOT / "tools" / "bin" / "ps5-native-tool"
    inspect = subprocess.run(
        [str(native_tool), "self", "--inspect", "--file", str(eboot)],
        capture_output=True,
        text=True,
        check=True,
    )
    inspect_out = inspect.stdout + "\n" + inspect.stderr
    assert re.search(r"\bvalid\b", inspect_out, re.IGNORECASE)
    assert not re.search(r"\binvalid\b", inspect_out, re.IGNORECASE)
```

- [ ] **Step 2: Ejecutar pytest para confirmar el fallo esperado (RED)**

Run: `pytest tests/test_smoke_build.py -v`
Expected: FAIL con `AssertionError: Missing build script: .../scripts/build_smoke_ps5.py`.

- [ ] **Step 3: Implementar `smoke/dkb_ps5_smoke.c` y `scripts/build_smoke_ps5.py`**

Crear `/home/saul/Projects/dkb-ps5-recomp/smoke/dkb_ps5_smoke.c`:

```c
/*
 * dkb-ps5-recomp - Phase 0 Hardware & RADV Smoke Executable (Title ID: PPSA99200)
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Captures:
 *   1. PS5 firmware + DMEM (12,016 MiB) / FMEM (720 MiB) + floor 220 MiB + wchar_t==2
 *   2. Static RADV NAVI21 instance & GPU enumeration via vk_icdGetInstanceProcAddr
 *   3. Required extensions (k_required_ext[]) + VK_KHR_display + VK_EXT_mesh_shader
 *      + VK_AMD_buffer_marker + VK_EXT_descriptor_buffer
 *   4. Exact vk_caps tuple (float64, sbuf_align, subgroup[4], gather_bits) for dkb_xlate.id
 *   5. Live VK_EXT_external_memory_host probe on a 2 MiB DMEM allocation
 *      (UMA_ZERO_COPY_OK vs FALLBACK_SHADOW_ON)
 */

#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>

#include <ps5platform/kernel.h>
#include <ps5platform/klog.h>

#include "dkb_plat_ps5.h"
#include "dkb_radv_fixes.h"

extern int32_t sceSystemServiceHideSplashScreen(void);
extern int32_t sceKernelUsleep(uint32_t microseconds);
extern PFN_vkVoidFunction vk_icdGetInstanceProcAddr(VkInstance instance, const char *pName);

static void klog_printf(const char *fmt, ...) {
    char buf[1024];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    sceKernelDebugOutText(0, buf);
}

static bool has_ext_name(const VkExtensionProperties *exts, uint32_t count, const char *name) {
    for (uint32_t i = 0; i < count; ++i) {
        if (strcmp(exts[i].extensionName, name) == 0) {
            return true;
        }
    }
    return false;
}

static uint32_t find_graphics_queue_family(
    PFN_vkGetPhysicalDeviceQueueFamilyProperties pfn_qprops,
    VkPhysicalDevice gpu
) {
    uint32_t count = 0;
    pfn_qprops(gpu, &count, NULL);
    if (count == 0) {
        return UINT32_MAX;
    }
    VkQueueFamilyProperties *qprops =
        (VkQueueFamilyProperties *)calloc(count, sizeof(*qprops));
    if (!qprops) {
        return UINT32_MAX;
    }
    pfn_qprops(gpu, &count, qprops);
    uint32_t chosen = UINT32_MAX;
    for (uint32_t i = 0; i < count; ++i) {
        if ((qprops[i].queueFlags & VK_QUEUE_GRAPHICS_BIT) != 0) {
            chosen = i;
            break;
        }
    }
    free(qprops);
    return chosen;
}

static uint32_t pick_memory_type(uint32_t type_bits) {
    for (uint32_t i = 0; i < 32; ++i) {
        if ((type_bits & (1u << i)) != 0) {
            return i;
        }
    }
    return UINT32_MAX;
}

static bool probe_external_memory_host_dmem(
    VkInstance instance,
    VkPhysicalDevice gpu,
    uint32_t gfx_family,
    uint64_t dmem_total_bytes,
    uint64_t min_align
) {
    PFN_vkCreateDevice pfn_create_dev =
        (PFN_vkCreateDevice)vk_icdGetInstanceProcAddr(instance, "vkCreateDevice");
    PFN_vkGetDeviceProcAddr pfn_get_dev_proc =
        (PFN_vkGetDeviceProcAddr)vk_icdGetInstanceProcAddr(instance, "vkGetDeviceProcAddr");
    if (!pfn_create_dev || !pfn_get_dev_proc || gfx_family == UINT32_MAX) {
        klog_printf("[dkb-ps5] ext_mem_host probe: FALLBACK_SHADOW_ON (missing device entry points)\n");
        return false;
    }

    const size_t probe_bytes = 2u << 20;
    int64_t phys_addr = 0;
    size_t map_align = (min_align > PS5_KERNEL_PAGE_SIZE) ? (size_t)min_align : PS5_KERNEL_PAGE_SIZE;
    int64_t search_end = (dmem_total_bytes > 0) ? (int64_t)dmem_total_bytes : sceKernelGetDirectMemorySize();

    int32_t rc = sceKernelAllocateDirectMemory(
        0, search_end, probe_bytes, PS5_KERNEL_DIRECT_ALIGNMENT,
        PS5_KERNEL_DIRECT_TYPE_CPU, &phys_addr
    );
    if (rc != 0) {
        klog_printf("[dkb-ps5] ext_mem_host probe: FALLBACK_SHADOW_ON (alloc DMEM rc=0x%08x)\n", (unsigned)rc);
        return false;
    }

    void *dmem_ptr = NULL;
    rc = sceKernelMapDirectMemory(
        &dmem_ptr, probe_bytes,
        PS5_KERNEL_PROT_CPU_READ | PS5_KERNEL_PROT_CPU_WRITE,
        0, phys_addr, map_align
    );
    if (rc != 0 || !dmem_ptr) {
        klog_printf("[dkb-ps5] ext_mem_host probe: FALLBACK_SHADOW_ON (map DMEM rc=0x%08x)\n", (unsigned)rc);
        sceKernelReleaseDirectMemory(phys_addr, probe_bytes);
        return false;
    }
    memset(dmem_ptr, 0xA5, 4096);

    float prio = 1.0f;
    VkDeviceQueueCreateInfo qci;
    memset(&qci, 0, sizeof(qci));
    qci.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO;
    qci.queueFamilyIndex = gfx_family;
    qci.queueCount = 1;
    qci.pQueuePriorities = &prio;

    const char *dev_exts[] = {VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME};
    VkDeviceCreateInfo dci;
    memset(&dci, 0, sizeof(dci));
    dci.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO;
    dci.queueCreateInfoCount = 1;
    dci.pQueueCreateInfos = &qci;
    dci.enabledExtensionCount = 1;
    dci.ppEnabledExtensionNames = dev_exts;

    VkDevice dev = VK_NULL_HANDLE;
    VkResult vr = pfn_create_dev(gpu, &dci, NULL, &dev);
    if (vr != VK_SUCCESS || dev == VK_NULL_HANDLE) {
        klog_printf("[dkb-ps5] ext_mem_host probe: FALLBACK_SHADOW_ON (vkCreateDevice=%d)\n", (int)vr);
        sceKernelMunmap(dmem_ptr, probe_bytes);
        sceKernelReleaseDirectMemory(phys_addr, probe_bytes);
        return false;
    }

    PFN_vkGetMemoryHostPointerPropertiesEXT pfn_host_props =
        (PFN_vkGetMemoryHostPointerPropertiesEXT)pfn_get_dev_proc(dev, "vkGetMemoryHostPointerPropertiesEXT");
    PFN_vkCreateBuffer pfn_create_buf =
        (PFN_vkCreateBuffer)pfn_get_dev_proc(dev, "vkCreateBuffer");
    PFN_vkGetBufferMemoryRequirements pfn_buf_reqs =
        (PFN_vkGetBufferMemoryRequirements)pfn_get_dev_proc(dev, "vkGetBufferMemoryRequirements");
    PFN_vkAllocateMemory pfn_alloc_mem =
        (PFN_vkAllocateMemory)pfn_get_dev_proc(dev, "vkAllocateMemory");
    PFN_vkBindBufferMemory pfn_bind_buf =
        (PFN_vkBindBufferMemory)pfn_get_dev_proc(dev, "vkBindBufferMemory");
    PFN_vkDestroyBuffer pfn_destroy_buf =
        (PFN_vkDestroyBuffer)pfn_get_dev_proc(dev, "vkDestroyBuffer");
    PFN_vkFreeMemory pfn_free_mem =
        (PFN_vkFreeMemory)pfn_get_dev_proc(dev, "vkFreeMemory");
    PFN_vkDestroyDevice pfn_destroy_dev =
        (PFN_vkDestroyDevice)pfn_get_dev_proc(dev, "vkDestroyDevice");

    bool uma_ok = false;
    VkBuffer buf = VK_NULL_HANDLE;
    VkDeviceMemory mem = VK_NULL_HANDLE;

    if (pfn_host_props && pfn_create_buf && pfn_buf_reqs && pfn_alloc_mem && pfn_bind_buf) {
        VkMemoryHostPointerPropertiesEXT hp;
        memset(&hp, 0, sizeof(hp));
        hp.sType = VK_STRUCTURE_TYPE_MEMORY_HOST_POINTER_PROPERTIES_EXT;

        vr = pfn_host_props(dev, VK_EXTERNAL_MEMORY_HANDLE_TYPE_HOST_ALLOCATION_BIT_EXT, dmem_ptr, &hp);
        if (vr == VK_SUCCESS && hp.memoryTypeBits != 0) {
            VkExternalMemoryBufferCreateInfo ext_buf_ci;
            memset(&ext_buf_ci, 0, sizeof(ext_buf_ci));
            ext_buf_ci.sType = VK_STRUCTURE_TYPE_EXTERNAL_MEMORY_BUFFER_CREATE_INFO;
            ext_buf_ci.handleTypes = VK_EXTERNAL_MEMORY_HANDLE_TYPE_HOST_ALLOCATION_BIT_EXT;

            VkBufferCreateInfo bci;
            memset(&bci, 0, sizeof(bci));
            bci.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO;
            bci.pNext = &ext_buf_ci;
            bci.size = probe_bytes;
            bci.usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_STORAGE_BUFFER_BIT;
            bci.sharingMode = VK_SHARING_MODE_EXCLUSIVE;

            if (pfn_create_buf(dev, &bci, NULL, &buf) == VK_SUCCESS) {
                VkMemoryRequirements reqs;
                pfn_buf_reqs(dev, buf, &reqs);
                uint32_t mtype = pick_memory_type(reqs.memoryTypeBits & hp.memoryTypeBits);
                if (mtype != UINT32_MAX && reqs.size <= probe_bytes) {
                    VkImportMemoryHostPointerInfoEXT imp;
                    memset(&imp, 0, sizeof(imp));
                    imp.sType = VK_STRUCTURE_TYPE_IMPORT_MEMORY_HOST_POINTER_INFO_EXT;
                    imp.handleType = VK_EXTERNAL_MEMORY_HANDLE_TYPE_HOST_ALLOCATION_BIT_EXT;
                    imp.pHostPointer = dmem_ptr;

                    VkMemoryAllocateInfo mai;
                    memset(&mai, 0, sizeof(mai));
                    mai.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO;
                    mai.pNext = &imp;
                    mai.allocationSize = reqs.size;
                    mai.memoryTypeIndex = mtype;

                    if (pfn_alloc_mem(dev, &mai, NULL, &mem) == VK_SUCCESS &&
                        pfn_bind_buf(dev, buf, mem, 0) == VK_SUCCESS) {
                        uma_ok = true;
                        klog_printf(
                            "[dkb-ps5] ext_mem_host probe: UMA_ZERO_COPY_OK (ptr=%p align=%llu mtype=%u typeBits=0x%x)\n",
                            dmem_ptr, (unsigned long long)min_align, mtype, hp.memoryTypeBits
                        );
                    }
                }
            }
        }
        if (!uma_ok) {
            klog_printf("[dkb-ps5] ext_mem_host probe: FALLBACK_SHADOW_ON (vr=%d typeBits=0x%x)\n", (int)vr, hp.memoryTypeBits);
        }
    } else {
        klog_printf("[dkb-ps5] ext_mem_host probe: FALLBACK_SHADOW_ON (device proc NULL)\n");
    }

    if (buf != VK_NULL_HANDLE && pfn_destroy_buf) pfn_destroy_buf(dev, buf, NULL);
    if (mem != VK_NULL_HANDLE && pfn_free_mem) pfn_free_mem(dev, mem, NULL);
    if (pfn_destroy_dev) pfn_destroy_dev(dev, NULL);
    sceKernelMunmap(dmem_ptr, probe_bytes);
    sceKernelReleaseDirectMemory(phys_addr, probe_bytes);
    return uma_ok;
}

int main(void) {
    ps5_klog_capture_stderr("[dkb-ps5] ");
    sceSystemServiceHideSplashScreen();

    klog_printf("[dkb-ps5] ==========================================================\n");
    klog_printf("[dkb-ps5] dkb-ps5-recomp Phase 0 Hardware & RADV Smoke (%s)\n", DKB_PS5_TITLE_ID);
    klog_printf("[dkb-ps5] ==========================================================\n");
    klog_printf("[dkb-ps5] wchar_t size: %zu bytes (UTF-16 expected=2)\n", sizeof(wchar_t));

    struct ps5_kernel_sw_version sw;
    memset(&sw, 0, sizeof(sw));
    sw.size = sizeof(sw);
    if (sceKernelGetSystemSwVersion(&sw) == 0) {
        klog_printf("[dkb-ps5] PS5 Firmware: %s (0x%08x)\n", sw.text, sw.version);
    }

    DkbPs5Arena arena;
    if (dkb_mem_query_arena(&arena)) {
        klog_printf(
            "[dkb-ps5] Memory (attr3=0x%x swap=%d): direct_total=%llu MiB, direct_free=%llu MiB, "
            "largest=%llu MiB, flexible_free=%llu MiB, ranges=%u, floor_%uMiB=%s\n",
            DKB_PS5_PARAM_ATTR3, DKB_PS5_HAS_SWAP,
            (unsigned long long)(arena.dmem_total_bytes >> 20),
            (unsigned long long)(arena.dmem_free_bytes >> 20),
            (unsigned long long)(arena.dmem_largest_bytes >> 20),
            (unsigned long long)(arena.fmem_free_bytes >> 20),
            arena.free_ranges, arena.floor_mb,
            dkb_mem_avail_floor_ok(&arena) ? "OK" : "LOW"
        );
    } else {
        klog_printf("[dkb-ps5] WARN: dkb_mem_query_arena() failed\n");
    }

    DkbRadvConfig radv = dkb_radv_default_config();
    klog_printf(
        "[dkb-ps5] RADV defaults: gpl=%d feedback=%s replay_threads=%d astc_bc=%d astc_bc1=%d vk_subgroup_pin=%d\n",
        radv.gpl, radv.feedback, radv.replay_threads, radv.astc_bc, radv.astc_bc1, radv.vk_subgroup_pin
    );
    klog_printf(
        "[dkb-ps5] Scaffolding probes: display=%d input=%d audio=%d\n",
        dkb_display_probe_init(), dkb_input_probe_init(), dkb_audio_probe_init()
    );

    PFN_vkEnumerateInstanceExtensionProperties pfn_enum_inst_ext =
        (PFN_vkEnumerateInstanceExtensionProperties)vk_icdGetInstanceProcAddr(
            VK_NULL_HANDLE, "vkEnumerateInstanceExtensionProperties");
    PFN_vkCreateInstance pfn_create_inst =
        (PFN_vkCreateInstance)vk_icdGetInstanceProcAddr(VK_NULL_HANDLE, "vkCreateInstance");

    if (!pfn_enum_inst_ext || !pfn_create_inst) {
        klog_printf("[dkb-ps5] FAIL: vk_icdGetInstanceProcAddr returned NULL\n");
        sceKernelUsleep(2000000);
        return 1;
    }

    uint32_t inst_ext_count = 0;
    pfn_enum_inst_ext(NULL, &inst_ext_count, NULL);
    VkExtensionProperties *inst_exts = NULL;
    if (inst_ext_count > 0) {
        inst_exts = (VkExtensionProperties *)calloc(inst_ext_count, sizeof(*inst_exts));
        if (inst_exts) {
            pfn_enum_inst_ext(NULL, &inst_ext_count, inst_exts);
        }
    }
    bool has_khr_surface = inst_exts && has_ext_name(inst_exts, inst_ext_count, VK_KHR_SURFACE_EXTENSION_NAME);
    bool has_khr_display = inst_exts && has_ext_name(inst_exts, inst_ext_count, VK_KHR_DISPLAY_EXTENSION_NAME);
    klog_printf(
        "[dkb-ps5] Instance extensions=%u (%s=%s, %s=%s)\n",
        inst_ext_count,
        VK_KHR_SURFACE_EXTENSION_NAME, has_khr_surface ? "OK" : "missing",
        VK_KHR_DISPLAY_EXTENSION_NAME, has_khr_display ? "OK" : "missing"
    );

    const char *want_inst_exts[4];
    uint32_t enabled_inst_ext_count = 0;
    if (has_khr_surface) want_inst_exts[enabled_inst_ext_count++] = VK_KHR_SURFACE_EXTENSION_NAME;
    if (has_khr_display) want_inst_exts[enabled_inst_ext_count++] = VK_KHR_DISPLAY_EXTENSION_NAME;

    VkApplicationInfo app_info;
    memset(&app_info, 0, sizeof(app_info));
    app_info.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO;
    app_info.pApplicationName = "dkb-ps5-smoke";
    app_info.applicationVersion = VK_MAKE_VERSION(0, 5, 2);
    app_info.pEngineName = "dkb-ps5-recomp";
    app_info.engineVersion = VK_MAKE_VERSION(0, 5, 2);
    app_info.apiVersion = VK_API_VERSION_1_3;

    VkInstanceCreateInfo inst_ci;
    memset(&inst_ci, 0, sizeof(inst_ci));
    inst_ci.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO;
    inst_ci.pApplicationInfo = &app_info;
    inst_ci.enabledExtensionCount = enabled_inst_ext_count;
    inst_ci.ppEnabledExtensionNames = enabled_inst_ext_count ? want_inst_exts : NULL;

    VkInstance instance = VK_NULL_HANDLE;
    VkResult vr = pfn_create_inst(&inst_ci, NULL, &instance);
    if (vr != VK_SUCCESS || instance == VK_NULL_HANDLE) {
        klog_printf("[dkb-ps5] FAIL: vkCreateInstance failed (%d)\n", (int)vr);
        free(inst_exts);
        sceKernelUsleep(2000000);
        return 2;
    }

    PFN_vkEnumeratePhysicalDevices pfn_enum_gpus =
        (PFN_vkEnumeratePhysicalDevices)vk_icdGetInstanceProcAddr(instance, "vkEnumeratePhysicalDevices");
    PFN_vkGetPhysicalDeviceProperties2 pfn_gpu_props2 =
        (PFN_vkGetPhysicalDeviceProperties2)vk_icdGetInstanceProcAddr(instance, "vkGetPhysicalDeviceProperties2");
    PFN_vkGetPhysicalDeviceFeatures2 pfn_gpu_feats2 =
        (PFN_vkGetPhysicalDeviceFeatures2)vk_icdGetInstanceProcAddr(instance, "vkGetPhysicalDeviceFeatures2");
    PFN_vkGetPhysicalDeviceQueueFamilyProperties pfn_qprops =
        (PFN_vkGetPhysicalDeviceQueueFamilyProperties)vk_icdGetInstanceProcAddr(instance, "vkGetPhysicalDeviceQueueFamilyProperties");
    PFN_vkEnumerateDeviceExtensionProperties pfn_enum_dev_ext =
        (PFN_vkEnumerateDeviceExtensionProperties)vk_icdGetInstanceProcAddr(instance, "vkEnumerateDeviceExtensionProperties");
    PFN_vkGetPhysicalDeviceDisplayPropertiesKHR pfn_get_displays =
        (PFN_vkGetPhysicalDeviceDisplayPropertiesKHR)vk_icdGetInstanceProcAddr(instance, "vkGetPhysicalDeviceDisplayPropertiesKHR");
    PFN_vkDestroyInstance pfn_destroy_inst =
        (PFN_vkDestroyInstance)vk_icdGetInstanceProcAddr(instance, "vkDestroyInstance");

    uint32_t gpu_count = 0;
    vr = pfn_enum_gpus ? pfn_enum_gpus(instance, &gpu_count, NULL) : VK_ERROR_INITIALIZATION_FAILED;
    int missing_required = 0;

    if (vr == VK_SUCCESS && gpu_count > 0 && pfn_gpu_props2 && pfn_gpu_feats2 && pfn_enum_dev_ext) {
        VkPhysicalDevice gpus[4];
        if (gpu_count > 4) gpu_count = 4;
        pfn_enum_gpus(instance, &gpu_count, gpus);

        VkPhysicalDeviceExternalMemoryHostPropertiesEXT ext_host_props;
        memset(&ext_host_props, 0, sizeof(ext_host_props));
        ext_host_props.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_EXTERNAL_MEMORY_HOST_PROPERTIES_EXT;

        VkPhysicalDeviceSubgroupProperties sg_props;
        memset(&sg_props, 0, sizeof(sg_props));
        sg_props.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES;
        sg_props.pNext = &ext_host_props;

        VkPhysicalDeviceVulkan13Properties p13_props;
        memset(&p13_props, 0, sizeof(p13_props));
        p13_props.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_PROPERTIES;
        p13_props.pNext = &sg_props;

        VkPhysicalDeviceProperties2 p2;
        memset(&p2, 0, sizeof(p2));
        p2.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2;
        p2.pNext = &p13_props;
        pfn_gpu_props2(gpus[0], &p2);

        VkPhysicalDeviceVulkan13Features f13;
        memset(&f13, 0, sizeof(f13));
        f13.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES;

        VkPhysicalDeviceFeatures2 f2;
        memset(&f2, 0, sizeof(f2));
        f2.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2;
        f2.pNext = &f13;
        pfn_gpu_feats2(gpus[0], &f2);

        klog_printf(
            "[dkb-ps5] GPU[0]: %s (vendor=0x%04x device=0x%04x api=%u.%u.%u)\n",
            p2.properties.deviceName, p2.properties.vendorID, p2.properties.deviceID,
            VK_VERSION_MAJOR(p2.properties.apiVersion),
            VK_VERSION_MINOR(p2.properties.apiVersion),
            VK_VERSION_PATCH(p2.properties.apiVersion)
        );

        /* Compute exact vk_caps tuple matching runtime/vk_caps.c + runtime/gfx_shader.c */
        int cap_float64 = f2.features.shaderFloat64 ? 1 : 0;
        uint32_t raw_sbuf = (uint32_t)p2.properties.limits.minStorageBufferOffsetAlignment;
        uint32_t cap_sbuf_align = (raw_sbuf > 4u) ? raw_sbuf : 0u;
        uint32_t want_sg = DKB_RADV_WAVE_SIZE;
        int pin = (f13.subgroupSizeControl && radv.vk_subgroup_pin &&
                   p13_props.minSubgroupSize <= want_sg && want_sg <= p13_props.maxSubgroupSize) ? 1 : 0;
        VkShaderStageFlags pin_stages = pin ? p13_props.requiredSubgroupSizeStages : 0;
        uint32_t subgroup[4];
        subgroup[0] = (pin_stages & VK_SHADER_STAGE_VERTEX_BIT) ? want_sg : sg_props.subgroupSize;
        subgroup[1] = (pin_stages & VK_SHADER_STAGE_FRAGMENT_BIT) ? want_sg : sg_props.subgroupSize;
        subgroup[2] = (pin_stages & VK_SHADER_STAGE_COMPUTE_BIT) ? want_sg : sg_props.subgroupSize;
        subgroup[3] = (pin_stages & VK_SHADER_STAGE_GEOMETRY_BIT) ? want_sg : sg_props.subgroupSize;
        uint32_t cap_gather_bits = p2.properties.limits.subTexelPrecisionBits;

        klog_printf(
            "[dkb-ps5] vk_caps_json: {\"float64\": %d, \"sbuf_align\": %u, \"subgroup\": [%u, %u, %u, %u], \"gather_bits\": %u}\n",
            cap_float64, cap_sbuf_align, subgroup[0], subgroup[1], subgroup[2], subgroup[3], cap_gather_bits
        );

        uint32_t dev_ext_count = 0;
        pfn_enum_dev_ext(gpus[0], NULL, &dev_ext_count, NULL);
        VkExtensionProperties *dev_exts =
            (VkExtensionProperties *)calloc(dev_ext_count ? dev_ext_count : 1u, sizeof(*dev_exts));
        bool has_ext_mem_host = false;
        if (dev_exts) {
            pfn_enum_dev_ext(gpus[0], NULL, &dev_ext_count, dev_exts);
            klog_printf("[dkb-ps5] GPU[0] device extensions: %u\n", dev_ext_count);

            static const char *const kRequired[] = {
                VK_KHR_SWAPCHAIN_EXTENSION_NAME,
                VK_KHR_PUSH_DESCRIPTOR_EXTENSION_NAME,
                VK_EXT_DEPTH_CLIP_CONTROL_EXTENSION_NAME,
                VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME,
            };
            static const char *const kInspect[] = {
                "VK_EXT_mesh_shader",
                VK_AMD_BUFFER_MARKER_EXTENSION_NAME,
                VK_EXT_DESCRIPTOR_BUFFER_EXTENSION_NAME,
                VK_EXT_MEMORY_BUDGET_EXTENSION_NAME,
                VK_EXT_GRAPHICS_PIPELINE_LIBRARY_EXTENSION_NAME,
            };

            for (size_t i = 0; i < sizeof(kRequired) / sizeof(kRequired[0]); ++i) {
                bool ok = has_ext_name(dev_exts, dev_ext_count, kRequired[i]);
                klog_printf("[dkb-ps5]   REQUIRED %-44s : %s\n", kRequired[i], ok ? "OK" : "MISSING");
                if (!ok) ++missing_required;
            }
            for (size_t i = 0; i < sizeof(kInspect) / sizeof(kInspect[0]); ++i) {
                bool ok = has_ext_name(dev_exts, dev_ext_count, kInspect[i]);
                klog_printf("[dkb-ps5]   INSPECT  %-44s : %s\n", kInspect[i], ok ? "OK" : "missing");
            }
            has_ext_mem_host = has_ext_name(dev_exts, dev_ext_count, VK_EXT_EXTERNAL_MEMORY_HOST_EXTENSION_NAME);
            free(dev_exts);
        }

        if (pfn_get_displays) {
            uint32_t disp_count = 0;
            VkResult dr = pfn_get_displays(gpus[0], &disp_count, NULL);
            klog_printf("[dkb-ps5] VK_KHR_display count=%u (vr=%d)\n", disp_count, (int)dr);
        }

        if (has_ext_mem_host && pfn_qprops) {
            uint32_t gfx_q = find_graphics_queue_family(pfn_qprops, gpus[0]);
            (void)probe_external_memory_host_dmem(
                instance, gpus[0], gfx_q, arena.dmem_total_bytes,
                (uint64_t)ext_host_props.minImportedHostPointerAlignment
            );
        } else {
            klog_printf("[dkb-ps5] ext_mem_host probe: FALLBACK_SHADOW_ON (extension absent)\n");
        }
    } else {
        missing_required = 99;
    }

    if (pfn_destroy_inst) pfn_destroy_inst(instance, NULL);
    free(inst_exts);

    if (missing_required == 0) {
        klog_printf("[dkb-ps5] PHASE 0 SMOKE PASS: PS5 RADV ready for Donkey Kong Bananza!\n");
    } else {
        klog_printf("[dkb-ps5] PHASE 0 SMOKE FAIL: missing_required=%d\n", missing_required);
    }

    sceKernelUsleep(3000000);
    return missing_required == 0 ? 0 : 3;
}
```

Crear `/home/saul/Projects/dkb-ps5-recomp/scripts/build_smoke_ps5.py`:

```python
#!/usr/bin/env python3
"""Build and sign the Phase 0 PS5 RADV smoke FSELF (out/PPSA99200/eboot.bin)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SDK_ROOT = PROJECT_ROOT / "third_party" / "ps5-sdk"
BUILD_DIR = PROJECT_ROOT / "build" / "smoke"
OUT_DIR = PROJECT_ROOT / "out" / "PPSA99200"
TITLE_ID = "PPSA99200"


def run_cmd(cmd: list[str], what: str) -> subprocess.CompletedProcess[str]:
    print(f"[build] {what}: {' '.join(cmd[:6])}{' ...' if len(cmd) > 6 else ''}")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"ERROR during {what} (rc={res.returncode}):", file=sys.stderr)
        if res.stdout:
            print(res.stdout[-2000:], file=sys.stderr)
        if res.stderr:
            print(res.stderr[-2000:], file=sys.stderr)
        raise SystemExit(res.returncode)
    return res


def write_rsp(path: Path, args: list[str]) -> str:
    lines = []
    for arg in args:
        escaped = arg.replace("\\", "/").replace('"', '\\"')
        lines.append(f'"{escaped}"\n')
    path.write_text("".join(lines), encoding="utf-8")
    return f"@{path}"


def build_smoke() -> Path:
    kit = SDK_ROOT / "kit"
    tools = SDK_ROOT / "tools" / "bin"
    kit_json_path = kit / "kit.json"
    if not kit_json_path.is_file():
        raise FileNotFoundError(
            f"PS5 SDK not found at {kit}. Run scripts/setup_ps5_sdk.py first."
        )

    info = json.loads(kit_json_path.read_text(encoding="utf-8"))
    place = lambda s: s.replace("{kit}", str(kit))

    clang = str(tools / "clang")
    lld = str(tools / "ld.lld")
    nm = str(tools / "llvm-nm")
    native_tool = str(tools / "ps5-native-tool")

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    c_sources = [
        PROJECT_ROOT / "smoke" / "dkb_ps5_smoke.c",
        PROJECT_ROOT / "ps5" / "dkb_mem_ps5.c",
        PROJECT_ROOT / "ps5" / "dkb_display_ps5.c",
        PROJECT_ROOT / "ps5" / "dkb_input_ps5.c",
        PROJECT_ROOT / "ps5" / "dkb_audio_ps5.c",
    ]
    base_cflags = (
        [place(f) for f in info["target_flags"]]
        + [
            "-march=znver2",
            "-ffp-contract=off",
            "-O2",
            "-ffunction-sections",
            "-fdata-sections",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{PROJECT_ROOT / 'ps5'}",
            "-isystem",
            "/usr/include",
        ]
    )

    objs: list[str] = []
    for src in c_sources:
        obj = BUILD_DIR / f"{src.stem}.o"
        run_cmd([clang, *base_cflags, "-c", str(src), "-o", str(obj)], f"compile {src.name}")
        objs.append(str(obj))

    lk = info["link"]
    sdk_lib = kit / "sdk" / "target" / "lib"
    stubs = [str(kit / "lib" / "stubs" / n) for n in ("libSceAgc.so", "libSceAgcDriver.so")]
    elf = BUILD_DIR / "llvm-pie.elf"
    link_map = BUILD_DIR / "smoke.map"
    linker_script = PROJECT_ROOT / "ps5" / "ps5-dkb.ld"

    link_args = (
        [
            "-m",
            "elf_x86_64",
            "-pie",
            "--eh-frame-hdr",
            "-z",
            "max-page-size=0x4000",
            "-mllvm",
            "-emulated-tls",
            "-T",
            str(linker_script),
            "-L",
            str(kit / "link" / "native"),
        ]
        + [place(a) for a in lk["flags"]]
        + [
            "--version-script",
            str(kit / "link" / "native" / "app-symbols.map"),
            "--exclude-libs=ALL",
            "--gc-sections",
            "-e",
            "_start",
            f"-Map={link_map}",
            "-o",
            str(elf),
            str(kit / "obj" / "app_crt.o"),
            *objs,
        ]
        + stubs
        + [place(a) for a in lk["inputs"]]
        + ["--as-needed"]
        + sorted(str(sdk_lib / f) for f in os.listdir(sdk_lib) if f.endswith(".so"))
        + ["--hash-style=gnu"]
    )

    rsp_path = BUILD_DIR / "link.rsp"
    run_cmd([lld, write_rsp(rsp_path, link_args)], "link llvm-pie.elf")

    exported = set((kit / "link" / "exported.txt").read_text(encoding="utf-8").split())

    def undefined(kinds: tuple[str, ...]) -> list[str]:
        out = run_cmd([nm, "-D", "--undefined-only", str(elf)], "inspect dynamic imports").stdout
        syms: set[str] = set()
        for line in out.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] in kinds:
                syms.add(parts[1].split("@")[0])
        return sorted(syms)

    weak_unexported = [s for s in undefined(("w", "v")) if s not in exported]
    if weak_unexported:
        link_args_weak = link_args + [f"--defsym={s}=0" for s in weak_unexported]
        run_cmd([lld, write_rsp(rsp_path, link_args_weak)], "re-link resolving weak symbols")

    unresolved = [s for s in undefined(("U",)) if s not in exported]
    if unresolved:
        print(
            "ERROR: unresolved imports not in PS5 exported.txt:\n  "
            + "\n  ".join(unresolved[:30]),
            file=sys.stderr,
        )
        raise SystemExit(1)

    eboot_elf = BUILD_DIR / "eboot.elf.new"
    eboot_bin = OUT_DIR / "eboot.bin"
    run_cmd(
        [
            native_tool,
            "link",
            "--in",
            str(elf),
            "--out",
            str(eboot_elf),
            "--stub-dir",
            str(sdk_lib),
            "--stub",
            str(kit / "lib" / "stubs" / "libSceAgc.so"),
            "--stub",
            str(kit / "lib" / "stubs" / "libSceAgcDriver.so"),
            "--module-sdk",
            "0x02000009",
            "--companion-sdk",
            "0x08050001",
            "--file-name",
            "eboot.elf",
        ],
        "ps5-native-tool link",
    )
    run_cmd(
        [
            native_tool,
            "self",
            "--sign",
            "--in",
            str(eboot_elf),
            "--out",
            str(eboot_bin),
            "--magic",
            "0x1D3D154F",
        ],
        "ps5-native-tool self --sign",
    )
    inspect = run_cmd(
        [native_tool, "self", "--inspect", "--file", str(eboot_bin)],
        "ps5-native-tool self --inspect",
    )
    inspect_text = (inspect.stdout + "\n" + inspect.stderr).strip()
    print(inspect_text)
    if not re.search(r"\bvalid\b", inspect_text, re.IGNORECASE) or re.search(
        r"\binvalid\b", inspect_text, re.IGNORECASE
    ):
        raise RuntimeError(f"Signed FSELF failed inspection:\n{inspect_text}")

    sce_mod_out = OUT_DIR / "sce_module"
    sce_sys_out = OUT_DIR / "sce_sys"
    sce_mod_out.mkdir(parents=True, exist_ok=True)
    sce_sys_out.mkdir(parents=True, exist_ok=True)

    shutil.copy2(kit / "title" / "sce_module" / "libc.prx", sce_mod_out / "libc.prx")

    param = json.loads((kit / "title" / "sce_sys" / "param.json").read_text(encoding="utf-8-sig"))
    param["titleId"] = TITLE_ID
    param["conceptId"] = "99200"
    param["contentId"] = f"UP9000-{TITLE_ID}_00-PS5DKBRECOMP0001"
    param["attribute3"] = 0x140040
    param["kernel"] = {"flexibleMemorySize": 754974720}
    param["localizedParameters"] = {
        "defaultLanguage": "en-US",
        "en-US": {"titleName": "Donkey Kong Bananza PS5 (Phase 0 Smoke)"},
        "es-MX": {"titleName": "Donkey Kong Bananza PS5 (Prueba Fase 0)"},
    }
    (sce_sys_out / "param.json").write_text(json.dumps(param, indent=2) + "\n", encoding="utf-8")

    icon_src = kit / "title" / "sce_sys" / "icon0.png"
    if icon_src.is_file():
        shutil.copy2(icon_src, sce_sys_out / "icon0.png")

    size_mb = eboot_bin.stat().st_size / (1024 * 1024)
    print(f"[ok] Built signed PS5 FSELF: {eboot_bin} ({size_mb:.2f} MiB)")
    return eboot_bin


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Phase 0 PS5 RADV smoke FSELF (PPSA99200)")
    parser.parse_args()
    build_smoke()
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Ejecutar pytest para compilar, firmar e inspeccionar `eboot.bin` (GREEN)**

Run: `pytest tests/test_smoke_build.py -v`
Expected: PASS (`out/PPSA99200/eboot.bin`, `libc.prx`, `param.json` generados e inspeccionados con integridad válida).

- [ ] **Step 5: Commit atómico**

```bash
git add smoke/dkb_ps5_smoke.c scripts/build_smoke_ps5.py tests/test_smoke_build.py
git commit -m "feat(smoke): build and sign Phase 0 RADV/DMEM/vk_caps smoke FSELF (PPSA99200)"
```

---

### Task 6: Desplegador FTP Seguro PS5 y Verificación de Cierre Fase 0 (`scripts/deploy_ftp.py` + `tests/test_deploy_ftp.py`)

**Files:**
- Create: `/home/saul/Projects/dkb-ps5-recomp/scripts/deploy_ftp.py`
- Create: `/home/saul/Projects/dkb-ps5-recomp/tests/test_deploy_ftp.py`

**Interfaces:**
- Consumes: Salida empaquetada `out/PPSA99200/` (`eboot.bin`, `sce_module/libc.prx`, `sce_sys/param.json`, `sce_sys/icon0.png`).
- Produces: `ALLOWED_REMOTE_PREFIXES = ("/data/homebrew/PPSA99200", "/data/dkb-ps5")`, `assert_safe_remote(remote_path: str) -> str`, `DkbFtpDeployer`, `deploy_phase0_smoke(...) -> list[str]`.

- [ ] **Step 1: Escribir los tests fallidos en `tests/test_deploy_ftp.py`**

Crear `/home/saul/Projects/dkb-ps5-recomp/tests/test_deploy_ftp.py`:

```python
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import deploy_ftp  # noqa: E402


class _FakeFTP:
    def __init__(self) -> None:
        self.commands: list[str] = []
        self.uploads: list[str] = []

    def connect(self, host: str, port: int, timeout: int = 30) -> None:
        self.commands.append(f"CONNECT {host}:{port}")

    def login(self) -> None:
        self.commands.append("LOGIN")

    def set_pasv(self, val: bool) -> None:
        self.commands.append(f"PASV {val}")

    def sendcmd(self, cmd: str) -> None:
        self.commands.append(cmd)

    def delete(self, remote_path: str) -> None:
        self.commands.append(f"DELE {remote_path}")

    def storbinary(self, cmd: str, fp: Any, blocksize: int = 262144) -> None:
        _ = fp.read()
        self.uploads.append(cmd.removeprefix("STOR ").strip())

    def quit(self) -> None:
        self.commands.append("QUIT")


def test_assert_safe_remote_allows_only_dkb_prefixes() -> None:
    assert (
        deploy_ftp.assert_safe_remote("/data/homebrew/PPSA99200/eboot.bin")
        == "/data/homebrew/PPSA99200/eboot.bin"
    )
    assert (
        deploy_ftp.assert_safe_remote("/data/dkb-ps5/logs/dkb.log")
        == "/data/dkb-ps5/logs/dkb.log"
    )


@pytest.mark.parametrize(
    "bad_path",
    [
        "/data/homebrew/PPSA99200/../other/eboot.bin",
        "/data/homebrew/PPSA99200/../../etc/passwd",
        "/data/homebrew/PPSA99200_evil/eboot.bin",
        "/data/homebrew/PPSA00001/eboot.bin",
        "/system/priv/something",
        "relative/path/eboot.bin",
    ],
)
def test_assert_safe_remote_rejects_traversal_and_unauthorized_paths(bad_path: str) -> None:
    with pytest.raises(ValueError):
        deploy_ftp.assert_safe_remote(bad_path)


def test_deploy_uploads_param_json_last(tmp_path: Path) -> None:
    title_dir = tmp_path / "PPSA99200"
    (title_dir / "sce_module").mkdir(parents=True)
    (title_dir / "sce_sys").mkdir(parents=True)
    (title_dir / "eboot.bin").write_bytes(b"FSELF")
    (title_dir / "sce_module" / "libc.prx").write_bytes(b"PRX")
    (title_dir / "sce_sys" / "icon0.png").write_bytes(b"PNG")
    (title_dir / "sce_sys" / "param.json").write_text('{"titleId":"PPSA99200"}', encoding="utf-8")

    fake = _FakeFTP()
    uploaded = deploy_ftp.deploy_phase0_smoke(
        host="192.168.1.50",
        port=2121,
        title_dir=title_dir,
        ftp_factory=lambda: fake,
    )

    assert uploaded[-1] == "/data/homebrew/PPSA99200/sce_sys/param.json"
    assert fake.uploads == [
        "/data/homebrew/PPSA99200/eboot.bin",
        "/data/homebrew/PPSA99200/sce_module/libc.prx",
        "/data/homebrew/PPSA99200/sce_sys/icon0.png",
        "/data/homebrew/PPSA99200/sce_sys/param.json",
    ]
```

- [ ] **Step 2: Ejecutar pytest para confirmar el fallo esperado (RED)**

Run: `pytest tests/test_deploy_ftp.py -v`
Expected: FAIL con `ModuleNotFoundError: No module named 'deploy_ftp'`.

- [ ] **Step 3: Implementar `scripts/deploy_ftp.py`**

Crear `/home/saul/Projects/dkb-ps5-recomp/scripts/deploy_ftp.py`:

```python
#!/usr/bin/env python3
"""Safe PS5 FTP deployer for dkb-ps5-recomp (PPSA99200 + /data/dkb-ps5/)."""

from __future__ import annotations

import argparse
import ftplib
import os
import posixpath
import sys
from pathlib import Path
from typing import Callable

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TITLE_DIR = PROJECT_ROOT / "out" / "PPSA99200"

ALLOWED_REMOTE_PREFIXES: tuple[str, ...] = (
    "/data/homebrew/PPSA99200",
    "/data/dkb-ps5",
)


def assert_safe_remote(remote_path: str) -> str:
    if not remote_path.startswith("/"):
        raise ValueError(f"Remote path must be absolute: {remote_path}")
    raw_parts = [p for p in remote_path.split("/") if p]
    if ".." in raw_parts or "." in raw_parts:
        raise ValueError(f"Path traversal not allowed in remote path: {remote_path}")
    norm = posixpath.normpath(remote_path)
    if not any(norm == pref or norm.startswith(pref + "/") for pref in ALLOWED_REMOTE_PREFIXES):
        raise ValueError(f"Refusing to access path outside DKB PS5 directories: {remote_path}")
    return norm


class DkbFtpDeployer:
    def __init__(
        self,
        host: str,
        port: int = 2121,
        timeout: int = 60,
        ftp_factory: Callable[[], ftplib.FTP] | None = None,
    ) -> None:
        self.ftp = ftp_factory() if ftp_factory is not None else ftplib.FTP()
        self.ftp.connect(host, port, timeout=timeout)
        self.ftp.login()
        self.ftp.set_pasv(True)

    def close(self) -> None:
        try:
            self.ftp.quit()
        except Exception:
            try:
                self.ftp.close()
            except Exception:
                pass

    def mkdir_p(self, remote_dir: str) -> None:
        norm = assert_safe_remote(remote_dir)
        cur = ""
        for part in norm.strip("/").split("/"):
            cur += "/" + part
            try:
                self.ftp.sendcmd(f"MKD {cur}")
            except ftplib.error_perm:
                pass

    def delete_quiet(self, remote_path: str) -> None:
        norm = assert_safe_remote(remote_path)
        try:
            self.ftp.delete(norm)
        except ftplib.error_reply as exc:
            if not str(exc).startswith("226"):
                raise
        except ftplib.error_perm:
            pass

    def chmod_777(self, remote_path: str) -> None:
        norm = assert_safe_remote(remote_path)
        try:
            self.ftp.sendcmd(f"SITE CHMOD 777 {norm}")
        except Exception:
            pass

    def upload_file(self, local_path: Path, remote_path: str) -> str:
        norm = assert_safe_remote(remote_path)
        if not local_path.is_file():
            raise FileNotFoundError(f"Local file missing: {local_path}")
        self.delete_quiet(norm)
        with local_path.open("rb") as fp:
            self.ftp.storbinary(f"STOR {norm}", fp, blocksize=512 * 1024)
        self.chmod_777(norm)
        print(f"[ftp] Uploaded {local_path.name} -> {norm}")
        return norm


def deploy_phase0_smoke(
    host: str,
    port: int = 2121,
    title_dir: Path = DEFAULT_TITLE_DIR,
    dry_run: bool = False,
    ftp_factory: Callable[[], ftplib.FTP] | None = None,
) -> list[str]:
    required = (
        title_dir / "eboot.bin",
        title_dir / "sce_module" / "libc.prx",
        title_dir / "sce_sys" / "param.json",
    )
    missing = [str(p) for p in required if not p.is_file()]
    if missing:
        raise FileNotFoundError("Missing Phase 0 build artifact(s):\n  " + "\n  ".join(missing))

    upload_plan: list[tuple[Path, str]] = [
        (title_dir / "eboot.bin", "/data/homebrew/PPSA99200/eboot.bin"),
        (title_dir / "sce_module" / "libc.prx", "/data/homebrew/PPSA99200/sce_module/libc.prx"),
    ]
    icon = title_dir / "sce_sys" / "icon0.png"
    if icon.is_file():
        upload_plan.append((icon, "/data/homebrew/PPSA99200/sce_sys/icon0.png"))
    # param.json siempre al final para que ShadowMountPlus / Itemzflow detecte el paquete completo
    upload_plan.append((title_dir / "sce_sys" / "param.json", "/data/homebrew/PPSA99200/sce_sys/param.json"))

    remote_dirs = (
        "/data/dkb-ps5",
        "/data/dkb-ps5/logs",
        "/data/dkb-ps5/mesa-cache",
        "/data/homebrew/PPSA99200",
        "/data/homebrew/PPSA99200/sce_module",
        "/data/homebrew/PPSA99200/sce_sys",
    )

    if dry_run:
        for rdir in remote_dirs:
            assert_safe_remote(rdir)
            print(f"[dry-run] MKD {rdir}")
        for lpath, rpath in upload_plan:
            assert_safe_remote(rpath)
            print(f"[dry-run] STOR {lpath} -> {rpath}")
        return [r for _, r in upload_plan]

    deployer = DkbFtpDeployer(host, port=port, ftp_factory=ftp_factory)
    uploaded: list[str] = []
    try:
        for rdir in remote_dirs:
            deployer.mkdir_p(rdir)
            deployer.chmod_777(rdir)
        for lpath, rpath in upload_plan:
            uploaded.append(deployer.upload_file(lpath, rpath))
    finally:
        deployer.close()
    return uploaded


def main() -> int:
    parser = argparse.ArgumentParser(description="Safe FTP deployer for dkb-ps5-recomp PPSA99200")
    parser.add_argument("--host", default=os.environ.get("PS5_HOST", ""), help="PS5 IP address")
    parser.add_argument("--port", type=int, default=2121, help="ftpsrv port (default: 2121)")
    parser.add_argument("--title-dir", type=Path, default=DEFAULT_TITLE_DIR)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.dry_run and not args.host:
        parser.error("--host or PS5_HOST environment variable is required unless --dry-run is set")

    deploy_phase0_smoke(
        host=args.host or "dry-run",
        port=args.port,
        title_dir=args.title_dir,
        dry_run=args.dry_run,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Ejecutar suite completa de Fase 0 (GREEN)**

Run:
```bash
pytest -v
python3 scripts/deploy_ftp.py --dry-run
```
Expected: Todas las pruebas de `tests/test_naming_hygiene.py`, `tests/test_ps5_sdk.py`, `tests/test_dkb_audit.py`, `tests/test_ps5_compile.py`, `tests/test_smoke_build.py` y `tests/test_deploy_ftp.py` en PASS, y `--dry-run` mostrando `param.json` en la última línea.

- [ ] **Step 5: Commit final de Fase 0 y etiqueta de rollback tras verificación en consola**

```bash
git add scripts/deploy_ftp.py tests/test_deploy_ftp.py
git commit -m "feat(deploy): add safe PS5 FTP uploader for PPSA99200"
```

Tras ejecutar `python3 scripts/deploy_ftp.py --host <PS5_IP>` en PS5 Fat/Slim real y capturar `PHASE 0 SMOKE PASS`, `vk_caps_json` y `UMA_ZERO_COPY_OK` / `FALLBACK_SHADOW_ON` en `/data/dkb-ps5/logs/dkb.log`:

```bash
git tag -a phase-0-verified -m "Phase 0 verified: PS5 RADV toolchain, vk_caps frozen, ext_mem_host probed"
```
