# dkb-ps5-recomp — Phase 2 tests for Vulkan/RADV runtime archive, offline shader tooling, and FSELF.
# SPDX-License-Identifier: GPL-3.0-or-later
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
BUILD_RUNTIME_SCRIPT = SCRIPTS_DIR / "build_runtime_ps5.py"
PREPARE_SHADERS_SCRIPT = SCRIPTS_DIR / "prepare_ps5_shaders.py"
CAPS_JSON = PROJECT_ROOT / "docs" / "ps5_vk_caps.json"
VULKAN_ARCHIVE = PROJECT_ROOT / "build" / "libdkbrt_ps5.a"
VULKAN_MANIFEST = PROJECT_ROOT / "build" / "vulkan" / "runtime_manifest.json"
VULKAN_OBJ_DIR = PROJECT_ROOT / "build" / "vulkan" / "obj"
VULKAN_LINK_ELF = PROJECT_ROOT / "build" / "vulkan" / "link_check" / "link_check.elf"

SDK_DIR = PROJECT_ROOT / "third_party" / "ps5-sdk"
KIT_DIR = SDK_DIR / "kit"
TOOLS_DIR = SDK_DIR / "tools" / "bin"
LLVM_NM = TOOLS_DIR / "llvm-nm"
NATIVE_TOOL = TOOLS_DIR / "ps5-native-tool"

OUT_VULKAN = PROJECT_ROOT / "out" / "PPSA99200-vulkan"
BUILD_DKB = PROJECT_ROOT / "build" / "dkb458752"


def _unresolved_u_imports(elf: Path) -> list[str]:
    exported = set((KIT_DIR / "link" / "exported.txt").read_text(encoding="utf-8").split())
    nm_res = subprocess.run(
        [str(LLVM_NM), "-D", "--undefined-only", str(elf)],
        capture_output=True,
        text=True,
        check=True,
    )
    unresolved: list[str] = []
    for line in nm_res.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "U":
            sym = parts[1].split("@")[0]
            if sym not in exported:
                unresolved.append(sym)
    return sorted(set(unresolved))


def test_build_runtime_ps5_vulkan_compiles_and_link_checks_cleanly() -> None:
    assert BUILD_RUNTIME_SCRIPT.is_file(), f"Missing runtime build script: {BUILD_RUNTIME_SCRIPT}"

    res = subprocess.run(
        [sys.executable, str(BUILD_RUNTIME_SCRIPT), "--mode", "vulkan", "--link-check"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, (
        f"build_runtime_ps5.py --mode vulkan --link-check failed (rc={res.returncode}):\n"
        f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    )

    assert VULKAN_ARCHIVE.is_file(), f"Missing Vulkan runtime archive: {VULKAN_ARCHIVE}"
    archive_size = VULKAN_ARCHIVE.stat().st_size
    assert archive_size > 1_000_000, f"Vulkan archive unexpectedly small ({archive_size} bytes)"

    assert VULKAN_MANIFEST.is_file(), f"Missing Vulkan runtime manifest: {VULKAN_MANIFEST}"
    manifest = json.loads(VULKAN_MANIFEST.read_text(encoding="utf-8"))
    assert manifest["mode"] == "vulkan"
    assert manifest["failed_count"] == 0, f"Unexpected compile failures: {manifest}"
    assert manifest["archive"] == "build/libdkbrt_ps5.a"

    compiled_names = {Path(p).name for p in manifest["compiled"]}
    for required in (
        "vk_backend.c",
        "vk_caps.c",
        "vk_crumbs.c",
        "vk_device.c",
        "vk_driver_env.c",
        "vk_exec.c",
        "vk_exec_draw.c",
        "vk_fsr3.c",
        "vk_fsr3fi.c",
        "vk_framegen.c",
        "vk_memory.c",
        "vk_pipeline.c",
        "vk_present.c",
        "vk_texture.c",
        "vk_astc_bc1.c",
        "vk_objmv.c",
        "vk_objmv_pass.c",
        "vk_reactive.c",
        "vk_sidecar.c",
        "mods.c",
        "ov_nfp.c",
        "report.c",
        "scenario_save.c",
        "spirv_gs_fallback.c",
        "spirv_precise_fma.c",
        "spirv_ssbo_len.c",
        "dkb_map.c",
        "vk_vma.cpp",
        "gfx_window.c",
        "dkb_menu_ps5.cpp",
        "dkb_binds_ps5.cpp",
        "dkb_splash_ps5.c",
        "dkb_ui_text_ps5.c",
        "option_rows.cpp",
        "perf_counter.cpp",
        "imgui.cpp",
        "imgui_draw.cpp",
        "imgui_tables.cpp",
        "imgui_widgets.cpp",
        "imgui_impl_vulkan.cpp",
        "dkb_vk_dispatch.c",
        "dkb_display_ps5.c",
        "dkb_platform_ps5.c",
        "dkb_mem_ps5.c",
    ):
        assert required in compiled_names, f"Missing required Vulkan TU: {required}"
    for replaced in ("menu.cpp", "binds_page.cpp", "vk_splash.c"):
        assert replaced not in compiled_names, f"PC TU should be replaced on PS5: {replaced}"

    for forbidden in (
        "gfx_window_sdl.c",
        "gfx_window_win.c",
        "menu_sdl.cpp",
        "menu_win.cpp",
        "linux.c",
        "win32.c",
        "vk_exec_probe.c",
        "vk_dlssg.cpp",
    ):
        assert forbidden not in compiled_names, f"Forbidden Vulkan TU compiled: {forbidden}"

    # Verify ZERO /usr/include/ leakage across every compiled depfile
    depfiles = sorted(VULKAN_OBJ_DIR.glob("*.d"))
    assert len(depfiles) == manifest["compiled_count"], (
        f"Expected {manifest['compiled_count']} depfiles, found {len(depfiles)}"
    )
    leaks: list[str] = []
    for dep in depfiles:
        text = dep.read_text(encoding="utf-8", errors="replace").replace("\\\n", " ")
        _, _, rhs = text.partition(":")
        for tok in rhs.split():
            if tok.startswith("/usr/include/"):
                leaks.append(f"{dep.name}: {tok}")
    assert leaks == [], f"Host /usr/include/ header leakage detected: {leaks[:10]}"

    # Verify link-check ELF has 0 unresolved U imports outside exported.txt
    assert VULKAN_LINK_ELF.is_file(), f"Missing link-check ELF: {VULKAN_LINK_ELF}"
    assert _unresolved_u_imports(VULKAN_LINK_ELF) == []


def _import_prepare_shaders():
    assert PREPARE_SHADERS_SCRIPT.is_file(), f"Missing script: {PREPARE_SHADERS_SCRIPT}"
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import prepare_ps5_shaders  # noqa: PLC0415

    return prepare_ps5_shaders


def test_prepare_ps5_shaders_xlate_id_matches_gfx_shader_c_contract() -> None:
    mod = _import_prepare_shaders()
    caps = mod.load_ps5_caps(CAPS_JSON)
    assert caps["vk_caps"] == {
        "float64": 1,
        "sbuf_align": 0,
        "subgroup": [64, 32, 32, 64],
        "gather_bits": 8,
    }

    # Exact reference calculation from dkb-pc-recomp/runtime/gfx_shader.c:353-380
    base_hex = "a" * 64
    base_bytes = bytes.fromhex(base_hex)
    step1 = hashlib.sha256(base_bytes + b"TKHO f64=1 sbuf=0 sg=64,32,32 gather=8").digest()
    expected_hex = hashlib.sha256(step1 + b"TKHG" + struct.pack("<I", 64)).hexdigest()

    actual_hex = mod.compute_ps5_xlate_id(caps, base_xlate_id=base_hex)
    assert re.fullmatch(r"[0-9a-f]{64}", actual_hex) is not None
    assert actual_hex == expected_hex
    # Deterministic across repeated calls
    assert mod.compute_ps5_xlate_id(caps, base_xlate_id=base_hex) == expected_hex

    # Default host caps (float64=1, sbuf=0, sg=[32,32,32,32], gather=0) preserve base xlate_id
    default_caps = {
        "vk_caps": {
            "float64": 1,
            "sbuf_align": 0,
            "subgroup": [32, 32, 32, 32],
            "gather_bits": 0,
        }
    }
    assert mod.compute_ps5_xlate_id(default_caps, base_xlate_id=base_hex) == base_hex

    # Using real upstream build_xlate identity produces a valid 64-char hex digest
    real_effective = mod.compute_ps5_xlate_id(caps)
    assert re.fullmatch(r"[0-9a-f]{64}", real_effective) is not None
    assert real_effective != mod.base_xlate_identity()


def test_prepare_ps5_shaders_pack_wrapper_produces_tkspack1(tmp_path: Path) -> None:
    mod = _import_prepare_shaders()
    caps = mod.load_ps5_caps(CAPS_JSON)

    cache_dir = tmp_path / "shader-cache"
    (cache_dir / "in").mkdir(parents=True)
    key_hex = "11" * 32
    iid_hex = "22" * 32
    minimal_spv = struct.pack(
        "<15I",
        0x07230203, 0x00010500, 0, 10, 0,
        (4 << 16) | 15, 0, 1, 0x006E6961,
        (5 << 16) | 54, 2, 1, 0, 3,
        (1 << 16) | 56,
    )
    (cache_dir / f"{key_hex}.spv").write_bytes(minimal_spv)
    (cache_dir / f"{key_hex}.res.json").write_text('{"stage":"vs"}', encoding="utf-8")
    (cache_dir / f"{key_hex}.use").write_bytes(struct.pack("<5I", 0x4D554B54, 2, 0, 0, 0))
    (cache_dir / "in" / f"{iid_hex}.in").write_bytes(b"TKSI" + b"\x00" * 32)

    out_dir = tmp_path / "ps5-out"
    result = mod.pack_ps5_shader_cache(
        cache_dir=cache_dir,
        out_dir=out_dir,
        keep=True,
        caps=caps,
        base_xlate_id="b" * 64,
    )

    pack_path = out_dir / "shader-cache.pack"
    id_path = out_dir / "dkb_xlate.id"
    assert pack_path.is_file()
    assert id_path.is_file()
    assert result["packed_count"] == 4

    raw = pack_path.read_bytes()
    assert raw[:8] == b"TKSPACK1"
    count, reserved = struct.unpack_from("<II", raw, 8)
    assert count == 4
    assert reserved == 0
    assert id_path.read_text(encoding="ascii").strip() == "b" * 64


def test_prepare_ps5_shaders_cli_check_caps_exits_zero() -> None:
    assert PREPARE_SHADERS_SCRIPT.is_file()
    res = subprocess.run(
        [sys.executable, str(PREPARE_SHADERS_SCRIPT), "--check-caps", "--caps", str(CAPS_JSON)],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, (
        f"prepare_ps5_shaders.py --check-caps failed (rc={res.returncode}):\n"
        f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    )
    payload = json.loads(res.stdout)
    assert payload["title_id"] == "PPSA99200"
    assert payload["vk_caps"] == {
        "float64": 1,
        "sbuf_align": 0,
        "subgroup": [64, 32, 32, 64],
        "gather_bits": 8,
    }
    assert re.fullmatch(r"[0-9a-f]{64}", payload["base_xlate_id"]) is not None
    assert re.fullmatch(r"[0-9a-f]{64}", payload["effective_ps5_xlate_id"]) is not None
    assert payload["host_env"]["DKB_GATHER_BIAS"] == "8"
    assert payload["host_env"]["DKB_GPL"] == "0"


def test_vulkan_fself_and_package_when_built() -> None:
    eboot = OUT_VULKAN / "eboot.bin"
    if not eboot.is_file():
        pytest.skip(f"{eboot} not built yet (requires external game dump)")

    assert eboot.stat().st_size > 1_000_000, f"Unexpectedly small eboot.bin: {eboot}"
    assert (OUT_VULKAN / "sce_module" / "libc.prx").is_file()
    assert (OUT_VULKAN / "romfs-index.bin").is_file()
    if (BUILD_DKB / "aoc-0" / "aoc-index.bin").is_file():
        assert (OUT_VULKAN / "aoc-0" / "aoc-index.bin").is_file()

    # Verify dkb.ini exists beside eboot.bin with PS5 RADV/UMA settings
    ini_path = OUT_VULKAN / "dkb.ini"
    assert ini_path.is_file(), f"Missing dkb.ini beside Vulkan eboot.bin: {ini_path}"
    ini_text = ini_path.read_text(encoding="utf-8")
    assert re.search(r"^\s*memory\s*=\s*import\s*$", ini_text, re.MULTILINE)
    assert re.search(r"^\s*gpl\s*=\s*0\s*$", ini_text, re.MULTILINE)
    assert re.search(r"^\s*astc_bc\s*=\s*1\s*$", ini_text, re.MULTILINE)

    # Verify param.json
    param_path = OUT_VULKAN / "sce_sys" / "param.json"
    assert param_path.is_file()
    param_text = param_path.read_text(encoding="utf-8")
    param = json.loads(param_text)
    assert param["titleId"] == "PPSA99200"
    assert param["attribute3"] == 0x140040
    assert param["kernel"]["flexibleMemorySize"] == 754974720

    from test_naming_hygiene import LEGACY_PATTERN

    assert LEGACY_PATTERN.search(param_text) is None, f"Legacy token found in {param_path}"
    assert LEGACY_PATTERN.search(ini_text) is None, f"Legacy token found in {ini_path}"

    # Verify FSELF integrity
    assert NATIVE_TOOL.is_file()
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
    assert re.search(r"integrity\s*:\s*valid", combined, re.IGNORECASE), (
        f"Expected 'integrity: valid' in inspect output:\n{combined}"
    )

    # Verify Vulkan PIE ELF has 0 unresolved U imports outside exported.txt
    elf = BUILD_DKB / "llvm-pie-vulkan.elf"
    if elf.is_file():
        assert _unresolved_u_imports(elf) == []


def test_write_ps5_shader_id_and_manifest_writes_locked_caps(tmp_path: Path) -> None:
    mod = _import_prepare_shaders()
    caps = mod.load_ps5_caps(CAPS_JSON)

    # 1. Direct helper test with deterministic base_xlate_id
    out_dir = tmp_path / "shader-cache-direct"
    manifest = mod.write_ps5_shader_id_and_manifest(
        out_dir=out_dir,
        caps=caps,
        base_xlate_id="c" * 64,
    )
    id_file = out_dir / "dkb_xlate.id"
    manifest_file = out_dir / "ps5_shader_manifest.json"
    assert id_file.is_file()
    assert manifest_file.is_file()
    assert id_file.read_text(encoding="ascii").strip() == "c" * 64

    loaded = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert loaded == manifest
    assert loaded["title_id"] == "PPSA99200"
    assert loaded["vk_caps"] == caps["vk_caps"]
    assert loaded["base_xlate_id"] == "c" * 64
    assert loaded["effective_ps5_xlate_id"] == mod.compute_ps5_xlate_id(caps, base_xlate_id="c" * 64)

    # 2. CLI --write-id writes real upstream base identity + locked PS5 manifest
    cli_out = tmp_path / "shader-cache-cli"
    res = subprocess.run(
        [
            sys.executable,
            str(PREPARE_SHADERS_SCRIPT),
            "--write-id",
            "--caps",
            str(CAPS_JSON),
            "--out-dir",
            str(cli_out),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"--write-id failed:\n{res.stdout}\n{res.stderr}"
    cli_manifest = json.loads(res.stdout)
    expected_base = mod.base_xlate_identity()
    assert (cli_out / "dkb_xlate.id").read_text(encoding="ascii").strip() == expected_base
    assert cli_manifest["base_xlate_id"] == expected_base
    assert cli_manifest["effective_ps5_xlate_id"] == mod.compute_ps5_xlate_id(caps, base_xlate_id=expected_base)
    assert cli_manifest["vk_caps"] == caps["vk_caps"]

    # 3. Missing --xlate-dir fails cleanly without traceback when --verify-xlate is requested
    missing_xlate = tmp_path / "missing-xlate"
    fail_res = subprocess.run(
        [
            sys.executable,
            str(PREPARE_SHADERS_SCRIPT),
            "--verify-xlate",
            "--xlate-dir",
            str(missing_xlate),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert fail_res.returncode != 0
    assert "Traceback" not in fail_res.stderr
    assert "ERROR:" in fail_res.stderr


def test_built_dkb_xlate_binary_and_shader_cache_manifest_when_present(tmp_path: Path) -> None:
    xlate_dir = PROJECT_ROOT / "build" / "xlate"
    xlate_bin = xlate_dir / ("dkb_xlate.exe" if os.name == "nt" else "dkb_xlate")
    if not xlate_bin.is_file():
        pytest.skip(f"{xlate_bin} not built yet (run prepare_ps5_shaders.py --build-xlate)")

    mod = _import_prepare_shaders()
    caps = mod.load_ps5_caps(CAPS_JSON)
    expected_base = mod.base_xlate_identity()

    assert xlate_bin.stat().st_size > 1_000_000, f"Unexpectedly small dkb_xlate: {xlate_bin}"
    if os.name != "nt":
        assert os.access(xlate_bin, os.X_OK), f"{xlate_bin} is not executable"

    probe = mod.verify_xlate_binary(xlate_dir)
    assert probe["verified"] is True
    assert probe["xlate_id"] == expected_base
    assert "probe-nvn2-c0: passed" in probe["probe_nvn2_c0"]
    assert probe["serve_eof_returncode"] == 0

    # Verify CLI --verify-xlate --write-manifest into isolated temp dir
    tmp_cache = tmp_path / "shader-cache"
    res = subprocess.run(
        [
            sys.executable,
            str(PREPARE_SHADERS_SCRIPT),
            "--verify-xlate",
            "--write-manifest",
            "--xlate-dir",
            str(xlate_dir),
            "--out-dir",
            str(tmp_cache),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"--verify-xlate --write-manifest failed:\n{res.stdout}\n{res.stderr}"
    payload = json.loads(res.stdout)
    assert payload["base_xlate_id"] == expected_base
    assert payload["effective_ps5_xlate_id"] == mod.compute_ps5_xlate_id(caps, base_xlate_id=expected_base)
    assert payload["xlate_verification"]["verified"] is True
    assert (tmp_cache / "dkb_xlate.id").read_text(encoding="ascii").strip() == expected_base

    # If build/shader-cache/ exists, verify its locked manifest & id match caps
    built_cache = PROJECT_ROOT / "build" / "shader-cache"
    if (built_cache / "dkb_xlate.id").is_file():
        assert (built_cache / "dkb_xlate.id").read_text(encoding="ascii").strip() == expected_base
        built_manifest = json.loads((built_cache / "ps5_shader_manifest.json").read_text(encoding="utf-8"))
        assert built_manifest["title_id"] == "PPSA99200"
        assert built_manifest["vk_caps"] == caps["vk_caps"]
        assert built_manifest["effective_ps5_xlate_id"] == mod.compute_ps5_xlate_id(
            caps, base_xlate_id=expected_base
        )


def test_gen_ps_prompts_manifest_structure_when_generated() -> None:
    western_dir = PROJECT_ROOT / "build" / "romfs-patches-ps"
    nintendo_dir = PROJECT_ROOT / "build" / "romfs-patches-ps-nintendo"
    if not (western_dir / "manifest.tsv").is_file() and not (nintendo_dir / "manifest.tsv").is_file():
        pytest.skip("PlayStation prompt overlays not generated yet (requires external game dump)")

    archive_re = re.compile(r"^Font/Font(_\w+)?\.Nin_Ounce_NVN2\.bfarc\.zs$")
    hex64_re = re.compile(r"^[0-9a-f]{64}$")

    for overlay_dir, expected_upstream_layout in (
        (western_dir, "xbox"),
        (nintendo_dir, "nintendo"),
    ):
        manifest_path = overlay_dir / "manifest.tsv"
        assert manifest_path.is_file(), f"Missing prompt manifest: {manifest_path}"
        lines = manifest_path.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 6, f"Expected 1 header + 5 archive rows in {manifest_path}, got {len(lines)}"
        assert lines[0].startswith("# path\tsize\tsha256\toriginal_sha256")
        assert f"--layout {expected_upstream_layout}" in lines[0]

        seen_paths: set[str] = set()
        for row in lines[1:]:
            cols = row.split("\t")
            assert len(cols) == 4, f"Expected 4 TSV columns in {manifest_path}: {row!r}"
            rel_path, size_str, patched_sha, orig_sha = cols
            assert archive_re.fullmatch(rel_path), f"Unexpected prompt archive path: {rel_path}"
            assert rel_path not in seen_paths, f"Duplicate archive entry: {rel_path}"
            seen_paths.add(rel_path)

            assert hex64_re.fullmatch(patched_sha), f"Invalid sha256: {patched_sha}"
            assert hex64_re.fullmatch(orig_sha), f"Invalid original_sha256: {orig_sha}"
            assert patched_sha != orig_sha, f"Prompt archive {rel_path} appears unpatched"

            archive_file = overlay_dir / rel_path
            assert archive_file.is_file(), f"Missing patched archive listed in manifest: {archive_file}"
            raw = archive_file.read_bytes()
            assert len(raw) == int(size_str), f"Size mismatch for {archive_file}"
            assert hashlib.sha256(raw).hexdigest() == patched_sha, f"SHA-256 mismatch for {archive_file}"

    # Verify zero game files / archives / manifests are tracked by git
    tracked = subprocess.run(
        ["git", "-C", str(PROJECT_ROOT), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    for rel in tracked:
        assert not rel.endswith(".bfarc.zs"), f"Game archive tracked in git: {rel}"
        assert not rel.endswith("manifest.tsv"), f"Generated prompt manifest tracked in git: {rel}"
        assert Path(rel).name not in ("dkb_xlate", "dkb_xlate.exe", "dkb_xlate.id"), (
            f"Built translator artifact tracked in git: {rel}"
        )


def test_verify_xlate_binary_requires_and_validates_id_file(tmp_path: Path) -> None:
    mod = _import_prepare_shaders()
    xlate_dir = tmp_path / "xlate"
    xlate_dir.mkdir(parents=True)
    exe = xlate_dir / mod.XLATE_EXE_NAME
    exe.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "if '--probe-nvn2-c0' in sys.argv:\n"
        "    print('probe-nvn2-c0: passed (stub)')\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)

    # Missing .id file must fail loudly with FileNotFoundError.
    with pytest.raises(FileNotFoundError, match="Missing translator identity file"):
        mod.verify_xlate_binary(xlate_dir, base_xlate_id="a" * 64)

    # Mismatched .id file must fail with ValueError.
    id_file = exe.with_suffix(".id")
    id_file.write_text("b" * 64 + "\n", encoding="ascii")
    with pytest.raises(ValueError, match="Translator identity mismatch"):
        mod.verify_xlate_binary(xlate_dir, base_xlate_id="a" * 64)

    # Matching .id file succeeds.
    id_file.write_text("a" * 64 + "\n", encoding="ascii")
    result = mod.verify_xlate_binary(xlate_dir, base_xlate_id="a" * 64)
    assert result["verified"] is True
    assert result["id_file"] == str(id_file)
    assert result["xlate_id"] == "a" * 64


def test_build_xlate_write_manifest_honors_out_dir_and_no_bytecode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mod = _import_prepare_shaders()
    recorded_xlate_dirs: list[Path | None] = []

    def _fake_build_xlate(out_dir: Path | None = None, *, defined_float_minmax: bool = False) -> int:
        recorded_xlate_dirs.append(out_dir)
        return 0

    monkeypatch.setattr(mod, "run_build_xlate", _fake_build_xlate)

    custom_out = tmp_path / "custom-shader-cache"
    rc = mod.main(
        [
            "--build-xlate",
            "--write-manifest",
            "--out-dir",
            str(custom_out),
            "--caps",
            str(CAPS_JSON),
        ]
    )
    assert rc == 0
    assert recorded_xlate_dirs == [mod.DEFAULT_XLATE_DIR]
    assert (custom_out / "dkb_xlate.id").is_file()
    assert (custom_out / "ps5_shader_manifest.json").is_file()
    payload = json.loads(capsys.readouterr().out)
    assert payload["xlate_id_file"] == str(custom_out / "dkb_xlate.id")

    # Verify run_prepare_shaders invokes Python with -B and PYTHONDONTWRITEBYTECODE=1.
    captured_calls: list[tuple[list[str], dict[str, str]]] = []

    class _Done:
        returncode = 0

    def _fake_run(cmd: list[str], *, cwd: Path, env: dict[str, str], check: bool) -> _Done:
        captured_calls.append((cmd, env))
        return _Done()

    monkeypatch.setattr(mod.subprocess, "run", _fake_run)
    caps = mod.load_ps5_caps(CAPS_JSON)
    assert mod.run_prepare_shaders(tmp_path / "pc-build", caps=caps, no_run=True) == 0
    assert len(captured_calls) == 1
    cmd, env = captured_calls[0]
    assert cmd[1] == "-B"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"


def test_ps5_bahs_ndsr_recovery_and_gs_stage_classification() -> None:
    """Verify BAHS/NDSR shared-control dedup, raw Ampere compute SASS, and GS stage recovery."""
    import struct

    mod = _import_prepare_shaders()
    census = mod._import_upstream("dkb_shader_census")

    # 1. Stage classification: SPH version 4 graphics stages + raw Ampere compute SASS with low bits 1 or 2.
    def _sph(ver: int, stype: int, hdr_type: int = 1) -> bytes:
        w0 = (hdr_type & 31) | ((ver & 31) << 5) | ((stype & 15) << 10)
        return struct.pack("<I", w0) + b"\x00" * 60

    assert mod._ps5_stage_of_code(_sph(4, 1)) == "vs"
    assert mod._ps5_stage_of_code(_sph(4, 4)) == "gs"
    assert mod._ps5_stage_of_code(_sph(4, 5)) == "ps"
    assert mod._ps5_stage_of_code(_sph(4, 2)) is None  # tessellation
    assert mod._ps5_stage_of_code(_sph(4, 3)) is None  # tessellation
    # Raw Ampere compute SASS whose first word ends in 0x01 or 0x02 with non-4 version MUST be 'cs' (not dropped!).
    assert mod._ps5_stage_of_code(_sph(7, 0, hdr_type=1)) == "cs"
    assert mod._ps5_stage_of_code(_sph(0, 5, hdr_type=2)) == "cs"
    assert mod._ps5_stage_of_code(struct.pack("<I", 0x00007200) + b"\x00" * 60) == "cs"

    # 2. Synthetic BAHS where TWO records share the SAME control_at with DIFFERENT code_off (ps + gs).
    ctl = bytearray(0xD8)
    ctl[0:8] = census.CONTROL_MAGIC
    struct.pack_into("<I", ctl, 0x30, 0xD8)
    struct.pack_into("<I", ctl, 0x38, 64)
    struct.pack_into("<I", ctl, 0x44, 0)

    start = 32
    rec0_off = start
    rec1_off = start + 16
    ctl_off = start + 32
    pool_off = ctl_off + len(ctl)
    code0 = _sph(4, 5)  # ps at code_off=0
    code1 = _sph(4, 4)  # gs at code_off=64
    pool_bytes = code0 + code1

    bahs = bytearray(pool_off + len(pool_bytes))
    bahs[0:4] = b"BAHS"
    struct.pack_into("<3I", bahs, 20, start, len(pool_bytes), pool_off)
    struct.pack_into("<QIi", bahs, rec0_off, 0, len(ctl), ctl_off - rec0_off)
    struct.pack_into("<QIi", bahs, rec1_off, len(code0), len(ctl), ctl_off - rec1_off)
    bahs[ctl_off : ctl_off + len(ctl)] = ctl
    bahs[pool_off : pool_off + len(pool_bytes)] = pool_bytes

    recovered = list(mod._ps5_sharcb_stages(bytes(bahs), census))
    assert len(recovered) == 2, f"Expected both shared-control BAHS stages, got {len(recovered)}"
    assert [st for st, _, _ in recovered] == ["ps", "gs"]

    # 3. Synthetic NDSR where TWO entries share the SAME control_at with DIFFERENT code_at.
    ndsr = bytearray(12 + 32 + len(ctl) + len(pool_bytes))
    ndsr[0:4] = b"NDSR"
    ndsr_ctl = 12 + 32
    ndsr_code0 = ndsr_ctl + len(ctl)
    ndsr_code1 = ndsr_code0 + len(code0)
    struct.pack_into("<III", ndsr, 12, ndsr_ctl, 0, ndsr_code0)
    struct.pack_into("<III", ndsr, 28, ndsr_ctl, 0, ndsr_code1)
    ndsr[ndsr_ctl : ndsr_ctl + len(ctl)] = ctl
    ndsr[ndsr_code0 : ndsr_code0 + len(code0)] = code0
    ndsr[ndsr_code1 : ndsr_code1 + len(code1)] = _sph(7, 0, hdr_type=1)  # compute SASS

    recovered_ndsr = list(mod._ps5_ndsr_stages(bytes(ndsr), census))
    assert len(recovered_ndsr) == 2
    assert [st for st, _, _ in recovered_ndsr] == ["ps", "cs"]

    # 4. Prep tool template includes GS pre-translation and manifest records ps5_shader_prep_version >= 2.
    assert "prepare_nvn2_gs" in mod._PS5_SHADER_PREP_MAIN_TEMPLATE
    assert "nvn_geometry_control_pack_lowered" in mod._PS5_SHADER_PREP_MAIN_TEMPLATE
    assert mod._PS5_SHADER_PREP_VERSION >= 2


def test_prepare_ps5_shaders_upstream_python_env_handles_safepath() -> None:
    """Verify upstream tool subprocesses import sibling modules even when AppImage sets PYTHONSAFEPATH=1."""
    mod = _import_prepare_shaders()
    upstream_tools = mod.UPSTREAM_ROOT / "tools"
    if not (upstream_tools / "dkb_shader_census.py").is_file():
        pytest.skip(f"Upstream dkb_shader_census.py not found under {upstream_tools}")

    env = mod._upstream_python_env(
        upstream_tools,
        base_env={"PATH": os.environ.get("PATH", ""), "PYTHONSAFEPATH": "1", "PYTHONPATH": "/tmp/appdir"},
    )
    assert "PYTHONSAFEPATH" not in env
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(upstream_tools.resolve())
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"

    proc = subprocess.run(
        [sys.executable, "-B", str(upstream_tools / "dkb_shader_census.py"), "--help"],
        cwd=mod.UPSTREAM_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"dkb_shader_census.py --help failed: {proc.stderr}"
