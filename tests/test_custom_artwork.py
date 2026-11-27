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
        assert im.mode == "RGBA"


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
