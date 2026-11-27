# dkb-ps5-recomp — Procedural Donkey Kong Bananza PS5 artwork generator (zero external assets).
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate clean procedural PS5 title artwork (icon0.png, pic0.png, pic1.png)."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

ARTWORK_SPECS: dict[str, tuple[int, int]] = {
    "icon0.png": (512, 512),
    "pic0.png": (1920, 1080),
    "pic1.png": (1920, 1080),
}

# Donkey Kong Bananza dark jungle / gold / emerald palette (RGBA).
PALETTE_BG_TOP = (11, 18, 16, 255)      # #0B1210
PALETTE_BG_BOTTOM = (19, 32, 27, 255)   # #13201B
PALETTE_GOLD = (245, 183, 0, 255)       # #F5B700
PALETTE_AMBER = (217, 119, 6, 255)      # #D97706
PALETTE_EMERALD = (46, 230, 166, 255)   # #2EE6A6
PALETTE_CREAM = (244, 240, 224, 255)    # #F4F0E0


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)


def _encode_png_rgba(width: int, height: int, rows: list[bytes]) -> bytes:
    """Encode *rows* (each ``width * 4`` bytes) into a valid RGBA PNG byte stream."""
    raw = b"".join(b"\x00" + row for row in rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(raw, level=6)
    return (
        PNG_SIGNATURE
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def _lerp_rgba(c0: tuple[int, int, int, int], c1: tuple[int, int, int, int], t: float) -> bytes:
    inv = 1.0 - t
    return bytes(
        (
            int(c0[0] * inv + c1[0] * t),
            int(c0[1] * inv + c1[1] * t),
            int(c0[2] * inv + c1[2] * t),
            255,
        )
    )


def _render_pure_python_banner(width: int, height: int, variant: str) -> bytes:
    """Fast scanline-based procedural PNG generator using only Python stdlib."""
    gold_px = bytes(PALETTE_GOLD)
    amber_px = bytes(PALETTE_AMBER)
    emerald_px = bytes(PALETTE_EMERALD)
    card_px = bytes((24, 42, 35, 255))

    border = max(4, min(width, height) // 64)
    accent_h = max(6, height // 40)
    card_x0 = width // 8
    card_x1 = width - card_x0
    card_y0 = height // 4
    card_y1 = height - card_y0
    emblem_x0 = width // 2 - min(width, height) // 7
    emblem_x1 = width // 2 + min(width, height) // 7
    emblem_y0 = height // 2 - min(width, height) // 9
    emblem_y1 = height // 2 + min(width, height) // 9

    rows: list[bytes] = []
    for y in range(height):
        t = y / max(1, height - 1)
        if variant == "pic0.png":
            bg = _lerp_rgba(PALETTE_BG_BOTTOM, PALETTE_BG_TOP, t)
        else:
            bg = _lerp_rgba(PALETTE_BG_TOP, PALETTE_BG_BOTTOM, t)

        if y < border or y >= height - border:
            rows.append(gold_px * width)
            continue
        if border <= y < border + accent_h or height - border - accent_h <= y < height - border:
            rows.append(gold_px * border + emerald_px * (width - 2 * border) + gold_px * border)
            continue

        row = bytearray(bg * width)
        row[0 : border * 4] = gold_px * border
        row[(width - border) * 4 : width * 4] = gold_px * border

        if card_y0 <= y < card_y1:
            if y < card_y0 + border or y >= card_y1 - border:
                fill = amber_px
            else:
                fill = card_px
            row[card_x0 * 4 : card_x1 * 4] = fill * (card_x1 - card_x0)
            row[card_x0 * 4 : (card_x0 + border) * 4] = amber_px * border
            row[(card_x1 - border) * 4 : card_x1 * 4] = amber_px * border

        if emblem_y0 <= y < emblem_y1:
            # Diagonal stylized gold/emerald accent inside the emblem box.
            span = emblem_x1 - emblem_x0
            shift = int((y - emblem_y0) * 0.4)
            split = max(emblem_x0, min(emblem_x1, emblem_x0 + span // 2 + shift - (emblem_y1 - emblem_y0) // 5))
            row[emblem_x0 * 4 : split * 4] = gold_px * (split - emblem_x0)
            row[split * 4 : emblem_x1 * 4] = emerald_px * (emblem_x1 - split)

        rows.append(bytes(row))

    return _encode_png_rgba(width, height, rows)


def _render_with_pillow(width: int, height: int, variant: str) -> bytes:
    """Rich procedural Donkey Kong Bananza PS5 artwork via Pillow."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGBA", (width, height), PALETTE_BG_TOP)
    draw = ImageDraw.Draw(img)

    # Vertical dark jungle gradient.
    top = PALETTE_BG_BOTTOM if variant == "pic0.png" else PALETTE_BG_TOP
    bot = PALETTE_BG_TOP if variant == "pic0.png" else PALETTE_BG_BOTTOM
    for y in range(height):
        t = y / max(1, height - 1)
        color = (
            int(top[0] * (1.0 - t) + bot[0] * t),
            int(top[1] * (1.0 - t) + bot[1] * t),
            int(top[2] * (1.0 - t) + bot[2] * t),
            255,
        )
        draw.line([(0, y), (width, y)], fill=color)

    # Subtle diagonal jungle-emerald energy rays.
    step = max(32, width // 14)
    for x in range(-height, width + height, step):
        draw.line([(x, height), (x + height // 2, 0)], fill=(46, 230, 166, 24), width=max(2, width // 256))

    # Outer gold & emerald frame.
    pad = max(8, min(width, height) // 48)
    draw.rectangle([pad, pad, width - pad - 1, height - pad - 1], outline=PALETTE_GOLD, width=max(3, pad // 3))
    inner = pad * 2
    draw.rectangle(
        [inner, inner, width - inner - 1, height - inner - 1],
        outline=PALETTE_EMERALD,
        width=max(2, pad // 5),
    )

    # Central banana-gold medallion arc.
    cx, cy = width // 2, int(height * (0.44 if variant == "icon0.png" else 0.46))
    r_outer = int(min(width, height) * 0.27)
    r_inner = int(r_outer * 0.78)
    draw.ellipse([cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer], fill=(19, 32, 27, 235), outline=PALETTE_GOLD, width=max(4, r_outer // 16))
    draw.arc(
        [cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner],
        start=205,
        end=25,
        fill=PALETTE_EMERALD,
        width=max(4, r_outer // 14),
    )

    # Stylized crescent gold emblem inside medallion.
    pts: list[tuple[float, float]] = []
    for deg in range(-50, 115, 5):
        rad = math.radians(deg)
        pts.append((cx + math.cos(rad) * r_inner * 0.62, cy + math.sin(rad) * r_inner * 0.62))
    for deg in range(110, -55, -5):
        rad = math.radians(deg)
        pts.append((cx - r_inner * 0.14 + math.cos(rad) * r_inner * 0.44, cy + math.sin(rad) * r_inner * 0.44))
    if len(pts) >= 3:
        draw.polygon(pts, fill=PALETTE_GOLD, outline=PALETTE_AMBER)

    # Crisp typography using Pillow's built-in scalable default font.
    def _load_font(size: int):
        try:
            return ImageFont.load_default(size=size)
        except TypeError:
            return ImageFont.load_default()

    title_size = max(24, min(width, height) // (8 if variant == "icon0.png" else 11))
    sub_size = max(14, title_size // 2)
    font_title = _load_font(title_size)
    font_sub = _load_font(sub_size)

    if variant == "icon0.png":
        headline = "DKB PS5"
        subtitle = "PPSA99200"
    elif variant == "pic0.png":
        headline = "DONKEY KONG BANANZA"
        subtitle = "PS5 NATIVE RECOMPILATION  |  PPSA99200  |  RADV NAVI21"
    else:
        headline = "DKB-PS5-RECOMP"
        subtitle = "DUALSENSE  |  FSR 3.1  |  PPSA99200"

    draw.text((cx, int(height * 0.77)), headline, fill=PALETTE_CREAM, font=font_title, anchor="mm")
    draw.text((cx, int(height * 0.87)), subtitle, fill=PALETTE_EMERALD, font=font_sub, anchor="mm")

    import io

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def generate_dkb_artwork(out_dir: Path, *, use_pillow: bool = True) -> dict[str, Path]:
    """Generate ``icon0.png`` (512x512), ``pic0.png`` (1920x1080), and ``pic1.png`` (1920x1080)."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    pillow_available = False
    if use_pillow:
        try:
            import PIL.Image  # noqa: F401
            pillow_available = True
        except ImportError:
            pillow_available = False

    written: dict[str, Path] = {}
    for filename, (width, height) in ARTWORK_SPECS.items():
        if pillow_available:
            data = _render_with_pillow(width, height, filename)
        else:
            data = _render_pure_python_banner(width, height, filename)
        target = out_path / filename
        target.write_bytes(data)
        written[filename] = target
    return written
