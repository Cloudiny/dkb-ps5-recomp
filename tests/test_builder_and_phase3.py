# dkb-ps5-recomp — Phase 3 tests for PS5DkbBuilder (artwork, safe FTP deploy, CLI, GUI).
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import builtins
import ftplib
import io
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUILDER_DIR = PROJECT_ROOT / "builder"
BUILDER_FILES: tuple[str, ...] = (
    "__init__.py",
    "artwork.py",
    "ftp_deploy.py",
    "cli.py",
    "gui.py",
)

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class _FakePhase3FTP:
    """In-memory ftplib.FTP double supporting SIZE, MKD, CWD, DELE, SITE CHMOD, STOR."""

    def __init__(self, *, tolerate_226_delete: bool = False) -> None:
        self.commands: list[tuple[object, ...]] = []
        self.uploads: list[tuple[str, bytes]] = []
        self.dirs: set[str] = {"/", "/data", "/data/homebrew"}
        self.files: dict[str, bytes] = {}
        self.pasv: bool | None = None
        self.closed = False
        self.tolerate_226_delete = tolerate_226_delete

    def connect(self, host: str, port: int = 21, timeout: float = 30.0) -> str:
        self.commands.append(("connect", host, port, timeout))
        return "220 Fake PS5 ftpsrv ready"

    def login(self, user: str = "", passwd: str = "") -> str:
        self.commands.append(("login", user, passwd))
        return "230 User logged in"

    def set_pasv(self, val: bool) -> None:
        self.pasv = val
        self.commands.append(("set_pasv", val))

    def mkd(self, dirname: str) -> str:
        self.commands.append(("mkd", dirname))
        if dirname in self.dirs:
            raise ftplib.error_perm(f"550 {dirname}: File exists")
        parent = dirname.rsplit("/", 1)[0] or "/"
        if parent not in self.dirs:
            raise ftplib.error_perm(f"550 {parent}: No such file or directory")
        self.dirs.add(dirname)
        return f'257 "{dirname}" created'

    def cwd(self, dirname: str) -> str:
        self.commands.append(("cwd", dirname))
        if dirname not in self.dirs:
            raise ftplib.error_perm(f"550 {dirname}: No such directory")
        return f"250 CWD command successful: {dirname}"

    def size(self, filename: str) -> int | None:
        self.commands.append(("size", filename))
        if filename not in self.files:
            raise ftplib.error_perm(f"550 {filename}: No such file")
        return len(self.files[filename])

    def delete(self, filename: str) -> str:
        self.commands.append(("delete", filename))
        if self.tolerate_226_delete:
            self.files.pop(filename, None)
            raise ftplib.error_reply("226 File deleted")
        if filename not in self.files:
            raise ftplib.error_perm(f"550 {filename}: No such file")
        del self.files[filename]
        return "250 DELE command successful"

    def sendcmd(self, cmd: str) -> str:
        self.commands.append(("sendcmd", cmd))
        return "200 Command okay"

    def rename(self, fromname: str, toname: str) -> str:
        self.commands.append(("rename", fromname, toname))
        if fromname not in self.files:
            raise ftplib.error_perm(f"550 {fromname}: No such file")
        self.files[toname] = self.files.pop(fromname)
        return "250 Rename successful"

    def storbinary(
        self,
        cmd: str,
        fp: io.BufferedReader | io.BytesIO,
        blocksize: int = 8192,
    ) -> str:
        self.commands.append(("storbinary", cmd, blocksize))
        assert cmd.startswith("STOR "), f"Expected STOR command, got: {cmd!r}"
        remote_path = cmd[5:]
        data = fp.read()
        self.files[remote_path] = data
        self.uploads.append((remote_path, data))
        return "226 Transfer complete"

    def quit(self) -> str:
        self.commands.append(("quit",))
        self.closed = True
        return "221 Goodbye"

    def close(self) -> None:
        self.commands.append(("close",))
        self.closed = True


def _stage_full_title(root: Path) -> dict[str, Path]:
    title_dir = root / "out" / "PPSA99200-vulkan"
    (title_dir / "sce_module").mkdir(parents=True, exist_ok=True)
    (title_dir / "sce_sys").mkdir(parents=True, exist_ok=True)
    (title_dir / "aoc-0").mkdir(parents=True, exist_ok=True)
    # Large binaries/archives (> 64 KiB) to exercise SIZE-based incremental skipping.
    (title_dir / "eboot.bin").write_bytes(b"FSELF_DKB_VULKAN" * 4500)
    (title_dir / "sce_module" / "libc.prx").write_bytes(b"FSELF_LIBC_PRX!!" * 4500)
    (title_dir / "sce_sys" / "icon0.png").write_bytes(b"\x89PNG\r\n\x1a\nICON0")
    (title_dir / "sce_sys" / "pic0.png").write_bytes(b"\x89PNG\r\n\x1a\nPIC0")
    (title_dir / "sce_sys" / "pic1.png").write_bytes(b"\x89PNG\r\n\x1a\nPIC1")
    (title_dir / "sce_sys" / "param.json").write_text('{"titleId": "PPSA99200"}', encoding="utf-8")
    (title_dir / "dkb.ini").write_text("[display]\nwindow_size = 1920x1080\n", encoding="utf-8")
    (title_dir / "romfs-index.bin").write_bytes(b"ROMFSIDX" * 9000)
    (title_dir / "aoc-0" / "aoc-index.bin").write_bytes(b"AOCIDX!!" * 9000)

    prompts_dir = root / "build" / "romfs-patches-ps"
    (prompts_dir / "Font").mkdir(parents=True, exist_ok=True)
    (prompts_dir / "Font" / "Font.Nin_Ounce_NVN2.bfarc.zs").write_bytes(b"ZSTD_FONT_MAIN!!" * 4500)
    (prompts_dir / "manifest.tsv").write_text("Font/Font.Nin_Ounce_NVN2.bfarc.zs\t72000\n", encoding="utf-8")

    prompts_nintendo_dir = root / "build" / "romfs-patches-ps-nintendo"
    (prompts_nintendo_dir / "Font").mkdir(parents=True, exist_ok=True)
    (prompts_nintendo_dir / "Font" / "Font.Nin_Ounce_NVN2.bfarc.zs").write_bytes(b"ZSTD_FONT_NINT!!" * 4500)
    (prompts_nintendo_dir / "manifest.tsv").write_text("Font/Font.Nin_Ounce_NVN2.bfarc.zs\t72000\n", encoding="utf-8")

    shader_dir = root / "build" / "shader-cache"
    shader_dir.mkdir(parents=True, exist_ok=True)
    (shader_dir / "shader-cache.pack").write_bytes(b"TKSPACK1_SHADERS" * 4500)
    (shader_dir / "dkb_xlate.id").write_text("a" * 64 + "\n", encoding="utf-8")

    return {
        "title_dir": title_dir,
        "prompts_dir": prompts_dir,
        "prompts_nintendo_dir": prompts_nintendo_dir,
        "shader_dir": shader_dir,
    }


def _read_png_dimensions(png_path: Path) -> tuple[int, int]:
    data = png_path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{png_path.name} missing PNG magic header"
    ihdr_len, ihdr_tag = struct.unpack(">I4s", data[8:16])
    assert ihdr_tag == b"IHDR" and ihdr_len == 13
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def test_builder_package_metadata_license_and_hygiene() -> None:
    from test_naming_hygiene import LEGACY_PATTERN
    import builder

    assert builder.__version__ == "0.4.1"
    assert builder.TITLE_ID == "PPSA99200"
    assert builder.REMOTE_TITLE_ROOT == "/data/homebrew/PPSA99200"
    assert builder.REMOTE_DATA_ROOT == "/data/dkb-ps5"

    for fname in BUILDER_FILES:
        fpath = BUILDER_DIR / fname
        assert fpath.is_file(), f"Missing builder module: {fpath}"
        text = fpath.read_text(encoding="utf-8")
        assert "SPDX-License-Identifier: GPL-3.0-or-later" in text, (
            f"{fname} missing SPDX-License-Identifier: GPL-3.0-or-later"
        )
        match = LEGACY_PATTERN.search(text)
        assert match is None, f"Legacy token '{match.group(0)}' found in builder/{fname}"


def test_builder_cli_check_and_show_layout() -> None:
    for lang in ("en", "es"):
        res_check = subprocess.run(
            [sys.executable, "-m", "builder.cli", "--check", "--lang", lang],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res_check.returncode == 0, (
            f"--check ({lang}) failed (rc={res_check.returncode}):\n"
            f"stdout:\n{res_check.stdout}\nstderr:\n{res_check.stderr}"
        )
        out = res_check.stdout
        assert "ps5-sdk" in out.lower() or "sdk" in out.lower()
        assert "ps5_vk_caps.json" in out
        assert "dkb-pc-recomp" in out
        assert "libdkbrt_ps5.a" in out
        assert "eboot.bin" in out

    res_layout = subprocess.run(
        [sys.executable, "-m", "builder.cli", "--show-layout"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_layout.returncode == 0, res_layout.stderr
    layout_out = res_layout.stdout
    for expected in (
        "/data/homebrew/PPSA99200/",
        "eboot.bin",
        "sce_module/libc.prx",
        "sce_sys/param.json",
        "icon0.png",
        "pic0.png",
        "pic1.png",
        "/data/dkb-ps5/",
        "dkb.ini",
        "romfs-index.bin",
        "aoc-0/aoc-index.bin",
        "romfs-patches-ps/",
        "romfs-patches-ps-nintendo/",
        "shader-cache/",
        "mesa-cache/",
        "logs/",
        "saves/",
        "game/",
    ):
        assert expected in layout_out, f"--show-layout missing {expected!r}"


def test_artwork_generator_creates_valid_pngs_and_fallback(tmp_path: Path) -> None:
    from builder.artwork import ARTWORK_SPECS, generate_dkb_artwork

    out_pillow = tmp_path / "pillow"
    generated = generate_dkb_artwork(out_pillow, use_pillow=True)
    assert set(generated.keys()) == {"icon0.png", "pic0.png", "pic1.png"}
    for name, expected_dims in ARTWORK_SPECS.items():
        path = generated[name]
        assert path.is_file()
        assert _read_png_dimensions(path) == expected_dims

    out_pure = tmp_path / "pure_python"
    generated_pure = generate_dkb_artwork(out_pure, use_pillow=False)
    for name, expected_dims in ARTWORK_SPECS.items():
        path = generated_pure[name]
        assert path.is_file()
        assert _read_png_dimensions(path) == expected_dims


def test_ftp_deploy_confinement_save_protection_incremental_and_param_last(tmp_path: Path) -> None:
    from builder.ftp_deploy import (
        ALLOWED_REMOTE_PREFIXES,
        DkbFullFtpDeployer,
        assert_safe_remote,
        deploy_full_title,
        is_protected_save_path,
    )

    assert "/data/homebrew/PPSA99200" in ALLOWED_REMOTE_PREFIXES
    assert "/data/dkb-ps5" in ALLOWED_REMOTE_PREFIXES
    assert "/mnt/ext1/homebrew/PPSA99200" in ALLOWED_REMOTE_PREFIXES
    assert "/mnt/ext1/dkb-ps5" in ALLOWED_REMOTE_PREFIXES
    assert is_protected_save_path("/data/dkb-ps5/saves") is True
    assert is_protected_save_path("/data/dkb-ps5/saves/slot0.bin") is True
    assert is_protected_save_path("/mnt/ext1/dkb-ps5/saves/slot0.bin") is True
    assert is_protected_save_path("/data/dkb-ps5/logs/dkb.log") is False
    assert is_protected_save_path("/mnt/ext1/dkb-ps5/logs/dkb.log") is False

    for bad in (
        "/data/homebrew/PPSA99200/../other/eboot.bin",
        "/data/homebrew/PPSA00001/eboot.bin",
        "/system/priv/x",
        "relative/eboot.bin",
        "/data/dkb-ps5\\evil",
        "/data/dkb-ps5/bad\x00nul",
    ):
        with pytest.raises(ValueError):
            assert_safe_remote(bad)

    staged = _stage_full_title(tmp_path)

    # Dry-run MUST NOT open any network connection.
    def _forbid_network() -> _FakePhase3FTP:
        raise AssertionError("FTP must not connect in dry_run mode")

    dry = deploy_full_title(
        host="",
        title_dir=staged["title_dir"],
        prompts_dir=staged["prompts_dir"],
        shader_cache_dir=staged["shader_dir"],
        include_shaders=True,
        include_prompts=True,
        dry_run=True,
        ftp_factory=_forbid_network,
    )
    assert dry.dry_run is True
    assert dry.uploaded[-1] == "/data/homebrew/PPSA99200/sce_sys/param.json"
    assert "/data/dkb-ps5/saves" in dry.dirs
    assert not any(p.startswith("/data/dkb-ps5/saves/") for p in dry.uploaded)

    # First live deploy against fake FTP with an existing save file that MUST remain untouched.
    fake = _FakePhase3FTP(tolerate_226_delete=True)
    fake.dirs.add("/data/dkb-ps5")
    fake.dirs.add("/data/dkb-ps5/saves")
    fake.files["/data/dkb-ps5/saves/slot0.bin"] = b"KEEP_MY_BANANZA_SAVE"

    res1 = deploy_full_title(
        host="192.168.1.50",
        port=2121,
        title_dir=staged["title_dir"],
        prompts_dir=staged["prompts_dir"],
        shader_cache_dir=staged["shader_dir"],
        include_shaders=True,
        include_prompts=True,
        dry_run=False,
        ftp_factory=lambda: fake,
    )
    assert res1.dry_run is False
    assert res1.uploaded[-1] == "/data/homebrew/PPSA99200/sce_sys/param.json"
    assert "/data/homebrew/PPSA99200/eboot.bin" in res1.uploaded
    assert "/data/homebrew/PPSA99200/sce_module/libc.prx" in res1.uploaded
    assert "/data/homebrew/PPSA99200/sce_sys/icon0.png" in res1.uploaded
    assert "/data/homebrew/PPSA99200/sce_sys/pic0.png" in res1.uploaded
    assert "/data/homebrew/PPSA99200/sce_sys/pic1.png" in res1.uploaded
    assert "/data/dkb-ps5/dkb.ini" in res1.uploaded
    assert "/data/dkb-ps5/romfs-index.bin" in res1.uploaded
    assert "/data/dkb-ps5/aoc-0/aoc-index.bin" in res1.uploaded
    assert "/data/dkb-ps5/romfs-patches-ps/Font/Font.Nin_Ounce_NVN2.bfarc.zs" in res1.uploaded
    assert "/data/dkb-ps5/shader-cache/shader-cache.pack" in res1.uploaded
    assert fake.files["/data/dkb-ps5/saves/slot0.bin"] == b"KEEP_MY_BANANZA_SAVE"
    assert not any(
        cmd[0] in ("delete", "storbinary") and "/data/dkb-ps5/saves/" in str(cmd[1])
        for cmd in fake.commands
    )

    # Verify explicit write/delete guard under /data/dkb-ps5/saves/.
    with DkbFullFtpDeployer("192.168.1.50", ftp_factory=lambda: fake) as deployer:
        with pytest.raises((ValueError, PermissionError)):
            deployer.delete_quiet("/data/dkb-ps5/saves/slot0.bin")
        with pytest.raises((ValueError, PermissionError)):
            deployer.upload_file(staged["title_dir"] / "dkb.ini", "/data/dkb-ps5/saves/slot0.bin")

    # Second deploy (force=False):
    # - Modified SAME-SIZE dkb_xlate.id and dkb.ini MUST still be re-uploaded.
    # - Small/mutable control files (param.json, manifest.tsv, <= 64 KiB) MUST be re-uploaded.
    # - Unchanged large binaries/archives (> 64 KiB) MUST be skipped via SIZE.
    updated_xlate = "b" * 64 + "\n"
    updated_ini = "[display]\nwindow_size = 2560x1440\n"
    assert len(updated_xlate.encode("utf-8")) == (staged["shader_dir"] / "dkb_xlate.id").stat().st_size
    assert len(updated_ini.encode("utf-8")) == (staged["title_dir"] / "dkb.ini").stat().st_size
    (staged["shader_dir"] / "dkb_xlate.id").write_text(updated_xlate, encoding="utf-8")
    (staged["title_dir"] / "dkb.ini").write_text(updated_ini, encoding="utf-8")

    fake.uploads.clear()
    res2 = deploy_full_title(
        host="192.168.1.50",
        port=2121,
        title_dir=staged["title_dir"],
        prompts_dir=staged["prompts_dir"],
        shader_cache_dir=staged["shader_dir"],
        include_shaders=True,
        include_prompts=True,
        force=False,
        dry_run=False,
        ftp_factory=lambda: fake,
    )
    for expected_skipped in (
        "/data/homebrew/PPSA99200/sce_module/libc.prx",
        "/data/dkb-ps5/romfs-index.bin",
        "/data/dkb-ps5/aoc-0/aoc-index.bin",
        "/data/dkb-ps5/romfs-patches-ps/Font/Font.Nin_Ounce_NVN2.bfarc.zs",
    ):
        assert expected_skipped in res2.skipped, f"Expected large file skipped: {expected_skipped}"
        assert expected_skipped not in res2.uploaded

    for expected_always_uploaded in (
        "/data/homebrew/PPSA99200/eboot.bin",
        "/data/dkb-ps5/shader-cache/shader-cache.pack",
        "/data/dkb-ps5/shader-cache/dkb_xlate.id",
        "/data/dkb-ps5/dkb.ini",
        "/data/dkb-ps5/romfs-patches-ps/manifest.tsv",
        "/data/homebrew/PPSA99200/sce_sys/param.json",
    ):
        assert expected_always_uploaded in res2.uploaded, (
            f"Expected small/mutable file re-uploaded: {expected_always_uploaded}"
        )
        assert expected_always_uploaded not in res2.skipped

    assert fake.files["/data/dkb-ps5/shader-cache/dkb_xlate.id"] == updated_xlate.encode("utf-8")
    assert fake.files["/data/dkb-ps5/dkb.ini"] == updated_ini.encode("utf-8")
    assert res2.uploaded[-1] == "/data/homebrew/PPSA99200/sce_sys/param.json"

    # Verify Nintendo layout prompts deploy to /data/dkb-ps5/romfs-patches-ps-nintendo/
    res_nint = deploy_full_title(
        host="192.168.1.50",
        port=2121,
        title_dir=staged["title_dir"],
        prompts_dir=staged["prompts_nintendo_dir"],
        prompts_layout="nintendo",
        shader_cache_dir=staged["shader_dir"],
        include_shaders=False,
        include_prompts=True,
        force=False,
        dry_run=False,
        ftp_factory=lambda: fake,
    )
    assert "/data/dkb-ps5/romfs-patches-ps-nintendo/Font/Font.Nin_Ounce_NVN2.bfarc.zs" in res_nint.uploaded
    assert "/data/dkb-ps5/romfs-patches-ps-nintendo/manifest.tsv" in res_nint.uploaded

    # Verify M.2 NVMe (/mnt/ext1) deployment: storage marker + save protection + rewritten dkb.ini paths.
    fake.dirs.add("/mnt")
    fake.dirs.add("/mnt/ext1")
    fake.dirs.add("/mnt/ext1/dkb-ps5")
    fake.dirs.add("/mnt/ext1/dkb-ps5/saves")
    fake.files["/mnt/ext1/dkb-ps5/saves/slot0.bin"] = b"KEEP_M2_SAVE"
    res_m2 = deploy_full_title(
        host="192.168.1.50",
        port=2121,
        title_dir=staged["title_dir"],
        storage_root="/mnt/ext1",
        prompts_dir=staged["prompts_dir"],
        shader_cache_dir=staged["shader_dir"],
        include_shaders=True,
        include_prompts=True,
        force=False,
        dry_run=False,
        ftp_factory=lambda: fake,
    )
    assert "/mnt/ext1/homebrew/PPSA99200/eboot.bin" in res_m2.uploaded
    assert "/mnt/ext1/homebrew/PPSA99200/dkb_data_root.txt" in res_m2.uploaded
    assert fake.files["/mnt/ext1/homebrew/PPSA99200/dkb_data_root.txt"] == b"/mnt/ext1/dkb-ps5\n"
    assert "/mnt/ext1/dkb-ps5/dkb.ini" in res_m2.uploaded
    assert "/mnt/ext1/dkb-ps5/shader-cache/shader-cache.pack" in res_m2.uploaded
    assert res_m2.uploaded[-1] == "/mnt/ext1/homebrew/PPSA99200/sce_sys/param.json"
    assert fake.files["/mnt/ext1/dkb-ps5/saves/slot0.bin"] == b"KEEP_M2_SAVE"
    with DkbFullFtpDeployer("192.168.1.50", ftp_factory=lambda: fake) as deployer:
        with pytest.raises((ValueError, PermissionError)):
            deployer.delete_quiet("/mnt/ext1/dkb-ps5/saves/slot0.bin")

    # Third deploy (force=True): re-uploads all files, param.json strictly LAST.
    res3 = deploy_full_title(
        host="192.168.1.50",
        port=2121,
        title_dir=staged["title_dir"],
        prompts_dir=staged["prompts_dir"],
        shader_cache_dir=staged["shader_dir"],
        include_shaders=True,
        include_prompts=True,
        force=True,
        dry_run=False,
        ftp_factory=lambda: fake,
    )
    assert len(res3.uploaded) == len(res1.uploaded)
    assert res3.skipped == []
    assert res3.uploaded[-1] == "/data/homebrew/PPSA99200/sce_sys/param.json"
    assert fake.files["/data/dkb-ps5/saves/slot0.bin"] == b"KEEP_MY_BANANZA_SAVE"


def test_gui_imports_gracefully_without_pyqt6_and_constructs_offscreen(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import builder.gui as gui_mod

    # Simulate missing PyQt6 during gui.main()
    real_import = builtins.__import__

    def _block_pyqt6(name: str, *args: object, **kwargs: object):
        if name == "PyQt6" or name.startswith("PyQt6."):
            raise ImportError("Simulated missing PyQt6")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _block_pyqt6)
    rc = gui_mod.main(["--lang", "es"])
    assert rc != 0
    captured = capsys.readouterr()
    assert "PyQt6" in (captured.out + captured.err)
    monkeypatch.undo()

    # Construct main window offscreen if PyQt6 is installed
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)
    assert "PPSA99200" in win.windowTitle()
    en_title = win.windowTitle()
    assert win.stack.count() == 3
    assert win.layout_combo.currentData() == "western"
    assert win.fg_combo.currentData() == "off"
    assert win.storage_combo.currentData() == "/data"
    assert win.chk_ffpkg.isChecked()
    assert win.chk_pretranslate.isChecked()
    assert win.chk_prompts.isChecked()
    idx_m2 = win.storage_combo.findData("/mnt/ext1")
    assert idx_m2 >= 0
    win.storage_combo.setCurrentIndex(idx_m2)
    assert win._current_storage_root() == "/mnt/ext1"
    assert "/mnt/ext1/dkb-ps5" in win.p3_desc.text()
    assert "/mnt/ext1/homebrew/PPSA99200.ffpkg" in win.tree_box.toPlainText()
    assert not hasattr(win, "txt_keys_file")
    assert not hasattr(win, "cmb_art_fit")
    assert not hasattr(win, "spn_art_zoom")
    assert not hasattr(win, "spn_logo_scale")
    assert hasattr(win, "bananas_crest")
    for btn in (win.btn_verify, win.btn_ftp_only, win.btn_build, win.btn_build_deploy):
        assert not btn.icon().isNull()

    # Connect dialog renders cleanly and exposes PS5 storage picker
    dlg = gui_mod.PS5ConnectDialog(win, lang="es", host="", port=2121)
    assert "PS5" in dlg.windowTitle()
    assert dlg.ip_edit.text() == ""
    assert dlg.ip_edit.placeholderText() == "192.168.1.50"
    dlg.close()

    win.set_language("es")
    es_title = win.windowTitle()
    assert "PPSA99200" in es_title
    assert win.layout_combo.currentData() == "western"
    assert "Estándar PS5" in win.layout_combo.currentText()
    assert win._current_storage_root() == "/mnt/ext1"
    assert "/mnt/ext1/dkb-ps5" in win.p3_desc.text()
    assert en_title != ""
    win.close()
    app.processEvents()


def test_turnkey_packed_romfs_dds_4file_and_game_deploy(tmp_path: Path) -> None:
    """Verify packed romfs.bin + ExeFS staging, 4-file DDS shadowmount cleanup, and turnkey FTP deploy."""
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
    import build_dkb_ps5
    import gen_ps5_dkb_ini
    from builder.ftp_deploy import deploy_full_title

    # 1. Stage a synthetic split base+update+dlc dump and pack it.
    game_dir = tmp_path / "dump"
    for p, data in (
        (game_dir / "updates" / "458752" / "exefs" / "main", b"MAIN_EXEFS"),
        (game_dir / "updates" / "458752" / "exefs" / "sdk", b"SDK_EXEFS"),
        (game_dir / "updates" / "458752" / "exefs" / "rtld", b"RTLD_EXEFS"),
        (game_dir / "updates" / "458752" / "exefs" / "main.npdm", b"NPDM_EXEFS"),
        (game_dir / "base" / "romfs" / "A" / "keep.bin", b"BASE_ONLY_DATA"),
        (game_dir / "base" / "romfs" / "B" / "override.bin", b"OLD"),
        (game_dir / "updates" / "458752" / "romfs" / "B" / "override.bin", b"UPDATED_DATA_12345"),
        (game_dir / "dlc" / "040074a01bf13001" / "0" / "romfs" / "dlc.bin", b"DLC_PAYLOAD"),
    ):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    out_dir = tmp_path / "out" / "PPSA99200"
    build_dir = tmp_path / "build" / "dkb458752"
    staged_meta = build_dkb_ps5.stage_packed_game_files(game_dir, out_dir, build_dir, include_dlc=True)
    assert staged_meta["romfs_file_count"] == 2
    assert (out_dir / "game" / "romfs" / "romfs.bin").is_file()
    assert (out_dir / "game" / "romfs" / "index.json").is_file()
    assert (out_dir / "game" / "exefs" / "main").read_bytes() == b"MAIN_EXEFS"
    assert (out_dir / "aoc-0" / "romfs.bin").is_file()
    assert (build_dir / "romfs-index.bin").is_file()
    cfg_h = (build_dir / "romfs_config.h").read_text(encoding="utf-8")
    assert f'#define ROMFS_IMAGE_SHA256 "{staged_meta["romfs_sha256"]}"' in cfg_h

    # 2. Verify dkb.ini emits pipe_sync=0 (1-worker PS5 async), vram_headroom=0, xlate_id, and comments out romfs_dir in packed mode.
    caps = __import__("json").loads((PROJECT_ROOT / "docs" / "ps5_vk_caps.json").read_text(encoding="utf-8"))
    ini_text = gen_ps5_dkb_ini.generate_dkb_ini(caps=caps, packed_romfs=True, xlate_id="c" * 64)
    assert "pipe_sync = 0" in ini_text
    assert "vram_headroom = 0" in ini_text
    assert f"xlate_id = {'c' * 64}" in ini_text
    assert "# romfs_dir = /data/dkb-ps5/game/romfs" in ini_text

    # 3. Verify FTP deploy uploads 4-file DDS layout, deletes stale PNGs, and deploys game/ + aoc-0/romfs.bin.
    staged = _stage_full_title(tmp_path / "ftp_stage")
    tdir = staged["title_dir"]
    (tdir / "sce_sys" / "pic0.dds").write_bytes(b"DDS_PIC0_4K")
    (tdir / "sce_sys" / "pic1.dds").write_bytes(b"DDS_PIC1_4K")
    (tdir / "game" / "exefs").mkdir(parents=True, exist_ok=True)
    (tdir / "game" / "exefs" / "main").write_bytes(b"MAIN_BIN" * 10)
    (tdir / "game" / "romfs").mkdir(parents=True, exist_ok=True)
    (tdir / "game" / "romfs" / "romfs.bin").write_bytes(b"PACKED_ROMFS" * 10000)
    (tdir / "game" / "romfs" / "index.json").write_text('{"status":"pass"}', encoding="utf-8")
    (tdir / "aoc-0" / "romfs.bin").write_bytes(b"DLC_ROMFS" * 10000)

    fake = _FakePhase3FTP(tolerate_226_delete=True)
    fake.dirs.update({"/data/homebrew/PPSA99200", "/data/homebrew/PPSA99200/sce_sys"})
    fake.files["/data/homebrew/PPSA99200/sce_sys/pic0.png"] = b"STALE_PNG0"
    fake.files["/data/homebrew/PPSA99200/sce_sys/pic1.png"] = b"STALE_PNG1"

    res = deploy_full_title(
        host="192.168.1.50",
        title_dir=tdir,
        prompts_dir=staged["prompts_dir"],
        shader_cache_dir=staged["shader_dir"],
        ftp_factory=lambda: fake,
    )
    assert "/data/homebrew/PPSA99200/sce_sys/pic0.dds" in res.uploaded
    assert "/data/homebrew/PPSA99200/sce_sys/pic1.dds" in res.uploaded
    assert "/data/homebrew/PPSA99200/sce_sys/pic0.png" not in res.uploaded
    assert "/data/homebrew/PPSA99200/sce_sys/pic1.png" not in res.uploaded
    assert "/data/homebrew/PPSA99200/sce_sys/pic0.png" not in fake.files
    assert "/data/homebrew/PPSA99200/sce_sys/pic1.png" not in fake.files
    assert "/data/dkb-ps5/game/exefs/main" in res.uploaded
    assert "/data/dkb-ps5/game/romfs/romfs.bin" in res.uploaded
    assert "/data/dkb-ps5/game/romfs/index.json" not in res.uploaded
    assert "/data/dkb-ps5/aoc-0/romfs.bin" in res.uploaded
    assert res.uploaded[-1] == "/data/homebrew/PPSA99200/sce_sys/param.json"
