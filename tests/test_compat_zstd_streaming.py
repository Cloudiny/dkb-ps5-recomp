"""Streaming API of the PEP 784 ``compression.zstd`` compat shim (used by upstream extract_nup.py)."""

from __future__ import annotations

import importlib.util
import io
import os
import sys
import types
from pathlib import Path

import pytest

import builder.compat_compression_zstd as cz

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXTRACT_NUP = PROJECT_ROOT / "third_party" / "dkb-pc-recomp" / "tools" / "extract_nup.py"

PAYLOAD = os.urandom(1 << 16) + b"DKB PS5 streaming shim payload " * 4096


def _chunks(data: bytes, size: int):
    for i in range(0, len(data), size):
        yield data[i : i + size]


def test_decompressor_streams_one_frame_in_small_chunks() -> None:
    frame = cz.compress(PAYLOAD, level=3)
    dec = cz.ZstdDecompressor()
    out = b"".join(dec.decompress(chunk) for chunk in _chunks(frame, 4096))
    assert out == PAYLOAD
    assert dec.eof
    assert not dec.needs_input
    assert dec.unused_data == b""
    with pytest.raises(EOFError):
        dec.decompress(b"more")


def test_decompressor_keeps_trailing_bytes_and_honours_max_length() -> None:
    frame = cz.compress(PAYLOAD, level=3)
    dec = cz.ZstdDecompressor()
    first = dec.decompress(frame + b"TAIL", max_length=1000)
    assert first == PAYLOAD[:1000]
    assert not dec.eof
    rest = dec.decompress(b"")
    assert first + rest == PAYLOAD
    assert dec.eof
    assert dec.unused_data == b"TAIL"


def test_compressor_incremental_roundtrip() -> None:
    comp = cz.ZstdCompressor(level=5)
    frame = b"".join(comp.compress(chunk) for chunk in _chunks(PAYLOAD, 7000)) + comp.flush()
    assert comp.last_mode == cz.ZstdCompressor.FLUSH_FRAME
    assert cz.decompress(frame) == PAYLOAD
    second = comp.compress(b"next frame", cz.ZstdCompressor.FLUSH_FRAME)
    assert cz.decompress(second) == b"next frame"


def test_extract_nup_streams_through_the_shim(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: AppImage pydeps shadowed compression.zstd without ZstdDecompressor, breaking .nup extraction."""
    package = types.ModuleType("compression")
    package.__path__ = []  # type: ignore[attr-defined]
    package.zstd = cz  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "compression", package)
    monkeypatch.setitem(sys.modules, "compression.zstd", cz)

    spec = importlib.util.spec_from_file_location("extract_nup_under_test", EXTRACT_NUP)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    zstd = module.Zstd()
    assert zstd.kind == "compression.zstd"
    frame = cz.compress(PAYLOAD, level=3)
    out = b"".join(zstd.stream(io.BytesIO(frame), len(frame)))
    assert out == PAYLOAD
