#!/usr/bin/env python3
"""Stage, download (SHA-256 verified), package, and verify third_party/ps5-sdk/."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DEST = PROJECT_ROOT / "third_party" / "ps5-sdk"
DEFAULT_SDK_URL = (
    "https://github.com/Cloudiny/dkb-ps5-recomp/"
    "releases/download/ps5-kit-v1/ps5-kit-v1.tar.zst"
)
DEFAULT_SDK_SHA256 = "57f1c2a98b915eae28435387452bb91979a6b14847ffc9cc42a94903a4596081"

REQUIRED_SDK_FILES: tuple[str, ...] = (
    "tools/bin/clang",
    "tools/bin/ld.lld",
    "tools/bin/llvm-nm",
    "tools/bin/ps5-native-tool",
    "kit/kit.json",
    "kit/lib/libvulkan_radeon.ps5.a",
    "kit/lib/stubs/libSceAgc.so",
    "kit/lib/stubs/libSceAgcDriver.so",
    "kit/link/exported.txt",
    "kit/link/native/ps5-pie.ld",
    "kit/link/native/app-symbols.map",
    "kit/link/radv-platform-local.map",
    "kit/title/sce_module/libc.prx",
    "kit/sdk/target/lib/libps5platform.a",
    "kit/obj/app_crt.o",
)

_TOOL_PROBES: tuple[tuple[str, tuple[str, ...], tuple[int, ...]], ...] = (
    ("clang", ("--version",), (0,)),
    ("ld.lld", ("--version",), (0,)),
    ("llvm-nm", ("--version",), (0,)),
    ("ps5-native-tool", ("--help",), (0, 2)),
)


def resolve_sdk_url(explicit: str | None = None) -> str:
    if explicit and explicit.strip():
        return explicit.strip()
    for env_key in ("DKB_PS5_SDK_URL", "PS5_SDK_URL"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    return DEFAULT_SDK_URL


def resolve_sdk_sha256(explicit: str | None = None) -> str:
    if explicit and explicit.strip():
        return explicit.strip().lower()
    for env_key in ("DKB_PS5_SDK_SHA256", "PS5_SDK_SHA256"):
        val = os.environ.get(env_key, "").strip().lower()
        if val:
            return val
    return DEFAULT_SDK_SHA256


def resolve_sdk_source(sdk_src: Path | None, dest: Path = DEFAULT_DEST) -> Path:
    """Resolve the PS5 SDK source directory from CLI arg, DKB_PS5_SDK_SRC, or *dest*."""
    if sdk_src is not None:
        return sdk_src.expanduser()

    env_src = os.environ.get("DKB_PS5_SDK_SRC", "").strip()
    if env_src:
        return Path(env_src).expanduser()

    if (dest / "kit" / "kit.json").is_file():
        return dest

    raise ValueError(
        "PS5 SDK source not specified. Run `python3 scripts/setup_ps5_sdk.py --download`, "
        "pass --sdk-src, or set DKB_PS5_SDK_SRC."
    )


def verify_ps5_sdk(sdk_root: Path) -> dict[str, str]:
    """Validate required SDK files, kit.json metadata, and executable toolchain binaries."""
    if not sdk_root.exists():
        raise FileNotFoundError(f"PS5 SDK root does not exist: {sdk_root}")

    for rel in REQUIRED_SDK_FILES:
        candidate = sdk_root / rel
        if not candidate.exists():
            raise FileNotFoundError(f"Missing required PS5 SDK file: {candidate}")

    kit_json_path = sdk_root / "kit" / "kit.json"
    try:
        kit_data = json.loads(kit_json_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid kit.json at {kit_json_path}: {exc}") from exc

    if not isinstance(kit_data, dict) or "target_flags" not in kit_data or "link" not in kit_data:
        raise ValueError(f"kit.json at {kit_json_path} must contain 'target_flags' and 'link'")

    tool_outputs: dict[str, str] = {}
    for tool_name, args, allowed_rcs in _TOOL_PROBES:
        tool_path = sdk_root / "tools" / "bin" / tool_name
        proc = subprocess.run(
            [str(tool_path), *args],
            capture_output=True,
            text=True,
            check=False,
        )
        output = "\n".join(part.strip() for part in (proc.stdout, proc.stderr) if part.strip())
        if proc.returncode not in allowed_rcs or not output:
            raise RuntimeError(
                f"PS5 SDK tool {tool_name} failed (rc={proc.returncode}): {output or '<no output>'}"
            )
        tool_outputs[tool_name] = output

    return tool_outputs


def _remove_dest(dest: Path) -> None:
    if dest.is_symlink() or dest.is_file():
        dest.unlink(missing_ok=True)
    elif dest.is_dir():
        shutil.rmtree(dest)


def _strip_upstream_artwork(sdk_root: Path) -> None:
    """Remove any sample title artwork so zero third-party art remains in third_party/ps5-sdk."""
    sce_sys = sdk_root / "kit" / "title" / "sce_sys"
    if not sce_sys.is_dir():
        return
    for pattern in ("*.png", "*.dds"):
        for fp in sce_sys.glob(pattern):
            fp.unlink(missing_ok=True)


def _extract_tar_archive(archive_path: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    if archive_path.suffix == ".zst" or archive_path.name.endswith(".tar.zst"):
        try:
            subprocess.run(["tar", "--zstd", "-xf", str(archive_path), "-C", str(dest_dir)], check=True)
            return
        except (subprocess.CalledProcessError, FileNotFoundError):
            try:
                import compression.zstd as _zstd  # type: ignore[import-not-found]

                raw = _zstd.decompress(archive_path.read_bytes())
                tar_tmp = archive_path.with_suffix("")
                tar_tmp.write_bytes(raw)
                try:
                    with tarfile.open(tar_tmp, "r:") as tf:
                        tf.extractall(dest_dir, filter="tar")
                finally:
                    tar_tmp.unlink(missing_ok=True)
                return
            except ImportError as exc:
                raise RuntimeError("Need `tar --zstd` / `zstd` or Python compression.zstd to unpack .tar.zst") from exc
    with tarfile.open(archive_path, "r:*") as tf:
        tf.extractall(dest_dir, filter="tar")


_GITHUB_RELEASE_URL_RE = re.compile(
    r"^https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/([^/?#]+)"
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(1 << 20):
            h.update(chunk)
    return h.hexdigest().lower()


def download_and_extract_sdk(
    url: str | None = None,
    dest: Path = DEFAULT_DEST,
    *,
    expected_sha256: str | None = None,
    force: bool = False,
) -> tuple[Path, dict[str, str]]:
    """Download, verify SHA-256, extract, and validate the clean open-source PS5 SDK tarball."""
    resolved_url = resolve_sdk_url(url)
    resolved_sha = resolve_sdk_sha256(expected_sha256)

    if (dest / "kit" / "kit.json").is_file() and not force:
        return dest, verify_ps5_sdk(dest)

    with tempfile.TemporaryDirectory(prefix="ps5_sdk_dl_") as td_str:
        td = Path(td_str)
        archive_name = Path(resolved_url.split("?")[0]).name or "ps5-kit-v1.tar.zst"
        archive_path = td / archive_name
        print(f"[sdk] Downloading PS5 SDK from {resolved_url} ...")
        headers = {"User-Agent": "dkb-ps5-recomp-setup/1.0"}
        token = (
            os.environ.get("DKB_PS5_SDK_TOKEN", "").strip()
            or os.environ.get("GH_TOKEN", "").strip()
            or os.environ.get("GITHUB_TOKEN", "").strip()
        )
        if token and not resolved_url.startswith("file://"):
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(resolved_url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=300) as resp, archive_path.open("wb") as out_fp:
                while chunk := resp.read(1 << 20):
                    out_fp.write(chunk)
        except urllib.error.HTTPError as exc:
            gh_match = _GITHUB_RELEASE_URL_RE.match(resolved_url)
            gh_bin = shutil.which("gh")
            if exc.code in (401, 403, 404) and gh_match and gh_bin:
                repo, tag, asset_name = gh_match.groups()
                print(f"[sdk] Direct URL returned HTTP {exc.code}; retrying via `gh release download` ({repo} @ {tag})...")
                subprocess.run(
                    [
                        gh_bin,
                        "release",
                        "download",
                        tag,
                        "--repo",
                        repo,
                        "--pattern",
                        asset_name,
                        "--dir",
                        str(td),
                        "--clobber",
                    ],
                    check=True,
                )
                downloaded = td / asset_name
                if downloaded != archive_path:
                    downloaded.replace(archive_path)
            else:
                raise
        actual_sha = _sha256_file(archive_path)
        if resolved_sha and actual_sha != resolved_sha:
            raise RuntimeError(
                f"PS5 SDK SHA-256 mismatch for {archive_name}: got {actual_sha}, expected {resolved_sha}"
            )
        print(f"[sdk] Verified SHA-256: {actual_sha}")

        stage_dir = td / "extract"
        _extract_tar_archive(archive_path, stage_dir)
        _strip_upstream_artwork(stage_dir)
        info = verify_ps5_sdk(stage_dir)

        if dest.exists() or dest.is_symlink():
            _remove_dest(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(stage_dir), str(dest))
        return dest, info


def package_sdk_archive(sdk_root: Path, out_tar: Path) -> tuple[Path, str]:
    """Create a clean, artwork-free redistributable `.tar.zst` archive + `.sha256` from *sdk_root*."""
    resolved = sdk_root.expanduser().resolve()
    verify_ps5_sdk(resolved)
    out_tar = out_tar.expanduser().resolve()
    out_tar.parent.mkdir(parents=True, exist_ok=True)
    if out_tar.exists():
        out_tar.unlink()
    dirs = [d for d in ("kit", "tools", "ref") if (resolved / d).exists()]
    subprocess.run(
        [
            "tar",
            "--zstd",
            "--exclude=kit/title/sce_sys/*.png",
            "--exclude=kit/title/sce_sys/*.dds",
            "--exclude=*.pyc",
            "--exclude=__pycache__",
            "-cf",
            str(out_tar),
            "-C",
            str(resolved),
            *dirs,
        ],
        check=True,
    )
    sha = hashlib.sha256(out_tar.read_bytes()).hexdigest().lower()
    Path(f"{out_tar}.sha256").write_text(f"{sha}  {out_tar.name}\n", encoding="utf-8")
    return out_tar, sha


def _stage_and_verify(
    src: Path,
    dest: Path = DEFAULT_DEST,
    mode: str = "symlink",
    force: bool = False,
) -> tuple[Path, dict[str, str]]:
    """Stage the PS5 SDK at *dest* via symlink or copy and return *(dest, tool_outputs)*."""
    if mode not in ("symlink", "copy"):
        raise ValueError(f"Unsupported staging mode: {mode!r} (expected 'symlink' or 'copy')")

    if not src.is_dir():
        raise FileNotFoundError(f"PS5 SDK source directory not found: {src}")

    src_info = verify_ps5_sdk(src)

    already_exists = dest.exists() or dest.is_symlink()
    if already_exists:
        if force:
            _remove_dest(dest)
        elif src.resolve() == dest.resolve() and not dest.is_symlink():
            return dest, src_info
        elif mode == "symlink" and dest.is_symlink() and dest.resolve() == src.resolve():
            return dest, src_info
        elif mode == "copy" and not dest.is_symlink() and (dest / "kit" / "kit.json").is_file():
            return dest, verify_ps5_sdk(dest)
        else:
            raise FileExistsError(
                f"PS5 SDK destination already exists at {dest}; pass --force to replace"
            )

    dest.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        if mode == "symlink":
            dest.symlink_to(src.resolve(), target_is_directory=True)
            created = True
            info = verify_ps5_sdk(dest)
        else:
            shutil.copytree(src, dest, symlinks=True)
            created = True
            info = verify_ps5_sdk(dest)
    except Exception:
        if created:
            _remove_dest(dest)
        raise

    return dest, info


def stage_ps5_sdk(
    src: Path,
    dest: Path = DEFAULT_DEST,
    mode: str = "symlink",
    force: bool = False,
) -> Path:
    """Stage the PS5 SDK at *dest* via symlink or copy, then verify its contents."""
    staged, _ = _stage_and_verify(src, dest=dest, mode=mode, force=force)
    return staged


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Stage, download, package, or verify PS5 SDK under third_party/ps5-sdk/."
    )
    parser.add_argument("--sdk-src", type=Path, default=None, help="Local PS5 SDK root (or DKB_PS5_SDK_SRC).")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST, help=f"Destination (default: {DEFAULT_DEST}).")
    parser.add_argument("--download", action="store_true", help="Download and SHA-256 verify ps5-kit tarball automatically.")
    parser.add_argument("--url", type=str, default=None, help="Override SDK tarball URL (or DKB_PS5_SDK_URL).")
    parser.add_argument("--sha256", type=str, default=None, help="Override expected SDK SHA-256.")
    parser.add_argument("--package-out", type=Path, default=None, help="Package a clean artwork-free .tar.zst SDK tarball.")
    parser.add_argument("--copy", action="store_true", help="Copy SDK instead of symlinking.")
    parser.add_argument("--force", action="store_true", help="Replace existing SDK at --dest.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.package_out is not None:
        src = resolve_sdk_source(args.sdk_src, args.dest)
        tar_path, sha = package_sdk_archive(src, args.package_out)
        print(f"[ok] Packaged clean PS5 SDK: {tar_path} (sha256={sha})")
        return 0

    if args.download:
        staged, info = download_and_extract_sdk(
            url=args.url,
            dest=args.dest,
            expected_sha256=args.sha256,
            force=args.force,
        )
    else:
        src = resolve_sdk_source(args.sdk_src, args.dest)
        mode = "copy" if args.copy else "symlink"
        staged, info = _stage_and_verify(src, dest=args.dest, mode=mode, force=args.force)

    for tool_name, output in info.items():
        lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
        summary = lines[1] if len(lines) > 1 and lines[0].rstrip(":") == "usage" else lines[0]
        print(f"  {tool_name}: {summary}")
    print(f"[ok] PS5 SDK ready at {staged}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
