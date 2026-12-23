#!/usr/bin/env python3
"""Content-keyed compile cache for the ninja ``cc_gen`` chunk rule.

A compile is skipped when the object on disk was produced from byte-identical
inputs: same command line (with build-tree paths normalized away), same
include-directory contents (except unrelated C source bodies), same compiler binary size at the same normalized
path, and the same source bytes. A freshly extracted builder tree gives every
file new timestamps, so a plain ninja rebuild recompiles all lifted chunks on
every release; keyed by content instead of mtime, a new release only
recompiles the chunks that actually changed.

The object directory may also be shared across builder trees
(``--obj-cache-dir`` of ``scripts/build_dkb_ps5.py`` symlinks it into place).
Ninja consumes clang's depfile. A ``@ROOT@``-tokenized twin (``<depfile>.canon``) is
rewritten back to the current tree on a cache hit, so a depfile stored by
another tree stays valid here.

Usage (generated into build.ninja by build_dkb_ps5.py when an object cache is
configured):

    rule cc_gen
      command = <python> scripts/cc_gen_cached.py --root <work_root> -- $cc $cflags -MD -MF $out.d -c $in -o $out
      restat = 1
      deps = gcc
      depfile = $out.d

With ``restat = 1`` a hit leaves the object untouched, so ninja treats the
edge as clean and does not dirty the link step. ``--root`` may be repeated
(work root and tree root); paths under any of them are normalized to
``@ROOT<i>@`` tokens before hashing and in the stored depfiles. Tokens are
numbered by role (the working directory, then each ``--root`` in order), so
two builder trees number them the same whatever their path lengths.

Known limitation: the compiler is identified by its normalized path and size.
A same-size compiler swap at the same path is not detected; SDK updates in
practice ship different files and sizes.

The per-object stamp key design follows the content-hash cache pattern used
by other PS5 recompilation builders (per-object ``.key`` files checked before
each compile).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

KEY_VERSION = b"cc_gen_cached v3\n"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _canonicalize(text: str, roots: list[Path]) -> str:
    """Replace every known tree root (longest first) with its ``@ROOT<i>@`` token."""
    for i, r in sorted(enumerate(roots), key=lambda kv: -len(str(kv[1]))):
        root = str(r)
        if not root:
            continue
        # Require a trailing path/token boundary so /tmp/a never rewrites /tmp/ab.
        pat = re.compile(r"(?:(?<=^)|(?<=[\s:=,\"'\-])|(?<=-I)|(?<=-isystem))" + re.escape(root) + r"(?=[/\\:\s\"'=]|$)")
        text = pat.sub(f"@ROOT{i}@", text)
    return text


def _depfile_inputs(dependencies: str) -> list[str]:
    """Return dependency paths from a Make-style depfile (RHS after the first unescaped ':')."""
    if not dependencies:
        return []
    text = dependencies.replace("\\\r\n", " ").replace("\\\n", " ")
    colon = -1
    i = 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            i += 2
            continue
        if text[i] == ":":
            colon = i
            break
        i += 1
    if colon < 0:
        return []
    rhs = text[colon + 1 :]
    tokens: list[str] = []
    cur: list[str] = []
    i = 0
    while i < len(rhs):
        ch = rhs[i]
        if ch == "\\" and i + 1 < len(rhs) and rhs[i + 1] in (" ", "\t", "#", "$", "\\"):
            cur.append(rhs[i + 1])
            i += 2
            continue
        if ch.isspace():
            if cur:
                tokens.append("".join(cur))
                cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    if cur:
        tokens.append("".join(cur))
    return tokens


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _restore(text: str, roots: list[Path]) -> str:
    for i, r in enumerate(roots):
        text = text.replace(f"@ROOT{i}@", str(r))
    return text


def _dir_files(path: Path) -> list[tuple[str, int, int]]:
    """(relative path, size, mtime_ns) for every file below *path*, sorted.

    Lift ``manifest.json`` files are skipped: they record lift timing
    metadata, are never included by compiled code, and their
    nondeterministic ``seconds`` fields would otherwise invalidate every
    chunk key after each re-lift."""
    entries: list[tuple[str, int, int]] = []
    for base, _dirs, names in os.walk(path):
        for name in sorted(names):
            if name == "manifest.json":
                continue
            p = Path(base) / name
            try:
                st = p.stat()
            except OSError:
                continue
            entries.append((p.relative_to(path).as_posix(), st.st_size, st.st_mtime_ns))
    entries.sort()
    return entries


def _dir_digest(path: Path, roots: list[Path], digest_cache: dict | None, *, omit_c: bool = False) -> str:
    """Hash every file below *path*. Reuses the content digest from
    *digest_cache* while the (path, size, mtime) stats are unchanged, so the
    276 invocations of one ninja run hash the include directories once."""
    files = _dir_files(path)
    if not files:
        return "empty"
    stats_key = hashlib.sha256(
        json.dumps([omit_c, [str(p) for p in roots], str(path), files], sort_keys=True).encode()
    ).hexdigest()
    if digest_cache is not None and stats_key in digest_cache:
        return digest_cache[stats_key]
    h = hashlib.sha256()
    for rel, _size, _mtime in files:
        h.update(rel.encode() + b"\0")
        # Keep names: a new file can shadow a later include or change __has_include.
        if not omit_c or not rel.endswith(".c"):
            h.update(_sha256_file(path / rel).encode())
    digest = h.hexdigest()
    if digest_cache is not None:
        digest_cache[stats_key] = digest
    return digest


def _include_dirs(flags: list[str]) -> list[Path]:
    dirs: list[Path] = []
    i = 0
    while i < len(flags):
        flag = flags[i]
        if flag == "-I" or flag == "-isystem":
            if i + 1 < len(flags):
                dirs.append(Path(flags[i + 1]))
                i += 2
                continue
        elif flag.startswith("-I") and len(flag) > 2:
            dirs.append(Path(flag[2:]))
        i += 1
    # Keep one digest per directory even when listed through several flags.
    seen: dict[str, Path] = {}
    for d in dirs:
        seen.setdefault(str(d), d)
    return [seen[k] for k in sorted(seen)]


def _compiler_identity(cc: str, roots: list[Path]) -> str:
    """Normalized path + size: stable across builder trees, detects SDK
    updates (which ship different files) without hashing the whole binary."""
    p = Path(cc)
    try:
        st = p.stat()
        size = st.st_size
    except OSError:
        size = -1
    return f"{_canonicalize(p.as_posix(), roots)}:{size}"


def object_key(cmd: list[str], roots: Path | list[Path], digest_cache: dict | None = None,
               *, dependencies: str = "") -> str:
    """Content key for a compile command: command line with build paths
    normalized, include-directory contents, compiler identity, source bytes.
    Output paths (-o/-MF) are excluded so the key does not depend on where
    the tree lives."""
    cc = cmd[0]
    rest = cmd[1:]
    roots = [roots] if not isinstance(roots, list) else roots
    src: Path | None = None
    keep: list[str] = []
    skip_next = False
    for i, arg in enumerate(rest):
        if skip_next:
            skip_next = False
            continue
        if arg in ("-o", "-MF"):
            skip_next = True  # output paths must not enter the key
            continue
        if arg == "-c":
            if i + 1 < len(rest):
                src = Path(rest[i + 1])
                skip_next = True
                continue
        keep.append(arg)
    flags_raw = list(keep)
    # Digest the real include directories; canonicalize only for the key, so
    # @ROOT0@-style paths (which do not exist on disk) never reach _dir_digest.
    # Only skip C bodies when the compiler recorded the source as the sole C input.
    # For included .c files or ambiguous Make syntax, retain the full directory hash.
    c_deps = [d for d in _depfile_inputs(dependencies) if d.endswith(".c")]
    omit_c = bool(src and src.suffix == ".c" and "-MD" in cmd and "-MMD" not in cmd
                  and c_deps == [_canonicalize(str(src), roots)])
    include_digests = [
        f"{_canonicalize(d.as_posix(), roots)}:{_dir_digest(d, roots, digest_cache, omit_c=omit_c)}"
        for d in _include_dirs(flags_raw)
    ]
    flags = [_canonicalize(a, roots) for a in flags_raw]
    h = hashlib.sha256()
    h.update(KEY_VERSION)
    h.update(hashlib.sha256(dependencies.encode()).digest())
    h.update(_compiler_identity(cc, roots).encode())
    h.update(" ".join(flags).encode())
    for line in include_digests:
        h.update(line.encode())
    if src is not None:
        h.update(_sha256_file(src).encode())
    return h.hexdigest()


def _load_digest_cache(path: Path | None) -> dict:
    if path is not None and path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    return {}


def _store_digest_cache(path: Path | None, cache: dict) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp{os.getpid()}")
    try:
        tmp.write_text(json.dumps(cache, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if "--" not in args:
        print("cc_gen_cached.py: expected -- <compiler command>", file=sys.stderr)
        return 2
    sep = args.index("--")
    pre, cmd = args[:sep], args[sep + 1 :]
    if not cmd:
        print("cc_gen_cached.py: empty compiler command", file=sys.stderr)
        return 2
    roots = [Path(".").resolve()]
    digest_cache_path: Path | None = None
    i = 0
    while i < len(pre):
        if pre[i] == "--root" and i + 1 < len(pre):
            roots.append(Path(pre[i + 1]).resolve())
            i += 2
            continue
        if pre[i] == "--digest-cache" and i + 1 < len(pre):
            digest_cache_path = Path(pre[i + 1])
            i += 2
            continue
        i += 1
    # One token per root, numbered by role: the cwd, then each --root in the
    # order given. Numbered by path length, the same inputs hashed differently
    # in two trees whose cwd and root swap length order. A root given twice
    # keeps its first number; a root nested in another keeps its own.
    roots = [Path(p) for p in dict.fromkeys(map(str, roots))]

    def value_after(flag: str) -> Path | None:
        if flag in cmd:
            j = cmd.index(flag)
            if j + 1 < len(cmd):
                return Path(cmd[j + 1])
        return None

    obj = value_after("-o")
    depfile = value_after("-MF")
    src = value_after("-c")
    if obj is None or src is None:
        print("cc_gen_cached.py: command lacks -c/-o", file=sys.stderr)
        return 2

    digest_cache = _load_digest_cache(digest_cache_path)
    canon = depfile.with_name(depfile.name + ".canon") if depfile is not None else None
    dependencies = ""
    if canon is not None and canon.is_file():
        try:
            dependencies = canon.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            pass  # damaged twin: it cannot key a hit; the recompile rewrites it
    key = object_key(cmd, roots, digest_cache, dependencies=dependencies)
    _store_digest_cache(digest_cache_path, digest_cache)
    stamp = obj.with_name(obj.name + ".key")

    # Stamp and depfile are compared as bytes: a damaged one must miss or be
    # rewritten, never fail the edge on decoding.
    if (
        obj.is_file()
        and stamp.is_file()
        and stamp.read_bytes() == key.encode("utf-8")
        and (depfile is None or dependencies)
    ):
        if depfile is not None:
            wanted = _restore(dependencies, roots).encode("utf-8")
            if not depfile.is_file() or depfile.read_bytes() != wanted:
                depfile.write_bytes(wanted)
        return 0

    stamp.unlink(missing_ok=True)
    if depfile is not None:
        depfile.unlink(missing_ok=True)
    res = subprocess.run(cmd, check=False)
    if res.returncode != 0:
        return res.returncode
    if depfile is not None and canon is not None:
        if not depfile.is_file() or not depfile.stat().st_size:
            print(f"cc_gen_cached.py: compiler did not produce depfile {depfile}", file=sys.stderr)
            return 1
        fresh = _canonicalize(depfile.read_text(encoding="utf-8"), roots)
        _atomic_write_text(canon, fresh)
        if fresh != dependencies:
            key = object_key(cmd, roots, digest_cache, dependencies=fresh)
            _store_digest_cache(digest_cache_path, digest_cache)
    _atomic_write_text(stamp, key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
