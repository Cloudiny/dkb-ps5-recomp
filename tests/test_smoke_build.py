from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUILD_SCRIPT = PROJECT_ROOT / "scripts" / "build_smoke_ps5.py"
OUT_DIR = PROJECT_ROOT / "out" / "PPSA99200"
NATIVE_TOOL = PROJECT_ROOT / "third_party" / "ps5-sdk" / "tools" / "bin" / "ps5-native-tool"


def test_build_and_inspect_phase0_smoke_fself() -> None:
    assert BUILD_SCRIPT.is_file(), f"Missing build script: {BUILD_SCRIPT}"

    build_res = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT)],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert build_res.returncode == 0, (
        f"build_smoke_ps5.py failed (rc={build_res.returncode}):\n"
        f"stdout:\n{build_res.stdout}\nstderr:\n{build_res.stderr}"
    )

    eboot = OUT_DIR / "eboot.bin"
    libc_prx = OUT_DIR / "sce_module" / "libc.prx"
    param_json = OUT_DIR / "sce_sys" / "param.json"
    icon0 = OUT_DIR / "sce_sys" / "icon0.png"

    assert eboot.is_file() and eboot.stat().st_size > 1_000_000, (
        f"Expected eboot.bin > 1_000_000 bytes, got {eboot}"
    )
    assert libc_prx.is_file() and libc_prx.stat().st_size > 0, (
        f"Expected non-empty libc.prx: {libc_prx}"
    )
    assert param_json.is_file(), f"Missing param.json: {param_json}"
    assert icon0.is_file(), f"Missing icon0.png: {icon0}"
    assert icon0.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), (
        f"icon0.png does not have PNG signature: {icon0}"
    )

    param = json.loads(param_json.read_text(encoding="utf-8"))
    assert param["titleId"] == "PPSA99200"
    assert param["conceptId"] == "99200"
    assert param["contentId"] == "UP9000-PPSA99200_00-PS5DKBRECOMP0001"
    assert param["attribute3"] == 0x140040
    assert param["kernel"]["flexibleMemorySize"] == 754974720
    assert "Donkey Kong Bananza" in param["localizedParameters"]["en-US"]["titleName"]

    assert NATIVE_TOOL.is_file(), f"Missing ps5-native-tool: {NATIVE_TOOL}"
    inspect_res = subprocess.run(
        [
            str(NATIVE_TOOL),
            "self",
            "--inspect",
            "--file",
            str(eboot),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert inspect_res.returncode == 0, (
        f"ps5-native-tool self --inspect failed (rc={inspect_res.returncode}):\n"
        f"stdout:\n{inspect_res.stdout}\nstderr:\n{inspect_res.stderr}"
    )
    combined_output = f"{inspect_res.stdout}\n{inspect_res.stderr}"
    assert re.search(r"\bvalid\b", combined_output, re.IGNORECASE), (
        f"Expected 'valid' in inspect output:\n{combined_output}"
    )
    assert not re.search(r"\binvalid\b", combined_output, re.IGNORECASE), (
        f"Unexpected 'invalid' in inspect output:\n{combined_output}"
    )
