# dkb-ps5-recomp — Bilingual ES/EN PyQt6 GUI (Universal 3-Page PS5 Builder, Obsidian & Banana-Gold Crystal theme).
# SPDX-License-Identifier: GPL-3.0-or-later
"""Desktop GUI (PS5DkbBuilderWindow) for building and safely deploying PPSA99200."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from builder import PROJECT_ROOT, TITLE_ID, __version__, wsl_backend
from builder.artwork import ArtworkOptions, generate_dkb_artwork
from builder.bc7_dds import generate_ps5_home_dds
from builder.bug_report import (
    create_bug_report_bundle,
    open_folder_in_file_manager,
    open_url_in_browser,
)
from builder.build_cancel import BuildCancelled, CancelRequest
from builder.bundled_sdk import ARCHIVE as SDK_ARCHIVE, _looks_like_sdk, resolve_bundled_sdk
from builder.cli import (
    collect_readiness,
    default_cli_prompts_dir,
    default_shaders_dir,
    default_title_dir,
    format_check_report,
    resolve_upstream_root,
    run_build_pipeline,
)
from builder.ffpkg import build_ffpkg
from builder.ftp_deploy import (
    STORAGE_LABELS,
    InstalledTitleInfo,
    deploy_ffpkg,
    deploy_full_title,
    deploy_title_update,
    detect_installed_title,
    discover_ps5_storages,
    normalize_storage_root,
    prompts_dir_name_for_layout,
    storage_paths,
)
from builder.game_source import resolve_game_source
from builder.progress_detail import detail_from_message
from builder.save_manager import (
    export_saves_from_ps5,
    import_saves_to_ps5,
    list_remote_save_profiles,
)

APP_NAME = "PS5DkbBuilder"
APP_TITLE = "Donkey Kong Bananza"
DATA_SLUG = "dkb-ps5"
INI_NAME = "dkb.ini"
PORT_SLUG = "dkb"
TARGET_NAME = "dkb458752"

# Decrypted-only extensions allowed in the Builder GUI (no .xci/.nsp, no prod.keys)
DECRYPTED_FILE_FILTER = "Decrypted Game (*.nup *.nx *.zip *.7z *.tar *.tar.gz *.tgz *.tar.xz)"
FORBIDDEN_ENCRYPTED_EXTS = (".xci", ".nsp")

# Obsidian & Banana-Gold Crystal desktop palette (Donkey Kong Bananza PS5)
THEME_QSS = """
QMainWindow, QDialog {
    background-color: #0d0b14;
    color: #f7f1e3;
    font-family: "Inter", "Noto Sans", "Segoe UI", sans-serif;
    font-size: 13px;
}
QWidget#Sidebar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #110e1b, stop:1 #090710);
    border-right: 1px solid #352b4a;
}
QFrame#BrandHeader { background: transparent; }
QLabel#BrandTitle {
    color: #ffd43b;
    font-family: "Cinzel", "Georgia", "DejaVu Serif", serif;
    font-size: 17px;
    font-weight: 800;
    letter-spacing: 1.1px;
}
QLabel#BrandSub {
    color: #ffb703;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.7px;
}
QFrame#LangPill {
    background-color: #171324;
    border: 1px solid #3c3154;
    border-radius: 8px;
}
QPushButton#LangBtn {
    background: transparent;
    color: #c2b8d6;
    border: none;
    border-radius: 6px;
    padding: 6px 10px;
    font-weight: 700;
    font-size: 12px;
}
QPushButton#LangBtn[active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #ffb703, stop:1 #ffd43b);
    color: #0d0b14;
}
QPushButton#NavCard {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    text-align: left;
    padding: 11px 12px;
    color: #c2b8d6;
    font-weight: 600;
}
QPushButton#NavCard:hover {
    background-color: #1c172b;
    border: 1px solid #483a66;
    color: #f7f1e3;
}
QPushButton#NavCard[active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2d2117, stop:1 #1a1426);
    border: 1px solid #ffb703;
    border-left: 3px solid #ffd43b;
    color: #ffd43b;
}
QFrame#StatusCard {
    background-color: #171324;
    border: 1px solid #3c3154;
    border-radius: 10px;
}
QLabel#Eyebrow {
    color: #ff7b29;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1.1px;
    text-transform: uppercase;
}
QLabel#PageTitle {
    color: #ffd43b;
    font-family: "Cinzel", "Georgia", "DejaVu Serif", serif;
    font-size: 22px;
    font-weight: 800;
}
QLabel#PageDesc {
    color: #c8bfd9;
    font-size: 12px;
}
QFrame#Card {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #171324, stop:1 #110e1b);
    border: 1px solid #3c3154;
    border-radius: 12px;
}
QFrame#ModalFrame {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1c162b, stop:1 #0d0b14);
    border: 2px solid #ffb703;
    border-radius: 14px;
}
QLabel#CardTitle {
    color: #ffd43b;
    font-size: 15px;
    font-weight: 700;
}
QLabel#CardHint {
    color: #bfb5d1;
    font-size: 12px;
}
QLabel#FieldLabel {
    color: #f7f1e3;
    font-size: 12px;
    font-weight: 600;
}
QLineEdit, QComboBox, QSpinBox {
    background-color: #090710;
    color: #f7f1e3;
    border: 1px solid #443860;
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: #ffb703;
    selection-color: #0d0b14;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #ffd43b;
}
QComboBox::drop-down { border: none; width: 24px; }
QComboBox QAbstractItemView {
    background-color: #171324;
    color: #f7f1e3;
    border: 1px solid #ffb703;
    selection-background-color: #2d2117;
    selection-color: #ffd43b;
}
QCheckBox {
    color: #f7f1e3;
    spacing: 8px;
    font-weight: 500;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 4px;
    border: 1px solid #59497a;
    background-color: #090710;
}
QCheckBox::indicator:checked {
    background-color: #ffb703;
    border: 1px solid #ffd43b;
}
QPushButton {
    background-color: #211b33;
    color: #f7f1e3;
    border: 1px solid #483a66;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 700;
}
QPushButton:hover {
    background-color: #2e2445;
    border-color: #ffb703;
    color: #ffd43b;
}
QPushButton:disabled {
    color: #6b627d;
    background-color: #13101d;
    border-color: #262036;
}
QPushButton#PrimaryBtn {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffb703, stop:0.55 #e88a00, stop:1 #c75a00);
    border: 1px solid #ffd43b;
    color: #0d0b14;
    font-weight: 800;
    padding: 9px 18px;
}
QPushButton#PrimaryBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffd43b, stop:0.55 #ffb703, stop:1 #ff7b29);
    border: 1px solid #fff3bf;
    color: #0d0b14;
}
QPushButton#PrimaryBtn:disabled {
    color: #6b627d;
    background: #1a1526;
    border-color: #2e2640;
}
QProgressBar#BuildProgress {
    background-color: #090710;
    border: 1px solid #3c3154;
    border-radius: 8px;
    color: #ffd43b;
    text-align: center;
    font-weight: 700;
    font-size: 11.5px;
    min-height: 22px;
    max-height: 22px;
}
QProgressBar#BuildProgress::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #ff7b29, stop:0.55 #ffb703, stop:1 #ffd43b);
    border-radius: 7px;
}
QPlainTextEdit#LogBox {
    background-color: #08060d;
    color: #efe7d6;
    border: 1px solid #352b4a;
    border-radius: 10px;
    font-family: "JetBrains Mono", "Fira Code", "DejaVu Sans Mono", monospace;
    font-size: 11.5px;
    padding: 8px;
}
QPlainTextEdit#TreeBox {
    background-color: #08060d;
    color: #f7f1e3;
    border: 1px solid #3c3154;
    border-radius: 10px;
    font-family: "JetBrains Mono", "Fira Code", "DejaVu Sans Mono", monospace;
    font-size: 11.5px;
    padding: 10px;
}
QScrollArea, QScrollArea > QWidget > QWidget, QWidget#PageBody {
    border: none;
    background-color: #0d0b14;
}
QScrollBar:vertical {
    background: #0d0b14;
    width: 10px;
    margin: 2px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #3c3154;
    min-height: 28px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover { background: #ffd43b; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
"""

DKB_STYLESHEET = THEME_QSS
PORT_STYLESHEET = THEME_QSS

UI_STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "window_title": f"{APP_TITLE} — {APP_NAME} ({TITLE_ID} · v{__version__})",
        "brand_title": "DKB PS5",
        "brand_sub": f"{TITLE_ID} · v{__version__}",
        "nav_1_title": "1. Build & Shaders",
        "nav_1_sub": "Decrypted dump & shaders",
        "nav_2_title": "2. PS5 Layout & Art",
        "nav_2_sub": "Folder tree, cover & logo",
        "nav_3_title": "3. Deploy to PS5",
        "nav_3_sub": "Storage & save-safe FTP",
        "status_ready": "Ready to build",
        "btn_connect_sidebar": "Connect to PS5",
        "btn_connected_sidebar": "Connected",
        "btn_reconnect_page": "Reconnect",
        # Modal
        "modal_title": "Connect to your PS5",
        "modal_eyebrow": "PLAYSTATION 5 · FTPSRV",
        "modal_heading": "Connect to your PS5",
        "modal_desc": "Start ftpsrv on your PS5 to detect M.2 NVMe, Internal SSD, or USB storage and deploy directly.",
        "ip_label": "PS5 Local IP",
        "port_label": "FTP Port",
        "storage_detected_label": "Storage detected — choose where to install game and saves:",
        "btn_offline": "Continue Offline",
        "btn_connect_now": "Connect Now",
        "btn_use_storage": "Use selected storage",
        "modal_connecting": "Connecting to PS5 ftpsrv...",
        "modal_connected": "PS5 connected ({n} storage drive(s) detected).",
        "modal_failed": "Connection failed: {err}",
        # Page 1: Build & Shaders
        "p1_eyebrow": "NATIVE RECOMPILATION · PLAYSTATION 5",
        "p1_title": "Build & Offline Shader Pack",
        "p1_desc": (
            "Builds signed eboot.bin (Zen 2 + RADV NAVI21 Vulkan + FSR 3.1), DualSense button prompts, "
            "and offline shader-cache.pack for Donkey Kong Bananza from your decrypted dump."
        ),
        "card_src_title": "Game Source (Decrypted Only)",
        "card_src_hint": "Pick your extracted exefs + romfs folder OR decrypted .nup / .nx / archive (no .xci/.nsp or prod.keys).",
        "lbl_game_input": "Decrypted Game (extracted folder / .nup / .nx / archive)",
        "ph_game_input": "Select extracted Donkey Kong Bananza folder (exefs/ + romfs/) or decrypted .nup / archive",
        "btn_browse_file": "Archive...",
        "btn_browse_folder": "Folder...",
        "lbl_sdk": "PS5 Homebrew SDK (ps5-kit)",
        "ph_sdk": "Auto-detected (~/ps5-kit or bundled) — or click Browse...",
        "sdk_bundled": "[Bundled]",
        "sdk_ready": "[Ready]",
        "sdk_invalid": "[Missing kit.json / clang]",
        "lbl_output_dir": "Output Bundle Folder (eboot.bin + shader-cache.pack + .ffpkg)",
        "btn_browse": "Browse...",
        "card_preset_title": "PS5 Presets, FrameGen & All-in-One .ffpkg",
        "card_preset_hint": "Recommended: 1080p or 1440p @ 60/120 Hz, optional AMD FSR 3.1 2x FrameGen, + ShadowMountPlus .ffpkg.",
        "lbl_res": "Resolution",
        "lbl_fps": "Refresh Rate (Hz)",
        "lbl_fg": "Frame Generation",
        "fg_off": "Off",
        "fg_fsr3": "2x (AMD FSR 3.1)",
        "lbl_layout": "Prompt Layout",
        "prompt_western": "PS5 Standard (✕ Confirm / ○ Cancel)",
        "prompt_nintendo": "Nintendo Layout (○ Confirm / ✕ Cancel)",
        "chk_pretranslate": "Include offline shader-cache.pack (pre-translated SPIR-V shaders)",
        "chk_prompts": "Include PlayStation DualSense button prompts (Font/Font*.bfarc.zs)",
        "chk_ffpkg": f"Package as All-in-One UFS2 .ffpkg for ShadowMountPlus ({TITLE_ID}.ffpkg — Recommended)",
        # Page 2: Layout & Art
        "p2_eyebrow": "VISUAL IDENTITY & FOLDER LAYOUT",
        "p2_title": "PS5 Layout & Cover Art",
        "p2_desc": "Add your own Cover image (and optional Logo) — automatically cropped and converted to exact PS5 specs (512x512 icon0.png + 4K BC7 pic0/pic1.dds).",
        "card_art_title": "Custom PS5 Cover Art (Clean Cover-First + Optional Logo)",
        "card_art_hint": "Auto-sized to exact PS5 dimensions (512x512 icon0.png + 3840x2160 BC7_UNORM pic0.dds/pic1.dds; zero bundled/foreign artwork). Logo overlay is opt-in so it never clashes over cover art.",
        "lbl_cover_url": "Cover / Icon URL (optional PNG/JPG)",
        "btn_fetch_url": "Fetch Image",
        "lbl_cover_file": "Local Cover Image (required — PNG/JPG auto-fitted to icon0.png & 4K BC7 pic0/pic1.dds)",
        "lbl_logo_file": "Local Logo Overlay (optional — transparent PNG; only applied when enabled below)",
        "chk_logo_icon": "Overlay logo on 512x512 icon0.png",
        "chk_logo_pic0": "Overlay logo on 4K pic0.dds background",
        "btn_apply_art": "Apply PS5 Artwork",
        "btn_push_art_ps5": "Send Cover/Art Update to PS5",
        "card_tree_title": "Exact PS5 Folder Structure",
        "card_tree_hint": "Target layout for the selected PS5 storage drive (per-user saves isolated in saves/user_<uid>/).",
        # Page 3: Deploy
        "p3_eyebrow": "SAFE DEPLOYMENT · FTPSRV",
        "p3_title": "Deploy to PS5 (FTP)",
        "p3_desc": "Only writes inside {title_root} and {data_root}. Never touches other titles or saves/user_<uid>/.",
        "card_conn_title": "Console Connection & Storage",
        "card_conn_hint": "Start ftpsrv on your PS5, connect, and choose M.2 NVMe (/mnt/ext1 recommended), Internal SSD, or USB.",
        "lbl_storage": "PS5 Storage Target",
        "btn_connect_page": "Connect to PS5",
        "chk_dry_run": "Dry Run (no network)",
        "chk_force": "Force re-upload (ignore SIZE)",
        "deploy_auto_note": (
            f"Safe deploy uploads {TITLE_ID}.ffpkg (when .ffpkg is checked) or the loose PS5 bundle + {INI_NAME} + "
            "DualSense prompts + shader-cache.pack (skipping unchanged files by SIZE). Per-user saves in saves/user_<uid>/ are strictly protected."
        ),
        "card_update_title": f"Auto-Detect Installed Game ({TITLE_ID}) & Fast Update",
        "card_update_hint": f"Detects if {TITLE_ID} already exists on your PS5 and sends only updated eboot.bin / 4K artwork / param.json (mirroring /user/appmeta/{TITLE_ID}) without re-uploading RomFS.",
        "btn_detect_game": f"Detect {TITLE_ID} on PS5",
        "lbl_detect_none": f"{TITLE_ID} not detected on PS5 yet (connect ftpsrv and click Detect).",
        "lbl_detect_found": f"Installed {TITLE_ID} detected at {{path}} (eboot: {{size}}) — ready for fast update!",
        "chk_upd_eboot": "Update eboot.bin",
        "chk_upd_art": f"Update Cover/Art (icon0.png, 4K pic0/pic1.dds, param.json + appmeta/{TITLE_ID})",
        "chk_upd_ini": f"Update {INI_NAME}",
        "btn_push_update": "Send Update Only to PS5",
        "card_saves_title": "Save Game Manager (Import / Export · Per-User PS5)",
        "card_saves_hint": "Export or import Switch/PC-compatible saves under {data_root}/saves/user_<uid>/. Always close the game on PS5 before importing (an automatic local .zip backup is created first).",
        "btn_refresh_saves": "Scan Profiles",
        "btn_export_save": "Export Save (.zip)",
        "btn_import_save_zip": "Import Save (.zip)",
        "btn_import_save_dir": "Import Save Folder (JKSV / Ryujinx)",
        "saves_confirm_import": "Close the game on your PS5 before importing saves to prevent corruption.\nAn automatic local backup .zip of your current PS5 save will be created first.\n\nContinue?",
        "card_bug_title": "Report Issue & Extract PS5 Logs (GitHub)",
        "card_bug_hint": "Pulls PS5 runtime logs via FTP (100% read-only, saves excluded), sanitizes local IP/usernames, bundles a diagnostic .zip + optional screenshots, and opens a pre-filled GitHub Issue.",
        "lbl_bug_title": "Issue Title",
        "ph_bug_title": "e.g. Black screen after intro cutscene in Chapter 1",
        "lbl_bug_desc": "Description / Steps to Reproduce",
        "ph_bug_desc": "Describe what happened, what resolution/mode (.ffpkg or loose) you used, and how to reproduce it...",
        "btn_bug_add_imgs": "Attach Screenshots...",
        "btn_bug_clear_imgs": "Clear",
        "lbl_bug_no_imgs": "No screenshots attached (optional)",
        "lbl_bug_imgs_count": "{n} screenshot(s) attached",
        "btn_bug_zip_only": "Extract Logs (.zip)",
        "btn_bug_open_gh": "Extract Logs & Open GitHub Issue",
        "bug_done_msg": "Diagnostic bundle created:\n{zip_path}\n\nPS5 logs collected: {logs} · Screenshots: {imgs}\n\nDrag & drop the .zip (and screenshots) into the GitHub Issue box to attach them.",
        # Bottom bar
        "btn_verify": "Verify Kit",
        "btn_ftp_only": "FTP Upload Only",
        "btn_cancel": "Cancel",
        "btn_cancelling": "Cancelling...",
        "btn_build": "Build PS5",
        "btn_build_deploy": "Build + Deploy to PS5",
        "log_ready": f"[{DATA_SLUG}] {APP_NAME} v{__version__} ready ({TITLE_ID}). Select your decrypted game folder or connect your PS5.",
        "log_cancelling": "[cancel] Cancellation requested; waiting for active step to stop...",
        "log_cancelled": "[cancel] {msg}",
        "log_wsl_verify": "[WSL2] Checking private PS5DkbBuilder-v2 environment...",
        "err_no_game": "Select a decrypted game folder (exefs/ + romfs/) or decrypted .nup / archive first.",
        "err_decrypted_only": (
            "Encrypted .xci / .nsp files and prod.keys are not accepted in the GUI. "
            "Provide a decrypted extracted folder (exefs/ + romfs/) or decrypted .nup / archive."
        ),
        "err_no_ip": "Enter your PS5 Local IP first (or enable Dry Run).",
        "err_no_art": "Select a cover image (or fetch one from URL) first.",
        "err_need_cover_logo": "A Cover image is required before building. Select it in tab '2. PS5 Layout & Art' (Logo overlay is optional).",
        "close_while_busy": "[warn] A build or FTP upload is still running; wait for it to finish before closing.",
        "missing_pyqt6": (
            "PyQt6 is not installed. Install it (e.g. `pip install PyQt6`) to launch the GUI, "
            "or use `python3 -m builder.cli --help`."
        ),
    },
    "es": {
        "window_title": f"{APP_TITLE} — {APP_NAME} ({TITLE_ID} · v{__version__})",
        "brand_title": "DKB PS5",
        "brand_sub": f"{TITLE_ID} · v{__version__}",
        "nav_1_title": "1. Build y Shaders",
        "nav_1_sub": "Carpeta desencriptada y shaders",
        "nav_2_title": "2. Layout y Arte PS5",
        "nav_2_sub": "Estructura y portada / logo",
        "nav_3_title": "3. Deploy a PS5",
        "nav_3_sub": "Selector de disco y FTP seguro",
        "status_ready": "Listo para compilar",
        "btn_connect_sidebar": "Conectar a PS5",
        "btn_connected_sidebar": "Conectado",
        "btn_reconnect_page": "Reconectar",
        # Modal
        "modal_title": "Conectar a tu PS5",
        "modal_eyebrow": "PLAYSTATION 5 · FTPSRV",
        "modal_heading": "Conectar a tu PS5",
        "modal_desc": "Inicia ftpsrv en tu PS5 para detectar M.2 NVMe, SSD Interno o USB e instalar directamente.",
        "ip_label": "IP Local de PS5",
        "port_label": "Puerto FTP",
        "storage_detected_label": "Almacenamiento detectado — elige dónde instalar juego y partidas:",
        "btn_offline": "Seguir sin conexión",
        "btn_connect_now": "Conectar ahora",
        "btn_use_storage": "Usar disco seleccionado",
        "modal_connecting": "Conectando con ftpsrv en PS5...",
        "modal_connected": "PS5 conectado ({n} unidad(es) detectada(s)).",
        "modal_failed": "Error al conectar: {err}",
        # Page 1: Build & Shaders
        "p1_eyebrow": "RECOMPILACIÓN NATIVA · PLAYSTATION 5",
        "p1_title": "Compilar y Empaquetar Shaders",
        "p1_desc": (
            "Genera eboot.bin firmado (Zen 2 + RADV NAVI21 Vulkan + FSR 3.1), prompts DualSense "
            "y shader-cache.pack offline para Donkey Kong Bananza desde tu volcado desencriptado."
        ),
        "card_src_title": "Origen del Juego (Solo Desencriptado)",
        "card_src_hint": "Elige tu carpeta ya extraída (exefs + romfs) O archivo .nup / .nx / comprimido desencriptado (sin .xci/.nsp ni prod.keys).",
        "lbl_game_input": "Juego desencriptado (carpeta extraída / .nup / .nx / comprimido)",
        "ph_game_input": "Selecciona carpeta Donkey Kong Bananza (exefs/ + romfs/) o .nup / archivo desencriptado",
        "btn_browse_file": "Archivo...",
        "btn_browse_folder": "Carpeta...",
        "lbl_sdk": "SDK Homebrew PS5 (ps5-kit)",
        "ph_sdk": "Autodetectado (~/ps5-kit o incluido) — o pulsa Explorar...",
        "sdk_bundled": "[Bundled]",
        "sdk_ready": "[Listo]",
        "sdk_invalid": "[Falta kit.json / clang]",
        "lbl_output_dir": "Carpeta de Salida (eboot.bin + shader-cache.pack + .ffpkg)",
        "btn_browse": "Explorar...",
        "card_preset_title": "Ajustes PS5, FrameGen y .ffpkg Todo-en-Uno",
        "card_preset_hint": "Recomendado: 1080p o 1440p @ 60/120 Hz, AMD FSR 3.1 2x opcional, + .ffpkg ShadowMountPlus.",
        "lbl_res": "Resolución",
        "lbl_fps": "Frecuencia (Hz)",
        "lbl_fg": "Frame Generation",
        "fg_off": "Desactivado",
        "fg_fsr3": "2x (AMD FSR 3.1)",
        "lbl_layout": "Disposición de Botones",
        "prompt_western": "Estándar PS5 (✕ Confirmar / ○ Cancelar)",
        "prompt_nintendo": "Estilo Nintendo (○ Confirmar / ✕ Cancelar)",
        "chk_pretranslate": "Incluir shader-cache.pack offline (shaders SPIR-V precompilados)",
        "chk_prompts": "Incluir prompts DualSense de PlayStation (Font/Font*.bfarc.zs)",
        "chk_ffpkg": f"Empaquetar como .ffpkg UFS2 Todo-en-Uno para ShadowMountPlus ({TITLE_ID}.ffpkg — Recomendado)",
        # Page 2: Layout & Art
        "p2_eyebrow": "IDENTIDAD VISUAL Y ESTRUCTURA",
        "p2_title": "Layout PS5 y Arte de Portada",
        "p2_desc": "Agrega tu propia Portada (y Logo opcional) — se recortan y convierten automáticamente a medidas exactas de PS5 (icon0.png 512x512 + pic0/pic1.dds 4K BC7).",
        "card_art_title": "Arte Personalizado PS5 (Portada Limpia + Logo Opcional)",
        "card_art_hint": "Ajuste automático a medidas exactas de PS5 (icon0.png 512x512 + pic0/pic1.dds 4K BC7_UNORM; cero arte incluido/ajeno). Encimar el logo es opcional para no tapar la portada.",
        "lbl_cover_url": "URL de Portada / Ícono (PNG/JPG opcional)",
        "btn_fetch_url": "Descargar",
        "lbl_cover_file": "Portada Local (obligatoria — PNG/JPG autoajustada a icon0.png y 4K BC7 pic0/pic1.dds)",
        "lbl_logo_file": "Logo Local (opcional — PNG transparente; solo se aplica si activas las casillas)",
        "chk_logo_icon": "Encimar logo en icon0.png (512x512)",
        "chk_logo_pic0": "Encimar logo en fondo 4K pic0.dds",
        "btn_apply_art": "Aplicar Arte PS5",
        "btn_push_art_ps5": "Enviar Portada/Arte al PS5",
        "card_tree_title": "Estructura Exacta de Carpetas en PS5",
        "card_tree_hint": "Distribución en el disco PS5 elegido (partidas aisladas por usuario en saves/user_<uid>/).",
        # Page 3: Deploy
        "p3_eyebrow": "DESPLIEGUE SEGURO · FTPSRV",
        "p3_title": "Desplegar en PS5 (FTP)",
        "p3_desc": "Solo escribe dentro de {title_root} y {data_root}. Nunca toca otros títulos ni saves/user_<uid>/.",
        "card_conn_title": "Conexión con Consola y Almacenamiento",
        "card_conn_hint": "Inicia ftpsrv en tu PS5, conecta y elige M.2 NVMe (/mnt/ext1 recomendado), SSD Interno o USB.",
        "lbl_storage": "Disco Destino PS5",
        "btn_connect_page": "Conectar a PS5",
        "chk_dry_run": "Simulación (sin red)",
        "chk_force": "Forzar re-subida (ignorar SIZE)",
        "deploy_auto_note": (
            f"El despliegue seguro sube {TITLE_ID}.ffpkg (si .ffpkg está activo) o el paquete PS5 + {INI_NAME} + "
            "prompts DualSense + shader-cache.pack (omitiendo archivos iguales por SIZE). Las partidas en saves/user_<uid>/ están protegidas."
        ),
        "card_update_title": f"Autodetectar Juego Instalado ({TITLE_ID}) y Actualización Rápida",
        "card_update_hint": f"Detecta si {TITLE_ID} ya existe en tu PS5 y envía solo los cambios de eboot.bin / arte 4K / param.json (sincronizando /user/appmeta/{TITLE_ID}) sin resubir el RomFS.",
        "btn_detect_game": f"Detectar {TITLE_ID} en PS5",
        "lbl_detect_none": f"{TITLE_ID} aún no detectado en el PS5 (conecta ftpsrv y presiona Detectar).",
        "lbl_detect_found": f"{TITLE_ID} instalado detectado en {{path}} (eboot: {{size}}) — ¡listo para actualizar!",
        "chk_upd_eboot": "Actualizar eboot.bin",
        "chk_upd_art": f"Actualizar Portada/Arte (icon0.png, 4K pic0/pic1.dds, param.json + appmeta/{TITLE_ID})",
        "chk_upd_ini": f"Actualizar {INI_NAME}",
        "btn_push_update": "Enviar Solo Actualización al PS5",
        "card_saves_title": "Gestor de Partidas / Save Games (Importar / Exportar por Usuario)",
        "card_saves_hint": "Exporta o importa partidas compatibles con Switch/PC en {data_root}/saves/user_<uid>/. Cierra siempre el juego en tu PS5 antes de importar (se crea un respaldo local .zip automático antes de sobrescribir).",
        "btn_refresh_saves": "Detectar Perfiles",
        "btn_export_save": "Exportar Save (.zip)",
        "btn_import_save_zip": "Importar Save (.zip)",
        "btn_import_save_dir": "Importar Carpeta (JKSV / Ryujinx)",
        "saves_confirm_import": "Cierra el juego en tu PS5 antes de importar partidas para evitar corrupción.\nSe creará un respaldo local .zip automático de tu partida actual antes de sobrescribir.\n\n¿Continuar?",
        "card_bug_title": "Reportar Problema y Extraer Logs de PS5 (GitHub)",
        "card_bug_hint": "Extrae los logs de tu PS5 por FTP (100% solo lectura, sin partidas), limpia tu IP local y usuario, genera un .zip de diagnóstico + capturas opcionales y abre un GitHub Issue pre-llenado.",
        "lbl_bug_title": "Título del Problema",
        "ph_bug_title": "ej. Pantalla negra después de la cinemática del Capítulo 1",
        "lbl_bug_desc": "Descripción / Pasos para Reproducir",
        "ph_bug_desc": "Describe qué ocurrió, qué resolución/modo (.ffpkg o archivos sueltos) usaste y cómo reproducirlo...",
        "btn_bug_add_imgs": "Adjuntar Capturas...",
        "btn_bug_clear_imgs": "Limpiar",
        "lbl_bug_no_imgs": "Sin capturas adjuntas (opcional)",
        "lbl_bug_imgs_count": "{n} captura(s) adjunta(s)",
        "btn_bug_zip_only": "Solo Extraer Logs (.zip)",
        "btn_bug_open_gh": "Extraer Logs y Abrir Issue en GitHub",
        "bug_done_msg": "Paquete de diagnóstico creado:\n{zip_path}\n\nLogs de PS5 extraídos: {logs} · Capturas: {imgs}\n\nArrastra el .zip (y las capturas) a la caja del Issue en GitHub para adjuntarlos.",
        # Bottom bar
        "btn_verify": "Verificar Kit",
        "btn_ftp_only": "Solo Subir FTP",
        "btn_cancel": "Cancelar",
        "btn_cancelling": "Cancelando...",
        "btn_build": "Compilar PS5",
        "btn_build_deploy": "Compilar + Subir a PS5",
        "log_ready": f"[{DATA_SLUG}] {APP_NAME} v{__version__} listo ({TITLE_ID}). Elige tu carpeta desencriptada o conecta tu PS5.",
        "log_cancelling": "[cancel] Cancelación solicitada; esperando a que termine el paso actual...",
        "log_cancelled": "[cancel] {msg}",
        "log_wsl_verify": "[WSL2] Verificando entorno privado PS5DkbBuilder-v2...",
        "err_no_game": "Selecciona primero una carpeta desencriptada (exefs/ + romfs/) o archivo .nup / comprimido desencriptado.",
        "err_decrypted_only": (
            "No se permiten archivos encriptados (.xci / .nsp) ni prod.keys en la GUI. "
            "Usa una carpeta desencriptada (exefs/ + romfs/) o archivo .nup / comprimido desencriptado."
        ),
        "err_no_ip": "Ingresa primero la IP local de tu PS5 (o activa Simulación).",
        "err_no_art": "Selecciona primero una imagen de portada (o descárgala desde URL).",
        "err_need_cover_logo": "Se requiere una imagen de Portada antes de compilar. Selecciónala en '2. Layout y Arte PS5' (el Logo es opcional).",
        "close_while_busy": "[warn] Todavía hay una compilación o subida FTP en curso; espera a que termine antes de cerrar.",
        "missing_pyqt6": (
            "PyQt6 no está instalado. Instálalo (p. ej. `pip install PyQt6`) para abrir la GUI, "
            "o usa `python3 -m builder.cli --help`."
        ),
    },
}


def validate_decrypted_input(path_text: str) -> str | None:
    """Return error key ('err_no_game' or 'err_decrypted_only') if invalid, else None."""
    txt = path_text.strip()
    if not txt:
        return "err_no_game"
    p = Path(txt).expanduser()
    if p.suffix.lower() in FORBIDDEN_ENCRYPTED_EXTS:
        return "err_decrypted_only"
    if not p.exists():
        return "err_no_game"
    return None


def _prefs_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / APP_NAME / "prefs.json"


def _load_saved_lang(default: str = "en") -> str:
    try:
        data = json.loads(_prefs_path().read_text(encoding="utf-8"))
        val = str(data.get("lang", "")).strip().lower()
        if val in UI_STRINGS:
            return val
    except Exception:
        pass
    return default


def _save_lang(lang: str) -> None:
    if lang not in UI_STRINGS:
        return
    try:
        p = _prefs_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, Any] = {}
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        data["lang"] = lang
        p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass


def _should_show_modal_by_default(show_connect_modal: bool | None) -> bool:
    if show_connect_modal is not None:
        return show_connect_modal
    if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
        return False
    if os.environ.get("DKB_GUI_NO_MODAL", "").strip() == "1":
        return False
    return True


def _build_qt_classes() -> tuple[type[Any], type[Any]]:
    from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal  # noqa: PLC0415
    from PyQt6.QtGui import (  # noqa: PLC0415
        QCloseEvent,
        QColor,
        QDesktopServices,
        QIcon,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
    )
    from PyQt6.QtWidgets import (  # noqa: PLC0415
        QCheckBox,
        QComboBox,
        QDialog,
        QFileDialog,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPlainTextEdit,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QSpinBox,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )

    class BananasCrestWidget(QWidget):
        """Obsidian & Banana-Gold Crystal 3-banana crest emblem for DKB PS5."""

        def __init__(self, parent: QWidget | None = None) -> None:
            super().__init__(parent)
            self.setFixedSize(48, 48)

        def paintEvent(self, event: Any) -> None:  # noqa: N802
            del event
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

            # Obsidian crystal medallion backdrop
            painter.setPen(QPen(QColor("#ffb703"), 2.0))
            painter.setBrush(QColor("#141020"))
            painter.drawEllipse(QRectF(2.0, 2.0, 44.0, 44.0))
            painter.setPen(QPen(QColor("#ff7b29"), 1.1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(5.5, 5.5, 37.0, 37.0))

            def draw_banana(
                p0: QPointF,
                ctrl: QPointF,
                p1: QPointF,
                thickness: float,
                bright: bool,
            ) -> None:
                mid = QPointF(
                    0.25 * p0.x() + 0.5 * ctrl.x() + 0.25 * p1.x(),
                    0.25 * p0.y() + 0.5 * ctrl.y() + 0.25 * p1.y(),
                )
                tx = p1.x() - p0.x()
                ty = p1.y() - p0.y()
                length = max(1.0, (tx * tx + ty * ty) ** 0.5)
                nx, ny = -ty / length, tx / length
                if ny < 0:
                    nx, ny = -nx, -ny
                outer_ctrl = QPointF(ctrl.x() + nx * thickness, ctrl.y() + ny * thickness)
                inner_ctrl = QPointF(mid.x() - nx * thickness * 0.18, mid.y() - ny * thickness * 0.18)

                body = QPainterPath()
                body.moveTo(p0)
                body.quadTo(outer_ctrl, p1)
                body.quadTo(inner_ctrl, p0)
                body.closeSubpath()

                grad = QLinearGradient(p0, p1)
                grad.setColorAt(0.0, QColor("#ff7b29"))
                grad.setColorAt(0.45, QColor("#ffd43b" if bright else "#ffb703"))
                grad.setColorAt(1.0, QColor("#f59f00"))

                painter.setPen(
                    QPen(
                        QColor("#1e120a"),
                        1.7,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                )
                painter.setBrush(grad)
                painter.drawPath(body)

                sheen = QPainterPath()
                sheen.moveTo(QPointF(p0.x() + (p1.x() - p0.x()) * 0.22, p0.y() + (p1.y() - p0.y()) * 0.22))
                sheen.quadTo(
                    QPointF(outer_ctrl.x() * 0.72 + mid.x() * 0.28, outer_ctrl.y() * 0.72 + mid.y() * 0.28),
                    QPointF(p0.x() + (p1.x() - p0.x()) * 0.80, p0.y() + (p1.y() - p0.y()) * 0.80),
                )
                painter.setPen(QPen(QColor(255, 248, 200, 175), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(sheen)

                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#5e2c0a"))
                painter.drawEllipse(p1, 1.8, 1.8)

            stem = QPointF(15.0, 12.0)
            draw_banana(stem, QPointF(28.0, 14.0), QPointF(39.0, 22.0), 7.2, False)
            draw_banana(QPointF(14.0, 13.0), QPointF(23.0, 23.0), QPointF(34.0, 34.0), 8.2, True)
            draw_banana(QPointF(13.0, 14.0), QPointF(12.5, 27.0), QPointF(20.5, 39.0), 7.2, False)

            painter.setPen(QPen(QColor("#1e120a"), 1.4))
            painter.setBrush(QColor("#7d4414"))
            painter.drawRoundedRect(QRectF(10.0, 8.0, 7.5, 6.0), 2.0, 2.0)
            painter.end()

    def make_ps_icon(shape: str, size: int = 18) -> QIcon:
        px = QPixmap(size, size)
        px.fill(Qt.GlobalColor.transparent)
        painter = QPainter(px)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(255, 183, 3, 110), 1.0))
        painter.setBrush(QColor("#0d0b14"))
        painter.drawEllipse(QRectF(1.0, 1.0, size - 2.0, size - 2.0))
        c = size / 2.0
        r = size * 0.26
        if shape == "triangle":
            painter.setPen(QPen(QColor("#46d6a6"), 1.9))
            tri = QPainterPath()
            tri.moveTo(c, c - r * 1.1)
            tri.lineTo(c + r * 1.05, c + r * 0.85)
            tri.lineTo(c - r * 1.05, c + r * 0.85)
            tri.closeSubpath()
            painter.drawPath(tri)
        elif shape == "square":
            painter.setPen(QPen(QColor("#e882b8"), 1.9))
            painter.drawRoundedRect(QRectF(c - r, c - r, r * 2.0, r * 2.0), 1.4, 1.4)
        elif shape == "circle":
            painter.setPen(QPen(QColor("#ff7b29"), 1.9))
            painter.drawEllipse(QRectF(c - r, c - r, r * 2.0, r * 2.0))
        elif shape == "cross":
            painter.setPen(QPen(QColor("#70b4fc"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(c - r, c - r), QPointF(c + r, c + r))
            painter.drawLine(QPointF(c + r, c - r), QPointF(c - r, c + r))
        painter.end()
        return QIcon(px)

    class TaskWorker(QThread):
        progress = pyqtSignal(int, str)
        finished_ok = pyqtSignal(object)
        cancelled = pyqtSignal(str)
        failed = pyqtSignal(str)

        def __init__(self, fn: Callable[[Callable[[int, str], None]], Any]) -> None:
            super().__init__()
            self._fn = fn

        def emit_progress(self, pct: int, msg: str) -> None:
            self.progress.emit(pct, msg)

        def run(self) -> None:
            try:
                res = self._fn(self.emit_progress)
                self.finished_ok.emit(res)
            except BuildCancelled as exc:
                self.cancelled.emit(str(exc) or "Build cancelled.")
            except Exception as exc:  # noqa: BLE001
                self.failed.emit(str(exc))

    class PS5ConnectDialog(QDialog):
        """Startup PS5 ftpsrv connection & storage-detection modal."""

        def __init__(
            self,
            parent: QWidget | None = None,
            *,
            lang: str = "en",
            host: str = "",
            port: int = 2121,
            probe_fn: Callable[[str, int], list[Any]] | None = None,
        ) -> None:
            super().__init__(parent)
            self._lang = lang if lang in UI_STRINGS else "en"
            self._probe_fn = probe_fn or (lambda h, p: discover_ps5_storages(h, p, timeout=6.0))
            self._worker: TaskWorker | None = None
            self.selected_host = host.strip()
            self.selected_port = port
            self.selected_storage = "/mnt/ext1"
            self.detected_drives: list[str] = []
            self.connected = False

            t = UI_STRINGS[self._lang]
            self.setWindowTitle(t["modal_title"])
            self.setStyleSheet(THEME_QSS)
            self.setModal(True)
            self.setMinimumWidth(520)

            outer = QVBoxLayout(self)
            outer.setContentsMargins(14, 14, 14, 14)
            frame = QFrame()
            frame.setObjectName("ModalFrame")
            lay = QVBoxLayout(frame)
            lay.setContentsMargins(22, 20, 22, 20)
            lay.setSpacing(12)

            ey = QLabel(t["modal_eyebrow"])
            ey.setObjectName("Eyebrow")
            hd = QLabel(t["modal_heading"])
            hd.setObjectName("PageTitle")
            ds = QLabel(t["modal_desc"])
            ds.setObjectName("PageDesc")
            ds.setWordWrap(True)
            lay.addWidget(ey)
            lay.addWidget(hd)
            lay.addWidget(ds)

            grid = QGridLayout()
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(6)
            lbl_ip = QLabel(t["ip_label"])
            lbl_ip.setObjectName("FieldLabel")
            self.ip_edit = QLineEdit(self.selected_host)
            self.ip_edit.setPlaceholderText("192.168.1.50")
            self.ip_edit.setMinimumHeight(36)
            lbl_pt = QLabel(t["port_label"])
            lbl_pt.setObjectName("FieldLabel")
            self.port_spin = QSpinBox()
            self.port_spin.setRange(1, 65535)
            self.port_spin.setValue(port)
            self.port_spin.setMinimumHeight(36)
            self.port_spin.setMinimumWidth(110)
            grid.addWidget(lbl_ip, 0, 0)
            grid.addWidget(lbl_pt, 0, 1)
            grid.addWidget(self.ip_edit, 1, 0)
            grid.addWidget(self.port_spin, 1, 1)
            grid.setColumnStretch(0, 3)
            grid.setColumnStretch(1, 1)
            lay.addLayout(grid)

            self.lbl_status = QLabel("")
            self.lbl_status.setObjectName("CardHint")
            self.lbl_status.setWordWrap(True)
            lay.addWidget(self.lbl_status)

            self.lbl_storage = QLabel(t["storage_detected_label"])
            self.lbl_storage.setObjectName("FieldLabel")
            self.lbl_storage.hide()
            self.cmb_storage = QComboBox()
            self.cmb_storage.setMinimumHeight(36)
            self.cmb_storage.hide()
            lay.addWidget(self.lbl_storage)
            lay.addWidget(self.cmb_storage)

            btn_row = QHBoxLayout()
            self.btn_offline = QPushButton(t["btn_offline"])
            self.btn_primary = QPushButton(t["btn_connect_now"])
            self.btn_primary.setObjectName("PrimaryBtn")
            self.btn_offline.clicked.connect(self.reject)
            self.btn_primary.clicked.connect(self._on_primary_click)
            btn_row.addWidget(self.btn_offline)
            btn_row.addStretch(1)
            btn_row.addWidget(self.btn_primary)
            lay.addLayout(btn_row)
            outer.addWidget(frame)

        def _on_primary_click(self) -> None:
            t = UI_STRINGS[self._lang]
            if self.connected and self.cmb_storage.count() > 0:
                self.selected_storage = str(self.cmb_storage.currentData() or "/mnt/ext1")
                self.selected_host = self.ip_edit.text().strip()
                self.selected_port = int(self.port_spin.value())
                self.accept()
                return
            host = self.ip_edit.text().strip()
            if not host:
                self.lbl_status.setText(t["err_no_ip"])
                return
            port = int(self.port_spin.value())
            self.btn_primary.setEnabled(False)
            self.lbl_status.setText(t["modal_connecting"])

            def _probe(_emit: Callable[[int, str], None]) -> list[str]:
                found = self._probe_fn(host, port)
                return [item[0] if isinstance(item, tuple) else str(item) for item in found]

            self._worker = TaskWorker(_probe)
            self._worker.finished_ok.connect(self._on_connected)
            self._worker.failed.connect(self._on_failed)
            self._worker.start()

        def _on_connected(self, roots: list[str]) -> None:
            t = UI_STRINGS[self._lang]
            self.btn_primary.setEnabled(True)
            self.connected = True
            self.detected_drives = roots or ["/mnt/ext1", "/data"]
            self.cmb_storage.clear()
            for root in self.detected_drives:
                lbl_es, lbl_en = STORAGE_LABELS.get(root, (f"Almacenamiento ({root})", f"Storage ({root})"))
                self.cmb_storage.addItem(lbl_es if self._lang == "es" else lbl_en, root)
            prefer = "/mnt/ext1" if "/mnt/ext1" in self.detected_drives else self.detected_drives[0]
            idx = self.cmb_storage.findData(prefer)
            if idx >= 0:
                self.cmb_storage.setCurrentIndex(idx)
            self.lbl_status.setStyleSheet("color: #ffd43b; font-weight: 700;")
            self.lbl_status.setText(t["modal_connected"].format(n=len(self.detected_drives)))
            self.lbl_storage.show()
            self.cmb_storage.show()
            self.btn_primary.setText(t["btn_use_storage"])

        def _on_failed(self, err: str) -> None:
            t = UI_STRINGS[self._lang]
            self.btn_primary.setEnabled(True)
            self.lbl_status.setStyleSheet("color: #ff7b29;")
            self.lbl_status.setText(t["modal_failed"].format(err=err))

    class PS5DkbBuilderWindow(QMainWindow):
        """Universal 3-page PS5 Builder GUI for Donkey Kong Bananza PPSA99200 (Decrypted Only)."""

        def __init__(self, *, lang: str | None = None, show_connect_modal: bool | None = None) -> None:
            super().__init__()
            resolved_lang = lang if (lang in UI_STRINGS) else _load_saved_lang("en")
            self._lang = resolved_lang
            self._worker: TaskWorker | None = None
            self._task_result_pending: bool = False
            self._cancel_req: CancelRequest | None = None
            self._gui_set_sdk_env: bool = False
            self._ps5_connected = False
            self._storage_root = "/data"
            self._installed_info: InstalledTitleInfo | None = None
            self._bug_images: list[Path] = []
            self._nav_buttons: list[QPushButton] = []

            self.setStyleSheet(THEME_QSS)
            self.resize(1120, 780)
            self._build_ui()
            self._apply_lang()
            self._select_page(0)
            self._refresh_tree()
            self._sync_sdk_env()
            self._log(UI_STRINGS[self._lang]["log_ready"])

            if _should_show_modal_by_default(show_connect_modal):
                QTimer.singleShot(150, self._open_connect_modal)

        def _build_ui(self) -> None:
            central = QWidget()
            self.setCentralWidget(central)
            root_lay = QHBoxLayout(central)
            root_lay.setContentsMargins(0, 0, 0, 0)
            root_lay.setSpacing(0)

            # ---- Left Sidebar (246px) ----
            sidebar = QWidget()
            sidebar.setObjectName("Sidebar")
            sidebar.setFixedWidth(246)
            sb_lay = QVBoxLayout(sidebar)
            sb_lay.setContentsMargins(14, 16, 14, 14)
            sb_lay.setSpacing(12)

            brand = QFrame()
            brand.setObjectName("BrandHeader")
            b_lay = QHBoxLayout(brand)
            b_lay.setContentsMargins(2, 2, 2, 2)
            b_lay.setSpacing(10)
            self.bananas_crest = BananasCrestWidget(brand)
            b_lay.addWidget(self.bananas_crest)
            bt_col = QVBoxLayout()
            bt_col.setSpacing(1)
            self.lbl_brand_title = QLabel()
            self.lbl_brand_title.setObjectName("BrandTitle")
            self.lbl_brand_sub = QLabel()
            self.lbl_brand_sub.setObjectName("BrandSub")
            bt_col.addWidget(self.lbl_brand_title)
            bt_col.addWidget(self.lbl_brand_sub)
            b_lay.addLayout(bt_col)
            b_lay.addStretch(1)
            sb_lay.addWidget(brand)

            lang_pill = QFrame()
            lang_pill.setObjectName("LangPill")
            lp_lay = QHBoxLayout(lang_pill)
            lp_lay.setContentsMargins(3, 3, 3, 3)
            lp_lay.setSpacing(3)
            self.btn_lang_es = QPushButton("Español (ES)")
            self.btn_lang_es.setObjectName("LangBtn")
            self.btn_lang_en = QPushButton("English (EN)")
            self.btn_lang_en.setObjectName("LangBtn")
            self.btn_lang_es.clicked.connect(lambda: self._set_lang("es"))
            self.btn_lang_en.clicked.connect(lambda: self._set_lang("en"))
            lp_lay.addWidget(self.btn_lang_es)
            lp_lay.addWidget(self.btn_lang_en)
            sb_lay.addWidget(lang_pill)

            for idx, shape in enumerate(("triangle", "square", "cross")):
                btn = QPushButton()
                btn.setObjectName("NavCard")
                btn.setIcon(make_ps_icon(shape, 20))
                btn.setIconSize(QSize(20, 20))
                btn.clicked.connect(lambda _checked=False, i=idx: self._select_page(i))
                sb_lay.addWidget(btn)
                self._nav_buttons.append(btn)

            sb_lay.addStretch(1)

            status_card = QFrame()
            status_card.setObjectName("StatusCard")
            sc_lay = QVBoxLayout(status_card)
            sc_lay.setContentsMargins(12, 10, 12, 10)
            sc_lay.setSpacing(6)
            self.lbl_sidebar_status = QLabel()
            self.lbl_sidebar_status.setObjectName("CardHint")
            self.lbl_sidebar_status.setWordWrap(True)
            self.btn_connect_sb = QPushButton()
            self.btn_connect_sb.clicked.connect(self._open_connect_modal)
            sc_lay.addWidget(self.lbl_sidebar_status)
            sc_lay.addWidget(self.btn_connect_sb)
            sb_lay.addWidget(status_card)

            self.lbl_github_link = QLabel(
                '<a href="https://github.com/Cloudiny/dkb-ps5-recomp" '
                'style="color:#ffc815; text-decoration:none; font-size:11px; font-weight:600;">'
                "github.com/Cloudiny/dkb-ps5-recomp</a>"
            )
            self.lbl_github_link.setOpenExternalLinks(True)
            self.lbl_github_link.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sb_lay.addWidget(self.lbl_github_link)

            root_lay.addWidget(sidebar)

            # ---- Right Workspace (3 Pages + Progress + Log + Action Bar) ----
            right = QWidget()
            r_lay = QVBoxLayout(right)
            r_lay.setContentsMargins(18, 16, 18, 14)
            r_lay.setSpacing(10)

            self.stack = QStackedWidget()
            self.stack.addWidget(self._build_page_1())
            self.stack.addWidget(self._build_page_2())
            self.stack.addWidget(self._build_page_3())
            r_lay.addWidget(self.stack, 1)

            self.progress_bar = QProgressBar()
            self.progress_bar.setObjectName("BuildProgress")
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self.progress_bar.hide()
            r_lay.addWidget(self.progress_bar)

            self.detail_label = QLabel()
            self.detail_label.setObjectName("CardHint")
            self.detail_label.setWordWrap(True)
            self.detail_label.hide()
            r_lay.addWidget(self.detail_label)

            self.detail_bar = QProgressBar()
            self.detail_bar.setObjectName("BuildProgress")
            self.detail_bar.setRange(0, 100)
            self.detail_bar.setValue(0)
            self.detail_bar.setFormat("%p%")
            self.detail_bar.hide()
            r_lay.addWidget(self.detail_bar)

            self.log_box = QPlainTextEdit()
            self.log_box.setObjectName("LogBox")
            self.log_box.setReadOnly(True)
            self.log_box.setFixedHeight(126)
            r_lay.addWidget(self.log_box)

            act_row = QHBoxLayout()
            act_row.setSpacing(10)
            self.btn_verify = QPushButton()
            self.btn_verify.setIcon(make_ps_icon("square"))
            self.btn_ftp_only = QPushButton()
            self.btn_ftp_only.setIcon(make_ps_icon("circle"))
            self.btn_cancel = QPushButton()
            self.btn_cancel.setEnabled(False)
            self.btn_build = QPushButton()
            self.btn_build.setIcon(make_ps_icon("triangle"))
            self.btn_build_deploy = QPushButton()
            self.btn_build_deploy.setObjectName("PrimaryBtn")
            self.btn_build_deploy.setIcon(make_ps_icon("cross"))

            self.btn_verify.clicked.connect(self._on_verify)
            self.btn_ftp_only.clicked.connect(self._on_deploy_only)
            self.btn_cancel.clicked.connect(self._on_cancel)
            self.btn_build.clicked.connect(lambda: self._on_build(deploy_after=False))
            self.btn_build_deploy.clicked.connect(lambda: self._on_build(deploy_after=True))

            for b in (self.btn_verify, self.btn_ftp_only, self.btn_build, self.btn_build_deploy):
                b.setIconSize(QSize(18, 18))
            act_row.addWidget(self.btn_verify)
            act_row.addWidget(self.btn_ftp_only)
            act_row.addWidget(self.btn_cancel)
            act_row.addStretch(1)
            act_row.addWidget(self.btn_build)
            act_row.addWidget(self.btn_build_deploy)
            r_lay.addLayout(act_row)

            root_lay.addWidget(right, 1)

        def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
            inner.setObjectName("PageBody")
            sa = QScrollArea()
            sa.setWidgetResizable(True)
            sa.setFrameShape(QFrame.Shape.NoFrame)
            sa.viewport().setStyleSheet("background-color: #0d0b14;")
            sa.setWidget(inner)
            return sa

        def _build_page_1(self) -> QWidget:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(0, 0, 4, 0)
            lay.setSpacing(12)

            self.p1_eyebrow = QLabel()
            self.p1_eyebrow.setObjectName("Eyebrow")
            self.p1_title = QLabel()
            self.p1_title.setObjectName("PageTitle")
            self.p1_desc = QLabel()
            self.p1_desc.setObjectName("PageDesc")
            self.p1_desc.setWordWrap(True)
            lay.addWidget(self.p1_eyebrow)
            lay.addWidget(self.p1_title)
            lay.addWidget(self.p1_desc)

            # Card 1: Decrypted Game Source (NO prod.keys, NO .xci/.nsp)
            c1 = QFrame()
            c1.setObjectName("Card")
            c1_lay = QVBoxLayout(c1)
            c1_lay.setContentsMargins(16, 14, 16, 14)
            c1_lay.setSpacing(8)
            self.c1_title = QLabel()
            self.c1_title.setObjectName("CardTitle")
            self.c1_hint = QLabel()
            self.c1_hint.setObjectName("CardHint")
            self.c1_hint.setWordWrap(True)
            self.lbl_game_input = QLabel()
            self.lbl_game_input.setObjectName("FieldLabel")
            row_game = QHBoxLayout()
            self.game_edit = QLineEdit(os.environ.get("DKB_GAME_DIR", ""))
            self.btn_browse_folder = QPushButton()
            self.btn_browse_file = QPushButton()
            self.btn_browse_folder.clicked.connect(self._browse_game_folder)
            self.btn_browse_file.clicked.connect(self._browse_game_file)
            row_game.addWidget(self.game_edit, 1)
            row_game.addWidget(self.btn_browse_folder)
            row_game.addWidget(self.btn_browse_file)

            sdk_hdr = QHBoxLayout()
            self.lbl_sdk = QLabel()
            self.lbl_sdk.setObjectName("FieldLabel")
            self.lbl_sdk_status = QLabel()
            self.lbl_sdk_status.setObjectName("CardHint")
            sdk_hdr.addWidget(self.lbl_sdk)
            sdk_hdr.addStretch(1)
            sdk_hdr.addWidget(self.lbl_sdk_status)
            row_sdk = QHBoxLayout()
            self.sdk_edit = QLineEdit(self._detect_initial_sdk())
            self.sdk_edit.textChanged.connect(lambda _t: self._sync_sdk_env())
            self.btn_browse_sdk = QPushButton()
            self.btn_browse_sdk.clicked.connect(self._browse_sdk)
            row_sdk.addWidget(self.sdk_edit, 1)
            row_sdk.addWidget(self.btn_browse_sdk)

            self.lbl_output_dir = QLabel()
            self.lbl_output_dir.setObjectName("FieldLabel")
            row_out = QHBoxLayout()
            self.out_edit = QLineEdit(str(default_title_dir()))
            self.btn_browse_out = QPushButton()
            self.btn_browse_out.clicked.connect(self._browse_out_dir)
            row_out.addWidget(self.out_edit, 1)
            row_out.addWidget(self.btn_browse_out)

            c1_lay.addWidget(self.c1_title)
            c1_lay.addWidget(self.c1_hint)
            c1_lay.addWidget(self.lbl_game_input)
            c1_lay.addLayout(row_game)
            c1_lay.addLayout(sdk_hdr)
            c1_lay.addLayout(row_sdk)
            c1_lay.addWidget(self.lbl_output_dir)
            c1_lay.addLayout(row_out)
            lay.addWidget(c1)

            # Card 2: DKB PS5 Presets (1080p/1440p/4K Experimental, 60/120Hz, FSR 3.1 FrameGen, Prompts, Shaders, .ffpkg)
            c2 = QFrame()
            c2.setObjectName("Card")
            c2_lay = QVBoxLayout(c2)
            c2_lay.setContentsMargins(16, 14, 16, 14)
            c2_lay.setSpacing(10)
            self.c2_title = QLabel()
            self.c2_title.setObjectName("CardTitle")
            self.c2_hint = QLabel()
            self.c2_hint.setObjectName("CardHint")
            self.c2_hint.setWordWrap(True)

            grid = QGridLayout()
            grid.setSpacing(8)
            self.lbl_res = QLabel()
            self.lbl_res.setObjectName("FieldLabel")
            self.res_combo = QComboBox()
            self.res_combo.addItem("1920x1080 (Full HD)", "1920x1080")
            self.res_combo.addItem("2560x1440 (QHD Default)", "2560x1440")
            self.res_combo.addItem("3840x2160 (4K Experimental)", "3840x2160")
            self.res_combo.setCurrentIndex(1)

            self.lbl_fps = QLabel()
            self.lbl_fps.setObjectName("FieldLabel")
            self.fps_combo = QComboBox()
            self.fps_combo.addItem("60 Hz", 60)
            self.fps_combo.addItem("120 Hz", 120)

            self.lbl_fg = QLabel()
            self.lbl_fg.setObjectName("FieldLabel")
            self.fg_combo = QComboBox()
            self.fg_combo.addItem("Off", "off")
            self.fg_combo.addItem("2x (AMD FSR 3.1)", "fsr3")

            self.lbl_layout = QLabel()
            self.lbl_layout.setObjectName("FieldLabel")
            self.layout_combo = QComboBox()
            self.layout_combo.addItem("PS5 Standard (✕ Confirm / ○ Cancel)", "western")
            self.layout_combo.addItem("Nintendo Layout (○ Confirm / ✕ Cancel)", "nintendo")
            self.layout_combo.currentIndexChanged.connect(lambda _v: self._refresh_tree())

            grid.addWidget(self.lbl_res, 0, 0)
            grid.addWidget(self.lbl_fps, 0, 1)
            grid.addWidget(self.res_combo, 1, 0)
            grid.addWidget(self.fps_combo, 1, 1)
            grid.addWidget(self.lbl_fg, 2, 0)
            grid.addWidget(self.lbl_layout, 2, 1)
            grid.addWidget(self.fg_combo, 3, 0)
            grid.addWidget(self.layout_combo, 3, 1)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)

            self.chk_pretranslate = QCheckBox()
            self.chk_pretranslate.setChecked(True)
            self.chk_pretranslate.toggled.connect(lambda _v: self._refresh_tree())
            self.chk_prompts = QCheckBox()
            self.chk_prompts.setChecked(True)
            self.chk_prompts.toggled.connect(self._on_prompts_toggled)
            self.chk_ffpkg = QCheckBox()
            self.chk_ffpkg.setChecked(True)
            self.chk_ffpkg.toggled.connect(lambda _v: self._refresh_tree())

            c2_lay.addWidget(self.c2_title)
            c2_lay.addWidget(self.c2_hint)
            c2_lay.addLayout(grid)
            c2_lay.addWidget(self.chk_pretranslate)
            c2_lay.addWidget(self.chk_prompts)
            c2_lay.addWidget(self.chk_ffpkg)
            lay.addWidget(c2)
            lay.addStretch(1)
            return self._wrap_scroll(page)

        def _build_page_2(self) -> QWidget:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(0, 0, 4, 0)
            lay.setSpacing(12)

            self.p2_eyebrow = QLabel()
            self.p2_eyebrow.setObjectName("Eyebrow")
            self.p2_title = QLabel()
            self.p2_title.setObjectName("PageTitle")
            self.p2_desc = QLabel()
            self.p2_desc.setObjectName("PageDesc")
            self.p2_desc.setWordWrap(True)
            lay.addWidget(self.p2_eyebrow)
            lay.addWidget(self.p2_title)
            lay.addWidget(self.p2_desc)

            c_art = QFrame()
            c_art.setObjectName("Card")
            a_lay = QVBoxLayout(c_art)
            a_lay.setContentsMargins(16, 14, 16, 14)
            a_lay.setSpacing(8)
            self.c_art_title = QLabel()
            self.c_art_title.setObjectName("CardTitle")
            self.c_art_hint = QLabel()
            self.c_art_hint.setObjectName("CardHint")
            self.c_art_hint.setWordWrap(True)

            self.lbl_cover_url = QLabel()
            self.lbl_cover_url.setObjectName("FieldLabel")
            row_url = QHBoxLayout()
            self.url_edit = QLineEdit()
            self.url_edit.setPlaceholderText("https://.../cover.png")
            self.btn_fetch_url = QPushButton()
            self.btn_fetch_url.clicked.connect(self._on_fetch_art_url)
            row_url.addWidget(self.url_edit, 1)
            row_url.addWidget(self.btn_fetch_url)

            self.lbl_cover_file = QLabel()
            self.lbl_cover_file.setObjectName("FieldLabel")
            row_cov = QHBoxLayout()
            self.cover_edit = QLineEdit()
            self.btn_browse_cover = QPushButton()
            self.btn_browse_cover.clicked.connect(self._browse_cover)
            row_cov.addWidget(self.cover_edit, 1)
            row_cov.addWidget(self.btn_browse_cover)

            self.lbl_logo_file = QLabel()
            self.lbl_logo_file.setObjectName("FieldLabel")
            row_logo = QHBoxLayout()
            self.logo_edit = QLineEdit()
            self.btn_browse_logo = QPushButton()
            self.btn_browse_logo.clicked.connect(self._browse_logo)
            row_logo.addWidget(self.logo_edit, 1)
            row_logo.addWidget(self.btn_browse_logo)

            logo_opt_row = QHBoxLayout()
            self.chk_logo_icon = QCheckBox()
            self.chk_logo_icon.setChecked(False)
            self.chk_logo_pic0 = QCheckBox()
            self.chk_logo_pic0.setChecked(False)
            logo_opt_row.addWidget(self.chk_logo_icon)
            logo_opt_row.addWidget(self.chk_logo_pic0)
            logo_opt_row.addStretch(1)

            art_btn_row = QHBoxLayout()
            self.btn_apply_art = QPushButton()
            self.btn_apply_art.clicked.connect(self._on_apply_artwork)
            self.btn_push_art_ps5 = QPushButton()
            self.btn_push_art_ps5.clicked.connect(self._on_push_art_to_ps5)
            art_btn_row.addWidget(self.btn_apply_art)
            art_btn_row.addWidget(self.btn_push_art_ps5)
            art_btn_row.addStretch(1)

            a_lay.addWidget(self.c_art_title)
            a_lay.addWidget(self.c_art_hint)
            a_lay.addWidget(self.lbl_cover_url)
            a_lay.addLayout(row_url)
            a_lay.addWidget(self.lbl_cover_file)
            a_lay.addLayout(row_cov)
            a_lay.addWidget(self.lbl_logo_file)
            a_lay.addLayout(row_logo)
            a_lay.addLayout(logo_opt_row)
            a_lay.addLayout(art_btn_row)
            lay.addWidget(c_art)

            c_tree = QFrame()
            c_tree.setObjectName("Card")
            t_lay = QVBoxLayout(c_tree)
            t_lay.setContentsMargins(16, 14, 16, 14)
            t_lay.setSpacing(6)
            self.c_tree_title = QLabel()
            self.c_tree_title.setObjectName("CardTitle")
            self.c_tree_hint = QLabel()
            self.c_tree_hint.setObjectName("CardHint")
            self.tree_box = QPlainTextEdit()
            self.tree_box.setObjectName("TreeBox")
            self.tree_box.setReadOnly(True)
            self.tree_box.setMinimumHeight(200)
            t_lay.addWidget(self.c_tree_title)
            t_lay.addWidget(self.c_tree_hint)
            t_lay.addWidget(self.tree_box)
            lay.addWidget(c_tree)
            lay.addStretch(1)
            return self._wrap_scroll(page)

        def _build_page_3(self) -> QWidget:
            page = QWidget()
            lay = QVBoxLayout(page)
            lay.setContentsMargins(0, 0, 4, 0)
            lay.setSpacing(12)

            self.p3_eyebrow = QLabel()
            self.p3_eyebrow.setObjectName("Eyebrow")
            self.p3_title = QLabel()
            self.p3_title.setObjectName("PageTitle")
            self.p3_desc = QLabel()
            self.p3_desc.setObjectName("PageDesc")
            self.p3_desc.setWordWrap(True)
            lay.addWidget(self.p3_eyebrow)
            lay.addWidget(self.p3_title)
            lay.addWidget(self.p3_desc)

            c_conn = QFrame()
            c_conn.setObjectName("Card")
            c_lay = QVBoxLayout(c_conn)
            c_lay.setContentsMargins(16, 14, 16, 14)
            c_lay.setSpacing(10)
            self.c_conn_title = QLabel()
            self.c_conn_title.setObjectName("CardTitle")
            self.c_conn_hint = QLabel()
            self.c_conn_hint.setObjectName("CardHint")
            self.c_conn_hint.setWordWrap(True)

            grid = QGridLayout()
            grid.setSpacing(8)
            self.lbl_ip_p3 = QLabel()
            self.lbl_ip_p3.setObjectName("FieldLabel")
            self.ip_edit = QLineEdit(os.environ.get("PS5_HOST", ""))
            self.ip_edit.setPlaceholderText("192.168.1.50")
            self.lbl_port_p3 = QLabel()
            self.lbl_port_p3.setObjectName("FieldLabel")
            self.port_spin = QSpinBox()
            self.port_spin.setRange(1, 65535)
            self.port_spin.setValue(2121)
            self.lbl_storage_p3 = QLabel()
            self.lbl_storage_p3.setObjectName("FieldLabel")
            self.storage_combo = QComboBox()
            for root in ("/data", "/mnt/ext1", "/mnt/ext0", "/mnt/usb0"):
                lbl_es, lbl_en = STORAGE_LABELS.get(root, (root, root))
                self.storage_combo.addItem(lbl_es if self._lang == "es" else lbl_en, root)
            self.storage_combo.currentIndexChanged.connect(self._on_storage_changed)
            self.btn_connect_p3 = QPushButton()
            self.btn_connect_p3.clicked.connect(self._open_connect_modal)

            grid.addWidget(self.lbl_ip_p3, 0, 0)
            grid.addWidget(self.lbl_port_p3, 0, 1)
            grid.addWidget(self.ip_edit, 1, 0)
            grid.addWidget(self.port_spin, 1, 1)
            grid.addWidget(self.lbl_storage_p3, 2, 0)
            grid.addWidget(self.storage_combo, 3, 0)
            grid.addWidget(self.btn_connect_p3, 3, 1)
            grid.setColumnStretch(0, 3)
            grid.setColumnStretch(1, 1)

            opt_row = QHBoxLayout()
            self.chk_dry_run = QCheckBox()
            self.chk_force = QCheckBox()
            opt_row.addWidget(self.chk_dry_run)
            opt_row.addWidget(self.chk_force)
            opt_row.addStretch(1)

            self.lbl_deploy_note = QLabel()
            self.lbl_deploy_note.setObjectName("CardHint")
            self.lbl_deploy_note.setWordWrap(True)

            c_lay.addWidget(self.c_conn_title)
            c_lay.addWidget(self.c_conn_hint)
            c_lay.addLayout(grid)
            c_lay.addLayout(opt_row)
            c_lay.addWidget(self.lbl_deploy_note)
            lay.addWidget(c_conn)

            # Card 2: Auto-Detect Installed PPSA99200 & Fast Incremental Update
            c_upd = QFrame()
            c_upd.setObjectName("Card")
            u_lay = QVBoxLayout(c_upd)
            u_lay.setContentsMargins(16, 10, 16, 10)
            u_lay.setSpacing(6)
            self.btn_toggle_upd = QPushButton()
            self.btn_toggle_upd.setObjectName("CardTitle")
            self.btn_toggle_upd.setFlat(True)
            self.btn_toggle_upd.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_toggle_upd.setStyleSheet(
                "text-align: left; font-weight: 700; color: #ffd43b; border: none; padding: 2px 0;"
            )
            self._upd_expanded = False
            self.btn_toggle_upd.clicked.connect(self._toggle_upd_card)
            u_lay.addWidget(self.btn_toggle_upd)

            self._upd_body = QWidget()
            ub_lay = QVBoxLayout(self._upd_body)
            ub_lay.setContentsMargins(0, 4, 0, 0)
            ub_lay.setSpacing(8)
            self.c_upd_hint = QLabel()
            self.c_upd_hint.setObjectName("CardHint")
            self.c_upd_hint.setWordWrap(True)

            det_row = QHBoxLayout()
            self.btn_detect_game = QPushButton()
            self.btn_detect_game.clicked.connect(lambda: self._on_detect_installed(silent=False))
            self.lbl_detect_status = QLabel()
            self.lbl_detect_status.setObjectName("CardHint")
            self.lbl_detect_status.setWordWrap(True)
            det_row.addWidget(self.btn_detect_game)
            det_row.addWidget(self.lbl_detect_status, 1)

            upd_opts = QHBoxLayout()
            self.chk_upd_eboot = QCheckBox()
            self.chk_upd_eboot.setChecked(True)
            self.chk_upd_art = QCheckBox()
            self.chk_upd_art.setChecked(True)
            self.chk_upd_ini = QCheckBox()
            self.chk_upd_ini.setChecked(False)
            upd_opts.addWidget(self.chk_upd_eboot)
            upd_opts.addWidget(self.chk_upd_art)
            upd_opts.addWidget(self.chk_upd_ini)
            upd_opts.addStretch(1)

            self.btn_push_update = QPushButton()
            self.btn_push_update.clicked.connect(self._on_push_update)

            ub_lay.addWidget(self.c_upd_hint)
            ub_lay.addLayout(det_row)
            ub_lay.addLayout(upd_opts)
            ub_lay.addWidget(self.btn_push_update, 0, Qt.AlignmentFlag.AlignLeft)
            self._upd_body.setVisible(False)
            u_lay.addWidget(self._upd_body)
            lay.addWidget(c_upd)

            # Card 3: Standard Save Game Manager (Import / Export · Per-User PS5)
            c_saves = QFrame()
            c_saves.setObjectName("Card")
            s_lay = QVBoxLayout(c_saves)
            s_lay.setContentsMargins(16, 10, 16, 10)
            s_lay.setSpacing(6)
            self.btn_toggle_saves = QPushButton()
            self.btn_toggle_saves.setObjectName("CardTitle")
            self.btn_toggle_saves.setFlat(True)
            self.btn_toggle_saves.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_toggle_saves.setStyleSheet(
                "text-align: left; font-weight: 700; color: #ffd43b; border: none; padding: 2px 0;"
            )
            self._saves_expanded = False
            self.btn_toggle_saves.clicked.connect(self._toggle_saves_card)
            s_lay.addWidget(self.btn_toggle_saves)

            self._saves_body = QWidget()
            sb2_lay = QVBoxLayout(self._saves_body)
            sb2_lay.setContentsMargins(0, 4, 0, 0)
            sb2_lay.setSpacing(8)
            self.c_saves_hint = QLabel()
            self.c_saves_hint.setObjectName("CardHint")
            self.c_saves_hint.setWordWrap(True)

            prof_row = QHBoxLayout()
            self.btn_refresh_saves = QPushButton()
            self.btn_refresh_saves.clicked.connect(self._on_refresh_saves)
            self.saves_profile_combo = QComboBox()
            self.saves_profile_combo.addItem("default", "default")
            prof_row.addWidget(self.btn_refresh_saves)
            prof_row.addWidget(self.saves_profile_combo, 1)

            save_btn_row = QHBoxLayout()
            self.btn_export_save = QPushButton()
            self.btn_export_save.clicked.connect(self._on_export_save)
            self.btn_import_save_zip = QPushButton()
            self.btn_import_save_zip.clicked.connect(self._on_import_save_zip)
            self.btn_import_save_dir = QPushButton()
            self.btn_import_save_dir.clicked.connect(self._on_import_save_dir)
            save_btn_row.addWidget(self.btn_export_save)
            save_btn_row.addWidget(self.btn_import_save_zip)
            save_btn_row.addWidget(self.btn_import_save_dir)
            save_btn_row.addStretch(1)

            sb2_lay.addWidget(self.c_saves_hint)
            sb2_lay.addLayout(prof_row)
            sb2_lay.addLayout(save_btn_row)
            self._saves_body.setVisible(False)
            s_lay.addWidget(self._saves_body)
            lay.addWidget(c_saves)

            # Card 4: Collapsible Report Issue & Extract PS5 Logs (GitHub)
            c_bug = QFrame()
            c_bug.setObjectName("Card")
            b_lay = QVBoxLayout(c_bug)
            b_lay.setContentsMargins(16, 10, 16, 10)
            b_lay.setSpacing(6)
            self.btn_toggle_bug = QPushButton()
            self.btn_toggle_bug.setObjectName("CardTitle")
            self.btn_toggle_bug.setFlat(True)
            self.btn_toggle_bug.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_toggle_bug.setStyleSheet(
                "text-align: left; font-weight: 700; color: #ffd43b; border: none; padding: 2px 0;"
            )
            self._bug_expanded = False
            self.btn_toggle_bug.clicked.connect(self._toggle_bug_card)
            b_lay.addWidget(self.btn_toggle_bug)

            self._bug_body = QWidget()
            bb_lay = QVBoxLayout(self._bug_body)
            bb_lay.setContentsMargins(0, 4, 0, 0)
            bb_lay.setSpacing(8)
            self.c_bug_hint = QLabel()
            self.c_bug_hint.setObjectName("CardHint")
            self.c_bug_hint.setWordWrap(True)

            self.lbl_bug_title = QLabel()
            self.lbl_bug_title.setObjectName("FieldLabel")
            self.bug_title_edit = QLineEdit()

            self.lbl_bug_desc = QLabel()
            self.lbl_bug_desc.setObjectName("FieldLabel")
            self.bug_desc_edit = QPlainTextEdit()
            self.bug_desc_edit.setMaximumHeight(76)

            img_row = QHBoxLayout()
            self.btn_bug_add_imgs = QPushButton()
            self.btn_bug_add_imgs.clicked.connect(self._on_bug_add_imgs)
            self.btn_bug_clear_imgs = QPushButton()
            self.btn_bug_clear_imgs.clicked.connect(self._on_bug_clear_imgs)
            self.lbl_bug_imgs = QLabel()
            self.lbl_bug_imgs.setObjectName("CardHint")
            img_row.addWidget(self.btn_bug_add_imgs)
            img_row.addWidget(self.btn_bug_clear_imgs)
            img_row.addWidget(self.lbl_bug_imgs, 1)

            bug_btn_row = QHBoxLayout()
            self.btn_bug_zip_only = QPushButton()
            self.btn_bug_zip_only.clicked.connect(lambda: self._on_create_bug_report(open_github=False))
            self.btn_bug_open_gh = QPushButton()
            self.btn_bug_open_gh.setObjectName("PrimaryBtn")
            self.btn_bug_open_gh.clicked.connect(lambda: self._on_create_bug_report(open_github=True))
            bug_btn_row.addWidget(self.btn_bug_zip_only)
            bug_btn_row.addWidget(self.btn_bug_open_gh)
            bug_btn_row.addStretch(1)

            bb_lay.addWidget(self.c_bug_hint)
            bb_lay.addWidget(self.lbl_bug_title)
            bb_lay.addWidget(self.bug_title_edit)
            bb_lay.addWidget(self.lbl_bug_desc)
            bb_lay.addWidget(self.bug_desc_edit)
            bb_lay.addLayout(img_row)
            bb_lay.addLayout(bug_btn_row)
            self._bug_body.setVisible(False)
            b_lay.addWidget(self._bug_body)
            lay.addWidget(c_bug)

            lay.addStretch(1)
            return self._wrap_scroll(page)

        def set_language(self, lang: str) -> None:
            """Public bilingual switcher ('en'|'es') updating all visible labels."""
            self._set_lang(lang)

        def _set_lang(self, lang: str) -> None:
            if lang not in UI_STRINGS:
                return
            self._lang = lang
            _save_lang(lang)
            self._apply_lang()
            self._refresh_tree()

        def _apply_lang(self) -> None:
            t = UI_STRINGS[self._lang]
            self.setWindowTitle(t["window_title"])
            self.lbl_brand_title.setText(t["brand_title"])
            self.lbl_brand_sub.setText(t["brand_sub"])

            for btn, active in ((self.btn_lang_es, self._lang == "es"), (self.btn_lang_en, self._lang == "en")):
                btn.setProperty("active", "true" if active else "false")
                btn.style().unpolish(btn)
                btn.style().polish(btn)

            nav_texts = (
                f"{t['nav_1_title']}\n{t['nav_1_sub']}",
                f"{t['nav_2_title']}\n{t['nav_2_sub']}",
                f"{t['nav_3_title']}\n{t['nav_3_sub']}",
            )
            for btn, txt in zip(self._nav_buttons, nav_texts, strict=True):
                btn.setText(txt.replace("&", "&&"))

            if self._ps5_connected:
                ip = self.ip_edit.text().strip()
                self.lbl_sidebar_status.setText(f"● PS5: {ip}\n{self._storage_root}")
                self.lbl_sidebar_status.setStyleSheet("color: #ffd43b; font-weight: 700;")
                self.btn_connect_sb.setText(f"✓ {t['btn_connected_sidebar']}")
            else:
                self.lbl_sidebar_status.setText(t["status_ready"])
                self.lbl_sidebar_status.setStyleSheet("")
                self.btn_connect_sb.setText(t["btn_connect_sidebar"])

            # Page 1
            self.p1_eyebrow.setText(t["p1_eyebrow"])
            self.p1_title.setText(t["p1_title"])
            self.p1_desc.setText(t["p1_desc"])
            self.c1_title.setText(t["card_src_title"])
            self.c1_hint.setText(t["card_src_hint"])
            self.lbl_game_input.setText(t["lbl_game_input"])
            self.game_edit.setPlaceholderText(t["ph_game_input"])
            self.btn_browse_folder.setText(t["btn_browse_folder"])
            self.btn_browse_file.setText(t["btn_browse_file"])
            self.lbl_sdk.setText(t["lbl_sdk"])
            self.sdk_edit.setPlaceholderText(t["ph_sdk"])
            self.btn_browse_sdk.setText(t["btn_browse"])
            self._sync_sdk_env()
            self.lbl_output_dir.setText(t["lbl_output_dir"])
            self.btn_browse_out.setText(t["btn_browse"])
            self.c2_title.setText(t["card_preset_title"])
            self.c2_hint.setText(t["card_preset_hint"])
            self.lbl_res.setText(t["lbl_res"])
            self.lbl_fps.setText(t["lbl_fps"])
            self.lbl_fg.setText(t["lbl_fg"])
            self.fg_combo.setItemText(0, t["fg_off"])
            self.fg_combo.setItemText(1, t["fg_fsr3"])
            self.lbl_layout.setText(t["lbl_layout"])
            self.layout_combo.setItemText(0, t["prompt_western"])
            self.layout_combo.setItemText(1, t["prompt_nintendo"])
            self.chk_pretranslate.setText(t["chk_pretranslate"])
            self.chk_prompts.setText(t["chk_prompts"])
            self.chk_ffpkg.setText(t["chk_ffpkg"])

            # Page 2
            self.p2_eyebrow.setText(t["p2_eyebrow"])
            self.p2_title.setText(t["p2_title"])
            self.p2_desc.setText(t["p2_desc"])
            self.c_art_title.setText(t["card_art_title"])
            self.c_art_hint.setText(t["card_art_hint"])
            self.lbl_cover_url.setText(t["lbl_cover_url"])
            self.btn_fetch_url.setText(t["btn_fetch_url"])
            self.lbl_cover_file.setText(t["lbl_cover_file"])
            self.btn_browse_cover.setText(t["btn_browse"])
            self.lbl_logo_file.setText(t["lbl_logo_file"])
            self.btn_browse_logo.setText(t["btn_browse"])
            self.chk_logo_icon.setText(t["chk_logo_icon"])
            self.chk_logo_pic0.setText(t["chk_logo_pic0"])
            self.btn_apply_art.setText(t["btn_apply_art"])
            self.btn_push_art_ps5.setText(t["btn_push_art_ps5"])
            self.c_tree_title.setText(t["card_tree_title"])
            self.c_tree_hint.setText(t["card_tree_hint"])

            # Page 3
            title_root, data_root = storage_paths(self._current_storage_root())
            self.p3_eyebrow.setText(t["p3_eyebrow"])
            self.p3_title.setText(t["p3_title"])
            self.p3_desc.setText(t["p3_desc"].format(title_root=title_root, data_root=data_root))
            self.c_conn_title.setText(t["card_conn_title"])
            self.c_conn_hint.setText(t["card_conn_hint"])
            self.lbl_ip_p3.setText(t["ip_label"])
            self.lbl_port_p3.setText(t["port_label"])
            self.lbl_storage_p3.setText(t["lbl_storage"])
            self.btn_connect_p3.setText(t["btn_reconnect_page"] if self._ps5_connected else t["btn_connect_page"])
            self.chk_dry_run.setText(t["chk_dry_run"])
            self.chk_force.setText(t["chk_force"])
            self.lbl_deploy_note.setText(t["deploy_auto_note"])
            self.btn_toggle_upd.setText(f"{'▾' if self._upd_expanded else '▸'}  {t['card_update_title']}")
            self.c_upd_hint.setText(t["card_update_hint"])
            self.btn_detect_game.setText(t["btn_detect_game"])
            self.chk_upd_eboot.setText(t["chk_upd_eboot"])
            self.chk_upd_art.setText(t["chk_upd_art"])
            self.chk_upd_ini.setText(t["chk_upd_ini"])
            self.btn_push_update.setText(t["btn_push_update"])
            self.btn_toggle_saves.setText(f"{'▾' if self._saves_expanded else '▸'}  {t['card_saves_title']}")
            self.c_saves_hint.setText(t["card_saves_hint"].format(data_root=data_root))
            self.btn_refresh_saves.setText(t["btn_refresh_saves"])
            self.btn_export_save.setText(t["btn_export_save"])
            self.btn_import_save_zip.setText(t["btn_import_save_zip"])
            self.btn_import_save_dir.setText(t["btn_import_save_dir"])
            self.btn_toggle_bug.setText(f"{'▾' if self._bug_expanded else '▸'}  {t['card_bug_title']}")
            self.c_bug_hint.setText(t["card_bug_hint"])
            self.lbl_bug_title.setText(t["lbl_bug_title"])
            self.bug_title_edit.setPlaceholderText(t["ph_bug_title"])
            self.lbl_bug_desc.setText(t["lbl_bug_desc"])
            self.bug_desc_edit.setPlaceholderText(t["ph_bug_desc"])
            self.btn_bug_add_imgs.setText(t["btn_bug_add_imgs"])
            self.btn_bug_clear_imgs.setText(t["btn_bug_clear_imgs"])
            self._refresh_bug_imgs_label()
            self.btn_bug_zip_only.setText(t["btn_bug_zip_only"])
            self.btn_bug_open_gh.setText(t["btn_bug_open_gh"])
            if self._installed_info is not None:
                sz = (
                    f"{self._installed_info.eboot_size / (1024 * 1024):.1f} MiB"
                    if self._installed_info.eboot_size is not None
                    else "n/a"
                )
                self.lbl_detect_status.setText(
                    t["lbl_detect_found"].format(path=self._installed_info.title_root, size=sz)
                )
            else:
                self.lbl_detect_status.setText(t["lbl_detect_none"])

            cur_idx = self.storage_combo.currentIndex()
            for i in range(self.storage_combo.count()):
                root = str(self.storage_combo.itemData(i))
                lbl_es, lbl_en = STORAGE_LABELS.get(root, (root, root))
                self.storage_combo.setItemText(i, lbl_es if self._lang == "es" else lbl_en)
            if cur_idx >= 0:
                self.storage_combo.setCurrentIndex(cur_idx)

            # Bottom bar
            self.btn_verify.setText(t["btn_verify"])
            self.btn_ftp_only.setText(t["btn_ftp_only"])
            if self._cancel_req is not None and self._cancel_req.requested():
                self.btn_cancel.setText(t["btn_cancelling"])
            else:
                self.btn_cancel.setText(t["btn_cancel"])
            self.btn_build.setText(t["btn_build"])
            self.btn_build_deploy.setText(t["btn_build_deploy"])

        def _select_page(self, idx: int) -> None:
            self.stack.setCurrentIndex(idx)
            for i, btn in enumerate(self._nav_buttons):
                btn.setProperty("active", "true" if i == idx else "false")
                btn.style().unpolish(btn)
                btn.style().polish(btn)

        def _current_storage_root(self) -> str:
            return normalize_storage_root(str(self.storage_combo.currentData() or "/data"))

        def _on_prompts_toggled(self, checked: bool) -> None:
            self.layout_combo.setEnabled(checked)
            self._refresh_tree()

        def _on_storage_changed(self, _idx: int) -> None:
            self._storage_root = self._current_storage_root()
            self._apply_lang()
            self._refresh_tree()

        def _refresh_tree(self) -> None:
            title_root, data_root = storage_paths(self._current_storage_root())
            layout = str(self.layout_combo.currentData() or "western")
            prompts_name = prompts_dir_name_for_layout(layout)
            prompts_line = (
                f"  ├── {prompts_name}/                (DualSense prompts)\n"
                if self.chk_prompts.isChecked()
                else ""
            )
            shaders_line = (
                "  ├── shader-cache/shader-cache.pack   (offline SPIR-V shaders)\n"
                if self.chk_pretranslate.isChecked()
                else ""
            )
            if self.chk_ffpkg.isChecked():
                tree = (
                    f"{self._storage_root}/homebrew/{TITLE_ID}.ffpkg   [ShadowMountPlus UFS2 -> /app0 read-only]\n"
                    f"  ├── eboot.bin\n"
                    f"  ├── {PORT_SLUG}_data_root.txt\n"
                    f"  ├── {INI_NAME}                       (default offline seed)\n"
                    f"  ├── sce_module/libc.prx\n"
                    f"  ├── sce_sys/{{param.json, icon0.png, pic0.dds, pic1.dds}}\n"
                    f"  ├── romfs-index.bin\n"
                    f"  ├── game/exefs/{{main, main.npdm, rtld, sdk}}\n"
                    f"  ├── game/romfs/romfs.bin             (packed Donkey Kong Bananza RomFS)\n"
                    f"{prompts_line}"
                    f"{shaders_line}"
                    f"  └── aoc-0/                           (optional DLC)\n\n"
                    f"{data_root}/                       [Writable PS5 user data]\n"
                    f"  ├── {INI_NAME}                       (in-game PS5 menu settings)\n"
                    f"  ├── saves/user_<ps5_uid>/            (isolated per PS5 user profile!)\n"
                    f"  ├── mesa-cache/\n"
                    f"  └── logs/"
                )
            else:
                tree = (
                    f"{title_root}/\n"
                    f"  ├── eboot.bin\n"
                    f"  ├── {PORT_SLUG}_data_root.txt\n"
                    f"  ├── sce_module/libc.prx\n"
                    f"  └── sce_sys/{{param.json, icon0.png, pic0.dds, pic1.dds}}\n\n"
                    f"{data_root}/\n"
                    f"  ├── {INI_NAME}\n"
                    f"  ├── romfs-index.bin\n"
                    f"  ├── game/exefs/{{main, main.npdm, rtld, sdk}}\n"
                    f"  ├── game/romfs/romfs.bin\n"
                    f"{prompts_line}"
                    f"{shaders_line}"
                    f"  ├── saves/user_<ps5_uid>/            (isolated per PS5 user profile!)\n"
                    f"  ├── mesa-cache/\n"
                    f"  └── logs/"
                )
            self.tree_box.setPlainText(tree)

        def _open_connect_modal(self) -> None:
            dlg = PS5ConnectDialog(
                self,
                lang=self._lang,
                host=self.ip_edit.text().strip(),
                port=int(self.port_spin.value()),
            )
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.connected:
                self._ps5_connected = True
                self.ip_edit.setText(dlg.selected_host)
                self.port_spin.setValue(dlg.selected_port)
                try:
                    self._storage_root = normalize_storage_root(dlg.selected_storage)
                except ValueError:
                    self._storage_root = "/data"
                idx = self.storage_combo.findData(self._storage_root)
                if idx >= 0:
                    self.storage_combo.setCurrentIndex(idx)
                self._apply_lang()
                self._refresh_tree()
                self._log(f"[ps5] Connected to {dlg.selected_host}:{dlg.selected_port} (storage={self._storage_root})")
                self._on_detect_installed(silent=True)

        def _detect_initial_sdk(self) -> str:
            bundled = resolve_bundled_sdk()
            if bundled is not None:
                return str(bundled)
            env_src = os.environ.get("DKB_PS5_SDK_SRC", "").strip()
            if env_src:
                return env_src
            home_kit = Path.home() / "ps5-kit"
            if _looks_like_sdk(home_kit):
                return str(home_kit)
            return ""

        def _is_sdk_bundled(self, sdk_path: Path | None) -> bool:
            app_root = os.environ.get("DKB_APPIMAGE_ROOT", "").strip()
            if app_root and sdk_path is not None:
                try:
                    if sdk_path.resolve().is_relative_to(Path(app_root).expanduser().resolve()):
                        return True
                except OSError:
                    pass
            return (PROJECT_ROOT / SDK_ARCHIVE).is_file() or (PROJECT_ROOT.parent / SDK_ARCHIVE).is_file()

        def _selected_sdk(self) -> Path | None:
            txt = self.sdk_edit.text().strip()
            return Path(txt).expanduser() if txt else None

        def _sync_sdk_env(self) -> None:
            t = UI_STRINGS[self._lang]
            txt = self.sdk_edit.text().strip()
            if txt:
                os.environ["DKB_PS5_SDK_SRC"] = str(Path(txt).expanduser())
                self._gui_set_sdk_env = True
            elif self._gui_set_sdk_env:
                os.environ.pop("DKB_PS5_SDK_SRC", None)
                self._gui_set_sdk_env = False
            sdk_path = self._selected_sdk()
            if self._is_sdk_bundled(sdk_path) and (sdk_path is None or _looks_like_sdk(sdk_path)):
                self.lbl_sdk_status.setText(t["sdk_bundled"])
                self.lbl_sdk_status.setStyleSheet("color: #ffd43b; font-weight: 700;")
            elif sdk_path is not None and _looks_like_sdk(sdk_path):
                self.lbl_sdk_status.setText(t["sdk_ready"])
                self.lbl_sdk_status.setStyleSheet("color: #46d6a6; font-weight: 700;")
            elif sdk_path is not None:
                self.lbl_sdk_status.setText(t["sdk_invalid"])
                self.lbl_sdk_status.setStyleSheet("color: #ff7b29; font-weight: 600;")
            else:
                self.lbl_sdk_status.setText("")
                self.lbl_sdk_status.setStyleSheet("")

        def _browse_sdk(self) -> None:
            start_dir = self.sdk_edit.text().strip() or str(Path.home())
            d = QFileDialog.getExistingDirectory(self, UI_STRINGS[self._lang]["lbl_sdk"], start_dir)
            if d:
                self.sdk_edit.setText(d)
                self._sync_sdk_env()

        def _browse_game_folder(self) -> None:
            d = QFileDialog.getExistingDirectory(self, UI_STRINGS[self._lang]["lbl_game_input"])
            if d:
                self.game_edit.setText(d)

        def _browse_game_file(self) -> None:
            f, _ = QFileDialog.getOpenFileName(
                self, UI_STRINGS[self._lang]["lbl_game_input"], "", DECRYPTED_FILE_FILTER
            )
            if f:
                self.game_edit.setText(f)

        def _browse_out_dir(self) -> None:
            d = QFileDialog.getExistingDirectory(self, UI_STRINGS[self._lang]["lbl_output_dir"])
            if d:
                self.out_edit.setText(d)

        def _browse_cover(self) -> None:
            f, _ = QFileDialog.getOpenFileName(
                self, UI_STRINGS[self._lang]["lbl_cover_file"], "", "Images (*.png *.jpg *.jpeg *.webp)"
            )
            if f:
                self.cover_edit.setText(f)

        def _browse_logo(self) -> None:
            f, _ = QFileDialog.getOpenFileName(
                self, UI_STRINGS[self._lang]["lbl_logo_file"], "", "PNG Images (*.png)"
            )
            if f:
                self.logo_edit.setText(f)

        def _log(self, msg: str) -> None:
            self.log_box.appendPlainText(msg)

        def _is_busy(self) -> bool:
            return self._task_result_pending or (self._worker is not None and self._worker.isRunning())

        def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
            if self._is_busy():
                event.ignore()
                self._log(UI_STRINGS[self._lang]["close_while_busy"])
                return
            super().closeEvent(event)

        def _set_busy(self, busy: bool, label: str = "") -> None:
            t = UI_STRINGS[self._lang]
            self._task_result_pending = busy
            for b in (
                self.btn_verify,
                self.btn_ftp_only,
                self.btn_build,
                self.btn_build_deploy,
                self.btn_apply_art,
                self.btn_push_art_ps5,
                self.btn_detect_game,
                self.btn_push_update,
                self.btn_refresh_saves,
                self.btn_export_save,
                self.btn_import_save_zip,
                self.btn_import_save_dir,
                self.btn_bug_zip_only,
                self.btn_bug_open_gh,
                self.btn_connect_sb,
                self.btn_lang_es,
                self.btn_lang_en,
                *self._nav_buttons,
            ):
                b.setEnabled(not busy)
            self.stack.setEnabled(not busy)
            if busy:
                self._cancel_req = CancelRequest()
                self.btn_cancel.setText(t["btn_cancel"])
                self.btn_cancel.setEnabled(True)
                self.progress_bar.setValue(0)
                self.progress_bar.setFormat(f"%p% · {label}" if label else "%p%")
                self.progress_bar.show()
            else:
                self._cancel_req = None
                self.btn_cancel.setText(t["btn_cancel"])
                self.btn_cancel.setEnabled(False)
                self.progress_bar.hide()
                self.detail_label.clear()
                self.detail_label.hide()
                self.detail_bar.setRange(0, 100)
                self.detail_bar.setValue(0)
                self.detail_bar.setTextVisible(True)
                self.detail_bar.setFormat("%p%")
                self.detail_bar.hide()

        def _on_progress(self, pct: int, msg: str) -> None:
            self.progress_bar.setValue(max(0, min(100, pct)))
            detail = detail_from_message(msg)
            if detail is not None:
                done, total, description = detail
                self.detail_label.setText(description)
                self.detail_label.show()
                if total == 0:
                    self.detail_bar.setRange(0, 0)
                    self.detail_bar.setTextVisible(False)
                else:
                    scale = 1
                    while total // scale > 2_000_000_000:
                        scale *= 1024
                    scaled_total = max(1, total // scale)
                    scaled_done = min(scaled_total, max(0, done // scale))
                    self.detail_bar.setRange(0, scaled_total)
                    self.detail_bar.setValue(scaled_done)
                    self.detail_bar.setTextVisible(True)
                    self.detail_bar.setFormat(
                        f"{100.0 * done / total:.1f}% ({done}/{total})"
                        if scale == 1
                        else f"{100.0 * done / total:.1f}%"
                    )
                self.detail_bar.show()
                if "[detail] " in msg:
                    msg = description
            if pct >= 100:
                self.detail_label.hide()
                self.detail_bar.hide()
            if msg:
                self._log(msg)

        def _on_cancel(self) -> None:
            req = self._cancel_req
            if req is None:
                return
            t = UI_STRINGS[self._lang]
            try:
                req.request("keep")
            except OSError as exc:
                self._log(f"[err] {exc}")
                return
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setText(t["btn_cancelling"])
            self._log(t["log_cancelling"])

        def _on_fetch_art_url(self) -> None:
            url = self.url_edit.text().strip()
            if not url.startswith(("http://", "https://")):
                self._log(f"[warn] {UI_STRINGS[self._lang]['err_no_art']}")
                return
            try:
                out_dir = Path(tempfile.gettempdir()) / f"{DATA_SLUG}_art_dl"
                out_dir.mkdir(parents=True, exist_ok=True)
                ext = ".png" if url.lower().endswith(".png") else ".jpg"
                dst = out_dir / f"cover{ext}"
                req = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/{__version__}"})
                with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
                    dst.write_bytes(resp.read())
                self.cover_edit.setText(str(dst))
                self._log(f"[art] Downloaded cover image -> {dst}")
            except Exception as exc:  # noqa: BLE001
                self._log(f"[err] Fetch failed: {exc}")

        def _on_apply_artwork(self) -> None:
            cover_txt = self.cover_edit.text().strip()
            logo_txt = self.logo_edit.text().strip()
            if not cover_txt or not Path(cover_txt).is_file():
                QMessageBox.warning(self, TITLE_ID, UI_STRINGS[self._lang]["err_no_art"])
                return
            title_dir = self._resolve_title_dir(is_win32=sys.platform == "win32")
            logo_path = Path(logo_txt) if logo_txt and Path(logo_txt).is_file() else None
            overlay_icon = self.chk_logo_icon.isChecked()
            overlay_pic0 = self.chk_logo_pic0.isChecked()
            if sys.platform == "win32":
                if self._is_busy():
                    return
                self._set_busy(True, label="Artwork (WSL2)...")

                def _do_artwork(emit: Callable[[int, str], None]) -> Path:
                    return wsl_backend.generate_artwork(
                        title_dir,
                        Path(cover_txt),
                        logo_path,
                        overlay_logo_on_icon=overlay_icon,
                        overlay_logo_on_pic0=overlay_pic0,
                        progress_cb=emit,
                    )

                self._worker = TaskWorker(_do_artwork)
                self._worker.progress.connect(self._on_progress)
                self._worker.finished_ok.connect(self._on_artwork_done)
                self._worker.cancelled.connect(self._on_build_cancelled)
                self._worker.failed.connect(self._on_task_failed)
                self._worker.start()
                return
            sce_sys = title_dir / "sce_sys"
            opts = ArtworkOptions(
                cover_image=Path(cover_txt),
                logo_image=logo_path,
                overlay_logo_on_icon=overlay_icon,
                overlay_logo_on_pic0=overlay_pic0,
            )
            try:
                generate_dkb_artwork(sce_sys, options=opts)
                generate_ps5_home_dds(sce_sys, options=opts)
                self._log(f"[ok] Applied 512x512 icon0.png + 4K BC7 pic0/pic1.dds -> {sce_sys}")
            except Exception as exc:  # noqa: BLE001
                self._log(f"[err] Artwork failed: {exc}")

        def _on_artwork_done(self, sce_sys: Any) -> None:
            self._set_busy(False)
            self._log(f"[ok] Applied 512x512 icon0.png + 4K BC7 pic0/pic1.dds -> {sce_sys}")

        def _on_verify(self) -> None:
            if self._is_busy():
                return
            self._sync_sdk_env()
            if sys.platform == "win32":
                title_dir = Path(self.out_edit.text().strip() or str(default_title_dir()))
                layout = str(self.layout_combo.currentData() or "western")
                _, shaders_dir = self._resolve_aux_dirs(title_dir, layout)
                sdk_dir = self._selected_sdk()
                self._set_busy(True, label="Verify Kit (WSL2)...")
                self._log(UI_STRINGS[self._lang]["log_wsl_verify"])

                def _do_verify(emit: Callable[[int, str], None]) -> dict[str, Any]:
                    return wsl_backend.collect_readiness(
                        title_dir,
                        shaders_dir,
                        sdk_dir=sdk_dir,
                        progress_cb=emit,
                    )

                self._worker = TaskWorker(_do_verify)
                self._worker.progress.connect(self._on_progress)
                self._worker.finished_ok.connect(self._on_verify_done)
                self._worker.cancelled.connect(self._on_build_cancelled)
                self._worker.failed.connect(self._on_task_failed)
                self._worker.start()
                return
            report, _ = format_check_report(collect_readiness(), lang=self._lang)
            self._log(report)

        def _on_verify_done(self, report: Any) -> None:
            self._set_busy(False)
            text, _ = format_check_report(report, lang=self._lang)
            self._log(text)

        def _resolve_title_dir(self, *, is_win32: bool) -> Path:
            raw = Path(self.out_edit.text().strip() or str(default_title_dir())).expanduser()
            if is_win32 and raw.name not in (TITLE_ID, f"{TITLE_ID}-vulkan"):
                return raw / f"{TITLE_ID}-vulkan"
            return raw

        def _resolve_aux_dirs(
            self,
            title_dir: Path,
            prompts_layout: str,
            *,
            force_local: bool = False,
        ) -> tuple[Path, Path]:
            custom = force_local or (title_dir.resolve() != default_title_dir().resolve())
            prompts_name = prompts_dir_name_for_layout(prompts_layout)
            local_prompts = title_dir / prompts_name
            local_shaders = title_dir / "shader-cache"
            prompts_dir = (
                local_prompts
                if (custom or local_prompts.is_dir())
                else default_cli_prompts_dir(prompts_layout)
            )
            shaders_dir = (
                local_shaders
                if (custom or (local_shaders / "shader-cache.pack").is_file())
                else default_shaders_dir()
            )
            return prompts_dir, shaders_dir

        def _on_deploy_only(self) -> None:
            if self._is_busy():
                return
            host = self.ip_edit.text().strip()
            dry_run = self.chk_dry_run.isChecked()
            if not dry_run and not host:
                self._select_page(2)
                QMessageBox.warning(self, TITLE_ID, UI_STRINGS[self._lang]["err_no_ip"])
                return
            is_win32 = sys.platform == "win32"
            title_dir = self._resolve_title_dir(is_win32=is_win32)
            layout = str(self.layout_combo.currentData() or "western")
            prompts_dir, shaders_dir = self._resolve_aux_dirs(title_dir, layout, force_local=is_win32)
            include_shaders = self.chk_pretranslate.isChecked()
            include_prompts = self.chk_prompts.isChecked()
            use_ffpkg = self.chk_ffpkg.isChecked()
            force = self.chk_force.isChecked()
            port = int(self.port_spin.value())
            storage_root = self._current_storage_root()
            self._set_busy(True, label="FTP Deploy...")
            cancel_req = self._cancel_req

            def _do_deploy(emit: Callable[[int, str], None]) -> Any:
                if cancel_req is not None and cancel_req.requested():
                    raise BuildCancelled("FTP deployment cancelled.")
                if use_ffpkg:
                    ffpkg_path = title_dir.parent / f"{TITLE_ID}.ffpkg"
                    ini_cand = title_dir / INI_NAME
                    return deploy_ffpkg(
                        host,
                        port,
                        ffpkg_path,
                        storage_root=storage_root,
                        dkb_ini=ini_cand if ini_cand.is_file() else None,
                        dry_run=dry_run,
                        progress_cb=lambda m: emit(50, m),
                    )
                game_txt = self.game_edit.text().strip()
                loose_game = Path(game_txt).expanduser() if game_txt and Path(game_txt).expanduser().is_dir() else None
                return deploy_full_title(
                    host,
                    port,
                    title_dir,
                    storage_root=storage_root,
                    prompts_dir=prompts_dir,
                    prompts_layout=layout,
                    shader_cache_dir=shaders_dir,
                    game_dir=loose_game,
                    include_shaders=include_shaders,
                    include_prompts=include_prompts,
                    include_game=True,
                    force=force,
                    dry_run=dry_run,
                    progress_cb=lambda m: emit(50, m),
                )

            self._worker = TaskWorker(_do_deploy)
            self._worker.progress.connect(self._on_progress)
            self._worker.finished_ok.connect(self._on_deploy_done)
            self._worker.cancelled.connect(self._on_build_cancelled)
            self._worker.failed.connect(self._on_task_failed)
            self._worker.start()

        def _on_deploy_done(self, res: Any) -> None:
            self._set_busy(False)
            self._log(
                f"[ok] FTP deploy complete: {len(res.uploaded)} uploaded, {len(res.skipped)} skipped "
                "(saves/user_<uid>/ protected)."
            )

        def _on_detect_installed(self, *, silent: bool = False) -> None:
            if self._is_busy():
                return
            host = self.ip_edit.text().strip()
            if not host:
                if not silent:
                    self._select_page(2)
                    QMessageBox.warning(self, TITLE_ID, UI_STRINGS[self._lang]["err_no_ip"])
                return
            port = int(self.port_spin.value())
            self._set_busy(True, label=f"Detect {TITLE_ID}...")

            def _do_detect(emit: Callable[[int, str], None]) -> InstalledTitleInfo | None:
                emit(40, f"[ps5] Scanning PS5 drives for {TITLE_ID}...")
                return detect_installed_title(host, port)

            def _done(info: InstalledTitleInfo | None) -> None:
                self._set_busy(False)
                self._installed_info = info
                if info is not None:
                    self._storage_root = info.storage_root
                    idx = self.storage_combo.findData(self._storage_root)
                    if idx >= 0:
                        self.storage_combo.setCurrentIndex(idx)
                    self._log(
                        f"[ps5] Auto-detected existing {info.title_id} at {info.title_root} "
                        f"(appmeta={'yes' if info.has_appmeta else 'no'}, ffpkg={'yes' if info.has_ffpkg else 'no'})."
                    )
                elif not silent:
                    self._log(f"[ps5] {TITLE_ID} not found on connected PS5 drives.")
                self._apply_lang()
                self._refresh_tree()

            self._worker = TaskWorker(_do_detect)
            self._worker.progress.connect(self._on_progress)
            self._worker.finished_ok.connect(_done)
            self._worker.cancelled.connect(self._on_build_cancelled)
            self._worker.failed.connect(self._on_task_failed)
            self._worker.start()

        def _on_push_art_to_ps5(self) -> None:
            self._push_incremental_update(update_eboot=False, update_artwork=True, update_ini=False)

        def _on_push_update(self) -> None:
            self._push_incremental_update(
                update_eboot=self.chk_upd_eboot.isChecked(),
                update_artwork=self.chk_upd_art.isChecked(),
                update_ini=self.chk_upd_ini.isChecked(),
            )

        def _push_incremental_update(
            self,
            *,
            update_eboot: bool,
            update_artwork: bool,
            update_ini: bool,
        ) -> None:
            if self._is_busy():
                return
            host = self.ip_edit.text().strip()
            dry_run = self.chk_dry_run.isChecked()
            if not dry_run and not host:
                self._select_page(2)
                QMessageBox.warning(self, TITLE_ID, UI_STRINGS[self._lang]["err_no_ip"])
                return
            title_dir = self._resolve_title_dir(is_win32=sys.platform == "win32")
            port = int(self.port_spin.value())
            storage_root = (
                self._installed_info.storage_root
                if self._installed_info is not None
                else self._current_storage_root()
            )
            self._set_busy(True, label=f"Update {TITLE_ID}...")

            def _do_upd(emit: Callable[[int, str], None]) -> Any:
                target_root = storage_root
                if not dry_run and self._installed_info is None:
                    emit(15, f"[ps5] Auto-detecting {TITLE_ID} on {host}:{port}...")
                    detected = detect_installed_title(host, port)
                    if detected is not None:
                        target_root = detected.storage_root
                        emit(30, f"[ps5] Found {TITLE_ID} at {detected.title_root} — sending incremental update...")
                return deploy_title_update(
                    host,
                    port,
                    title_dir,
                    storage_root=target_root,
                    update_eboot=update_eboot,
                    update_artwork=update_artwork,
                    update_ini=update_ini,
                    sync_appmeta=True,
                    dry_run=dry_run,
                    progress_cb=lambda m: emit(65, m),
                )

            self._worker = TaskWorker(_do_upd)
            self._worker.progress.connect(self._on_progress)
            self._worker.finished_ok.connect(self._on_deploy_done)
            self._worker.cancelled.connect(self._on_build_cancelled)
            self._worker.failed.connect(self._on_task_failed)
            self._worker.start()

        def _on_refresh_saves(self) -> None:
            if self._is_busy():
                return
            host = self.ip_edit.text().strip()
            if not host:
                self._select_page(2)
                QMessageBox.warning(self, TITLE_ID, UI_STRINGS[self._lang]["err_no_ip"])
                return
            port = int(self.port_spin.value())
            storage_root = self._current_storage_root()
            self._set_busy(True, "Scanning PS5 save profiles...")
            self._worker = TaskWorker(
                lambda _emit: list_remote_save_profiles(host, port, storage_root=storage_root)
            )
            self._worker.progress.connect(self._on_progress)
            self._worker.finished_ok.connect(self._on_refresh_saves_done)
            self._worker.cancelled.connect(self._on_build_cancelled)
            self._worker.failed.connect(self._on_task_failed)
            self._worker.start()

        def _on_refresh_saves_done(self, profiles: Any) -> None:
            self._set_busy(False)
            storage_root = self._current_storage_root()
            self.saves_profile_combo.clear()
            if not profiles:
                self.saves_profile_combo.addItem("default (empty)", "default")
                self._log(f"[saves] No existing saves found under {storage_root}/{DATA_SLUG}/saves/.")
                return
            for p in profiles:
                self.saves_profile_combo.addItem(p.label(), p.name)
            self._log(f"[saves] Detected {len(profiles)} save profile(s) on PS5.")

        def _on_export_save(self) -> None:
            if self._is_busy():
                return
            host = self.ip_edit.text().strip()
            if not host:
                self._select_page(2)
                QMessageBox.warning(self, TITLE_ID, UI_STRINGS[self._lang]["err_no_ip"])
                return
            profile = str(self.saves_profile_combo.currentData() or "default")
            safe_prof = profile.replace("(", "").replace(")", "")
            default_zip = str(Path.home() / f"{DATA_SLUG}-{safe_prof}-save.zip")
            out_file, _ = QFileDialog.getSaveFileName(
                self, UI_STRINGS[self._lang]["btn_export_save"], default_zip, "ZIP Archive (*.zip)"
            )
            if not out_file:
                return
            port = int(self.port_spin.value())
            storage_root = self._current_storage_root()
            self._set_busy(True, f"Exporting PS5 save ({profile})...")
            self._worker = TaskWorker(
                lambda emit: export_saves_from_ps5(
                    host,
                    port,
                    Path(out_file),
                    profile=profile,
                    storage_root=storage_root,
                    progress_cb=lambda m: emit(50, m),
                )
            )
            self._worker.progress.connect(self._on_progress)
            self._worker.finished_ok.connect(
                lambda r: (self._set_busy(False), self._log(f"[ok] Save exported -> {r['out_path']} ({r['files']} files)"))
            )
            self._worker.cancelled.connect(self._on_build_cancelled)
            self._worker.failed.connect(self._on_task_failed)
            self._worker.start()

        def _do_import_save(self, src_path: Path) -> None:
            if self._is_busy():
                return
            host = self.ip_edit.text().strip()
            if not host:
                self._select_page(2)
                QMessageBox.warning(self, TITLE_ID, UI_STRINGS[self._lang]["err_no_ip"])
                return
            ans = QMessageBox.question(
                self,
                TITLE_ID,
                UI_STRINGS[self._lang]["saves_confirm_import"],
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            profile = str(self.saves_profile_combo.currentData() or "default")
            port = int(self.port_spin.value())
            storage_root = self._current_storage_root()
            self._set_busy(True, f"Importing save -> PS5 ({profile})...")
            self._worker = TaskWorker(
                lambda emit: import_saves_to_ps5(
                    host,
                    port,
                    src_path,
                    profile=profile,
                    storage_root=storage_root,
                    progress_cb=lambda m: emit(50, m),
                )
            )
            self._worker.progress.connect(self._on_progress)
            self._worker.finished_ok.connect(
                lambda r: (
                    self._set_busy(False),
                    self._log(
                        f"[ok] Save imported -> {r['remote_dir']} ({r['files']} files"
                        + (f", backup: {r['backup_zip']})" if r.get("backup_zip") else ")")
                    ),
                )
            )
            self._worker.cancelled.connect(self._on_build_cancelled)
            self._worker.failed.connect(self._on_task_failed)
            self._worker.start()

        def _on_import_save_zip(self) -> None:
            zip_file, _ = QFileDialog.getOpenFileName(
                self, UI_STRINGS[self._lang]["btn_import_save_zip"], str(Path.home()), "ZIP Archive (*.zip)"
            )
            if zip_file:
                self._do_import_save(Path(zip_file))

        def _on_import_save_dir(self) -> None:
            folder = QFileDialog.getExistingDirectory(
                self, UI_STRINGS[self._lang]["btn_import_save_dir"], str(Path.home())
            )
            if folder:
                self._do_import_save(Path(folder))

        def _toggle_upd_card(self) -> None:
            self._upd_expanded = not self._upd_expanded
            self._upd_body.setVisible(self._upd_expanded)
            t = UI_STRINGS[self._lang]
            self.btn_toggle_upd.setText(f"{'▾' if self._upd_expanded else '▸'}  {t['card_update_title']}")

        def _toggle_saves_card(self) -> None:
            self._saves_expanded = not self._saves_expanded
            self._saves_body.setVisible(self._saves_expanded)
            t = UI_STRINGS[self._lang]
            self.btn_toggle_saves.setText(f"{'▾' if self._saves_expanded else '▸'}  {t['card_saves_title']}")

        def _toggle_bug_card(self) -> None:
            self._bug_expanded = not self._bug_expanded
            self._bug_body.setVisible(self._bug_expanded)
            t = UI_STRINGS[self._lang]
            self.btn_toggle_bug.setText(f"{'▾' if self._bug_expanded else '▸'}  {t['card_bug_title']}")

        def _refresh_bug_imgs_label(self) -> None:
            t = UI_STRINGS[self._lang]
            if not self._bug_images:
                self.lbl_bug_imgs.setText(t["lbl_bug_no_imgs"])
            else:
                names = ", ".join(p.name for p in self._bug_images[:3])
                if len(self._bug_images) > 3:
                    names += f" (+{len(self._bug_images) - 3})"
                self.lbl_bug_imgs.setText(f"{t['lbl_bug_imgs_count'].format(n=len(self._bug_images))}: {names}")

        def _on_bug_add_imgs(self) -> None:
            files, _ = QFileDialog.getOpenFileNames(
                self,
                UI_STRINGS[self._lang]["btn_bug_add_imgs"],
                str(Path.home()),
                "Images (*.png *.jpg *.jpeg *.webp)",
            )
            if files:
                existing = {p.resolve() for p in self._bug_images}
                for f in files:
                    p = Path(f)
                    if p.is_file() and p.resolve() not in existing:
                        self._bug_images.append(p)
                        existing.add(p.resolve())
                self._refresh_bug_imgs_label()

        def _on_bug_clear_imgs(self) -> None:
            self._bug_images.clear()
            self._refresh_bug_imgs_label()

        def _on_create_bug_report(self, *, open_github: bool) -> None:
            if self._is_busy():
                return
            host = self.ip_edit.text().strip()
            port = int(self.port_spin.value())
            storage_root = self._current_storage_root()
            title_dir = self._resolve_title_dir(is_win32=sys.platform == "win32")
            out_dir = title_dir / "bug_reports"
            title = self.bug_title_edit.text().strip()
            description = self.bug_desc_edit.toPlainText().strip()
            screenshots = list(self._bug_images)
            console_text = self.log_box.toPlainText()
            deploy_mode = "ffpkg" if self.chk_ffpkg.isChecked() else "loose"
            resolution = f"{self.res_combo.currentText()} @ {int(self.fps_combo.currentData() or 60)}Hz"
            frame_gen = self.fg_combo.currentText()

            self._set_busy(True, "Collecting PS5 logs & building diagnostic .zip...")
            self._worker = TaskWorker(
                lambda emit: create_bug_report_bundle(
                    out_dir=out_dir,
                    title=title,
                    description=description,
                    images=screenshots,
                    ps5_host=host or None,
                    ps5_port=port,
                    storage_root=storage_root,
                    builder_log_text=console_text,
                    config_summary={
                        "Deploy Mode": deploy_mode,
                        "Resolution": resolution,
                        "FrameGen": frame_gen,
                    },
                    progress_cb=lambda m: emit(50, m),
                )
            )
            self._worker.progress.connect(self._on_progress)
            self._worker.finished_ok.connect(
                lambda res: self._on_bug_report_done(res, open_github=open_github)
            )
            self._worker.cancelled.connect(self._on_build_cancelled)
            self._worker.failed.connect(self._on_task_failed)
            self._worker.start()

        def _on_bug_report_done(self, result: Any, *, open_github: bool) -> None:
            self._set_busy(False)
            zip_path = result.zip_path
            self._log(
                f"[bug] Bundle ready: {zip_path} "
                f"(ps5_logs={len(result.collected_logs)}, screenshots={len(result.attached_images)})"
            )
            open_folder_in_file_manager(zip_path.parent)
            if open_github:
                if open_url_in_browser(result.issue_url):
                    self._log(f"[bug] Opened GitHub Issue in browser -> {result.issue_url[:96]}...")
                else:
                    QDesktopServices.openUrl(QUrl(result.issue_url))
            QMessageBox.information(
                self,
                TITLE_ID,
                UI_STRINGS[self._lang]["bug_done_msg"].format(
                    zip_path=str(zip_path),
                    logs=len(result.collected_logs),
                    imgs=len(result.attached_images),
                ),
            )

        def _on_build(self, *, deploy_after: bool) -> None:
            if self._is_busy():
                return
            err_key = validate_decrypted_input(self.game_edit.text())
            if err_key is not None:
                self._select_page(0)
                self._log(f"[warn] {UI_STRINGS[self._lang][err_key]}")
                QMessageBox.warning(self, TITLE_ID, UI_STRINGS[self._lang][err_key])
                return
            cover_txt = self.cover_edit.text().strip()
            logo_txt = self.logo_edit.text().strip()
            if not (cover_txt and Path(cover_txt).is_file()):
                self._select_page(1)
                self._log(f"[warn] {UI_STRINGS[self._lang]['err_need_cover_logo']}")
                QMessageBox.warning(self, TITLE_ID, UI_STRINGS[self._lang]["err_need_cover_logo"])
                return
            if deploy_after and not self.chk_dry_run.isChecked() and not self.ip_edit.text().strip():
                self._select_page(2)
                self._log(f"[warn] {UI_STRINGS[self._lang]['err_no_ip']}")
                QMessageBox.warning(self, TITLE_ID, UI_STRINGS[self._lang]["err_no_ip"])
                return

            self._sync_sdk_env()
            sdk_dir = self._selected_sdk()
            is_win32 = sys.platform == "win32"
            game_source = Path(self.game_edit.text().strip()).expanduser()
            title_dir = self._resolve_title_dir(is_win32=is_win32)
            res = str(self.res_combo.currentData() or "2560x1440")
            hz = int(self.fps_combo.currentData() or 60)
            fg = str(self.fg_combo.currentData() or "off")
            layout = str(self.layout_combo.currentData() or "western")
            include_shaders = self.chk_pretranslate.isChecked()
            include_prompts = self.chk_prompts.isChecked()
            use_ffpkg = self.chk_ffpkg.isChecked()
            storage_root = self._current_storage_root()
            host = self.ip_edit.text().strip()
            port = int(self.port_spin.value())
            force = self.chk_force.isChecked()
            dry_run = self.chk_dry_run.isChecked()
            logo_path = Path(logo_txt) if (logo_txt and Path(logo_txt).is_file()) else None
            artwork_opts = ArtworkOptions(
                cover_image=Path(cover_txt),
                logo_image=logo_path,
                overlay_logo_on_icon=self.chk_logo_icon.isChecked(),
                overlay_logo_on_pic0=self.chk_logo_pic0.isChecked(),
            )
            self._set_busy(True, label="PS5 Build...")
            cancel_req = self._cancel_req

            def _check_cancel(msg: str = "Build cancelled by user.") -> None:
                if cancel_req is not None and cancel_req.requested():
                    raise BuildCancelled(msg)

            def _do_build(emit: Callable[[int, str], None]) -> Any:
                _check_cancel()
                prompts_dir, shaders_dir = self._resolve_aux_dirs(title_dir, layout, force_local=is_win32)
                ffpkg_out: Path | None = None
                effective_game: Path | None = game_source if game_source.is_dir() else None

                if is_win32:
                    emit(10, f"[WSL2] Building {TITLE_ID} ({res} @ {hz}Hz, fg={fg}, storage={storage_root})...")
                    scale = 0.72 if use_ffpkg else (0.88 if deploy_after else 1.0)
                    built_target = wsl_backend.run_full_build(
                        game_dir=game_source,
                        sdk_dir=sdk_dir,
                        title_dir=title_dir,
                        shaders_dir=shaders_dir,
                        prompts_dir=prompts_dir,
                        res=res,
                        hz=hz,
                        frame_gen=fg,
                        storage_root=storage_root,
                        include_prompts=include_prompts,
                        prompts_layout=layout,
                        include_shaders=include_shaders,
                        cover_image=artwork_opts.cover_image,
                        logo_image=artwork_opts.logo_image,
                        overlay_logo_on_icon=artwork_opts.overlay_logo_on_icon,
                        overlay_logo_on_pic0=artwork_opts.overlay_logo_on_pic0,
                        pack_ffpkg=False,
                        progress_cb=lambda pct, m: emit(int(pct * scale), m),
                        cancel_request=cancel_req,
                    )
                    _check_cancel("Build cancelled before .ffpkg packaging.")
                    if use_ffpkg:
                        emit(72, f"[ffpkg] Packing All-in-One UFS2 {TITLE_ID}.ffpkg...")
                        ffpkg_out = wsl_backend.run_ffpkg(
                            title_dir=title_dir,
                            game_dir=game_source,
                            sdk_dir=sdk_dir,
                            shaders_dir=shaders_dir,
                            prompts_dir=prompts_dir,
                            include_shaders=include_shaders,
                            include_prompts=include_prompts,
                            storage_root=storage_root,
                            progress_cb=lambda pct, m: emit(max(72, min(88 if deploy_after else 98, pct)), m),
                            cancel_request=None,
                        )
                else:
                    emit(10, f"[build] Building {TITLE_ID} ({res} @ {hz}Hz, fg={fg}, storage={storage_root})...")
                    effective_game = game_source
                    if effective_game.is_file() or (
                        not (effective_game / "exefs").is_dir()
                        and not (effective_game / "updates" / "458752" / "exefs").is_dir()
                    ):
                        effective_game = resolve_game_source(
                            effective_game,
                            work_dir=title_dir.parent / "extracted-dumps",
                            upstream_root=resolve_upstream_root(),
                            keys_path=None,
                            allow_encrypted=False,
                            log_cb=lambda m: emit(22, m),
                        )
                    _check_cancel()

                    built_target = run_build_pipeline(
                        game_dir=effective_game,
                        title_dir=title_dir,
                        res=res,
                        hz=hz,
                        frame_gen=fg,
                        storage_root=storage_root,
                        include_prompts=include_prompts,
                        prompts_layout=layout,
                        prompts_dir=prompts_dir,
                        include_shaders=include_shaders,
                        shaders_dir=shaders_dir,
                        artwork_options=artwork_opts,
                        keys_path=None,
                        log_cb=lambda m: emit(55, m),
                    )
                    _check_cancel("Build cancelled before .ffpkg packaging.")

                    if use_ffpkg:
                        emit(72, f"[ffpkg] Packing All-in-One UFS2 {TITLE_ID}.ffpkg...")
                        romfs_idx = next(
                            (
                                p
                                for p in (
                                    title_dir / "romfs-index.bin",
                                    title_dir / ".work" / "build" / TARGET_NAME / "romfs-index.bin",
                                    PROJECT_ROOT / "build" / TARGET_NAME / "romfs-index.bin",
                                )
                                if p.is_file()
                            ),
                            None,
                        )
                        ffpkg_out = build_ffpkg(
                            title_dir,
                            game_dir=effective_game,
                            romfs_index=romfs_idx,
                            shader_cache_dir=shaders_dir if include_shaders else None,
                            prompts_dir=prompts_dir if include_prompts and prompts_dir.is_dir() else None,
                            storage_root=storage_root,
                            include_shaders=include_shaders,
                            include_prompts=include_prompts,
                            progress_cb=lambda m: emit(84, m),
                        )

                if cancel_req is not None and not cancel_req.finish_build():
                    raise BuildCancelled("Build cancelled before FTP deployment.")

                if deploy_after:
                    emit(90, f"[ftp] Deploying to PS5 ({storage_root})...")
                    if use_ffpkg and ffpkg_out is not None:
                        ini_cand = title_dir / INI_NAME
                        deploy_ffpkg(
                            host,
                            port,
                            ffpkg_out,
                            storage_root=storage_root,
                            dkb_ini=ini_cand if ini_cand.is_file() else None,
                            dry_run=dry_run,
                            progress_cb=lambda m: emit(95, m),
                        )
                    else:
                        deploy_full_title(
                            host,
                            port,
                            title_dir,
                            storage_root=storage_root,
                            prompts_dir=prompts_dir,
                            prompts_layout=layout,
                            shader_cache_dir=shaders_dir,
                            game_dir=effective_game,
                            include_shaders=include_shaders,
                            include_prompts=include_prompts,
                            include_game=True,
                            force=force,
                            dry_run=dry_run,
                            progress_cb=lambda m: emit(95, m),
                        )
                emit(100, "[ok] Pipeline complete!")
                return ffpkg_out or built_target

            self._worker = TaskWorker(_do_build)
            self._worker.progress.connect(self._on_progress)
            self._worker.finished_ok.connect(self._on_build_done)
            self._worker.cancelled.connect(self._on_build_cancelled)
            self._worker.failed.connect(self._on_task_failed)
            self._worker.start()

        def _on_build_cancelled(self, message: str) -> None:
            self._set_busy(False)
            self._log(UI_STRINGS[self._lang]["log_cancelled"].format(msg=message))

        def _on_build_done(self, _res: Any) -> None:
            self.progress_bar.setValue(100)
            self._set_busy(False)
            self._log("[ok] PS5 build pipeline finished cleanly!")

        def _on_task_failed(self, err: str) -> None:
            self._set_busy(False)
            self._log(f"[err] {err}")

    return PS5ConnectDialog, PS5DkbBuilderWindow


try:
    PS5ConnectDialog, PS5DkbBuilderWindow = _build_qt_classes()
    _IMPORT_OK = True
except ImportError:
    _IMPORT_OK = False
    PS5ConnectDialog = object  # type: ignore[assignment,misc]
    PS5DkbBuilderWindow = object  # type: ignore[assignment,misc]


def launch_gui(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{APP_TITLE} — {APP_NAME}")
    parser.add_argument("--lang", choices=("es", "en"), default=None, help="Initial GUI language (es|en).")
    parser.add_argument("--no-modal", action="store_true", help="Skip startup PS5 FTP modal.")
    args, qt_args = parser.parse_known_args(argv)

    try:
        from PyQt6.QtWidgets import QApplication  # noqa: PLC0415
    except ImportError:
        lang = args.lang if args.lang in UI_STRINGS else "en"
        print(UI_STRINGS[lang]["missing_pyqt6"], file=sys.stderr)
        return 1

    app = QApplication.instance() or QApplication([sys.argv[0], *qt_args])
    win_cls = PS5DkbBuilderWindow if _IMPORT_OK else _build_qt_classes()[1]
    show_modal = False if args.no_modal else None
    win = win_cls(lang=args.lang, show_connect_modal=show_modal)
    win.show()
    return int(app.exec())


main = launch_gui


if __name__ == "__main__":
    raise SystemExit(launch_gui())
