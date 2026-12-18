#!/usr/bin/env python3
"""Merge recorded shader-answer lists (shader-answers.bin) from several play sessions into one file.

The runtime appends one fixed-size record per resolved (program, answers) input id (gfx_shader.c, "shader-answers.bin"):
records are keyed by their 32-byte input id (bytes 36..68), which depends only on shader code and used answers, not on
the build or console. Merged records enable boot prebuild of compute pipelines (vk_pipeline.c:lb_start) as well as
avoiding duplicate translation work. The merged file can be shipped as <title_dir>/shader-answers.bin; the PS5 port
seeds it to <data_root>/shader-answers.bin on first launch.
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

MAGIC = b"TOTKSANS"
HEADER = struct.Struct("<8sII")  # magic, version, rec_size
INPUT_ID_OFFSET = 36
INPUT_ID_LEN = 32
GFX_STAGE_CS = 5


def read_answers(path: Path) -> tuple[int, int, list[bytes]]:
    """Return (version, rec_size, records). A trailing partial record (interrupted write) is dropped."""
    data = path.read_bytes()
    if len(data) < HEADER.size:
        raise ValueError(f"{path}: too short for a shader-answers header")
    magic, version, rec_size = HEADER.unpack_from(data)
    if magic != MAGIC:
        raise ValueError(f"{path}: not a shader-answers file (magic {magic!r})")
    if rec_size < INPUT_ID_OFFSET + INPUT_ID_LEN:
        raise ValueError(f"{path}: record size {rec_size} too small")
    body = data[HEADER.size:]
    n = len(body) // rec_size
    return version, rec_size, [body[i * rec_size:(i + 1) * rec_size] for i in range(n)]


def merge_answers(paths: list[Path]) -> tuple[bytes, list[tuple[Path, int, int]]]:
    """Merge files in order, deduplicating by 32-byte input id. Returns (file bytes, [(path, records, new)])."""
    if not paths:
        raise ValueError("no input files")
    seen: set[bytes] = set()
    out: list[bytes] = []
    stats: list[tuple[Path, int, int]] = []
    fmt: tuple[int, int] | None = None
    for path in paths:
        version, rec_size, recs = read_answers(path)
        if fmt is None:
            fmt = (version, rec_size)
        elif fmt != (version, rec_size):
            raise ValueError(
                f"{path}: version {version} / record size {rec_size} differs from {fmt[0]} / {fmt[1]} "
                "(lists from different runtime versions cannot be merged)"
            )
        new = 0
        for rec in recs:
            iid = rec[INPUT_ID_OFFSET:INPUT_ID_OFFSET + INPUT_ID_LEN]
            if iid not in seen:
                seen.add(iid)
                out.append(rec)
                new += 1
        stats.append((path, len(recs), new))
    assert fmt is not None
    return HEADER.pack(MAGIC, fmt[0], fmt[1]) + b"".join(out), stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("inputs", nargs="+", type=Path, help="shader-answers.bin files to merge, in order")
    parser.add_argument("--out", type=Path, required=True, help="merged file to write")
    args = parser.parse_args(argv)
    try:
        blob, stats = merge_answers(args.inputs)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    for path, total, new in stats:
        print(f"{path}: {total} records, {new} new")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_name(args.out.name + ".tmp")
    tmp.write_bytes(blob)
    tmp.replace(args.out)
    rec_size = struct.unpack_from("<I", blob, 12)[0]
    body = blob[HEADER.size:]
    total_out = len(body) // rec_size
    cs_count = sum(
        1 for i in range(total_out)
        if struct.unpack_from("<I", body, i * rec_size)[0] == GFX_STAGE_CS
    )
    print(f"{args.out}: {total_out} records ({cs_count} compute)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
