"""Content-keyed chunk compile cache (``scripts/cc_gen_cached.py``)."""

from __future__ import annotations

import filecmp
import shlex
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


def _counting_clang(shim: Path, log: Path, clang: str) -> None:
    """Write a $cc stand-in that logs each real invocation, then runs clang."""
    shim.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\nexec "{clang}" "$@"\n', encoding="utf-8")
    shim.chmod(0o755)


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


def _run(
    root: Path,
    clang: Path,
    src: Path,
    obj: Path,
    extra_flags: tuple[str, ...] = (),
    *,
    cwd: Path | None = None,
    roots: tuple[Path, ...] = (),
) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(WRAPPER),
        "--root",
        str(root),
        *[arg for r in roots for arg in ("--root", str(r))],
        "--",
        str(clang),
        "-isystem",
        str(root / "include"),
        "-O2",
        "-MD",
        *extra_flags,
        "-c",
        str(src),
        "-o",
        str(obj),
        "-MF",
        str(obj) + ".d",
    ]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)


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


def test_ninja_consumed_depfile_and_unrelated_c_edit(tmp_path: Path) -> None:
    root, clang, src, inc = _make_tree(tmp_path, "tree")
    other = inc / "other.c"
    other.write_text("int a;")
    obj = root / "code.o"
    assert _run(root, clang, src, obj).returncode == 0
    dep = root / "code.o.d"
    expected = dep.read_bytes()
    dep.unlink()
    other.write_text("int b;")
    assert _run(root, clang, src, obj).returncode == 0
    assert _invocations(root / "invocations.txt") == 1
    assert dep.read_bytes() == expected
    (root / "code.o.d.canon").write_text("broken")
    assert _run(root, clang, src, obj).returncode == 0
    assert _invocations(root / "invocations.txt") == 2


def test_stamp_with_invalid_bytes_recompiles(tmp_path: Path) -> None:
    """A stamp that is not the key, damaged bytes included, is a miss."""
    root, clang, src, _ = _make_tree(tmp_path, "tree")
    obj = root / "code.o"
    assert _run(root, clang, src, obj).returncode == 0
    (root / "code.o.key").write_bytes(b"\xff")
    result = _run(root, clang, src, obj)
    assert result.returncode == 0, result.stderr
    assert _invocations(root / "invocations.txt") == 2
    assert _run(root, clang, src, obj).returncode == 0
    assert _invocations(root / "invocations.txt") == 2  # the rewritten stamp hits again


def test_depfile_with_invalid_bytes_is_restored_without_recompiling(tmp_path: Path) -> None:
    """On a hit the depfile is rewritten from the canon, whatever it holds."""
    root, clang, src, _ = _make_tree(tmp_path, "tree")
    obj = root / "code.o"
    assert _run(root, clang, src, obj).returncode == 0
    depfile = root / "code.o.d"
    expected = depfile.read_bytes()
    depfile.write_bytes(b"\xff")
    result = _run(root, clang, src, obj)
    assert result.returncode == 0, result.stderr
    assert _invocations(root / "invocations.txt") == 1
    assert depfile.read_bytes() == expected


def test_canon_with_invalid_bytes_recompiles_and_is_rewritten(tmp_path: Path) -> None:
    """A damaged canon can neither key nor restore a hit."""
    root, clang, src, _ = _make_tree(tmp_path, "tree")
    obj = root / "code.o"
    assert _run(root, clang, src, obj).returncode == 0
    canon = root / "code.o.d.canon"
    canon.write_bytes(b"\xff")
    result = _run(root, clang, src, obj)
    assert result.returncode == 0, result.stderr
    assert _invocations(root / "invocations.txt") == 2
    assert str(root) not in canon.read_text(encoding="utf-8")  # decodes again, still canonical
    assert _run(root, clang, src, obj).returncode == 0
    assert _invocations(root / "invocations.txt") == 2


def test_compiler_success_without_requested_depfile_is_an_error(tmp_path: Path) -> None:
    root, clang, src, _ = _make_tree(tmp_path, "tree")
    obj = root / "code.o"
    clang.write_text("#!/usr/bin/env python3\n")
    (root / "code.o.d").write_text("stale")
    result = _run(root, clang, src, obj)
    assert result.returncode != 0
    assert "depfile" in result.stderr
    assert not (root / "code.o.key").exists()


def test_included_c_changes_and_header_shadowing(tmp_path: Path) -> None:
    cc = shutil.which("clang")
    if not cc:
        pytest.skip("clang required")
    root, _, src, inc = _make_tree(tmp_path, "tree", body='#include "part.c"\nint f(void){return VALUE;}\n')
    part = inc / "part.c"
    part.write_text("#define VALUE 1\n")
    obj = root / "code.o"
    override = root / "override"
    override.mkdir()

    def build():
        result = _run(root, Path(cc), src, obj, ("-I", str(override)))
        assert result.returncode == 0, result.stderr
        return obj.read_bytes()

    first = build()
    part.write_text("#define VALUE 2\n")
    second = build()
    assert first != second
    (override / "part.c").write_text("#define VALUE 3\n")
    assert second != build()


def test_shared_object_dir_across_roots_of_different_lengths(tmp_path: Path) -> None:
    """What ``--obj-cache-dir`` shares: object, stamp and canon travel to a tree
    whose root has another length. Real clang; the served object must equal a
    plain compile in the receiving tree."""
    cc = shutil.which("clang")
    if not cc:
        pytest.skip("clang required")
    # One shim outside both trees: the compiler identity is the same in each key.
    counting = tmp_path / "count-clang"
    compiles = tmp_path / "compiles.log"
    _counting_clang(counting, compiles, cc)
    body = '#include "cfg.h"\nint answer(void) { return CFG; }\n'
    root_a, _, src_a, _ = _make_tree(tmp_path, "a", body=body)
    root_b, _, src_b, _ = _make_tree(tmp_path, "builder-tree-with-a-long-name", body=body)
    obj_a, obj_b = root_a / "obj" / "code.o", root_b / "obj" / "code.o"
    obj_a.parent.mkdir()
    obj_b.parent.mkdir()
    assert _run(root_a, counting, src_a, obj_a).returncode == 0
    assert _lines(compiles) == 1

    # ninja has consumed the depfile, so only the three shared files arrive.
    _share_object(obj_a, obj_b)
    result = _run(root_b, counting, src_b, obj_b)
    assert result.returncode == 0, result.stderr
    assert _lines(compiles) == 1  # hit: clang never ran in tree B
    depfile = (root_b / "obj" / "code.o.d").read_text(encoding="utf-8")
    assert str(root_b / "include" / "cfg.h") in depfile and str(root_a) not in depfile

    plain = root_b / "obj" / "plain.o"
    subprocess.run(
        [cc, "-isystem", str(root_b / "include"), "-O2", "-c", str(src_b), "-o", str(plain)],
        check=True,
    )
    assert filecmp.cmp(plain, obj_b, shallow=False)  # cmp: with and without the cache


def _share_object(src_obj: Path, dst_obj: Path) -> None:
    """Copy what ``--obj-cache-dir`` shares: the object, its stamp, the canon."""
    for name in (src_obj.name, src_obj.name + ".key", src_obj.name + ".d.canon"):
        shutil.copy2(src_obj.with_name(name), dst_obj.with_name(name))


def test_root_tokens_follow_roles_not_path_lengths(tmp_path: Path) -> None:
    """``@ROOT<i>@`` numbers come from roles: the cwd, then each ``--root`` in
    order. Taken from path lengths, a tree whose cwd is longer than its root
    and one whose cwd is shorter keyed the same inputs differently."""
    cc = shutil.which("clang")
    if not cc:
        pytest.skip("clang required")
    counting = tmp_path / "count-clang"
    compiles = tmp_path / "compiles.log"
    _counting_clang(counting, compiles, cc)
    body = '#include "cfg.h"\nint answer(void) { return CFG; }\n'

    def tree(root: Path, cwd: Path) -> tuple[Path, Path]:
        """Sources under *root*, object under *cwd*. The include dir is a second
        --root nested in the first, which is then given a second time."""
        _, _, src, _ = _make_tree(tmp_path, root.name, body=body)
        obj = cwd / "obj" / "code.o"
        obj.parent.mkdir(parents=True)
        return src, obj

    def build(root: Path, src: Path, obj: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
        # Long enough for clang to give every dependency its own depfile line
        # in every tree, so only the token numbers can tell the keys apart.
        return _run(root, counting, src, obj, cwd=cwd, roots=(root / "include", root))

    cwd_long, cwd_short = tmp_path / ("w" * 120), tmp_path / "w"
    root_a, root_b, root_c = (tmp_path / (c * n) for c, n in (("a", 40), ("b", 100), ("c", 40)))
    src_a, obj_a = tree(root_a, cwd_long)  # cwd longer than the root
    src_b, obj_b = tree(root_b, cwd_short)  # root longer than the cwd
    src_c, obj_c = tree(root_c, root_c / "build")  # cwd nested in the root

    assert build(root_a, src_a, obj_a, cwd_long).returncode == 0
    assert _lines(compiles) == 1

    _share_object(obj_a, obj_b)
    result = build(root_b, src_b, obj_b, cwd_short)
    assert result.returncode == 0, result.stderr
    assert _lines(compiles) == 1  # hit: same roles, same key
    depfile_b = obj_b.with_name("code.o.d")
    restored = depfile_b.read_bytes()
    text = restored.decode("utf-8")
    assert text.startswith(f"{obj_b}:") and str(src_b) in text
    assert str(root_b / "include" / "cfg.h") in text  # the nested --root as well
    assert str(root_a) not in text and str(cwd_long) not in text

    _share_object(obj_a, obj_c)
    result = build(root_c, src_c, obj_c, root_c / "build")
    assert result.returncode == 0, result.stderr
    assert _lines(compiles) == 1
    text = obj_c.with_name("code.o.d").read_text(encoding="utf-8")
    assert text.startswith(f"{obj_c}:") and str(root_c / "include" / "cfg.h") in text

    (root_b / "include" / "cfg.h").write_text("#define CFG 2\n", encoding="utf-8")
    assert build(root_b, src_b, obj_b, cwd_short).returncode == 0
    assert _lines(compiles) == 2
    assert depfile_b.read_bytes() == restored  # what clang writes here was restored


def _lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


def _write_build_ninja(tree: Path, build: Path, obj: Path, cc: Path) -> None:
    """The ``cc_gen`` rule as ``build_dkb_ps5.py`` emits it with an object
    cache, over the chunk sources in ``tree/gen``, plus a link step that
    counts its own runs."""
    q = shlex.quote
    (build / "build.ninja").write_text(
        "\n".join(
            [
                "ninja_required_version = 1.10",
                f"cc = {q(str(cc))}",
                f"cflags = -isystem {q(str(tree / 'gen'))} -O2",
                "",
                "rule cc_gen",
                f"  command = {q(sys.executable)} {q(WRAPPER.as_posix())} --root {q(str(tree))} "
                f"--digest-cache {q(str(obj / '.cc-dir-digests.json'))} "
                "-- $cc $cflags -MD -MF $out.d -c $in -o $out",
                "  restat = 1",
                "  deps = gcc",
                "  depfile = $out.d",
                "  description = CC $in",
                "",
                "rule link",
                f"  command = echo link >> {q(str(build / 'links.log'))} && cat $in > $out",
                "  description = LINK $out",
                "",
                *(
                    f"build {q(str(obj / f'{name}.o'))}: cc_gen {q(str(tree / 'gen' / f'{name}.c'))}"
                    for name in "abc"
                ),
                "build " + q(str(build / "lib.bin")) + ": link "
                + " ".join(q(str(obj / f"{name}.o")) for name in "abc"),
                "",
            ]
        ),
        encoding="utf-8",
    )


def _ninja(build: Path) -> tuple[int, int, int]:
    """One ninja build: (real clang runs, link runs, cc_gen edges ninja ran)."""
    proc = subprocess.run(["ninja", "-C", str(build)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return (
        _lines(build / "compiles.log"),
        _lines(build / "links.log"),
        proc.stdout.count("] CC "),
    )


def test_ninja_restat_and_deps_gcc_with_real_clang(tmp_path: Path) -> None:
    """Under a real ninja and clang, the emitted rule behaves as claimed:
    fresh timestamps plus an unrelated C edit are hits that leave the link
    clean (``restat = 1``), and a header edit recompiles its dependents."""
    ninja, clang = shutil.which("ninja"), shutil.which("clang")
    if not ninja or not clang:
        pytest.skip("ninja and clang required")
    tree = tmp_path / "tree"
    gen = tree / "gen"  # like the real gen dir: chunks and headers share one -I dir
    build = tree / "build"
    obj = build / "obj"
    obj.mkdir(parents=True)
    gen.mkdir()
    (gen / "cfg.h").write_text("#define CFG 1\n", encoding="utf-8")
    bodies = {
        "a": '#include "cfg.h"\nint a(void) { return CFG; }\n',
        "b": '#include "cfg.h"\nint b(void) { return CFG + 1; }\n',
        "c": "int c(void) { return 3; }\n",  # never includes cfg.h
    }
    for name, body in bodies.items():
        (gen / f"{name}.c").write_text(body, encoding="utf-8")
    unused = gen / "unused.c"  # in the -I directory, included by nobody
    unused.write_text("int unused;\n", encoding="utf-8")
    counting = build / "count-clang"  # logs each real compile, then runs clang
    counting.write_text(
        f'#!/bin/sh\necho "$*" >> "{build}/compiles.log"\nexec "{clang}" "$@"\n',
        encoding="utf-8",
    )
    counting.chmod(0o755)
    _write_build_ninja(tree, build, obj, counting)

    assert _ninja(build) == (3, 1, 3)  # cold: every chunk compiles, one link

    # A re-lift gives every chunk a new mtime, so ninja runs the rule for all
    # three; only an unrelated C body differs, so none reaches clang.
    unused.write_text("int unused, unused2;\n", encoding="utf-8")
    for name in bodies:
        (gen / f"{name}.c").touch()
    assert _ninja(build) == (3, 1, 3)  # objects untouched: restat keeps the link clean

    (gen / "cfg.h").write_text("#define CFG 2\n", encoding="utf-8")
    assert _ninja(build) == (5, 2, 2)  # ninja's dep log names a and b only
    assert _ninja(build)[:2] == (5, 2)  # nothing changed: no compile, no link

    # Known limit: the -I directory is keyed as a whole. Once the rule runs for
    # c again, it recompiles although c never included cfg.h.
    for name in bodies:
        (gen / f"{name}.c").touch()
    assert _ninja(build) == (6, 3, 3)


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


def test_canonicalize_respects_path_boundaries() -> None:
    scripts_dir = PROJECT_ROOT / "scripts"
    sys.path.insert(0, str(scripts_dir))
    try:
        import cc_gen_cached
    finally:
        sys.path.remove(str(scripts_dir))

    roots = [Path("/tmp/a")]
    text = "-I/tmp/a/inc -isystem /tmp/a /tmp/ab/inc /tmp/a/code.c: /tmp/ab/other.h /tmp/a"
    out = cc_gen_cached._canonicalize(text, roots)
    assert "-I@ROOT0@/inc" in out
    assert "-isystem @ROOT0@" in out
    assert "/tmp/ab/inc" in out
    assert "/tmp/ab/other.h" in out
    assert out.endswith(" @ROOT0@")


def test_omit_c_ignores_dot_c_substrings_in_header_paths(tmp_path: Path) -> None:
    cc = shutil.which("clang")
    if not cc:
        pytest.skip("clang required")
    root = tmp_path / "tree"
    inc = root / "include" / ".cache"
    inc.mkdir(parents=True)
    (inc / "foo.cfg").write_text("#define VAL 7\n", encoding="utf-8")
    unrelated = root / "include" / "unrelated.c"
    unrelated.write_text("int u(void) { return 1; }\n", encoding="utf-8")
    src = root / "code.c"
    src.write_text('#include ".cache/foo.cfg"\nint f(void) { return VAL; }\n', encoding="utf-8")
    counting = tmp_path / "count-clang"
    compiles = tmp_path / "compiles.log"
    _counting_clang(counting, compiles, cc)
    obj = root / "obj" / "code.o"
    obj.parent.mkdir()
    assert _run(root, counting, src, obj).returncode == 0
    assert _lines(compiles) == 1
    unrelated.write_text("int u(void) { return 2; }\n", encoding="utf-8")
    assert _run(root, counting, src, obj).returncode == 0
    assert _lines(compiles) == 1  # unrelated .c edit stays a hit despite .cache/ and .cfg in depfile
