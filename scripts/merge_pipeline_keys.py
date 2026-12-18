#!/usr/bin/env python3
"""Merge recorded pipeline lists (pipeline-keys.bin) from several play sessions into one file.

The runtime appends one fixed-size record per graphics pipeline it built (vk_pipeline.c, "pipeline keys"):
shaders are named by their input id, so a record does not depend on the build or the console that wrote it.
Records are deduplicated by their bytes, the same rule the runtime applies. The merged file can be shipped as
<title_dir>/pipeline-keys.bin; the PS5 port seeds it to <data_root>/pipeline-keys.bin on first launch.
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

MAGIC = b"TOTKPKEY"
HEADER = struct.Struct("<8sII")  # magic, version, rec_size


def read_keys(path: Path) -> tuple[int, int, list[bytes]]:
    """Return (version, rec_size, records). A trailing partial record (interrupted write) is dropped."""
    data = path.read_bytes()
    if len(data) < HEADER.size:
        raise ValueError(f"{path}: too short for a pipeline-keys header")
    magic, version, rec_size = HEADER.unpack_from(data)
    if magic != MAGIC:
        raise ValueError(f"{path}: not a pipeline-keys file (magic {magic!r})")
    if rec_size == 0:
        raise ValueError(f"{path}: record size 0")
    body = data[HEADER.size:]
    n = len(body) // rec_size
    return version, rec_size, [body[i * rec_size:(i + 1) * rec_size] for i in range(n)]


def merge_keys(paths: list[Path]) -> tuple[bytes, list[tuple[Path, int, int]]]:
    """Merge files in order. Returns (file bytes, [(path, records, new records)])."""
    if not paths:
        raise ValueError("no input files")
    seen: set[bytes] = set()
    out: list[bytes] = []
    stats: list[tuple[Path, int, int]] = []
    fmt: tuple[int, int] | None = None
    for path in paths:
        version, rec_size, recs = read_keys(path)
        if fmt is None:
            fmt = (version, rec_size)
        elif fmt != (version, rec_size):
            raise ValueError(
                f"{path}: version {version} / record size {rec_size} differs from {fmt[0]} / {fmt[1]} "
                "(lists from different runtime versions cannot be merged)"
            )
        new = 0
        for rec in recs:
            if rec not in seen:
                seen.add(rec)
                out.append(rec)
                new += 1
        stats.append((path, len(recs), new))
    assert fmt is not None
    return HEADER.pack(MAGIC, fmt[0], fmt[1]) + b"".join(out), stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("inputs", nargs="+", type=Path, help="pipeline-keys.bin files to merge, in order")
    parser.add_argument("--out", type=Path, required=True, help="merged file to write")
    args = parser.parse_args(argv)
    try:
        blob, stats = merge_keys(args.inputs)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    for path, total, new in stats:
        print(f"{path}: {total} records, {new} new")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_name(args.out.name + ".tmp")
    tmp.write_bytes(blob)
    tmp.replace(args.out)
    print(f"{args.out}: {(len(blob) - HEADER.size) // struct.unpack_from('<I', blob, 12)[0]} records")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
