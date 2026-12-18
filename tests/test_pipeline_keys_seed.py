"""Pipeline list (pipeline-keys.bin) merge tool and first-launch seeding."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import merge_pipeline_keys as mk  # noqa: E402
import merge_shader_answers as ma  # noqa: E402


def _keys(records: list[bytes], version: int = 3, rec_size: int = 8, tail: bytes = b"") -> bytes:
    return struct.pack("<8sII", b"TOTKPKEY", version, rec_size) + b"".join(records) + tail


def _ans_rec(stage: int, iid: bytes, rec_size: int = 217, payload: bytes = b"\x00") -> bytes:
    assert len(iid) == 32
    buf = bytearray(rec_size)
    struct.pack_into("<I", buf, 0, stage)
    buf[36:68] = iid
    buf[68:68 + len(payload)] = payload
    return bytes(buf)


def _answers(records: list[bytes], version: int = 2, rec_size: int = 217, tail: bytes = b"") -> bytes:
    return struct.pack("<8sII", b"TOTKSANS", version, rec_size) + b"".join(records) + tail


def test_merge_deduplicates_and_keeps_order(tmp_path: Path) -> None:
    a, b, c = b"A" * 8, b"B" * 8, b"C" * 8
    (tmp_path / "one.bin").write_bytes(_keys([a, b]))
    (tmp_path / "two.bin").write_bytes(_keys([b, c], tail=b"xyz"))  # partial last record is dropped
    blob, stats = mk.merge_keys([tmp_path / "one.bin", tmp_path / "two.bin"])
    assert blob == _keys([a, b, c])
    assert [(n, new) for _, n, new in stats] == [(2, 2), (2, 1)]


def test_merge_refuses_other_formats(tmp_path: Path) -> None:
    (tmp_path / "v3.bin").write_bytes(_keys([b"A" * 8]))
    (tmp_path / "v4.bin").write_bytes(_keys([b"A" * 8], version=4))
    (tmp_path / "bad.bin").write_bytes(b"NOTAKEYS" + b"\0" * 16)
    with pytest.raises(ValueError, match="differs"):
        mk.merge_keys([tmp_path / "v3.bin", tmp_path / "v4.bin"])
    with pytest.raises(ValueError, match="not a pipeline-keys file"):
        mk.merge_keys([tmp_path / "bad.bin"])


def test_runtime_format_matches_merge_tool() -> None:
    # v0.6.0 moved the pipeline-keys format (KeysHeader, KeyRec, magic) into runtime/pipe_keys.h.
    pipe_keys_h = (PROJECT_ROOT / "third_party" / "dkb-pc-recomp" / "runtime" / "pipe_keys.h").read_text(
        encoding="utf-8", errors="replace"
    )
    assert "typedef struct { char magic[8]; uint32_t version, rec_size; } KeysHeader;" in pipe_keys_h
    assert '"TOTKPKEY"' in pipe_keys_h
    assert "#define KEYS_VERSION 3" in pipe_keys_h
    assert "KeyRec" in pipe_keys_h


def test_platform_seeds_pipeline_keys_and_ffpkg_ships_them() -> None:
    plat_c = (PROJECT_ROOT / "ps5" / "dkb_platform_ps5.c").read_text(encoding="utf-8")
    assert 'ps5_seed_file_from_app0(root, "pipeline-keys.bin"' in plat_c
    assert 'ps5_seed_file_from_app0(root, "shader-answers.bin"' in plat_c
    assert 'ps5_seed_file_from_app0(root, "dkb.ini"' in plat_c
    assert '"[dkb-ps5] seeded %s from %s\\n"' in plat_c
    ffpkg = (PROJECT_ROOT / "builder" / "ffpkg.py").read_text(encoding="utf-8")
    assert 'stage_dir / "pipeline-keys.bin"' in ffpkg
    assert 'stage_dir / "shader-answers.bin"' in ffpkg


def test_merge_shader_answers_dedups_by_input_id(tmp_path: Path) -> None:
    id1, id2, id3 = b"1" * 32, b"2" * 32, b"3" * 32
    r1 = _ans_rec(0, id1, payload=b"\x01")
    r2 = _ans_rec(5, id2, payload=b"\x02")
    r2_dup = _ans_rec(5, id2, payload=b"\x99")  # same input id, different trailing bytes -> skipped
    r3 = _ans_rec(5, id3, payload=b"\x03")
    (tmp_path / "one.bin").write_bytes(_answers([r1, r2]))
    (tmp_path / "two.bin").write_bytes(_answers([r2_dup, r3], tail=b"partial"))
    blob, stats = ma.merge_answers([tmp_path / "one.bin", tmp_path / "two.bin"])
    assert blob == _answers([r1, r2, r3])
    assert [(n, new) for _, n, new in stats] == [(2, 2), (2, 1)]


def test_merge_shader_answers_refuses_other_formats(tmp_path: Path) -> None:
    r1 = _ans_rec(5, b"1" * 32)
    (tmp_path / "v2.bin").write_bytes(_answers([r1], version=2))
    (tmp_path / "v1.bin").write_bytes(_answers([r1], version=1))
    (tmp_path / "bad.bin").write_bytes(b"NOTANSWR" + b"\0" * 16)
    with pytest.raises(ValueError, match="differs"):
        ma.merge_answers([tmp_path / "v2.bin", tmp_path / "v1.bin"])
    with pytest.raises(ValueError, match="not a shader-answers file"):
        ma.merge_answers([tmp_path / "bad.bin"])


def test_runtime_answers_format_matches_merge_tool() -> None:
    src = (PROJECT_ROOT / "third_party" / "dkb-pc-recomp" / "runtime" / "gfx_shader.c").read_text(
        encoding="utf-8", errors="replace"
    )
    assert "typedef struct { char magic[8]; uint32_t version, rec_size; } RecHeader;" in src
    assert '"TOTKSANS"' in src
    assert "#define GFX_STAGE_CS" in (PROJECT_ROOT / "third_party" / "dkb-pc-recomp" / "runtime" / "gfx.h").read_text(
        encoding="utf-8", errors="replace"
    ) or "GFX_STAGE_CS" in src
