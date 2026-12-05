# Windows Desktop Builder & Offline WSL2 Release Guide

This guide explains how to package the portable Windows x64 `PS5DkbBuilder` (`.zip` + `.sha256`) for `dkb-ps5-recomp` (Donkey Kong Bananza PS5, `PPSA99200`) from scratch.

All application metadata (`APP_NAME`, `APP_TITLE`, `TITLE_ID`, `__version__`, and `default_sdk_url()`) is loaded directly from `builder/__init__.py` and `builder/bundled_sdk.py`.

---

## Option A — Standard Portable Windows x64 ZIP (can be built on Linux or Windows)

Builds a self-contained portable Windows GUI archive (`PS5DkbBuilder-v<VER>-windows-x64.zip` + `.sha256`) containing CPython 3.14 embeddable, PyQt6, Pillow, a branded `distlib` GUI `.exe`, and the clean `dkb-ps5-recomp` project source (excluding `.git`, `.venv`, `build/`, `out/`, `third_party/ps5-sdk`, game dumps, keys, or Ubuntu rootfs).

1. Install packaging dependencies in a clean Python 3.10+ environment:
   ```bash
   python3 -m venv /tmp/winbuilder-venv
   /tmp/winbuilder-venv/bin/pip install lief==0.17.6 pillow
   ```
2. Run the packager from the repository root:
   ```bash
   /tmp/winbuilder-venv/bin/python scripts/make_windows_builder.py
   ```
3. Outputs:
   - `out/PS5DkbBuilder-v<VER>-windows-x64.zip`
   - `out/PS5DkbBuilder-v<VER>-windows-x64.zip.sha256`

*(Running on Windows also writes full Win32 `VS_VERSION_INFO` metadata into `PS5DkbBuilder.exe`.)*

---

## Option B — Self-Contained Windows Offline ZIP with Private WSL2 + `ps5-kit-v1` (Windows x64 host)

Builds an all-in-one Windows archive that embeds a clean Ubuntu 24.04 WSL2 rootfs (with GCC/G++, `clang-20`/`lld-20`, `ninja-build`, `.NET 10`, `glslang-tools`, `spirv-tools`, `zstd`, `dosfstools`, `file`, `backports_zstd`, `zstandard`, `lz4`, `numpy`, `capstone`, `cryptography`, `Pillow`, and pinned Khronos Vulkan Headers `v1.4.321`) plus the verified open-source `ps5-kit-v1.tar.zst` SDK.

### Step 1 — Prepare the private WSL2 factory image (Windows x64 with WSL2 + Python 3.13+)

```powershell
py scripts/prepare_private_wsl_image.py --out Z:\ps5-wsl-image --work Z:\ps5-wsl-factory
```

- Creates an isolated factory distro `PS5DkbBuilder-Factory-v1` from the official Ubuntu 24.04 WSL image (verified against Ubuntu's `SHA256SUMS`).
- Writes the private image marker `/etc/dkb-builder-image` containing `dkb-builder-image-v2` for `PS5DkbBuilder-v2`.
- Never touches, modifies, or exports personal Ubuntu, Docker, or Podman distributions.
- Exports `wsl-rootfs.tar`, `wsl-rootfs.tar.sha256`, and `wsl-rootfs-packages.txt` into `--out`.

### Step 2 — Package the Windows Offline ZIP

```powershell
python scripts/make_windows_builder.py `
  --rootfs Z:\ps5-wsl-image\wsl-rootfs.tar `
  --rootfs-sha256 Z:\ps5-wsl-image\wsl-rootfs.tar.sha256 `
  --package-manifest Z:\ps5-wsl-image\wsl-rootfs-packages.txt `
  --sdk-archive Z:\downloads\ps5-kit-v1.tar.zst `
  --out Z:\releases\PS5DkbBuilder-v0.3.0-windows-x64-offline.zip
```

*(If `--sdk-archive` is omitted, `make_windows_builder.py` downloads `ps5-kit-v1.tar.zst` from `https://github.com/Cloudiny/dkb-ps5-recomp/releases/download/ps5-kit-v1/ps5-kit-v1.tar.zst`, or from `--sdk-url` / `DKB_PS5_KIT_URL`, and verifies its SHA-256 digest.)*

---

## Redistribution & Release Checklist

- Verify `ps5-kit-v1.tar.zst` matches SHA-256 `57f1c2a98b915eae28435387452bb91979a6b14847ffc9cc42a94903a4596081` and is hosted under `Cloudiny/dkb-ps5-recomp`'s `ps5-kit-v1` release tag.
- Preserve `RUNTIME-NOTICES.txt`, `distlib-LICENSE.txt`, `LICENSE`, `CREDITS.md`, and `wsl-rootfs-packages.txt`.
- Never bundle copyrighted game dumps (`.nsp`, `.xci`, `.nup`), `prod.keys`, `eboot.bin`, `.AppImage`, `.ffpkg`, or generated shaders.
- Upload the `.zip` and `.zip.sha256` to GitHub Releases on `Cloudiny/dkb-ps5-recomp`.
