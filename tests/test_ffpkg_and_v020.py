# dkb-ps5-recomp — Unit tests for v0.2.0 .ffpkg packager, updates/ priority, deploy_ffpkg, CLI --ffpkg, and AppImage hygiene.
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
for _p in (PROJECT_ROOT, SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from test_builder_and_phase3 import _FakePhase3FTP  # noqa: E402


def _make_minimal_title_dir(root: Path, *, with_dds: bool = True) -> Path:
    title_dir = root / "out" / "PPSA99200-vulkan"
    (title_dir / "sce_module").mkdir(parents=True, exist_ok=True)
    (title_dir / "sce_sys").mkdir(parents=True, exist_ok=True)
    (title_dir / "eboot.bin").write_bytes(b"FSELF_EBOOT")
    (title_dir / "sce_module" / "libc.prx").write_bytes(b"FSELF_LIBC")
    (title_dir / "sce_sys" / "param.json").write_text('{"titleId":"PPSA99200"}', encoding="utf-8")
    (title_dir / "sce_sys" / "icon0.png").write_bytes(b"PNG_ICON0")
    if with_dds:
        (title_dir / "sce_sys" / "pic0.dds").write_bytes(b"DDS_PIC0")
        (title_dir / "sce_sys" / "pic1.dds").write_bytes(b"DDS_PIC1")
    else:
        (title_dir / "sce_sys" / "pic0.png").write_bytes(b"PNG_PIC0")
        (title_dir / "sce_sys" / "pic1.png").write_bytes(b"PNG_PIC1")
    (title_dir / "dkb.ini").write_text(
        "[paths]\nromfs_dir = /data/dkb-ps5/game/romfs\nxlate = listen://19114\n",
        encoding="utf-8",
    )
    return title_dir


def _make_minimal_game_dir(root: Path) -> Path:
    game_dir = root / "game_dump"
    (game_dir / "exefs").mkdir(parents=True, exist_ok=True)
    for name in ("main", "sdk", "rtld", "main.npdm"):
        (game_dir / "exefs" / name).write_bytes(b"EXEFS_" + name.encode("ascii"))
    (game_dir / "romfs").mkdir(parents=True, exist_ok=True)
    (game_dir / "romfs" / "romfs.bin").write_bytes(b"PACKED_ROMFS_PAYLOAD")
    return game_dir


def test_locate_extracted_dump_prefers_highest_update_over_base(tmp_path: Path) -> None:
    from builder.game_source import locate_extracted_dump, resolve_game_source

    for rel in ("base/exefs", "updates/65536/exefs", "updates/196608/exefs"):
        d = tmp_path / "dump" / rel
        d.mkdir(parents=True)
        for name in ("main", "sdk", "rtld", "main.npdm"):
            (d / name).write_bytes(b"OK")

    found = locate_extracted_dump(tmp_path / "dump")
    assert found == tmp_path / "dump" / "updates" / "196608"

    # Also verify nested container root resolves highest updates/<ver>/exefs
    found_outer = locate_extracted_dump(tmp_path)
    assert found_outer == tmp_path / "dump" / "updates" / "196608"

    # Encrypted .xci/.nsp rejected cleanly when allow_encrypted=False
    xci = tmp_path / "game.xci"
    xci.write_bytes(b"XCI")
    with pytest.raises(ValueError, match="decrypted-only"):
        resolve_game_source(xci, work_dir=tmp_path / "work", allow_encrypted=False)


def test_resolve_ufs2tool_dll_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from builder import ffpkg

    monkeypatch.delenv("DKB_UFS2TOOL_DLL", raising=False)
    monkeypatch.delenv("DKB_APPIMAGE_ROOT", raising=False)
    assert ffpkg.resolve_ufs2tool_dll() == ffpkg.DEFAULT_UFS2TOOL_DLL
    assert ffpkg.DEFAULT_UFS2TOOL_DLL.is_file()
    assert (ffpkg.DEFAULT_UFS2TOOL_DLL.parent / "LICENSE").is_file()

    app_root = tmp_path / "appdir_share"
    app_dll = app_root / "tools" / "ufs2tool" / "UFS2Tool.dll"
    app_dll.parent.mkdir(parents=True)
    app_dll.write_bytes(b"MZ")
    monkeypatch.setenv("DKB_APPIMAGE_ROOT", str(app_root))
    assert ffpkg.resolve_ufs2tool_dll() == app_dll

    env_dll = tmp_path / "custom" / "UFS2Tool.dll"
    monkeypatch.setenv("DKB_UFS2TOOL_DLL", str(env_dll))
    assert ffpkg.resolve_ufs2tool_dll() == env_dll


def test_build_ffpkg_stages_all_assets_and_runs_newfs_and_fsck(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from builder import ffpkg

    title_dir = _make_minimal_title_dir(tmp_path, with_dds=True)
    game_dir = _make_minimal_game_dir(tmp_path)

    # Custom title_dir outputs must take precedence over repo defaults
    (title_dir / "romfs-index.bin").write_bytes(b"TITLE_ROMFS_IDX")
    (title_dir / "aoc-0").mkdir(parents=True)
    (title_dir / "aoc-0" / "aoc-index.bin").write_bytes(b"TITLE_AOC_IDX")
    (title_dir / "aoc-0" / "romfs.bin").write_bytes(b"TITLE_AOC_ROMFS")
    (title_dir / "shader-cache").mkdir(parents=True)
    (title_dir / "shader-cache" / "shader-cache.pack").write_bytes(b"TKSPACK1_TITLE")
    (title_dir / "shader-cache" / "nvn2-origins.bin").write_bytes(b"ORIGINS")
    (title_dir / "shader-cache" / "shader-prepared.bin").write_bytes(b"TOTKSPRP")
    (title_dir / "shader-cache" / "dkb_xlate.id").write_text("a" * 64 + "\n", encoding="utf-8")
    (title_dir / "romfs-patches-ps" / "Font").mkdir(parents=True)
    (title_dir / "romfs-patches-ps" / "manifest.tsv").write_text("m\n", encoding="utf-8")
    (title_dir / "romfs-patches-ps" / "Font" / "Font.bfarc.zs").write_bytes(b"ZSTD_W")
    (title_dir / "romfs-patches-ps-nintendo" / "Font").mkdir(parents=True)
    (title_dir / "romfs-patches-ps-nintendo" / "manifest.tsv").write_text("m\n", encoding="utf-8")
    (title_dir / "romfs-patches-ps-nintendo" / "Font" / "Font.bfarc.zs").write_bytes(b"ZSTD_N")

    fake_dll = tmp_path / "UFS2Tool.dll"
    fake_dll.write_bytes(b"MZ")
    out_ffpkg = tmp_path / "out" / "PPSA99200.ffpkg"

    recorded_cmds: list[list[str]] = []
    staged_files: dict[str, bytes] = {}

    def _fake_run(cmd: list[str], **kwargs):
        recorded_cmds.append(list(cmd))
        if "newfs" in cmd:
            stage_dir = Path(cmd[cmd.index("-D") + 1])
            for p in stage_dir.rglob("*"):
                if p.is_file():
                    staged_files[p.relative_to(stage_dir).as_posix()] = p.read_bytes()
            Path(cmd[-1]).write_bytes(b"UFS2_TEST_IMG")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "fsck_ufs" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="** test.ffpkg is clean\n", stderr="")
        raise AssertionError(f"Unexpected subprocess command: {cmd}")

    monkeypatch.setattr(ffpkg.shutil, "which", lambda name: "/usr/bin/dotnet" if name == "dotnet" else None)
    monkeypatch.setattr(ffpkg.subprocess, "run", _fake_run)

    res = ffpkg.build_ffpkg(
        title_dir,
        game_dir=game_dir,
        storage_root="/mnt/ext1",
        out_ffpkg=out_ffpkg,
        ufs2tool_dll=fake_dll,
    )
    assert res == out_ffpkg
    assert out_ffpkg.read_bytes() == b"UFS2_TEST_IMG"
    assert not (out_ffpkg.parent / f".{out_ffpkg.stem}_ffpkg_stage").exists()

    # Check exact UFS2 newfs flags
    newfs_cmd = recorded_cmds[0]
    assert newfs_cmd[:15] == [
        "dotnet",
        str(fake_dll),
        "newfs",
        "-O",
        "2",
        "-b",
        "65536",
        "-f",
        "65536",
        "-m",
        "0",
        "-S",
        "4096",
        "-i",
        "262144",
    ]
    assert "-D" in newfs_cmd
    assert recorded_cmds[1][2:4] == ["fsck_ufs", "-nf"]

    # Check staged /app0 tree contents
    for expected in (
        "eboot.bin",
        "dkb_data_root.txt",
        "sce_module/libc.prx",
        "sce_sys/param.json",
        "sce_sys/icon0.png",
        "sce_sys/pic0.dds",
        "sce_sys/pic1.dds",
        "dkb.ini",
        "game/exefs/main",
        "game/exefs/sdk",
        "game/exefs/rtld",
        "game/exefs/main.npdm",
        "game/romfs/romfs.bin",
        "romfs-index.bin",
        "aoc-0/aoc-index.bin",
        "aoc-0/romfs.bin",
        "shader-cache/shader-cache.pack",
        "shader-cache/nvn2-origins.bin",
        "shader-cache/shader-prepared.bin",
        "shader-cache/dkb_xlate.id",
        "romfs-patches-ps/manifest.tsv",
        "romfs-patches-ps/Font/Font.bfarc.zs",
        "romfs-patches-ps-nintendo/manifest.tsv",
        "romfs-patches-ps-nintendo/Font/Font.bfarc.zs",
    ):
        assert expected in staged_files, f"Missing staged file: {expected}"

    assert staged_files["dkb_data_root.txt"] == b"/mnt/ext1/dkb-ps5\n"
    ini_text = staged_files["dkb.ini"].decode("utf-8")
    assert "xlate" not in ini_text
    assert "/mnt/ext1/dkb-ps5/game/romfs" in ini_text


def test_build_ffpkg_fails_when_fsck_ufs_nonzero_and_cleans_stage_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from builder import ffpkg

    title_dir = _make_minimal_title_dir(tmp_path, with_dds=False)
    game_dir = _make_minimal_game_dir(tmp_path)
    fake_dll = tmp_path / "UFS2Tool.dll"
    fake_dll.write_bytes(b"MZ")
    out_ffpkg = tmp_path / "out" / "PPSA99200.ffpkg"

    def _fake_run_bad_fsck(cmd: list[str], **kwargs):
        if "newfs" in cmd:
            Path(cmd[-1]).write_bytes(b"BAD_IMG")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="CORRUPT SUPERBLOCK")

    monkeypatch.setattr(ffpkg.shutil, "which", lambda name: "/usr/bin/dotnet" if name == "dotnet" else None)
    monkeypatch.setattr(ffpkg.subprocess, "run", _fake_run_bad_fsck)

    with pytest.raises(RuntimeError, match="integrity check failed"):
        ffpkg.build_ffpkg(title_dir, game_dir=game_dir, out_ffpkg=out_ffpkg, ufs2tool_dll=fake_dll)

    assert not out_ffpkg.exists()
    assert not out_ffpkg.with_suffix(".ffpkg.tmp").exists()
    assert not (out_ffpkg.parent / f".{out_ffpkg.stem}_ffpkg_stage").exists()


def test_deploy_ffpkg_allows_ffpkg_paths_and_preserves_existing_ini_and_saves(tmp_path: Path) -> None:
    from builder import ftp_deploy

    assert "/data/homebrew/PPSA99200.ffpkg" in ftp_deploy.ALLOWED_FFPKG_PATHS
    assert "/mnt/ext1/homebrew/PPSA99200.ffpkg" in ftp_deploy.ALLOWED_FFPKG_PATHS
    assert ftp_deploy.SaveProtectionError is ftp_deploy.ProtectedSavePathError

    ffpkg_file = tmp_path / "PPSA99200.ffpkg"
    ffpkg_file.write_bytes(b"UFS2_FFPKG_PAYLOAD")
    ini_file = tmp_path / "dkb.ini"
    ini_file.write_text("[paths]\nromfs_dir = /data/dkb-ps5/game/romfs\n", encoding="utf-8")

    # Dry-run must not connect
    dry = ftp_deploy.deploy_ffpkg(
        host="",
        ffpkg_path=ffpkg_file,
        storage_root="/mnt/ext1",
        dkb_ini=ini_file,
        dry_run=True,
        ftp_factory=lambda: (_ for _ in ()).throw(AssertionError("no network in dry_run")),
    )
    assert dry.dry_run is True
    assert dry.uploaded == ["/mnt/ext1/homebrew/PPSA99200.ffpkg", "/mnt/ext1/dkb-ps5/dkb.ini"]

    # First live deploy: uploads .ffpkg AND initial dkb.ini when absent, leaves saves untouched
    fake = _FakePhase3FTP(tolerate_226_delete=True)
    fake.dirs.update({"/mnt", "/mnt/ext1", "/mnt/ext1/dkb-ps5", "/mnt/ext1/dkb-ps5/saves"})
    fake.files["/mnt/ext1/dkb-ps5/saves/slot0.bin"] = b"KEEP_SAVE"

    res1 = ftp_deploy.deploy_ffpkg(
        host="10.0.0.10",
        ffpkg_path=ffpkg_file,
        storage_root="/mnt/ext1",
        dkb_ini=ini_file,
        ftp_factory=lambda: fake,
    )
    assert res1.uploaded == ["/mnt/ext1/homebrew/PPSA99200.ffpkg", "/mnt/ext1/dkb-ps5/dkb.ini"]
    assert fake.files["/mnt/ext1/homebrew/PPSA99200.ffpkg"] == b"UFS2_FFPKG_PAYLOAD"
    assert b"/mnt/ext1/dkb-ps5/game/romfs" in fake.files["/mnt/ext1/dkb-ps5/dkb.ini"]
    assert fake.files["/mnt/ext1/dkb-ps5/saves/slot0.bin"] == b"KEEP_SAVE"

    # Second deploy: dkb.ini already exists on PS5 -> skipped (not overwritten!)
    fake.files["/mnt/ext1/dkb-ps5/dkb.ini"] = b"USER_CUSTOM_INI"
    res2 = ftp_deploy.deploy_ffpkg(
        host="10.0.0.10",
        ffpkg_path=ffpkg_file,
        storage_root="/mnt/ext1",
        dkb_ini=ini_file,
        ftp_factory=lambda: fake,
    )
    assert res2.uploaded == ["/mnt/ext1/homebrew/PPSA99200.ffpkg"]
    assert res2.skipped == ["/mnt/ext1/dkb-ps5/dkb.ini"]
    assert fake.files["/mnt/ext1/dkb-ps5/dkb.ini"] == b"USER_CUSTOM_INI"
    assert fake.files["/mnt/ext1/dkb-ps5/saves/slot0.bin"] == b"KEEP_SAVE"

    # Save path protection remains strictly enforced
    with ftp_deploy.DkbFullFtpDeployer("10.0.0.10", ftp_factory=lambda: fake) as deployer:
        with pytest.raises(ftp_deploy.SaveProtectionError):
            deployer.upload_file(ffpkg_file, "/mnt/ext1/dkb-ps5/saves/slot0.bin")
        with pytest.raises(ftp_deploy.SaveProtectionError):
            deployer.delete_quiet("/mnt/ext1/dkb-ps5/saves/slot0.bin")


def test_cli_ffpkg_show_layout_and_deploy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from builder import cli as builder_cli

    args = builder_cli.build_arg_parser().parse_args(
        ["--ffpkg", "--ffpkg-out", "/tmp/custom.ffpkg", "--deploy", "10.0.0.5"]
    )
    assert args.ffpkg is True
    assert args.ffpkg_out == Path("/tmp/custom.ffpkg")
    assert args.deploy_ftp == "10.0.0.5"

    layout = builder_cli.format_layout(lang="en", storage_root="/mnt/ext1")
    assert "/mnt/ext1/homebrew/PPSA99200.ffpkg" in layout
    assert "/mnt/ext1/dkb-ps5/" in layout
    assert "saves/" in layout
    assert "Single-file" in layout
    assert "Loose-folder" in layout

    title_dir = _make_minimal_title_dir(tmp_path, with_dds=True)
    game_dir = _make_minimal_game_dir(tmp_path)
    out_ffpkg = tmp_path / "custom_out" / "PPSA99200.ffpkg"

    built_calls: list[dict[str, object]] = []
    deploy_calls: list[dict[str, object]] = []

    def _fake_build_ffpkg(tdir, **kwargs):
        built_calls.append({"title_dir": tdir, **kwargs})
        p = Path(kwargs["out_ffpkg"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"FAKE_FFPKG")
        return p

    def _fake_deploy_ffpkg(host, **kwargs):
        deploy_calls.append({"host": host, **kwargs})
        from builder.ftp_deploy import DeployResult

        return DeployResult(uploaded=["/mnt/ext1/homebrew/PPSA99200.ffpkg"], dry_run=bool(kwargs.get("dry_run")))

    monkeypatch.setattr(builder_cli, "build_ffpkg", _fake_build_ffpkg)
    monkeypatch.setattr(builder_cli, "deploy_ffpkg", _fake_deploy_ffpkg)

    rc = builder_cli.main(
        [
            "--title-dir",
            str(title_dir),
            "--game-dir",
            str(game_dir),
            "--storage",
            "/mnt/ext1",
            "--ffpkg",
            "--ffpkg-out",
            str(out_ffpkg),
            "--deploy",
            "192.168.1.99",
        ]
    )
    assert rc == 0
    assert len(built_calls) == 1
    assert built_calls[0]["game_dir"] == game_dir
    assert len(deploy_calls) == 1
    assert deploy_calls[0]["host"] == "192.168.1.99"
    assert deploy_calls[0]["ffpkg_path"] == out_ffpkg
    stdout = capsys.readouterr().out
    assert ".ffpkg ready" in stdout


def test_make_appimage_bundles_ufs2tool_and_compression_zstd_and_rejects_ffpkg(tmp_path: Path) -> None:
    import make_appimage
    import builder.compat_compression_zstd as cz

    assert make_appimage.APP_VERSION == "0.6.0"
    assert make_appimage.DEFAULT_APPIMAGE_NAME == "PS5DkbBuilder-v0.6.0-linux-x64.AppImage"

    # PEP 784 compat shim roundtrip
    sample = b"DKB PS5 compression.zstd shim test payload " * 32
    comp = cz.compress(sample, level=5)
    info = cz.get_frame_info(comp)
    assert info.dictionary_id == 0
    assert info.decompressed_size == len(sample)
    assert cz.decompress(comp) == sample
    with cz.ZstdFile(io.BytesIO(comp)) as zf:
        assert zf.read() == sample
    with pytest.raises(cz.ZstdError):
        cz.decompress(b"not-valid-zstd")

    appdir = make_appimage.stage_appdir(
        tmp_path / "AppDir",
        bundle_sdk=False,
        bundle_xlate=False,
        bundle_runtime_lib=False,
    )
    share_root = appdir / "usr" / "share" / "dkb-ps5-recomp"
    assert (share_root / "tools" / "ufs2tool" / "UFS2Tool.dll").is_file()
    assert (share_root / "tools" / "ufs2tool" / "LICENSE").is_file()
    assert (share_root / "pydeps" / "compression" / "__init__.py").is_file()
    assert (share_root / "pydeps" / "compression" / "zstd.py").is_file()
    assert "$SHARE_ROOT/pydeps" in (appdir / "AppRun").read_text(encoding="utf-8")

    # assert_appdir_clean allows tools/ufs2tool & pydeps/compression, but rejects .ffpkg/.keys
    make_appimage.assert_appdir_clean(appdir)
    for bad_rel in (
        "usr/share/dkb-ps5-recomp/PPSA99200.ffpkg",
        "usr/share/dkb-ps5-recomp/tools/ufs2tool/leak.ffpkg",
        "usr/share/dkb-ps5-recomp/prod.keys",
    ):
        bad = appdir / bad_rel
        bad.write_bytes(b"BAD")
        with pytest.raises(RuntimeError, match="hygiene violation"):
            make_appimage.assert_appdir_clean(appdir)
        bad.unlink()
