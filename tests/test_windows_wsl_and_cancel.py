# dkb-ps5-recomp — Unit tests for Windows WSL2 backend, cancellation, progress, bundled SDK, and ffpkg symlink guard.
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# ---------------------------------------------------------------------------
# 1. CancelRequest & BuildCancelled
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["keep", "discard"])
def test_cancel_request_atomic_bind_and_finish(tmp_path: Path, mode: str) -> None:
    from builder.build_cancel import CANCELLED_PREFIX, BuildCancelled, CancelRequest

    assert CANCELLED_PREFIX == "PS5_BUILD_CANCELLED "
    assert issubclass(BuildCancelled, Exception)

    req = CancelRequest()
    marker = tmp_path / "cancel.flag"
    assert not req.requested()
    assert req.request(mode)
    assert not req.request("keep")
    req.bind(marker)
    assert marker.read_text(encoding="ascii") == mode
    assert req.requested()
    assert not req.finish_build()
    req.unbind()


def test_cancel_request_bind_before_request_and_finish_window(tmp_path: Path) -> None:
    from builder.build_cancel import CancelRequest

    req = CancelRequest()
    marker = tmp_path / "cancel.flag"
    req.bind(marker)
    assert not marker.exists()
    assert req.request("discard")
    assert marker.read_text(encoding="ascii") == "discard"

    req2 = CancelRequest()
    with pytest.raises(ValueError, match="Invalid cancellation mode"):
        req2.request("abort")
    assert req2.finish_build()
    assert not req2.request("discard")


# ---------------------------------------------------------------------------
# 2. progress_detail (zero Qt dependencies, total=0 indeterminate)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "message, expected",
    [
        ("[detail] 5/10 Extracting", (5, 10, "Extracting")),
        ("[detail] 123/0 Discovering functions", (0, 0, "Discovering functions")),
        ("[cc] 50/1041 (54s elapsed)", (50, 1041, "Cross-compilation: [cc] 50/1041 (54s elapsed)")),
        ("C generated: 12/40 chunks", (12, 40, "C code generation: C generated: 12/40 chunks")),
        ("[shaders] 23,134/23,144 processed", (23134, 23144, "Shader translation: [shaders] 23,134/23,144 processed")),
        ("[3/7] Compiling shaders", (0, 0, "Stage 3/7: Compiling shaders")),
        ("Writing cylinder groups... 75%", (75, 100, "FFPKG: Writing cylinder groups... 75%")),
        ("Adding files to image... 100%", (100, 100, "FFPKG: Adding files to image... 100%")),
        ("[ar] Archiving libdkbrt_ps5.a", (0, 0, "Archiving compiled objects")),
        ("[ffpkg] Verifying UFS2 filesystem integrity", (0, 0, "Verifying UFS2 filesystem integrity")),
        ("[pack] Packed 100 shaders", (0, 0, "Shader pack complete; preparing next operation")),
        ("ordinary log line", None),
    ],
)
def test_detail_from_message_formats_and_indeterminate(message: str, expected: tuple[int, int, str] | None) -> None:
    from builder.progress_detail import detail_from_message

    assert detail_from_message(message) == expected


def test_make_nup_progress_throttling_and_zero_qt() -> None:
    from builder import build_cancel, progress_detail

    # Verify neither module imports PyQt6 directly
    assert "PyQt6" not in Path(build_cancel.__file__).read_text(encoding="utf-8")
    assert "PyQt6" not in Path(progress_detail.__file__).read_text(encoding="utf-8")

    msgs: list[str] = []
    times = iter([0.0, 0.0, 0.1, 1.2, 1.3])
    cb = progress_detail.make_nup_progress(msgs.append, clock=lambda: next(times))
    cb(0, 100)
    cb(10, 100)
    cb(80, 100)
    cb(100, 100)
    assert [progress_detail.detail_from_message(s)[:2] for s in msgs] == [(0, 100), (80, 100), (100, 100)]
    assert "[detail] 100/100 NUP extraction & verification:" in msgs[-1]


# ---------------------------------------------------------------------------
# 3. bundled_sdk resolution & Cloudiny/dkb-ps5-recomp ps5-kit-v1 URL
# ---------------------------------------------------------------------------


def _make_fake_sdk_dir(root: Path) -> Path:
    (root / "kit").mkdir(parents=True, exist_ok=True)
    (root / "tools" / "bin").mkdir(parents=True, exist_ok=True)
    (root / "kit" / "kit.json").write_text('{"target_flags": [], "link": {}}', encoding="utf-8")
    (root / "tools" / "bin" / "clang").write_bytes(b"\x7fELF")
    return root


def test_bundled_sdk_default_url_and_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    from builder import bundled_sdk

    for key in ("DKB_PS5_KIT_URL", "DKB_PS5_SDK_URL", "PS5_SDK_URL"):
        monkeypatch.delenv(key, raising=False)

    assert bundled_sdk.DIGEST == "57f1c2a98b915eae28435387452bb91979a6b14847ffc9cc42a94903a4596081"
    assert (
        bundled_sdk.default_sdk_url()
        == "https://github.com/Cloudiny/dkb-ps5-recomp/releases/download/ps5-kit-v1/ps5-kit-v1.tar.zst"
    )

    monkeypatch.setenv("DKB_PS5_KIT_URL", "https://example.invalid/ps5-kit-v1.tar.zst")
    assert bundled_sdk.default_sdk_url() == "https://example.invalid/ps5-kit-v1.tar.zst"


def test_bundled_sdk_resolves_env_appimage_windows_and_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from builder import bundled_sdk

    for key in ("DKB_PS5_SDK_SRC", "DKB_APPIMAGE_ROOT", "PS5_KIT_DIR"):
        monkeypatch.delenv(key, raising=False)

    empty_root = tmp_path / "empty_project"
    empty_root.mkdir()
    assert bundled_sdk.installed_sdk(project_root=empty_root) is None

    # 1. Windows offline bundle directory (<project>/ps5-sdk or <project>/third_party/ps5-sdk)
    win_root = tmp_path / "win_bundle" / "project"
    win_sdk = _make_fake_sdk_dir(win_root.parent / "ps5-sdk")
    win_root.mkdir(parents=True)
    assert bundled_sdk.installed_sdk(project_root=win_root) == win_sdk

    # 2. PS5_KIT_DIR env var
    kit_dir = _make_fake_sdk_dir(tmp_path / "kit_env")
    monkeypatch.setenv("PS5_KIT_DIR", str(kit_dir))
    assert bundled_sdk.installed_sdk(project_root=empty_root) == kit_dir

    # 3. DKB_APPIMAGE_ROOT env var takes precedence over PS5_KIT_DIR
    app_root = tmp_path / "appimage_share"
    app_sdk = _make_fake_sdk_dir(app_root / "third_party" / "ps5-sdk")
    monkeypatch.setenv("DKB_APPIMAGE_ROOT", str(app_root))
    assert bundled_sdk.installed_sdk(project_root=empty_root) == app_sdk

    # 4. DKB_PS5_SDK_SRC takes highest precedence
    src_sdk = _make_fake_sdk_dir(tmp_path / "explicit_sdk")
    monkeypatch.setenv("DKB_PS5_SDK_SRC", str(src_sdk))
    assert bundled_sdk.installed_sdk(project_root=empty_root) == src_sdk


def test_bundled_sdk_extracts_verified_archive_and_rejects_bad_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from builder import bundled_sdk

    for key in ("DKB_PS5_SDK_SRC", "DKB_APPIMAGE_ROOT", "PS5_KIT_DIR"):
        monkeypatch.delenv(key, raising=False)

    proj = tmp_path / "proj"
    proj.mkdir()
    archive = proj / bundled_sdk.ARCHIVE
    payload = b"synthetic-zstd-payload"
    archive.write_bytes(payload)

    # Bad checksum raises ValueError
    with pytest.raises(ValueError, match="checksum failed"):
        bundled_sdk.installed_sdk(project_root=proj)

    # Matching checksum extracts to cache
    good_digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(bundled_sdk, "DIGEST", good_digest)
    cache_home = tmp_path / "xdg_cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache_home))

    extracted_calls: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs):
        extracted_calls.append(list(cmd))
        dest_dir = Path(cmd[cmd.index("-C") + 1])
        _make_fake_sdk_dir(dest_dir)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(bundled_sdk.subprocess, "run", _fake_run)
    res = bundled_sdk.installed_sdk(project_root=proj)
    assert res == cache_home / "dkb-builder" / good_digest
    assert (res / "kit" / "kit.json").is_file()
    assert extracted_calls and extracted_calls[0][:4] == ["tar", "-x", "--zstd", "-f"]


# ---------------------------------------------------------------------------
# 4. wsl_backend: foreign UNC rejection, shell=False argv, JSON-over-stdin
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-le", "utf-16-be"])
def test_wsl_diagnostic_encoding(encoding: str) -> None:
    from builder.wsl_backend import decode_wsl

    value = "The distribution failed to start. Error code: 6, failure step: 2"
    assert decode_wsl(value.encode(encoding)) == value


@pytest.mark.parametrize(
    "foreign_path",
    [
        r"\\wsl$\Ubuntu\home\user\game",
        r"\\wsl.localhost\Debian\tmp\sdk",
        r"//wsl$/Ubuntu-22.04/home/user/out",
        r"//wsl.localhost/Arch/data/cache",
        r"\\WSL$\Kali\tmp\x",
    ],
)
def test_wsl_backend_rejects_foreign_wsl_unc_paths(foreign_path: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from builder import wsl_backend

    # Ensure wsl.exe is never invoked when a foreign path is passed
    monkeypatch.setattr(
        wsl_backend,
        "ensure_private_distro",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("wsl must not be invoked")),
    )
    with pytest.raises(ValueError, match="foreign WSL distribution"):
        wsl_backend.validate_host_path(foreign_path)

    with pytest.raises(ValueError, match="foreign WSL distribution"):
        wsl_backend.run_full_build(
            game_dir=foreign_path,
            title_dir=r"C:\out\PPSA99200",
            shader_cache_dir=r"C:\out\shader-cache",
        )


def test_wsl_backend_allows_private_distro_unc_and_uses_shell_false_json_stdin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from builder import wsl_backend

    assert wsl_backend.DISTRO == "PS5DkbBuilder-v2"
    wsl_backend.validate_host_path(r"\\wsl$\PS5DkbBuilder-v2\home\dkb\sdk")

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
    monkeypatch.delenv("DKB_WSL_HOME", raising=False)
    assert wsl_backend._storage() == tmp_path / "LocalAppData" / "PS5DkbBuilder" / "wsl"

    monkeypatch.setattr(wsl_backend, "ensure_private_distro", lambda _p=None: wsl_backend.DISTRO)

    popen_calls: list[dict] = []

    class _FakeProc:
        def __init__(self, cmd, **kwargs):
            self.stdin = io.BytesIO()
            self._written = b""
            orig_close = self.stdin.close

            def _capture_close():
                self._written = self.stdin.getvalue()
                orig_close()

            self.stdin.close = _capture_close
            out_lines = [
                (wsl_backend.PROGRESS + json.dumps([42, "[cc] 10/20 test.c"]) + "\n").encode("utf-8"),
                (wsl_backend.RESULT + json.dumps(r"C:\out\PPSA99200.ffpkg") + "\n").encode("utf-8"),
            ]
            self.stdout = io.BytesIO(b"".join(out_lines))
            popen_calls.append({"cmd": cmd, "kwargs": kwargs, "proc": self})

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def wait(self):
            return 0

    monkeypatch.setattr(wsl_backend.subprocess, "Popen", _FakeProc)

    progress_events: list[tuple[int, str]] = []
    res = wsl_backend.run_full_build(
        game_dir=r"C:\Games\DKB",
        title_dir=r"C:\Out\PPSA99200",
        shader_cache_dir=r"C:\Out\shader-cache",
        progress_cb=lambda pct, msg: progress_events.append((pct, msg)),
    )
    assert res == Path(r"C:\Out\PPSA99200.ffpkg") or res == Path(r"C:\out\PPSA99200.ffpkg")
    assert len(popen_calls) == 1
    call = popen_calls[0]
    assert isinstance(call["cmd"], list)
    assert call["cmd"][0] == "wsl.exe"
    assert "--distribution" in call["cmd"] and wsl_backend.DISTRO in call["cmd"]
    assert call["kwargs"].get("shell") is False
    # Host paths must NOT be interpolated in argv; they travel via JSON on stdin
    assert r"C:\Games\DKB" not in " ".join(call["cmd"])
    sent_payload = json.loads(call["proc"]._written.decode("utf-8"))
    assert sent_payload["game_dir"] == r"C:\Games\DKB"
    assert sent_payload["title_dir"] == r"C:\Out\PPSA99200"
    assert progress_events == [(42, "[cc] 10/20 test.c")]


def test_wsl_backend_raises_build_cancelled_when_worker_reports_cancel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from builder import wsl_backend
    from builder.build_cancel import CANCELLED_PREFIX, BuildCancelled, CancelRequest

    monkeypatch.setattr(wsl_backend, "ensure_private_distro", lambda _p=None: wsl_backend.DISTRO)

    class _FakeCancelledProc:
        def __init__(self, cmd, **kwargs):
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(
                (CANCELLED_PREFIX + json.dumps("Build cancelled cleanly.") + "\n").encode("utf-8")
            )

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def wait(self):
            return 0

    monkeypatch.setattr(wsl_backend.subprocess, "Popen", _FakeCancelledProc)

    req = CancelRequest()
    with pytest.raises(BuildCancelled, match="Build cancelled cleanly"):
        wsl_backend.run_full_build(
            game_dir=r"C:\Games\DKB",
            title_dir=r"C:\Out\PPSA99200",
            shader_cache_dir=r"C:\Out\shader-cache",
            cancel_request=req,
        )


# ---------------------------------------------------------------------------
# 5. wsl_entry: path conversion & dkb-ps5-recomp pipeline wiring
# ---------------------------------------------------------------------------


def test_wsl_entry_convert_rejects_foreign_unc_and_wires_dkb_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from builder import cli, ffpkg, game_source, wsl_entry

    monkeypatch.setenv("WSL_DISTRO_NAME", "PS5DkbBuilder-v2")
    with pytest.raises(ValueError, match="active WSL distribution"):
        wsl_entry.convert("-u", r"\\wsl$\Ubuntu\home\user\file")
    assert wsl_entry.convert("-u", r"\\wsl$\PS5DkbBuilder-v2\home\dkb\file") == "/home/dkb/file"

    fake_marker = tmp_path / "dkb-builder-image"
    fake_marker.write_text("dkb-builder-image-v2\n", encoding="ascii")
    monkeypatch.setattr(wsl_entry, "IMAGE_MARKER_PATH", fake_marker)
    monkeypatch.setattr(wsl_entry.platform, "release", lambda: "5.15.153.1-microsoft-standard-WSL2")
    monkeypatch.setattr(wsl_entry.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(wsl_entry.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    monkeypatch.setattr(
        wsl_entry,
        "convert",
        lambda direction, p: str(p) if direction == "-u" else f"W:{p}",
    )
    monkeypatch.setattr(wsl_entry, "verify_ps5_sdk", lambda _sdk: {"clang": "23.1.6"})
    monkeypatch.setattr(
        wsl_entry.subprocess,
        "check_output",
        lambda cmd, **_kw: "Microsoft.NETCore.App 10.0.0 [/usr/share/dotnet]\n",
    )

    fake_sdk = _make_fake_sdk_dir(tmp_path / "ps5-sdk")
    fake_game = tmp_path / "game"
    fake_game.mkdir()
    title_dir = tmp_path / "out" / "PPSA99200-vulkan"
    shader_dir = tmp_path / "out" / "shader-cache"

    called: dict[str, object] = {}
    monkeypatch.setattr(cli, "collect_readiness", lambda: {"sdk_ok": True})
    assert wsl_entry.dispatch("check", {"sdk_dir": str(fake_sdk)}) == {"sdk_ok": True}

    def _fake_resolve_game_source(src, **kwargs):
        called["resolve_game_source"] = Path(src)
        return fake_game

    def _fake_run_build_pipeline(**kwargs):
        called["run_build_pipeline"] = kwargs
        eboot = Path(kwargs["title_dir"]) / "eboot.bin"
        eboot.parent.mkdir(parents=True, exist_ok=True)
        eboot.write_bytes(b"EBOOT")
        return eboot

    def _fake_build_ffpkg(tdir, **kwargs):
        called["build_ffpkg"] = {"title_dir": Path(tdir), **kwargs}
        out_p = Path(tdir).parent / "PPSA99200.ffpkg"
        out_p.write_bytes(b"FFPKG")
        return out_p

    monkeypatch.setattr(game_source, "resolve_game_source", _fake_resolve_game_source)
    monkeypatch.setattr(cli, "run_build_pipeline", _fake_run_build_pipeline)
    monkeypatch.setattr(ffpkg, "build_ffpkg", _fake_build_ffpkg)

    res = wsl_entry.dispatch(
        "build",
        {
            "sdk_dir": str(fake_sdk),
            "game_dir": str(fake_game),
            "title_dir": str(title_dir),
            "shader_cache_dir": str(shader_dir),
            "pack_ffpkg": True,
        },
    )
    assert res == f"W:{title_dir.parent / 'PPSA99200.ffpkg'}"
    assert called["resolve_game_source"] == fake_game
    assert called["run_build_pipeline"]["title_dir"] == title_dir
    assert called["build_ffpkg"]["title_dir"] == title_dir

    called.clear()
    res_ffpkg = wsl_entry.dispatch(
        "ffpkg",
        {
            "sdk_dir": str(fake_sdk),
            "game_dir": str(fake_game),
            "title_dir": str(title_dir),
            "shader_cache_dir": str(shader_dir),
        },
    )
    assert res_ffpkg == f"W:{title_dir.parent / 'PPSA99200.ffpkg'}"
    assert called["build_ffpkg"]["title_dir"] == title_dir


# ---------------------------------------------------------------------------
# 6. wsl_supervisor: .build-session.json cleanup, pre-existing .ffpkg, stop_group
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "linux", reason="Linux process-group supervisor")
def test_wsl_supervisor_discard_unlinks_session_and_protects_preexisting_ffpkg(tmp_path: Path) -> None:
    from builder.wsl_supervisor import MARKER, cleanup, prepare_workspace

    assert MARKER == ".build-session.json"

    title = tmp_path / "PPSA99200"
    shader = tmp_path / "shader-cache"
    package = tmp_path / "PPSA99200.ffpkg"
    package.write_bytes(b"completed package")
    personal = tmp_path / "personal.txt"
    personal.write_text("leave me alone", encoding="utf-8")

    # Pre-existing eboot.bin must NOT be claimed as builder-owned
    (title / "sce_sys").mkdir(parents=True)
    pre_eboot = title / "eboot.bin"
    pre_eboot.write_bytes(b"preexisting eboot")

    workspace = prepare_workspace(title, shader)
    assert (tmp_path / ".build-session.json").is_file()

    # Simulate partial artifacts created during the cancelled build
    (tmp_path / "_work").mkdir()
    (tmp_path / "_work" / "partial.o").write_text("obj", encoding="utf-8")
    (tmp_path / ".PPSA99200_ffpkg_stage_abc").mkdir()
    (tmp_path / ".PPSA99200_ffpkg_stage_abc" / "tmp").write_text("x", encoding="utf-8")
    shader.mkdir()
    (shader / "shader-cache.pack").write_text("partial", encoding="utf-8")
    (title / "dkb.ini").write_text("partial ini", encoding="utf-8")

    assert cleanup(workspace, shader, "discard") == []
    # .build-session.json must be unlinked so FTP Upload Only is never locked out
    assert not (tmp_path / ".build-session.json").exists()
    # Pre-existing completed .ffpkg, personal files, and pre-existing eboot.bin remain untouched
    assert package.read_bytes() == b"completed package"
    assert personal.read_text(encoding="utf-8") == "leave me alone"
    assert pre_eboot.read_bytes() == b"preexisting eboot"
    # Builder-owned partial artifacts were cleaned up
    assert not (tmp_path / "_work").exists()
    assert not (tmp_path / ".PPSA99200_ffpkg_stage_abc").exists()
    assert not shader.exists()
    assert not (title / "dkb.ini").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux process-group supervisor")
def test_wsl_supervisor_stop_group_kills_process_group_before_cleanup(tmp_path: Path) -> None:
    from builder.wsl_supervisor import stop_group

    # Launch a background child in its own session that spawns a grandchild sleep
    proc = subprocess.Popen(
        [sys.executable, "-c", "import subprocess, time; subprocess.Popen(['sleep', '30']); time.sleep(30)"],
        start_new_session=True,
    )
    stop_group(proc, grace=0.5)
    assert proc.poll() is not None


@pytest.mark.skipif(sys.platform != "linux", reason="Linux process-group supervisor")
def test_wsl_supervisor_supervise_cancel_discard_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from builder.build_cancel import CANCELLED_PREFIX
    from builder.wsl_supervisor import supervise

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    out_root = tmp_path / "out"
    out_root.mkdir()
    title = out_root / "PPSA99200-vulkan"
    shader = out_root / "shader-cache"
    pre_ffpkg = out_root / "PPSA99200.ffpkg"
    pre_ffpkg.write_bytes(b"KEEP_ME")
    cancel_file = tmp_path / "cancel"

    child_script = (
        "import pathlib, sys, time; "
        f"p = pathlib.Path({str(cancel_file)!r}); "
        f"w = pathlib.Path({str(out_root / '_work')!r}); w.mkdir(exist_ok=True); "
        "(w / 'obj.o').write_text('tmp'); "
        "p.write_text('discard'); "
        "time.sleep(30)"
    )
    rc = supervise(
        {"title_dir": str(title), "shader_cache_dir": str(shader)},
        cancel_file,
        child_command=[sys.executable, "-c", child_script],
        convert=lambda p: Path(p),
    )
    assert rc == 0
    assert CANCELLED_PREFIX in capsys.readouterr().out
    assert not (out_root / ".build-session.json").exists()
    assert not (out_root / "_work").exists()
    assert pre_ffpkg.read_bytes() == b"KEEP_ME"


# ---------------------------------------------------------------------------
# 7. ffpkg._link_or_copy_tree dangling symlink guard
# ---------------------------------------------------------------------------


def test_ffpkg_rejects_broken_symlink(tmp_path: Path) -> None:
    from builder.ffpkg import _link_or_copy_tree

    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    (src / "broken.bin").symlink_to(tmp_path / "does_not_exist.bin")
    with pytest.raises(FileNotFoundError, match="Unresolvable symbolic link"):
        _link_or_copy_tree(src, dst)


# ---------------------------------------------------------------------------
# 8. Zero foreign port names in newly created files
# ---------------------------------------------------------------------------


def test_no_foreign_port_names_in_new_windows_wsl_files() -> None:
    forbidden = (
        "orbi" + "tals",
        "PPSA" + "99201",
        "ent_" + "table",
        "Switch" + "Recomp",
        "HWA" + "oI",
        "Eo" + "W",
        "To" + "tK",
    )
    targets = [
        PROJECT_ROOT / "builder" / "build_cancel.py",
        PROJECT_ROOT / "builder" / "progress_detail.py",
        PROJECT_ROOT / "builder" / "bundled_sdk.py",
        PROJECT_ROOT / "builder" / "wsl_backend.py",
        PROJECT_ROOT / "builder" / "wsl_entry.py",
        PROJECT_ROOT / "builder" / "wsl_supervisor.py",
        PROJECT_ROOT / "tests" / "test_windows_wsl_and_cancel.py",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        low = text.lower()
        for tok in forbidden:
            assert tok.lower() not in low, f"Forbidden foreign token '{tok}' found in {path}"
