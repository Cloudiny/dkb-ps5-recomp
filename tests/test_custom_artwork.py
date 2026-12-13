# dkb-ps5-recomp — Unit tests for optional user-supplied PS5 cover/logo artwork composer.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify custom Cover/Logo composition, framing controls, and CLI integration."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from builder.artwork import ARTWORK_SPECS, ArtworkOptions, generate_dkb_artwork
from builder.cli import main as cli_main


def _make_sample_cover(path: Path, size: tuple[int, int] = (1280, 720)) -> Path:
    img = Image.new("RGB", size, (220, 120, 20))
    img.save(path, format="JPEG")
    return path


def _make_sample_logo(path: Path, size: tuple[int, int] = (600, 220)) -> Path:
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    for y in range(40, 180):
        for x in range(60, 540):
            img.putpixel((x, y), (255, 220, 40, 255))
    img.save(path, format="PNG")
    return path


def test_compose_custom_cover_and_logo_all_specs(tmp_path: Path) -> None:
    cover = _make_sample_cover(tmp_path / "cover.jpg")
    logo = _make_sample_logo(tmp_path / "logo.png")
    out_dir = tmp_path / "sce_sys"

    opts = ArtworkOptions(
        cover_image=cover,
        logo_image=logo,
        fit_mode="cover",
        cover_zoom=1.15,
        cover_offset_x=0.05,
        cover_offset_y=-0.05,
        logo_scale=0.85,
        logo_offset_x=0.0,
        logo_offset_y=0.30,
    )
    written = generate_dkb_artwork(out_dir, options=opts)

    assert set(written.keys()) == set(ARTWORK_SPECS.keys())
    for name, (exp_w, exp_h) in ARTWORK_SPECS.items():
        im = Image.open(written[name])
        assert im.size == (exp_w, exp_h), f"{name} size mismatch: {im.size}"
        assert im.mode == "RGB"


def test_compose_custom_artwork_contain_mode_and_cli(tmp_path: Path) -> None:
    cover = _make_sample_cover(tmp_path / "cover.jpg", size=(800, 1000))
    logo = _make_sample_logo(tmp_path / "logo.png")
    title_dir = tmp_path / "PPSA99200"

    rc = cli_main(
        [
            "--generate-artwork",
            "--title-dir",
            str(title_dir),
            "--cover-image",
            str(cover),
            "--logo-image",
            str(logo),
            "--artwork-fit",
            "contain",
            "--cover-zoom",
            "1.1",
            "--logo-scale",
            "0.75",
        ]
    )
    assert rc == 0
    for name, (exp_w, exp_h) in ARTWORK_SPECS.items():
        p = title_dir / "sce_sys" / name
        assert p.is_file()
        assert Image.open(p).size == (exp_w, exp_h)

    import struct
    from builder.bc7_dds import (
        DDS_TOTAL_HEADER_SIZE,
        DXGI_FORMAT_BC7_UNORM,
        PS5_HOME_DDS_SIZE,
        _encode_bc7_mode6_python,
    )

    exp_w, exp_h = PS5_HOME_DDS_SIZE
    exp_bytes = exp_w * exp_h + DDS_TOTAL_HEADER_SIZE
    for dds_name in ("pic0.dds", "pic1.dds"):
        dp = title_dir / "sce_sys" / dds_name
        assert dp.is_file()
        assert dp.stat().st_size == exp_bytes
        hdr = dp.read_bytes()[:DDS_TOTAL_HEADER_SIZE]
        assert hdr[:4] == b"DDS "
        assert hdr[84:88] == b"DX10"
        assert struct.unpack_from("<I", hdr, 128)[0] == DXGI_FORMAT_BC7_UNORM

    # Verify pure-Python BC7 fallback produces exact DX10 BC7_UNORM output too
    small = _encode_bc7_mode6_python(bytes([120, 80, 40, 255] * 64), 8, 8)
    assert len(small) == DDS_TOTAL_HEADER_SIZE + 64
    assert small[:4] == b"DDS "
    assert small[84:88] == b"DX10"
    assert struct.unpack_from("<I", small, 128)[0] == DXGI_FORMAT_BC7_UNORM


def test_cover_first_opt_in_logo_and_24bit_rgb_icon0(tmp_path: Path) -> None:
    from builder.artwork import compose_custom_artwork

    cover = tmp_path / "cover.png"
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (640, 360), (20, 60, 120, 255)).save(cover)
    Image.new("RGBA", (200, 80), (255, 220, 0, 255)).save(logo)

    # Cover-only (logo_image=None) works cleanly and produces 24-bit RGB icon0.png
    out_cover_only = tmp_path / "cover_only"
    compose_custom_artwork(out_cover_only, ArtworkOptions(cover_image=cover))
    with Image.open(out_cover_only / "icon0.png") as im_co:
        assert (im_co.size, im_co.mode) == ((512, 512), "RGB")

    # Even when logo_image is passed, default opt-in flags keep cover clean
    out_clean = tmp_path / "clean"
    compose_custom_artwork(out_clean, ArtworkOptions(cover_image=cover, logo_image=logo))
    with Image.open(out_clean / "icon0.png") as im_clean:
        assert im_clean.mode == "RGB"
        assert im_clean.getpixel((256, 410))[0] < 80

    # Opt-in overlay_logo_on_icon stamps logo onto icon0.png
    out_with_logo = tmp_path / "with_logo"
    compose_custom_artwork(
        out_with_logo,
        ArtworkOptions(cover_image=cover, logo_image=logo, overlay_logo_on_icon=True),
    )
    with Image.open(out_with_logo / "icon0.png") as im_logo:
        assert im_logo.mode == "RGB"
        assert im_logo.getpixel((256, 410))[0] > 180

    # Pure-python fallback also produces 24-bit RGB icon0.png
    out_pure = tmp_path / "pure"
    pure = generate_dkb_artwork(out_pure, use_pillow=False)
    with Image.open(pure["icon0.png"]) as im_pure:
        assert (im_pure.size, im_pure.mode) == ((512, 512), "RGB")


def test_appmeta_mirror_detect_installed_and_incremental_update(tmp_path: Path) -> None:
    import ftplib
    import io
    import pytest

    from builder import INI_NAME, TITLE_ID
    from builder.ftp_deploy import (
        APPMETA_TITLE_ROOT,
        assert_safe_remote,
        deploy_full_title,
        deploy_title_update,
        detect_installed_title,
    )

    class _FakeFTP:
        def __init__(self, existing: dict[str, int] | None = None) -> None:
            self.existing: dict[str, int] = dict(existing or {})
            self.uploaded: list[str] = []
            self.deleted: list[str] = []
            self.dirs: set[str] = {"/", "/data", "/data/homebrew", "/mnt", "/mnt/ext1", "/user", "/user/appmeta"}

        def connect(self, host: str, port: int, timeout: float = 10.0) -> None:
            pass

        def login(self) -> None:
            pass

        def set_pasv(self, val: bool) -> None:
            pass

        def size(self, path: str) -> int:
            if path in self.existing:
                return self.existing[path]
            raise ftplib.error_perm(f"550 {path} not found")

        def cwd(self, path: str) -> None:
            if path not in self.dirs and not any(k.startswith(path.rstrip("/") + "/") for k in self.existing):
                raise ftplib.error_perm("550 no dir")

        def mkd(self, path: str) -> None:
            self.dirs.add(path)

        def sendcmd(self, cmd: str) -> str:
            return "200 OK"

        def delete(self, path: str) -> None:
            self.deleted.append(path)
            self.existing.pop(path, None)

        def storbinary(self, cmd: str, fp: io.BufferedReader, blocksize: int = 8192) -> str:
            remote = cmd.split(" ", 1)[1]
            data = fp.read()
            self.uploaded.append(remote)
            self.existing[remote] = len(data)
            return "226 OK"

        def quit(self) -> None:
            pass

        def close(self) -> None:
            pass

    # Other title IDs in /user/appmeta MUST remain forbidden
    with pytest.raises(ValueError):
        assert_safe_remote("/user/appmeta/PPSA00001/icon0.png")
    assert assert_safe_remote(f"{APPMETA_TITLE_ROOT}/icon0.png") == f"{APPMETA_TITLE_ROOT}/icon0.png"

    # detect_installed_title
    probe_ftp = _FakeFTP(
        {
            f"/mnt/ext1/homebrew/{TITLE_ID}/eboot.bin": 100 * 1024 * 1024,
            f"/mnt/ext1/homebrew/{TITLE_ID}/sce_sys/param.json": 1024,
            f"/user/appmeta/{TITLE_ID}/param.json": 1024,
        }
    )
    info = detect_installed_title("10.0.0.195", 2121, ftp_factory=lambda: probe_ftp)
    assert info is not None
    assert info.title_id == TITLE_ID
    assert info.storage_root == "/mnt/ext1"
    assert info.has_eboot is True
    assert info.has_appmeta is True
    assert detect_installed_title("10.0.0.195", 2121, ftp_factory=lambda: _FakeFTP()) is None

    # deploy_title_update mirrors sce_sys + param.json to appmeta and deletes stale PNGs
    title_dir = tmp_path / TITLE_ID
    sce_sys = title_dir / "sce_sys"
    sce_mod = title_dir / "sce_module"
    sce_sys.mkdir(parents=True)
    sce_mod.mkdir(parents=True)
    (title_dir / "eboot.bin").write_bytes(b"ELF" + b"\x00" * 64)
    (sce_mod / "libc.prx").write_bytes(b"LIBC")
    (title_dir / INI_NAME).write_text("[video]\n", encoding="utf-8")
    (sce_sys / "icon0.png").write_bytes(b"PNG")
    (sce_sys / "pic0.dds").write_bytes(b"DDS ")
    (sce_sys / "pic1.dds").write_bytes(b"DDS ")
    (sce_sys / "param.json").write_text("{}", encoding="utf-8")

    upd_ftp = _FakeFTP()
    res = deploy_title_update(
        "10.0.0.195",
        2121,
        title_dir,
        storage_root="/mnt/ext1",
        update_eboot=True,
        update_artwork=True,
        update_ini=True,
        sync_appmeta=True,
        ftp_factory=lambda: upd_ftp,
    )
    assert f"/mnt/ext1/homebrew/{TITLE_ID}/eboot.bin" in res.uploaded
    assert f"/mnt/ext1/homebrew/{TITLE_ID}/sce_sys/icon0.png" in res.uploaded
    assert f"{APPMETA_TITLE_ROOT}/icon0.png" in res.uploaded
    assert f"{APPMETA_TITLE_ROOT}/pic0.dds" in res.uploaded
    assert f"{APPMETA_TITLE_ROOT}/pic1.dds" in res.uploaded
    assert f"{APPMETA_TITLE_ROOT}/param.json" in res.uploaded
    assert res.uploaded[-1] == f"{APPMETA_TITLE_ROOT}/param.json"
    assert f"/mnt/ext1/homebrew/{TITLE_ID}/sce_sys/pic0.png" in upd_ftp.deleted
    assert f"{APPMETA_TITLE_ROOT}/pic0.png" in upd_ftp.deleted

    # deploy_full_title also mirrors sce_sys to /user/appmeta/PPSA99200/ with param.json last
    full_ftp = _FakeFTP()
    res_full = deploy_full_title(
        "10.0.0.195",
        2121,
        title_dir,
        storage_root="/data",
        include_shaders=False,
        include_prompts=False,
        include_game=False,
        ftp_factory=lambda: full_ftp,
    )
    assert f"{APPMETA_TITLE_ROOT}/icon0.png" in res_full.uploaded
    assert f"{APPMETA_TITLE_ROOT}/param.json" in res_full.uploaded
    assert res_full.uploaded.index(f"{APPMETA_TITLE_ROOT}/icon0.png") < res_full.uploaded.index(
        f"{APPMETA_TITLE_ROOT}/param.json"
    )
    assert res_full.uploaded[-1] == f"/data/homebrew/{TITLE_ID}/sce_sys/param.json"
    assert f"{APPMETA_TITLE_ROOT}/pic0.png" in full_ftp.deleted

    # CLI flags parse and dry-run --update-only works
    rc_upd = cli_main(["--title-dir", str(title_dir), "--update-only", "--dry-run"])
    assert rc_upd == 0


def test_audit_release_builders_detects_parity_and_drift(tmp_path: Path) -> None:
    import sys
    import zipfile

    scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import audit_release_builders

    repo = tmp_path / "repo"
    (repo / "builder").mkdir(parents=True)
    (repo / "scripts").mkdir(parents=True)
    (repo / "ps5").mkdir(parents=True)
    (repo / "builder" / "__init__.py").write_text("TITLE_ID = 'PPSA99200'\n", encoding="utf-8")
    (repo / "scripts" / "build_dkb_ps5.py").write_text("# build\n", encoding="utf-8")
    (repo / "ps5" / "dkb_platform_ps5.c").write_text("int ok = 1;\n", encoding="utf-8")

    clean_zip = tmp_path / "clean.zip"
    with zipfile.ZipFile(clean_zip, "w") as zf:
        zf.write(repo / "builder" / "__init__.py", "PS5DkbBuilder/project/builder/__init__.py")
        zf.write(repo / "scripts" / "build_dkb_ps5.py", "PS5DkbBuilder/project/scripts/build_dkb_ps5.py")
        zf.write(repo / "ps5" / "dkb_platform_ps5.c", "PS5DkbBuilder/project/ps5/dkb_platform_ps5.c")
    assert audit_release_builders.main(["--repo", str(repo), "--win-zip", str(clean_zip)]) == 0

    drifted_zip = tmp_path / "drift.zip"
    with zipfile.ZipFile(drifted_zip, "w") as zf:
        zf.write(repo / "builder" / "__init__.py", "PS5DkbBuilder/project/builder/__init__.py")
        zf.writestr("PS5DkbBuilder/project/scripts/build_dkb_ps5.py", "# stale\n")
        zf.write(repo / "ps5" / "dkb_platform_ps5.c", "PS5DkbBuilder/project/ps5/dkb_platform_ps5.c")
    assert audit_release_builders.main(["--repo", str(repo), "--win-zip", str(drifted_zip)]) == 1
