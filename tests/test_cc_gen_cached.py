"""Content-keyed chunk compile cache (``scripts/cc_gen_cached.py``)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WRAPPER = PROJECT_ROOT / "scripts" / "cc_gen_cached.py"

# A stand-in compiler: copies the source to the object (so output bytes track
# input bytes), writes a depfile naming both paths absolutely, and counts how
# many times it actually ran.
FAKE_CLANG = """#!/usr/bin/env python3
import sys
from pathlib import Path

args = sys.argv[1:]
src = Path(args[args.index("-c") + 1])
out = Path(args[args.index("-o") + 1])
mf = Path(args[args.index("-MF") + 1]) if "-MF" in args else None
out.write_bytes(src.read_bytes())
if mf is not None:
    mf.write_text(f"{out}: {src}\\n")
counter = Path(__file__).parent / "invocations.txt"
count = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(count + 1))
"""


def _invocations(counter: Path) -> int:
    return int(counter.read_text()) if counter.exists() else 0


def _make_tree(tmp_path: Path, name: str, header: str = "#define CFG 1\n", body: str = "int answer(void) { return CFG; }\n"):
    root = tmp_path / name
    inc = root / "include"
    inc.mkdir(parents=True)
    (inc / "cfg.h").write_text(header, encoding="utf-8")
    src = root / "code.c"
    src.write_text(body, encoding="utf-8")
    clang = root / "fake-clang"
    clang.write_text(FAKE_CLANG, encoding="utf-8")
    clang.chmod(clang.stat().st_mode | 0o111)
    return root, clang, src, inc


def _run(root: Path, clang: Path, src: Path, obj: Path, extra_flags: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(WRAPPER),
        "--root",
        str(root),
        "--",
        str(clang),
        "-isystem",
        str(root / "include"),
        "-O2",
        *extra_flags,
        "-c",
        str(src),
        "-o",
        str(obj),
        "-MF",
        str(obj) + ".d",
    ]
    return subprocess.run(cmd, capture_output=True, text=True)


def test_second_identical_run_skips_the_compiler(tmp_path: Path) -> None:
    root, clang, src, _inc = _make_tree(tmp_path, "tree")
    obj = root / "obj" / "code.o"
    obj.parent.mkdir()

    first = _run(root, clang, src, obj)
    assert first.returncode == 0, first.stderr
    assert obj.is_file()
    assert (root / "obj" / "code.o.key").is_file()

    mtime_before = obj.stat().st_mtime_ns
    second = _run(root, clang, src, obj)
    assert second.returncode == 0, second.stderr
    assert _invocations(root / "invocations.txt") == 1  # fake clang ran once
    assert obj.stat().st_mtime_ns == mtime_before  # restat: a hit does not touch the object


def test_identical_content_in_another_tree_hits_the_cache(tmp_path: Path) -> None:
    root_a, clang_a, _src_a, _inc_a = _make_tree(tmp_path, "treeA")
    obj_a = root_a / "obj" / "code.o"
    obj_a.parent.mkdir()
    assert _run(root_a, clang_a, root_a / "code.c", obj_a).returncode == 0
    assert _invocations(root_a / "invocations.txt") == 1

    # A fresh builder tree: identical bytes, brand-new timestamps.
    root_b = tmp_path / "treeB"
    shutil.copytree(root_a, root_b)

    obj_b = root_b / "obj" / "code.o"
    assert _run(root_b, root_b / "fake-clang", root_b / "code.c", obj_b).returncode == 0
    assert _invocations(root_b / "invocations.txt") == 1  # no compile: cache hit across trees


def test_changed_source_recompiles(tmp_path: Path) -> None:
    root, clang, src, _inc = _make_tree(tmp_path, "tree")
    obj = root / "obj" / "code.o"
    obj.parent.mkdir()
    assert _run(root, clang, src, obj).returncode == 0

    src.write_text("int answer(void) { return CFG + 1; }\n", encoding="utf-8")
    assert _run(root, clang, src, obj).returncode == 0
    assert _invocations(root / "invocations.txt") == 2


def test_changed_include_directory_recompiles(tmp_path: Path) -> None:
    root, clang, src, inc = _make_tree(tmp_path, "tree")
    obj = root / "obj" / "code.o"
    obj.parent.mkdir()
    assert _run(root, clang, src, obj).returncode == 0

    (inc / "cfg.h").write_text("#define CFG 2\n", encoding="utf-8")
    assert _run(root, clang, src, obj).returncode == 0
    assert _invocations(root / "invocations.txt") == 2


def test_changed_flag_recompiles(tmp_path: Path) -> None:
    root, clang, src, _inc = _make_tree(tmp_path, "tree")
    obj = root / "obj" / "code.o"
    obj.parent.mkdir()
    assert _run(root, clang, src, obj).returncode == 0
    assert _run(root, clang, src, obj, extra_flags=("-DNDEBUG",)).returncode == 0
    assert _invocations(root / "invocations.txt") == 2


def test_hit_rewrites_the_depfile_for_the_current_tree(tmp_path: Path) -> None:
    root_a, clang_a, _src_a, _inc_a = _make_tree(tmp_path, "treeA")
    obj_a = root_a / "obj" / "code.o"
    obj_a.parent.mkdir()
    assert _run(root_a, clang_a, root_a / "code.c", obj_a).returncode == 0

    root_b = tmp_path / "treeB"
    shutil.copytree(root_a, root_b)
    obj_b = root_b / "obj" / "code.o"
    depfile_b = root_b / "obj" / "code.o.d"
    assert _run(root_b, root_b / "fake-clang", root_b / "code.c", obj_b).returncode == 0

    depfile_text = depfile_b.read_text(encoding="utf-8")
    assert str(root_b) in depfile_text  # rewritten to the current tree
    assert str(root_a) not in depfile_text


def test_failed_compile_leaves_no_stamp(tmp_path: Path) -> None:
    root, clang, src, _inc = _make_tree(tmp_path, "tree")
    obj = root / "obj" / "code.o"
    obj.parent.mkdir()
    # A compiler that fails after writing nothing: the stamp must not appear,
    # so the next run still treats the object as missing.
    (root / "fake-clang").write_text("#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n", encoding="utf-8")
    (root / "fake-clang").chmod(0o755)
    res = _run(root, clang, src, obj)
    assert res.returncode == 1
    assert not obj.exists()
    assert not (root / "obj" / "code.o.key").exists()


def test_dir_digest_ignores_lift_manifest_timings(tmp_path: Path) -> None:
    """A re-lift rewrites gen manifest.json with fresh timing fields; the
    directory digest must not change (manifests never join the compile)."""
    scripts_dir = PROJECT_ROOT / "scripts"
    sys.path.insert(0, str(scripts_dir))
    try:
        import cc_gen_cached
    finally:
        sys.path.remove(str(scripts_dir))

    gen = tmp_path / "gen"
    gen.mkdir()
    (gen / "cfg.h").write_text("#pragma once\n", encoding="utf-8")
    (gen / "manifest.json").write_text('{"seconds": 0.28}', encoding="utf-8")
    before = cc_gen_cached._dir_digest(gen, [tmp_path], None)
    (gen / "manifest.json").write_text('{"seconds": 4.66}', encoding="utf-8")
    after = cc_gen_cached._dir_digest(gen, [tmp_path], None)
    assert before == after
    # a real header change still moves the digest
    (gen / "cfg.h").write_text("#pragma once\n// changed\n", encoding="utf-8")
    assert before != cc_gen_cached._dir_digest(gen, [tmp_path], None)


def test_object_key_ignores_the_tree_path(tmp_path: Path) -> None:
    scripts_dir = PROJECT_ROOT / "scripts"
    sys.path.insert(0, str(scripts_dir))
    try:
        import cc_gen_cached
    finally:
        sys.path.remove(str(scripts_dir))

    keys = []
    for name in ("treeA", "treeB"):
        root, clang, src, inc = _make_tree(tmp_path, name)
        cmd = [str(clang), "-isystem", str(inc), "-O2", "-c", str(src), "-o", str(root / "obj" / "code.o")]
        keys.append(cc_gen_cached.object_key(cmd, root))
    assert keys[0] == keys[1]


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda root: (root / "code.c").write_text("// changed\n", encoding="utf-8"), id="source"),
        pytest.param(lambda root: (root / "include" / "cfg.h").write_text("#define CFG 9\n", encoding="utf-8"), id="header"),
    ],
)
def test_object_key_detects_input_changes(tmp_path: Path, mutate) -> None:
    scripts_dir = PROJECT_ROOT / "scripts"
    sys.path.insert(0, str(scripts_dir))
    try:
        import cc_gen_cached
    finally:
        sys.path.remove(str(scripts_dir))

    root, clang, src, inc = _make_tree(tmp_path, "tree")
    base_cmd = [str(clang), "-isystem", str(inc), "-O2", "-c", str(src), "-o", str(root / "obj" / "code.o")]
    before = cc_gen_cached.object_key(base_cmd, root)
    mutate(root)
    after = cc_gen_cached.object_key(base_cmd, root)
    assert before != after
