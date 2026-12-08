# dkb-ps5-recomp — Regression tests for zero-external-repo vendoring and auto PS5 SDK download.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify vendored third_party/dkb-pc-recomp resolution, AppImage bundling, and SDK --download."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from builder import cli
from scripts import (
    build_dkb_ps5,
    build_runtime_ps5,
    gen_ps_prompts,
    make_appimage,
    prepare_ps5_shaders,
    setup_ps5_sdk,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_vendored_upstream_present_and_resolved_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DKB_UPSTREAM_SRC", raising=False)
    vendored = PROJECT_ROOT / "third_party" / "dkb-pc-recomp"
    assert (vendored / "recomp" / "gen.py").is_file()
    assert (vendored / "runtime" / "cfg.c").is_file()
    assert (vendored / "tools" / "dkb_ps_prompts.py").is_file()
    assert (vendored / "LICENSE").is_file()
    assert (vendored / "THIRD_PARTY_NOTICES.md").is_file()

    assert cli.resolve_upstream_root() == vendored
    assert build_dkb_ps5._resolve_upstream_root() == vendored
    assert prepare_ps5_shaders._resolve_upstream_root() == vendored
    assert gen_ps_prompts._resolve_upstream_root() == vendored
    assert vendored / "runtime" == build_runtime_ps5.UPSTREAM_RUNTIME


def test_appdir_bundles_vendored_upstream_cleanly(tmp_path: Path) -> None:
    appdir = make_appimage.stage_appdir(
        tmp_path / "AppDir",
        bundle_sdk=False,
        bundle_xlate=False,
        bundle_runtime_lib=False,
    )
    up = appdir / "usr" / "share" / "dkb-ps5-recomp" / "third_party" / "dkb-pc-recomp"
    assert (up / "recomp" / "gen.py").is_file()
    assert (up / "runtime" / "cfg.c").is_file()
    assert (up / "tools" / "dkb_ps_prompts.py").is_file()
    assert (up / "LICENSE").is_file()


def test_appdir_bundle_sdk_succeeds_and_strips_sample_art(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_sdk = tmp_path / "sdk"
    (fake_sdk / "tools" / "bin").mkdir(parents=True)
    (fake_sdk / "tools" / "bin" / "clang").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    (fake_sdk / "kit" / "title" / "sce_sys").mkdir(parents=True)
    (fake_sdk / "kit" / "kit.json").write_text('{"target_flags": [], "link": {}}', encoding="utf-8")
    (fake_sdk / "kit" / "title" / "sce_sys" / "icon0.png").write_bytes(b"PNG")
    (fake_sdk / "kit" / "title" / "sce_sys" / "pic0.dds").write_bytes(b"DDS")

    fake_proj = tmp_path / "proj"
    for d in ("builder", "scripts", "ps5", "docs"):
        shutil.copytree(PROJECT_ROOT / d, fake_proj / d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for f in ("LICENSE", "README.md", "CREDITS.md"):
        shutil.copy2(PROJECT_ROOT / f, fake_proj / f)
    (fake_proj / "third_party").mkdir()
    shutil.copytree(fake_sdk, fake_proj / "third_party" / "ps5-sdk")

    monkeypatch.setattr(make_appimage, "PROJECT_ROOT", fake_proj)
    appdir = make_appimage.stage_appdir(
        tmp_path / "AppDir",
        bundle_sdk=True,
        bundle_xlate=False,
        bundle_runtime_lib=False,
    )
    sdk_out = appdir / "usr" / "share" / "dkb-ps5-recomp" / "third_party" / "ps5-sdk"
    assert (sdk_out / "kit" / "kit.json").is_file()
    assert not (sdk_out / "kit" / "title" / "sce_sys" / "icon0.png").exists()
    assert not (sdk_out / "kit" / "title" / "sce_sys" / "pic0.dds").exists()


def test_setup_ps5_sdk_download_verifies_sha256_and_extracts(tmp_path: Path) -> None:
    fake_sdk = tmp_path / "fake_sdk"
    (fake_sdk / "tools" / "bin").mkdir(parents=True)
    for tool in ("clang", "ld.lld", "llvm-nm", "ps5-native-tool"):
        p = fake_sdk / "tools" / "bin" / tool
        p.write_text("#!/bin/sh\necho ok 1.0\n", encoding="utf-8")
        p.chmod(0o755)
    for rel in (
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
    ):
        fp = fake_sdk / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_bytes(b"STUB")
    (fake_sdk / "kit" / "kit.json").write_text('{"target_flags": [], "link": {}}', encoding="utf-8")

    tar_path = tmp_path / "ps5-kit-test.tar.zst"
    tar_out, sha_hex = setup_ps5_sdk.package_sdk_archive(fake_sdk, tar_path)
    assert tar_out == tar_path
    assert sha_hex == hashlib.sha256(tar_path.read_bytes()).hexdigest()

    dest = tmp_path / "dest_sdk"
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        setup_ps5_sdk.download_and_extract_sdk(
            url=tar_path.as_uri(),
            dest=dest,
            expected_sha256="0" * 64,
        )

    extracted, info = setup_ps5_sdk.download_and_extract_sdk(
        url=tar_path.as_uri(),
        dest=dest,
        expected_sha256=sha_hex,
    )
    assert extracted == dest
    assert (dest / "kit" / "kit.json").is_file()
    assert "clang" in info
    assert setup_ps5_sdk.DEFAULT_SDK_URL == (
        "https://github.com/Cloudiny/dkb-ps5-recomp/releases/download/ps5-kit-v1/ps5-kit-v1.tar.zst"
    )


def test_resolve_sdk_url_respects_env_and_cli_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DKB_PS5_SDK_URL", "https://example.invalid/custom.tar.zst")
    assert setup_ps5_sdk.resolve_sdk_url() == "https://example.invalid/custom.tar.zst"
    assert setup_ps5_sdk.resolve_sdk_url("https://example.invalid/explicit.tar.zst") == (
        "https://example.invalid/explicit.tar.zst"
    )


def test_setup_ps5_headers_respects_vulkan_include_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import setup_ps5_headers

    custom_inc = tmp_path / "custom_inc"
    (custom_inc / "vulkan").mkdir(parents=True)
    monkeypatch.setenv("DKB_VULKAN_INCLUDE_DIR", str(custom_inc))
    assert setup_ps5_headers.resolve_host_header_source("vulkan", Path("/usr/include/vulkan")) == (
        custom_inc / "vulkan"
    )


def test_gen_ps5_dkb_ini_emits_pad_layout_nintendo() -> None:
    import json
    from scripts import gen_ps5_dkb_ini

    caps = json.loads((PROJECT_ROOT / "docs" / "ps5_vk_caps.json").read_text(encoding="utf-8"))
    ini_nintendo = gen_ps5_dkb_ini.generate_dkb_ini(caps, pad_layout="nintendo")
    assert "pad_layout = nintendo" in ini_nintendo
    ini_auto = gen_ps5_dkb_ini.generate_dkb_ini(caps, pad_layout="auto")
    assert "pad_layout =" not in ini_auto


def test_ftp_upload_retries_on_broken_pipe(tmp_path: Path) -> None:
    from builder.ftp_deploy import DkbFullFtpDeployer

    payload = tmp_path / "eboot.bin"
    payload.write_bytes(b"ELF_TEST")
    attempts = {"stor": 0, "connects": 0}

    class _FlakyFtp:
        def connect(self, host: str, port: int, timeout: float = 30.0) -> None:
            attempts["connects"] += 1

        def login(self) -> None:
            pass

        def set_pasv(self, val: bool) -> None:
            pass

        def delete(self, path: str) -> None:
            pass

        def storbinary(self, cmd: str, fp: object, blocksize: int = 8192) -> None:
            attempts["stor"] += 1
            if attempts["stor"] == 1:
                raise BrokenPipeError("simulated mid-transfer drop")

        def sendcmd(self, cmd: str) -> str:
            return "200 OK"

        def quit(self) -> None:
            pass

        def close(self) -> None:
            pass

    with DkbFullFtpDeployer("127.0.0.1", ftp_factory=_FlakyFtp) as dep:
        remote = dep.upload_file(payload, "/data/homebrew/PPSA99200/eboot.bin", max_retries=3)
    assert remote == "/data/homebrew/PPSA99200/eboot.bin"
    assert attempts["stor"] == 2
    assert attempts["connects"] == 2


def test_gen_ps_prompts_resolve_romfs_source_finds_extracted_romfs_subdir(tmp_path: Path) -> None:
    """Issue #5: resolve_romfs_source() finds extracted-dkb/romfs/Font/Font.Nin_Ounce_NVN2.bfarc.zs."""
    dump_root = tmp_path / "extracted-dkb"
    font_file = dump_root / "romfs" / "Font" / "Font.Nin_Ounce_NVN2.bfarc.zs"
    font_file.parent.mkdir(parents=True)
    font_file.write_bytes(b"stub")

    kind, resolved_root, archives = gen_ps_prompts.resolve_romfs_source(dump_root)
    assert kind == "loose"
    assert resolved_root == (dump_root / "romfs").resolve()
    assert archives == [font_file.resolve()]


def test_release_compile_flags_and_v020_version() -> None:
    import builder

    assert builder.__version__ == "0.3.1"

    rt_text = (PROJECT_ROOT / "scripts" / "build_runtime_ps5.py").read_text(encoding="utf-8")
    assert '"-DNDEBUG"' in rt_text
    assert 'rt_port_version[] = "0.3.1-ps5"' in rt_text

    dkb_text = (PROJECT_ROOT / "scripts" / "build_dkb_ps5.py").read_text(encoding="utf-8")
    assert '"-DNDEBUG"' in dkb_text
    assert '"0.3.1-ps5"' in dkb_text
    assert "0.1.1" not in dkb_text


def test_ps5_platform_app0_ffpkg_fallback_and_stderr_stall_protection() -> None:
    plat_c = (PROJECT_ROOT / "ps5" / "dkb_platform_ps5.c").read_text(encoding="utf-8")
    for required in (
        "ps5_seed_ini_from_app0",
        "/app0/dkb.ini",
        "/app0/game/exefs/main.npdm",
        "/app0/game/romfs/romfs.bin",
        "/app0/game/romfs/index.json",
        "/app0/romfs-index.bin",
        "/app0/shader-cache/shader-cache.pack",
        "shader-cache/.writable",
        "romfs-patches-ps-nintendo",
        "romfs-patches-ps",
        "DKB_ROMFS_PATCHES",
        "DKB_PS5_VERBOSE",
        "verbose.flag",
        'freopen("/dev/null", "w", stderr)',
    ):
        assert required in plat_c, f"ps5/dkb_platform_ps5.c missing {required!r}"


def test_prepare_offline_ps5_shader_cache_uses_tmp_scratch_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import struct

    caps = json.loads((PROJECT_ROOT / "docs" / "ps5_vk_caps.json").read_text(encoding="utf-8"))
    romfs_dir = tmp_path / "romfs"
    romfs_dir.mkdir()
    (romfs_dir / "romfs.bin").write_bytes(b"ROMFS")
    (romfs_dir / "index.json").write_text('{"files":[]}', encoding="utf-8")

    xlate_dir = tmp_path / "xlate"
    xlate_dir.mkdir()
    (xlate_dir / prepare_ps5_shaders.XLATE_EXE_NAME).write_text("#!/bin/sh\n", encoding="utf-8")
    base_id = "d" * 64
    (xlate_dir / "dkb_xlate.id").write_text(base_id + "\n", encoding="ascii")

    out_dir = tmp_path / "out" / "shader-cache"
    seed_work = out_dir.parent / "shaders-nvn2"
    seed_work.mkdir(parents=True)
    (seed_work / "seed-nvn2.bin").write_bytes(b"DKBN2SD1\x00\x00\x00\x00" + b"\x00" * 16)
    (seed_work / "seed-nvn2-gs.bin").write_bytes(b"DKBGS001\x00\x00\x00\x00")

    fake_prep = xlate_dir / "dkb_ps5_shader_prep"
    fake_prep.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(prepare_ps5_shaders, "build_ps5_shader_prep_tool", lambda *a, **kw: fake_prep)

    seen_scratch_dirs: list[Path] = []
    key_hex = "33" * 32

    def _fake_run(cmd, env=None, check=False, **kwargs):
        sc = Path(env["DKB_SHADER_CACHE"])
        seen_scratch_dirs.append(sc)
        assert sc != out_dir
        assert sc.name.startswith("dkb_ps5_sc_")
        minimal_spv = struct.pack(
            "<15I",
            0x07230203, 0x00010500, 0, 10, 0,
            (4 << 16) | 15, 0, 1, 0x006E6961,
            (5 << 16) | 54, 2, 1, 0, 3,
            (1 << 16) | 56,
        )
        (sc / f"{key_hex}.spv").write_bytes(minimal_spv)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(prepare_ps5_shaders.subprocess, "run", _fake_run)

    manifest = prepare_ps5_shaders.prepare_offline_ps5_shader_cache(
        romfs_dir=romfs_dir,
        out_dir=out_dir,
        caps=caps,
        xlate_dir=xlate_dir,
    )
    assert len(seen_scratch_dirs) == 1
    assert not seen_scratch_dirs[0].exists(), "Scratch dir must be cleaned up after packing"
    assert (out_dir / "shader-cache.pack").is_file()
    assert manifest["packed_count"] == 1

    # Verify cleanup also happens in finally: when translation fails (removing dkb_xlate.id bypasses reuse).
    (out_dir / "dkb_xlate.id").unlink()

    def _failing_run(cmd, env=None, check=False, **kwargs):
        sc = Path(env["DKB_SHADER_CACHE"])
        assert (sc / "shader-cache.pack").is_file(), "Existing pack must be copied into scratch"
        seen_scratch_dirs.append(sc)
        raise RuntimeError("simulated prep failure")

    monkeypatch.setattr(prepare_ps5_shaders.subprocess, "run", _failing_run)
    with pytest.raises(RuntimeError, match="simulated prep failure"):
        prepare_ps5_shaders.prepare_offline_ps5_shader_cache(
            romfs_dir=romfs_dir,
            out_dir=out_dir,
            caps=caps,
            xlate_dir=xlate_dir,
            force=False,
        )
    assert len(seen_scratch_dirs) == 2
    assert not seen_scratch_dirs[1].exists(), "Scratch dir must be cleaned up in finally: on error"
