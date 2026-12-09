# dkb-ps5-recomp — Packaging tests for Windows Builder & private WSL2 offline image.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for scripts/make_windows_builder.py, prepare_private_wsl_image.py, windows_gui.py, and docs."""

from __future__ import annotations

import hashlib
import re
import sys
import zipfile
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def test_windows_runtime_lock_digests() -> None:
    from scripts import make_windows_builder

    lines = [
        line.strip()
        for line in make_windows_builder.LOCK.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(lines) >= 6
    for line in lines:
        digest, url = line.split()
        assert re.fullmatch(r"[0-9a-f]{64}", digest)
        assert url.startswith("https://")


def test_make_windows_builder_metadata_and_version_resource(monkeypatch: pytest.MonkeyPatch) -> None:
    import builder
    from builder import bundled_sdk
    from scripts import make_windows_builder

    assert builder.APP_NAME == "PS5DkbBuilder"
    assert builder.APP_TITLE == "Donkey Kong Bananza PS5"
    assert builder.TITLE_ID == "PPSA99200"
    assert make_windows_builder.DEFAULT_OUTPUT.name == f"PS5DkbBuilder-v{builder.__version__}-windows-x64.zip"

    for key in ("DKB_PS5_KIT_URL", "DKB_PS5_SDK_URL", "PS5_SDK_URL"):
        monkeypatch.delenv(key, raising=False)
    assert bundled_sdk.default_sdk_url() == (
        "https://github.com/Cloudiny/dkb-ps5-recomp/releases/download/ps5-kit-v1/ps5-kit-v1.tar.zst"
    )

    assert make_windows_builder._parse_version_tuple("0.2.1") == (0, 2, 1)
    assert make_windows_builder._parse_version_tuple("0.3.0rc1") == (0, 3, 0)
    blob = make_windows_builder.version_resource(0x0409, {"LegalCopyright": "GPL-3.0-or-later"})
    assert "PS5DkbBuilder".encode("utf-16-le") in blob
    assert "Donkey Kong Bananza PS5".encode("utf-16-le") in blob
    assert "VS_VERSION_INFO".encode("utf-16-le") in blob


@pytest.mark.parametrize(
    "argv",
    [
        ["--rootfs", "/tmp/only-rootfs.tar"],
        ["--rootfs-sha256", "/tmp/only.sha256"],
        ["--package-manifest", "/tmp/only-manifest.txt"],
        ["--rootfs", "/tmp/a.tar", "--rootfs-sha256", "/tmp/a.sha256"],
        ["--rootfs", "/tmp/a.tar", "--package-manifest", "/tmp/m.txt"],
        ["--rootfs-sha256", "/tmp/a.sha256", "--package-manifest", "/tmp/m.txt"],
    ],
)
def test_make_windows_builder_cli_offline_args_all_or_none(argv: list[str]) -> None:
    from scripts import make_windows_builder

    with pytest.raises(SystemExit):
        make_windows_builder.main(argv)


def test_make_windows_builder_build_rejects_partial_offline_args(tmp_path: Path) -> None:
    from scripts import make_windows_builder

    dummy = tmp_path / "dummy"
    dummy.write_bytes(b"x")
    with pytest.raises(ValueError, match="together|checksum|manifest"):
        make_windows_builder.build(tmp_path / "cache", tmp_path / "out.zip", rootfs=dummy)
    with pytest.raises(ValueError, match="together|checksum|manifest"):
        make_windows_builder.build(tmp_path / "cache", tmp_path / "out.zip", package_manifest=dummy)


def test_prepare_private_wsl_image_constants_and_setup() -> None:
    from builder import wsl_backend, wsl_entry
    from scripts import prepare_private_wsl_image

    assert prepare_private_wsl_image.FACTORY == "PS5DkbBuilder-Factory-v1"
    assert prepare_private_wsl_image.WSL_USER == wsl_backend.USER == "dkb"
    assert prepare_private_wsl_image.IMAGE_MARKER == wsl_backend.MARKER == "dkb-builder-image-v2"
    assert prepare_private_wsl_image.MARKER_PATH == str(wsl_entry.IMAGE_MARKER_PATH) == "/etc/dkb-builder-image"

    setup = prepare_private_wsl_image.build_factory_setup()
    for expected in (
        "dkb-builder-factory-v1",
        "dkb-builder-image-v2",
        "/etc/dkb-builder-image",
        "default=dkb",
        "build-essential",
        "dotnet-runtime-10.0",
        "clang-20",
        "lld-20",
        "ninja-build",
        "python3",
        "zstd",
        "dosfstools",
        "file",
        "glslang-tools",
        "spirv-tools",
        "backports_zstd",
        "python3-zstandard",
        "python3-lz4",
        "python3-numpy",
        "python3-capstone",
        "python3-cryptography",
        "python3-pil",
        "v1.4.321",
        "2cd90f9d20df57eac214c148f3aed885372ddcfe",
    ):
        assert expected in setup, f"Missing '{expected}' in factory setup script"


def test_windows_gui_launcher_targets_launch_gui() -> None:
    from scripts import windows_gui

    src = Path(windows_gui.__file__).read_text(encoding="utf-8")
    assert "from builder.gui import launch_gui" in src
    assert "launch_gui()" in src
    assert "from builder.gui import main" not in src
    assert "DKB" in src
    assert "PS5DkbBuilder" in src


def _stage_fake_lock(tmp_path: Path, cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import make_windows_builder

    cache.mkdir(parents=True, exist_ok=True)
    lock_entries = []
    for idx, line in enumerate(make_windows_builder.LOCK.read_text(encoding="utf-8").splitlines()):
        if not line.strip() or line.strip().startswith("#"):
            continue
        _, url = line.split()
        fname = url.rsplit("/", 1)[-1]
        zpath = cache / fname
        with zipfile.ZipFile(zpath, "w") as zf:
            if fname.startswith("distlib-"):
                zf.writestr("distlib/w64.exe", b"MZ-SYNTHETIC-STUB")
                zf.writestr("distlib-0.4.4.dist-info/licenses/LICENSE.txt", b"PSF License\n")
            else:
                zf.writestr(f"stub_{idx}.txt", b"ok\n")
        lock_entries.append((make_windows_builder._file_sha256(zpath), url))

    fake_lock = tmp_path / "windows_runtime.lock"
    fake_lock.write_text("\n".join(f"{d} {u}" for d, u in lock_entries) + "\n", encoding="utf-8")
    monkeypatch.setattr(make_windows_builder, "LOCK", fake_lock)
    monkeypatch.setattr(
        make_windows_builder,
        "brand_launcher",
        lambda stub, _icon, launcher: launcher.write_bytes(stub),
    )


def test_make_windows_builder_synthetic_zip_and_exclusions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from builder import APP_NAME
    from scripts import make_windows_builder

    cache = tmp_path / "cache"
    out_zip = tmp_path / "out" / f"{APP_NAME}-test-windows-x64.zip"
    _stage_fake_lock(tmp_path, cache, monkeypatch)

    result = make_windows_builder.build(cache, out_zip)
    assert result == out_zip
    assert out_zip.is_file()
    sha_file = Path(f"{out_zip}.sha256")
    assert sha_file.is_file()
    expected_sha = make_windows_builder._file_sha256(out_zip)
    assert sha_file.read_text(encoding="ascii").startswith(expected_sha)

    with zipfile.ZipFile(out_zip) as zf:
        names = set(zf.namelist())

    for required in (
        f"{APP_NAME}/{APP_NAME}.exe",
        f"{APP_NAME}/RUNTIME-NOTICES.txt",
        f"{APP_NAME}/distlib-LICENSE.txt",
        f"{APP_NAME}/runtime/python314._pth",
        f"{APP_NAME}/project/builder/__init__.py",
        f"{APP_NAME}/project/scripts/build_dkb_ps5.py",
        f"{APP_NAME}/project/ps5/dkb_platform_ps5.c",
        f"{APP_NAME}/project/tools/ufs2tool/UFS2Tool.dll",
        f"{APP_NAME}/project/third_party/dkb-pc-recomp/recomp/gen.py",
        f"{APP_NAME}/project/docs/ps5_vk_caps.json",
        f"{APP_NAME}/project/requirements.txt",
        f"{APP_NAME}/project/LICENSE",
        f"{APP_NAME}/project/CREDITS.md",
    ):
        assert required in names, f"Missing expected ZIP entry: {required}"

    forbidden_prefixes = (
        f"{APP_NAME}/project/.git/",
        f"{APP_NAME}/project/.venv/",
        f"{APP_NAME}/project/build/",
        f"{APP_NAME}/project/out/",
        f"{APP_NAME}/project/third_party/ps5-sdk/",
    )
    forbidden_exts = (".appimage", ".ffpkg", ".nsp", ".xci", ".nup", ".keys")
    for entry in names:
        assert not entry.startswith(forbidden_prefixes), f"Forbidden directory leaked into ZIP: {entry}"
        low = entry.lower()
        assert not low.endswith(forbidden_exts), f"Forbidden artifact extension leaked into ZIP: {entry}"
        assert Path(low).name != "eboot.bin", f"Forbidden eboot.bin leaked into ZIP: {entry}"


def test_make_windows_builder_offline_bundle_includes_wsl_and_sdk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from builder import APP_NAME, bundled_sdk
    from scripts import make_windows_builder

    cache = tmp_path / "cache"
    out_zip = tmp_path / "out" / f"{APP_NAME}-offline-windows-x64.zip"
    _stage_fake_lock(tmp_path, cache, monkeypatch)

    import io as _io
    import tarfile as _tarfile

    rootfs = tmp_path / "wsl-rootfs.tar"
    with _tarfile.open(rootfs, "w") as tf:
        data = b"dkb-builder-image-v2\n"
        info = _tarfile.TarInfo("etc/dkb-builder-image")
        info.size = len(data)
        tf.addfile(info, _io.BytesIO(data))
    rootfs_sha = tmp_path / "wsl-rootfs.tar.sha256"
    rootfs_sha.write_text(hashlib.sha256(rootfs.read_bytes()).hexdigest() + "\n", encoding="ascii")
    manifest = tmp_path / "wsl-rootfs-packages.txt"
    manifest.write_text("build-essential\nclang-20\n", encoding="utf-8")

    sdk_archive = tmp_path / "ps5-kit-v1.tar.zst"
    sdk_archive.write_bytes(b"synthetic-sdk-zst")
    monkeypatch.setattr(bundled_sdk, "DIGEST", hashlib.sha256(sdk_archive.read_bytes()).hexdigest())

    make_windows_builder.build(
        cache,
        out_zip,
        rootfs=rootfs,
        rootfs_sha256=rootfs_sha,
        package_manifest=manifest,
        sdk_archive=sdk_archive,
    )

    with zipfile.ZipFile(out_zip) as zf:
        names = set(zf.namelist())
    for required in (
        f"{APP_NAME}/project/wsl-rootfs.tar",
        f"{APP_NAME}/project/wsl-rootfs.tar.sha256",
        f"{APP_NAME}/project/wsl-rootfs-packages.txt",
        f"{APP_NAME}/project/{bundled_sdk.ARCHIVE}",
        f"{APP_NAME}/project/docs/windows-offline-release.md",
    ):
        assert required in names, f"Missing offline bundle entry: {required}"

    # Verify checksum mismatch rejection
    rootfs_sha.write_text("0" * 64 + "\n", encoding="ascii")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        make_windows_builder.build(
            cache,
            out_zip,
            rootfs=rootfs,
            rootfs_sha256=rootfs_sha,
            package_manifest=manifest,
            sdk_archive=sdk_archive,
        )


@pytest.mark.parametrize(
    "rel_path",
    [
        ".git/HEAD",
        ".venv/bin/python",
        "build/libdkbrt_ps5.a",
        "out/PPSA99200.ffpkg",
        "PS5DkbBuilder.AppImage",
        "dump.nsp",
        "dump.xci",
        "patch.nup",
        "prod.keys",
        "eboot.bin",
        "third_party/ps5-sdk/kit/kit.json",
    ],
)
def test_assert_project_clean_rejects_forbidden_artifacts(tmp_path: Path, rel_path: str) -> None:
    from scripts import make_windows_builder

    project = tmp_path / "project"
    target = project / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"forbidden")
    with pytest.raises(RuntimeError):
        make_windows_builder.assert_project_clean(project)


def test_docs_windows_offline_release_hygiene() -> None:
    doc = PROJECT_ROOT / "docs" / "windows-offline-release.md"
    assert doc.is_file()
    text = doc.read_text(encoding="utf-8")
    for required in (
        "PS5DkbBuilder",
        "PPSA99200",
        "Cloudiny/dkb-ps5-recomp",
        "PS5DkbBuilder-Factory-v1",
        "scripts/make_windows_builder.py",
        "scripts/prepare_private_wsl_image.py",
    ):
        assert required in text, f"docs/windows-offline-release.md missing '{required}'"
    low = text.lower()
    for forbidden in ("port_config.json", "ps5portbuilder", "gitea", "discord", "telegram", "slack"):
        assert forbidden not in low, f"Forbidden reference '{forbidden}' in docs/windows-offline-release.md"


def test_ensure_staged_headers_uses_kit_bundle_without_host_opus(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #10: WSL2 Windows builds must reuse kit_bundle/ps5-headers without /usr/include/opus."""
    from scripts import build_runtime_ps5, make_windows_builder

    missing_build = tmp_path / "build" / "ps5-headers"
    bundled = tmp_path / "kit_bundle" / "ps5-headers"
    (bundled / "vma").mkdir(parents=True)
    (bundled / "opus").mkdir(parents=True)
    (bundled / "vma" / "vk_mem_alloc.h").write_text("// vma\n", encoding="utf-8")
    (bundled / "zstd.h").write_text("// zstd\n", encoding="utf-8")
    (bundled / "opus" / "opus.h").write_text("// opus\n", encoding="utf-8")

    monkeypatch.setattr(build_runtime_ps5, "STAGED_HEADERS_DIR", missing_build)
    monkeypatch.setattr(build_runtime_ps5, "BUNDLED_HEADERS_DIR", bundled)

    def _forbid_host_stage(*_args, **_kwargs):
        raise AssertionError("stage_ps5_headers should not be called when kit_bundle/ps5-headers exists")

    monkeypatch.setattr(build_runtime_ps5.setup_ps5_headers, "stage_ps5_headers", _forbid_host_stage)

    assert build_runtime_ps5.ensure_staged_headers() == bundled
    # Also verify kit_bundle/ passes assert_project_clean()
    make_windows_builder.assert_project_clean(tmp_path)
