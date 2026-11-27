from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_dkb_ps5  # noqa: E402

SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
TOOLS_DIR = SDK_DIR / "tools" / "bin"
NATIVE_TOOL = TOOLS_DIR / "ps5-native-tool"
LLVM_NM = TOOLS_DIR / "llvm-nm"
OUT_HEADLESS = PROJECT_ROOT / "out" / "PPSA99200-headless"
BUILD_DKB = PROJECT_ROOT / "build" / "dkb458752"


def test_generate_modules_c_emits_ps5_paths_and_layout() -> None:
    layout = [
        ("main", 0x7000000000, 0x3A00000),
        ("sdk", 0x7003A00000, 0xE00000),
    ]
    linked = ["main", "sdk"]
    hashes = {
        "main": "6e8a88c70a17a1f6a005ec53d621d3c8d53dddc3a8c51f21a0caa5f4c329784e",
        "sdk": "3abe3c58afb318ac6964d2ee418398223de0d7894e3157ad759f248971d39d91",
    }
    expected = {
        "title_id": "040074A01BF12000",
        "display_version": "3.2.0",
        "title_version": 458752,
        "exefs_sha256": hashes,
    }

    code = build_dkb_ps5.generate_modules_c(layout, linked, hashes, expected=expected)

    assert "const RtLayoutEntry rt_layout[]" in code
    assert '{"main", MOD_MAIN_BASE, MOD_MAIN_SIZE}' in code
    assert '{"sdk", MOD_SDK_BASE, MOD_SDK_SIZE}' in code
    assert "int rt_linked_modules(RtModule *out, int max)" in code
    assert 'out[n++] = (RtModule){"main", MOD_MAIN_BASE, MOD_MAIN_SIZE, main_fn_addrs, main_fn_ptrs, main_fn_count};' in code
    assert 'out[n++] = (RtModule){"sdk", MOD_SDK_BASE, MOD_SDK_SIZE, sdk_fn_addrs, sdk_fn_ptrs, sdk_fn_count};' in code
    assert 'const char rt_default_exefs[] = "/data/dkb-ps5/game/exefs";' in code
    assert 'const char rt_default_romfs[] = "/data/dkb-ps5/game/romfs";' in code
    assert 'const char rt_default_profile[] = "/data/dkb-ps5/saves";' in code
    assert 'const char rt_game_target[] = "dkb458752";' in code
    assert 'const char rt_game_display[] = "3.2.0";' in code
    assert "const RtFileHash rt_exefs_sha256[]" in code
    assert "_Static_assert(MOD_MAIN_BASE == 0x7000000000ull && MOD_MAIN_SIZE == 0x3a00000ull" in code


def test_build_ninja_for_chunks_emits_ps5_znver2_rules(tmp_path: Path) -> None:
    gen_dir = tmp_path / "gen"
    out_dir = tmp_path / "build"
    (gen_dir / "main").mkdir(parents=True)
    (gen_dir / "sdk").mkdir(parents=True)
    c_main = gen_dir / "main" / "main_0000.c"
    c_main_tbl = gen_dir / "main" / "main_table.c"
    c_sdk = gen_dir / "sdk" / "sdk_0000.c"
    c_sdk_tbl = gen_dir / "sdk" / "sdk_table.c"
    modules_c = out_dir / "modules.c"
    for p in (c_main, c_main_tbl, c_sdk, c_sdk_tbl, modules_c):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("// stub\n", encoding="utf-8")

    mods = {
        "main": [c_main, c_main_tbl],
        "sdk": [c_sdk, c_sdk_tbl],
    }
    target_flags = ["-target", "x86_64-sie-ps5", "-fno-stack-protector", "-fno-plt", "-femulated-tls"]

    ninja_text, obj_paths = build_dkb_ps5.build_ninja_for_chunks(
        gen_dir=gen_dir,
        out_dir=out_dir,
        mods=mods,
        modules_c=modules_c,
        pool_depth=4,
        target_flags=target_flags,
    )

    assert "pool gen" in ninja_text
    assert "depth = 4" in ninja_text
    assert "x86_64-sie-ps5" in ninja_text
    assert "-march=znver2" in ninja_text
    assert "-ffp-contract=off" in ninja_text
    assert "-O2" in ninja_text
    assert "-ffunction-sections" in ninja_text
    assert "-fdata-sections" in ninja_text
    assert "-DDKB_PS5=1" in ninja_text
    assert "-Wno-return-type" in ninja_text
    assert "-Wno-unused-label" in ninja_text
    assert "-fno-strict-aliasing" in ninja_text
    assert "-fvisibility=hidden" in ninja_text
    assert "rule cc_gen" in ninja_text
    assert "pool = gen" in ninja_text
    assert len(obj_paths) == 5  # 4 chunk/table files + modules.o


def test_build_merged_romfs_index_and_dlc_presence(tmp_path: Path) -> None:
    game_dir = tmp_path / "game"
    base_romfs = game_dir / "base" / "romfs"
    upd_romfs = game_dir / "updates" / "458752" / "romfs"
    dlc_romfs = game_dir / "dlc" / "040074a01bf13001" / "0" / "romfs"
    out_dir = tmp_path / "out"

    (base_romfs / "Actor").mkdir(parents=True)
    (upd_romfs / "Actor").mkdir(parents=True)
    (dlc_romfs / "DlcPack").mkdir(parents=True)

    (base_romfs / "Actor" / "keep.bin").write_bytes(b"base-keep")
    (base_romfs / "Actor" / "override.bin").write_bytes(b"base-old")
    (upd_romfs / "Actor" / "override.bin").write_bytes(b"update-new-data")
    (upd_romfs / "Actor" / "added.bin").write_bytes(b"upd-added")
    (upd_romfs / ".listing").write_text("ignore", encoding="utf-8")
    (dlc_romfs / "DlcPack" / "dlc.bin").write_bytes(b"dlc-bytes")

    meta = build_dkb_ps5.build_merged_romfs_index(game_dir, out_dir)

    idx_bin = out_dir / "romfs-index.bin"
    cfg_h = out_dir / "romfs_config.h"
    aoc_bin = out_dir / "aoc-0" / "aoc-index.bin"
    assert idx_bin.is_file()
    assert cfg_h.is_file()
    assert aoc_bin.is_file()

    data = idx_bin.read_bytes()
    magic, count, strings_off = struct.unpack_from("<8sQQ", data, 0)
    assert magic == b"TOTKRFS1"
    assert count == 3
    assert strings_off == 24 + 3 * 24

    cfg_text = cfg_h.read_text(encoding="utf-8")
    assert "#define ROMFS_FILE_COUNT 3ull" in cfg_text
    assert f'#define ROMFS_INDEX_SHA256 "{hashlib.sha256(data).hexdigest()}"' in cfg_text

    # Verify update overrode base size (15 bytes vs 8 bytes)
    rows = [struct.unpack_from("<QQII", data, 24 + i * 24) for i in range(count)]
    names_and_sizes = {
        data[strings_off + r[2] : strings_off + r[2] + r[3] - 1].decode("utf-8"): r[1]
        for r in rows
    }
    assert names_and_sizes == {
        "Actor/added.bin": len(b"upd-added"),
        "Actor/keep.bin": len(b"base-keep"),
        "Actor/override.bin": len(b"update-new-data"),
    }
    assert meta["dlc_present"] is True
    assert meta["dlc_file_count"] == 1


def test_validate_exefs_hashes_detects_mismatch(tmp_path: Path) -> None:
    exefs = tmp_path / "exefs"
    exefs.mkdir()
    for name in ("main", "sdk", "rtld", "main.npdm"):
        (exefs / name).write_bytes(name.encode("utf-8"))

    expected_path = tmp_path / "expected.json"
    expected_path.write_text(
        json.dumps(
            {
                "title_id": "040074A01BF12000",
                "display_version": "3.2.0",
                "title_version": 458752,
                "exefs_sha256": {
                    name: hashlib.sha256(name.encode("utf-8")).hexdigest()
                    for name in ("main", "sdk", "rtld", "main.npdm")
                },
            }
        ),
        encoding="utf-8",
    )

    data, actual = build_dkb_ps5.validate_exefs(exefs, expected_path)
    assert data["display_version"] == "3.2.0"
    assert set(actual.keys()) == {"main", "sdk", "rtld", "main.npdm"}

    (exefs / "sdk").write_bytes(b"corrupted")
    with pytest.raises(SystemExit):
        build_dkb_ps5.validate_exefs(exefs, expected_path)


def test_headless_fself_and_package_when_built() -> None:
    eboot = OUT_HEADLESS / "eboot.bin"
    if not eboot.is_file():
        pytest.skip(f"{eboot} not built yet (requires external game dump)")

    assert eboot.stat().st_size > 1_000_000, f"Unexpectedly small eboot.bin: {eboot}"
    assert (OUT_HEADLESS / "sce_module" / "libc.prx").is_file()
    assert (OUT_HEADLESS / "romfs-index.bin").is_file()

    icon0 = OUT_HEADLESS / "sce_sys" / "icon0.png"
    assert icon0.is_file()
    assert icon0.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    param_path = OUT_HEADLESS / "sce_sys" / "param.json"
    assert param_path.is_file()
    param_text = param_path.read_text(encoding="utf-8")
    param = json.loads(param_text)
    assert param["titleId"] == "PPSA99200"
    assert param["attribute3"] == 0x140040
    assert param["kernel"]["flexibleMemorySize"] == 754974720

    # Zero legacy tokens in param.json
    from test_naming_hygiene import LEGACY_PATTERN

    assert LEGACY_PATTERN.search(param_text) is None, f"Legacy token found in {param_path}"

    # Inspect FSELF signature
    assert NATIVE_TOOL.is_file(), f"Missing ps5-native-tool: {NATIVE_TOOL}"
    inspect_res = subprocess.run(
        [str(NATIVE_TOOL), "self", "--inspect", "--file", str(eboot)],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert inspect_res.returncode == 0, (
        f"ps5-native-tool self --inspect failed:\n{inspect_res.stdout}\n{inspect_res.stderr}"
    )
    combined = f"{inspect_res.stdout}\n{inspect_res.stderr}"
    assert re.search(r"integrity\s*:\s*valid", combined, re.IGNORECASE) or (
        re.search(r"\bvalid\b", combined, re.IGNORECASE)
        and not re.search(r"\binvalid\b", combined, re.IGNORECASE)
    ), f"Expected valid integrity in inspect output:\n{combined}"

    # Verify lifted build artifacts & 0 unresolved imports
    elf = BUILD_DKB / "llvm-pie.elf"
    if elf.is_file():
        exported = set((KIT_DIR / "link" / "exported.txt").read_text(encoding="utf-8").split())
        nm_res = subprocess.run(
            [str(LLVM_NM), "-D", "--undefined-only", str(elf)],
            capture_output=True,
            text=True,
            check=True,
        )
        unresolved = []
        for line in nm_res.stdout.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] == "U":
                sym = parts[1].split("@")[0]
                if sym not in exported:
                    unresolved.append(sym)
        assert unresolved == [], f"Unresolved U imports outside exported.txt: {sorted(set(unresolved))}"

    idx_bin = BUILD_DKB / "romfs-index.bin"
    assert idx_bin.is_file()
    magic, file_count, _ = struct.unpack_from("<8sQQ", idx_bin.read_bytes(), 0)
    assert magic == b"TOTKRFS1"
    assert file_count > 1000
