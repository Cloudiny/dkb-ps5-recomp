# dkb-ps5-recomp — Bilingual ES/EN PyQt6 GUI for PS5DkbBuilder (Obsidian & Gold theme).
# SPDX-License-Identifier: GPL-3.0-or-later
"""Desktop GUI (PS5DkbBuilderWindow) for building and safely deploying PPSA99200."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from builder import PROJECT_ROOT, TITLE_ID, __version__
from builder.artwork import ArtworkOptions, generate_dkb_artwork
from builder.bc7_dds import generate_ps5_home_dds
from builder.cli import (
    _run_logged,
    collect_readiness,
    default_cli_prompts_dir,
    default_shaders_dir,
    default_title_dir,
    format_check_report,
    resolve_sdk_dir,
    resolve_upstream_root,
    run_build_pipeline,
    writable_work_root,
)
from builder.ftp_deploy import (
    STORAGE_LABELS,
    deploy_full_title,
    discover_ps5_storages,
    normalize_storage_root,
    prompts_dir_name_for_layout,
    storage_paths,
)
from builder.game_source import resolve_game_source

UI_STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "title": f"Donkey Kong Bananza — PS5DkbBuilder v{__version__} ({TITLE_ID})",
        "banner_title": "DONKEY KONG BANANZA",
        "subtitle": "Native PS5 Fat/Slim Packager & Save-Safe FTP Deployer",
        "badge": f"{TITLE_ID}  ·  v{__version__}",
        "lang_label": "Language:",
        "tab_main": "Build && PS5 Deploy",
        "tab_art": "PS5 Cover && Logo",
        "grp_paths": "1. Game Source (Folder or Archive) && Output",
        "game_dir": "Game Dump (Folder / File):",
        "game_placeholder": "Select extracted folder OR .nup / .nx / .xci / .nsp / .zip / .7z / .tar.gz",
        "browse_folder": "Folder...",
        "browse_file": "File...",
        "keys_file": "prod.keys (only .xci/.nsp):",
        "keys_placeholder": "Optional — auto-detected from ~/.switch/prod.keys",
        "browse": "Browse...",
        "title_dir": "PS5 Output Bundle:",
        "grp_cfg": "2. Display, Frame Gen && DualSense Prompts",
        "res": "Resolution:",
        "hz": "Refresh Rate (Hz):",
        "fg": "Frame Generation:",
        "fg_off": "Off",
        "fg_fsr3": "2x (AMD FSR 3.1)",
        "fg_tooltip": "60 Hz outputs 30 real -> 60 FPS (smooth 2x pacing); 120 Hz interpolates up to 60 -> 120 FPS.",
        "prompts_layout": "Prompt Layout:",
        "prompt_western": "PS5 Standard (✕ Confirm / ○ Cancel)",
        "prompt_nintendo": "Nintendo Layout (○ Confirm / ✕ Cancel)",
        "prompts_tooltip": "Generates DualSense Font/Font*.bfarc.zs icons and chooses Confirm/Cancel button order.",
        "grp_art": "Custom PS5 Cover && Logo Artwork (Optional — Never Bundled)",
        "cover_img": "Cover Image (PNG/JPG):",
        "logo_img": "Logo Image (PNG):",
        "art_auto_note": "Auto-fitted internally for PS5 Home Screen (icon0.png, pic0, pic1 + 4K BC7 DDS).",
        "btn_artwork": "Apply Artwork",
        "grp_ftp": "3. PS5 FTP Deployment (Protected: {data_root}/saves/)",
        "host": "PS5 IP / Host:",
        "port": "FTP Port:",
        "storage": "PS5 Storage:",
        "detect_storage": "Detect PS5 Drives...",
        "conn_eyebrow": "PLAYSTATION 5  ·  FTPSRV",
        "conn_title": "Connect to your PS5",
        "conn_desc": "Start ftpsrv on your PS5 to detect M.2 NVMe / USB drives and deploy directly.",
        "conn_pick_storage": "Storage detected — choose where to install game & saves:",
        "conn_use_storage": "Use selected storage",
        "conn_probe_btn": "Connect & Scan Drives",
        "conn_scanning": "Probing PS5 FTP storage roots...",
        "conn_found": "PS5 connected ({n} storage drives detected).",
        "conn_cancel": "Cancel",
        "dry_run": "Dry Run (no network)",
        "force": "Force re-upload (ignore SIZE)",
        "ftp_mandatory_note": "Mandatory bundle: deploys eboot.bin -> {title_root} and shader-cache/, PS prompts & game data -> {data_root} (skips unchanged files by SIZE).",
        "btn_check": "Check Environment",
        "btn_build": "Build PS5 Bundle",
        "btn_prompts": "Generate PS Prompts",
        "btn_deploy": "Deploy to PS5 (FTP)",
        "grp_log": "Live Build && Deployment Log",
        "need_game": "Select a valid game dump folder or supported container/archive file first.",
        "need_host": "Enter a PS5 IP/hostname (or enable Dry Run).",
        "busy": "Another operation is currently running.",
        "done": "Operation completed successfully.",
        "failed": "Operation failed:",
        "missing_pyqt6": (
            "PyQt6 is not installed. Install it (e.g. `pip install PyQt6`) to launch the GUI, "
            "or use `python3 -m builder.cli --help`."
        ),
    },
    "es": {
        "title": f"Donkey Kong Bananza — Constructor PS5DkbBuilder v{__version__} ({TITLE_ID})",
        "banner_title": "DONKEY KONG BANANZA",
        "subtitle": "Empaquetador Nativo PS5 Fat/Slim y Despliegue FTP Seguro",
        "badge": f"{TITLE_ID}  ·  v{__version__}",
        "lang_label": "Idioma:",
        "tab_main": "Compilación y Despliegue PS5",
        "tab_art": "Portada y Logo PS5",
        "grp_paths": "1. Origen del Juego (Carpeta o Archivo) y Salida",
        "game_dir": "Juego (Carpeta / Archivo):",
        "game_placeholder": "Elige carpeta descomprimida O archivo .nup / .nx / .xci / .nsp / .zip / .7z / .tar.gz",
        "browse_folder": "Carpeta...",
        "browse_file": "Archivo...",
        "keys_file": "prod.keys (solo .xci/.nsp):",
        "keys_placeholder": "Opcional — detección automática en ~/.switch/prod.keys",
        "browse": "Examinar...",
        "title_dir": "Paquete de Salida PS5:",
        "grp_cfg": "2. Pantalla, Frame Gen y Prompts DualSense",
        "res": "Resolución:",
        "hz": "Frecuencia (Hz):",
        "fg": "Generación de Cuadros:",
        "fg_off": "Desactivado",
        "fg_fsr3": "2x (AMD FSR 3.1)",
        "fg_tooltip": "En 60 Hz muestra 30 reales -> 60 FPS (ritmo 2x estable); en 120 Hz interpola hasta 60 -> 120 FPS.",
        "prompts_layout": "Disposición de Botones:",
        "prompt_western": "Estándar PS5 (✕ Confirmar / ○ Cancelar)",
        "prompt_nintendo": "Estilo Nintendo (○ Confirmar / ✕ Cancelar)",
        "prompts_tooltip": "Genera los iconos DualSense Font/Font*.bfarc.zs y define el orden Confirmar/Cancelar.",
        "grp_art": "Portada y Logo PS5 Personalizados (Opcional — Nunca Empaquetados)",
        "cover_img": "Imagen de Portada (PNG/JPG):",
        "logo_img": "Imagen de Logo (PNG):",
        "art_auto_note": "Ajuste y centrado automáticos internos para PS5 Home Screen (icon0.png, pic0, pic1 + DDS BC7 4K).",
        "btn_artwork": "Aplicar Portada/Logo",
        "grp_ftp": "3. Despliegue FTP en PS5 (Protegido: {data_root}/saves/)",
        "host": "IP / Host de PS5:",
        "port": "Puerto FTP:",
        "storage": "Almacenamiento PS5:",
        "detect_storage": "Detectar en PS5...",
        "conn_eyebrow": "PLAYSTATION 5  ·  FTPSRV",
        "conn_title": "Conectar a tu PS5",
        "conn_desc": "Inicia ftpsrv en tu PS5 para detectar SSD M.2 / USB y desplegar directamente.",
        "conn_pick_storage": "Almacenamiento detectado — elige dónde instalar juego y partidas:",
        "conn_use_storage": "Usar este almacenamiento",
        "conn_probe_btn": "Conectar y Escanear",
        "conn_scanning": "Escaneando unidades FTP en PS5...",
        "conn_found": "PS5 conectada ({n} unidades detectadas).",
        "conn_cancel": "Cancelar",
        "dry_run": "Simulación Dry Run (sin red)",
        "force": "Forzar reenvío (ignorar SIZE)",
        "ftp_mandatory_note": "Envío obligatorio: instala eboot.bin -> {title_root} y shader-cache/, prompts PS y datos -> {data_root} (omite iguales por SIZE).",
        "btn_check": "Verificar Entorno",
        "btn_build": "Compilar Paquete PS5",
        "btn_prompts": "Generar Prompts PS",
        "btn_deploy": "Desplegar en PS5 (FTP)",
        "grp_log": "Registro de Compilación y Despliegue en Vivo",
        "need_game": "Selecciona primero una carpeta del juego o un archivo compatible (.nup/.nx/.xci/.nsp/.zip/.7z).",
        "need_host": "Ingresa la IP/host de tu PS5 (o activa Dry Run).",
        "busy": "Ya hay una operación en curso.",
        "done": "Operación completada correctamente.",
        "failed": "La operación falló:",
        "missing_pyqt6": (
            "PyQt6 no está instalado. Instálalo (p. ej. `pip install PyQt6`) para abrir la GUI, "
            "o usa `python3 -m builder.cli --help`."
        ),
    },
}

# Obsidian & Burnished Gold desktop launcher theme.
DKB_STYLESHEET = """
QMainWindow {
    background-color: #16100a;
}
QWidget {
    color: #f2ead8;
    font-family: 'Segoe UI', 'SF Pro Text', 'Inter', 'Ubuntu', 'Noto Sans', sans-serif;
    font-size: 12.5px;
}
QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: #16100a;
    border: none;
}
QLabel {
    background: transparent;
    color: #e6dac4;
    font-weight: 500;
}
#BannerCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #231910, stop:0.6 #1b130c, stop:1 #16100a);
    border: 1px solid #6b5338;
    border-radius: 10px;
}
#BannerTitle {
    background: transparent;
    color: #f5c451;
    font-family: 'Cinzel', 'Georgia', 'DejaVu Serif', serif;
    font-size: 19px;
    font-weight: 800;
    letter-spacing: 1.4px;
}
#BannerSubtitle {
    background: transparent;
    color: #d6c8ad;
    font-size: 12.5px;
    font-weight: 500;
}
#VersionBadgePill {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2d2113, stop:1 #1a130a);
    border: 1px solid #a87e3c;
    border-radius: 12px;
    color: #f5c451;
    font-family: 'Cinzel', 'Georgia', 'DejaVu Serif', serif;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.9px;
    padding: 4px 12px;
}
QGroupBox {
    background-color: #1c150e;
    border: 1px solid #5c4932;
    border-radius: 9px;
    margin-top: 11px;
    padding: 10px 12px 9px 12px;
    font-size: 12.5px;
    font-weight: 800;
    color: #f5c451;
    letter-spacing: 0.3px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    top: 1px;
    padding: 0 7px;
    background-color: #16100a;
    color: #f5c451;
}
QTabWidget::pane {
    background-color: #16100a;
    border: 1px solid #5c4932;
    border-radius: 0px 9px 9px 9px;
    top: -1px;
    padding: 8px;
}
QTabBar::tab {
    background-color: #241b0f;
    border: 1px solid #5c4932;
    border-bottom: none;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    padding: 7px 20px;
    margin-right: 4px;
    font-size: 12.5px;
    font-weight: 700;
    color: #c9b99a;
}
QTabBar::tab:hover {
    background-color: #4e3d28;
    color: #ffffff;
}
QTabBar::tab:selected {
    background-color: #4e3d28;
    border: 1px solid #e5ab47;
    border-bottom: 1px solid #4e3d28;
    color: #ffffff;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #140f0a;
    border: 1px solid #5c4932;
    border-radius: 5px;
    padding: 5px 10px;
    min-height: 20px;
    color: #f2ead8;
    selection-background-color: #cc8b28;
    selection-color: #ffffff;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border: 1px solid #e5ab47;
    background-color: #19120b;
}
QLineEdit::placeholder {
    color: #8c7c65;
}
QComboBox QAbstractItemView {
    background-color: #19130b;
    border: 1px solid #e5ab47;
    selection-background-color: #cc8b28;
    selection-color: #ffffff;
    color: #f2ead8;
    padding: 4px;
    outline: none;
}
QComboBox QAbstractItemView::item {
    min-height: 24px;
    padding: 3px 8px;
}
QPlainTextEdit {
    background-color: #110c08;
    border: 1px solid #4a3a28;
    border-radius: 6px;
    padding: 8px 10px;
    color: #e8dec8;
    font-family: 'JetBrains Mono', 'Cascadia Mono', 'DejaVu Sans Mono', monospace;
    font-size: 11.5px;
    selection-background-color: #cc8b28;
    selection-color: #ffffff;
}
QCheckBox {
    background: transparent;
    color: #e6dac4;
    spacing: 8px;
    padding: 3px 2px;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #755c3e;
    background-color: #140f0a;
}
QCheckBox::indicator:hover {
    border-color: #e5ab47;
}
QCheckBox::indicator:checked {
    background-color: #cc8b28;
    border: 1px solid #f5c451;
}
QPushButton {
    background-color: #4e3d28;
    border: 1px solid #6b5338;
    border-radius: 6px;
    padding: 7px 14px;
    min-height: 20px;
    font-size: 12.5px;
    font-weight: 700;
    color: #f2ead8;
}
QPushButton:hover {
    background-color: #5c4830;
    border-color: #e5ab47;
    color: #ffffff;
}
QPushButton:pressed {
    background-color: #382c1d;
    border-color: #cc8b28;
}
QPushButton:disabled {
    color: #7a6e58;
    background-color: #2b2217;
    border-color: #3d2f1f;
}
QPushButton#primaryBtn {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #cc8b28, stop:0.5 #b3761e, stop:1 #8f5b12);
    border: 1px solid #e5ab47;
    border-radius: 7px;
    padding: 9px 18px;
    font-size: 13px;
    font-weight: 800;
    color: #ffffff;
    letter-spacing: 0.4px;
}
QPushButton#primaryBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #db9832, stop:0.5 #cc8b28, stop:1 #a66a16);
    border: 1px solid #ffffff;
    color: #ffffff;
}
QPushButton#primaryBtn:pressed {
    background-color: #6e440b;
    border: 1px solid #cc8b28;
}
QScrollBar:vertical {
    background: #16100a;
    width: 10px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #4e3d28;
    border-radius: 5px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #755c3e;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""

try:
    from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QThread, pyqtSignal
    from PyQt6.QtGui import (
        QColor,
        QIcon,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
    )
    from PyQt6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QDialog,
        QFileDialog,
        QFrame,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QPlainTextEdit,
        QPushButton,
        QScrollArea,
        QSpinBox,
        QTabWidget,
        QVBoxLayout,
        QWidget,
    )

    _IMPORT_OK = True
except ImportError:
    _IMPORT_OK = False
    QDialog = object  # type: ignore[assignment,misc]
    QMainWindow = object  # type: ignore[assignment,misc]
    QThread = object  # type: ignore[assignment,misc]
    QWidget = object  # type: ignore[assignment,misc]


def _import_pyqt6():
    """Runtime check for PyQt6 availability."""
    from PyQt6 import QtCore, QtWidgets  # noqa: PLC0415

    return QtCore, QtWidgets


if _IMPORT_OK:

    class _BananasCrestWidget(QWidget):
        """Vector 3-banana Donkey Kong Bananza crest matching the in-game PS5 menu."""

        def __init__(self, parent: QWidget | None = None) -> None:
            super().__init__(parent)
            self.setFixedSize(50, 44)

        def paintEvent(self, event: Any) -> None:  # noqa: N802
            del event
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

            def draw_banana(
                p0: QPointF,
                ctrl: QPointF,
                p1: QPointF,
                thickness: float,
                bright: bool,
            ) -> None:
                path = QPainterPath()
                path.moveTo(p0)
                path.quadTo(ctrl, p1)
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
                outer_ctrl = QPointF(
                    ctrl.x() + nx * thickness,
                    ctrl.y() + ny * thickness,
                )
                inner_ctrl = QPointF(
                    mid.x() - nx * thickness * 0.18,
                    mid.y() - ny * thickness * 0.18,
                )
                body = QPainterPath()
                body.moveTo(p0)
                body.quadTo(outer_ctrl, p1)
                body.quadTo(inner_ctrl, p0)
                body.closeSubpath()

                grad = QLinearGradient(p0, p1)
                grad.setColorAt(0.0, QColor("#e39d14"))
                grad.setColorAt(0.45, QColor("#fde338" if bright else "#f6c62b"))
                grad.setColorAt(1.0, QColor("#eaad19"))

                painter.setPen(QPen(QColor("#231206"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                painter.setBrush(grad)
                painter.drawPath(body)

                # Highlight rib along upper banana curve
                sheen = QPainterPath()
                sheen.moveTo(QPointF(p0.x() + (p1.x() - p0.x()) * 0.22, p0.y() + (p1.y() - p0.y()) * 0.22))
                sheen.quadTo(
                    QPointF(outer_ctrl.x() * 0.72 + mid.x() * 0.28, outer_ctrl.y() * 0.72 + mid.y() * 0.28),
                    QPointF(p0.x() + (p1.x() - p0.x()) * 0.80, p0.y() + (p1.y() - p0.y()) * 0.80),
                )
                painter.setPen(QPen(QColor(255, 252, 205, 165), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(sheen)

                # Dark brown banana tip
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#6d360d"))
                painter.drawEllipse(p1, 2.2, 2.2)

            stem = QPointF(15.0, 9.0)
            draw_banana(stem, QPointF(30.0, 12.0), QPointF(44.0, 22.0), 8.5, False)
            draw_banana(QPointF(14.0, 10.0), QPointF(24.0, 21.0), QPointF(37.0, 34.0), 9.5, True)
            draw_banana(QPointF(12.5, 11.0), QPointF(12.0, 26.0), QPointF(21.0, 40.0), 8.5, False)

            # Joined woody stem cap at top-left of cluster
            painter.setPen(QPen(QColor("#231206"), 1.6))
            painter.setBrush(QColor("#7d4414"))
            painter.drawRoundedRect(QRectF(9.5, 4.5, 8.5, 7.0), 2.5, 2.5)
            painter.end()

    def _make_ps_button_icon(shape: str, size: int = 20) -> QIcon:
        """Render crisp PlayStation Square/Triangle/Circle/Cross vector badge icons."""
        px = QPixmap(size, size)
        px.fill(Qt.GlobalColor.transparent)
        painter = QPainter(px)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Dark circular badge backdrop for clear contrast on both dark & gold buttons
        painter.setPen(QPen(QColor(255, 255, 255, 55), 1.0))
        painter.setBrush(QColor("#18100a"))
        painter.drawEllipse(QRectF(1.0, 1.0, size - 2.0, size - 2.0))

        c = size / 2.0
        r = size * 0.27
        if shape == "square":
            painter.setPen(QPen(QColor("#e882b8"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(c - r, c - r, r * 2.0, r * 2.0), 1.4, 1.4)
        elif shape == "triangle":
            painter.setPen(QPen(QColor("#46d6a6"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            tri = QPainterPath()
            tri.moveTo(c, c - r * 1.12)
            tri.lineTo(c + r * 1.08, c + r * 0.88)
            tri.lineTo(c - r * 1.08, c + r * 0.88)
            tri.closeSubpath()
            painter.drawPath(tri)
        elif shape == "circle":
            painter.setPen(QPen(QColor("#f66c60"), 2.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(c - r, c - r, r * 2.0, r * 2.0))
        elif shape == "cross":
            painter.setPen(QPen(QColor("#70b4fc"), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(c - r, c - r), QPointF(c + r, c + r))
            painter.drawLine(QPointF(c + r, c - r), QPointF(c - r, c + r))
        painter.end()
        return QIcon(px)

    class _BuilderWorker(QThread):
        """Background worker executing build, prompt generation, or FTP deployment."""

        log_line = pyqtSignal(str)
        finished_ok = pyqtSignal(str)
        finished_err = pyqtSignal(str)

        def __init__(self, fn: Callable[[Callable[[str], None]], str]) -> None:
            super().__init__()
            self._fn = fn

        def run(self) -> None:
            try:
                summary = self._fn(self.log_line.emit)
                self.finished_ok.emit(summary)
            except Exception as exc:  # noqa: BLE001
                self.finished_err.emit(str(exc))

    class _ConnectPs5Dialog(QDialog):
        """Obsidian & Gold dialog to probe ftpsrv and select PS5 target storage (/data, /mnt/ext1, USB)."""

        def __init__(
            self,
            parent: QWidget | None = None,
            *,
            lang: str = "en",
            initial_host: str = "",
            initial_port: int = 2121,
            initial_storage: str = "/data",
            probe_fn: Callable[[str, int], list[tuple[str, str, str]]] | None = None,
        ) -> None:
            super().__init__(parent)
            self._lang = lang if lang in UI_STRINGS else "en"
            self._probe_fn = probe_fn or (lambda h, p: discover_ps5_storages(h, p, timeout=6.0))
            self.selected_host = initial_host.strip()
            self.selected_port = initial_port
            self.selected_storage = normalize_storage_root(initial_storage)
            self._detected: list[tuple[str, str, str]] = [("/data", *STORAGE_LABELS["/data"])]
            self._probe_worker: _BuilderWorker | None = None
            self._awaiting_confirm = False

            t = UI_STRINGS[self._lang]
            self.setWindowTitle(t["conn_title"])
            self.setModal(True)
            self.setMinimumWidth(480)
            self.setStyleSheet(DKB_STYLESHEET)

            outer = QVBoxLayout(self)
            outer.setContentsMargins(16, 16, 16, 16)
            card = QFrame()
            card.setObjectName("BannerCard")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(18, 16, 18, 16)
            lay.setSpacing(10)

            eyebrow = QLabel(t["conn_eyebrow"])
            eyebrow.setStyleSheet("color: #f5c451; font-size: 11px; font-weight: 800; letter-spacing: 1px;")
            lay.addWidget(eyebrow)

            title = QLabel(t["conn_title"])
            title.setObjectName("BannerTitle")
            lay.addWidget(title)

            desc = QLabel(t["conn_desc"])
            desc.setObjectName("BannerSubtitle")
            desc.setWordWrap(True)
            lay.addWidget(desc)

            row_grid = QGridLayout()
            row_grid.setSpacing(8)
            row_grid.addWidget(QLabel(t["host"]), 0, 0)
            self.txt_ip = QLineEdit(initial_host.strip() or "192.168.1.50")
            row_grid.addWidget(self.txt_ip, 1, 0)
            row_grid.addWidget(QLabel(t["port"]), 0, 1)
            self.spn_ftp_port = QSpinBox()
            self.spn_ftp_port.setRange(1, 65535)
            self.spn_ftp_port.setValue(initial_port)
            self.spn_ftp_port.setFixedWidth(100)
            row_grid.addWidget(self.spn_ftp_port, 1, 1)
            row_grid.setColumnStretch(0, 1)
            lay.addLayout(row_grid)

            self.storage_panel = QWidget()
            sp_lay = QVBoxLayout(self.storage_panel)
            sp_lay.setContentsMargins(0, 4, 0, 0)
            sp_lay.setSpacing(6)
            lbl_pick = QLabel(t["conn_pick_storage"])
            lbl_pick.setWordWrap(True)
            sp_lay.addWidget(lbl_pick)
            self.cmb_detected = QComboBox()
            for storage_root, (lbl_es, lbl_en) in STORAGE_LABELS.items():
                self.cmb_detected.addItem(lbl_es if self._lang == "es" else lbl_en, storage_root)
            idx = self.cmb_detected.findData(self.selected_storage)
            if idx >= 0:
                self.cmb_detected.setCurrentIndex(idx)
            sp_lay.addWidget(self.cmb_detected)
            self.storage_panel.hide()
            lay.addWidget(self.storage_panel)

            self.lbl_status = QLabel("")
            self.lbl_status.setWordWrap(True)
            self.lbl_status.setStyleSheet("color: #f5c451; font-size: 12px;")
            lay.addWidget(self.lbl_status)

            btn_bar = QHBoxLayout()
            btn_bar.setSpacing(10)
            self.btn_cancel = QPushButton(t["conn_cancel"])
            self.btn_cancel.clicked.connect(self.reject)
            self.btn_go = QPushButton(t["conn_probe_btn"])
            self.btn_go.setObjectName("primaryBtn")
            self.btn_go.clicked.connect(self._on_go)
            btn_bar.addWidget(self.btn_cancel)
            btn_bar.addStretch(1)
            btn_bar.addWidget(self.btn_go)
            lay.addLayout(btn_bar)
            outer.addWidget(card)

        def _on_go(self) -> None:
            if self._awaiting_confirm:
                self.selected_host = self.txt_ip.text().strip()
                self.selected_port = int(self.spn_ftp_port.value())
                self.selected_storage = normalize_storage_root(str(self.cmb_detected.currentData() or "/data"))
                self.accept()
                return

            host = self.txt_ip.text().strip()
            port = int(self.spn_ftp_port.value())
            if not host:
                self.lbl_status.setText(UI_STRINGS[self._lang]["need_host"])
                return

            self.btn_go.setEnabled(False)
            self.lbl_status.setStyleSheet("color: #f5c451; font-size: 12px;")
            self.lbl_status.setText(UI_STRINGS[self._lang]["conn_scanning"])

            def _scan(log: Callable[[str], None]) -> str:
                del log
                self._detected = self._probe_fn(host, port)
                return str(len(self._detected))

            worker = _BuilderWorker(_scan)
            worker.finished_ok.connect(self._on_scan_ok)
            worker.finished_err.connect(self._on_scan_err)
            self._probe_worker = worker
            worker.start()

        def _on_scan_ok(self, count_str: str) -> None:
            self.btn_go.setEnabled(True)
            t = UI_STRINGS[self._lang]
            self.cmb_detected.clear()
            roots = [r for r, _, _ in self._detected]
            for root, lbl_es, lbl_en in self._detected:
                self.cmb_detected.addItem(lbl_es if self._lang == "es" else lbl_en, root)
            prefer = (
                self.selected_storage
                if self.selected_storage in roots
                else ("/mnt/ext1" if "/mnt/ext1" in roots else roots[0])
            )
            idx = self.cmb_detected.findData(prefer)
            self.cmb_detected.setCurrentIndex(idx if idx >= 0 else 0)
            self.storage_panel.show()
            self._awaiting_confirm = True
            self.btn_go.setText(t["conn_use_storage"])
            self.lbl_status.setStyleSheet("color: #6ce89c; font-size: 12px; font-weight: 700;")
            self.lbl_status.setText(t["conn_found"].format(n=count_str))

        def _on_scan_err(self, err: str) -> None:
            self.btn_go.setEnabled(True)
            self.lbl_status.setStyleSheet("color: #f66c60; font-size: 12px;")
            self.lbl_status.setText(f"{UI_STRINGS[self._lang]['failed']} {err}")


class PS5DkbBuilderWindow(QMainWindow):
    """Main bilingual ES/EN PyQt6 window for PS5DkbBuilder."""

    def __init__(self, lang: str = "en") -> None:
        if not _IMPORT_OK:
            raise RuntimeError(UI_STRINGS.get(lang, UI_STRINGS["en"])["missing_pyqt6"])
        super().__init__()
        self._lang = lang if lang in UI_STRINGS else "en"
        self._worker: Any | None = None
        self.resize(960, 900)
        self.setStyleSheet(DKB_STYLESHEET)
        self._init_ui()
        self.set_language(self._lang)

    def _init_ui(self) -> None:
        outer = QWidget(self)
        self.setCentralWidget(outer)
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(14, 12, 14, 12)
        outer_lay.setSpacing(8)

        # Header Banner Card (pinned at top, Obsidian & Burnished Gold style)
        banner = QFrame()
        banner.setObjectName("BannerCard")
        banner_lay = QHBoxLayout(banner)
        banner_lay.setContentsMargins(16, 10, 16, 10)
        banner_lay.setSpacing(12)

        self.bananas_crest = _BananasCrestWidget(banner)
        banner_lay.addWidget(self.bananas_crest, 0, Qt.AlignmentFlag.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.lbl_banner_title = QLabel()
        self.lbl_banner_title.setObjectName("BannerTitle")
        self.lbl_subtitle = QLabel()
        self.lbl_subtitle.setObjectName("BannerSubtitle")
        title_col.addWidget(self.lbl_banner_title)
        title_col.addWidget(self.lbl_subtitle)
        banner_lay.addLayout(title_col, 1)

        right_col = QVBoxLayout()
        right_col.setSpacing(5)
        right_col.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_badge = QLabel()
        self.lbl_badge.setObjectName("VersionBadgePill")
        self.lbl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_col.addWidget(self.lbl_badge)

        lang_row = QHBoxLayout()
        lang_row.setSpacing(6)
        self.lbl_lang = QLabel()
        self.cmb_lang = QComboBox()
        self.cmb_lang.addItem("English (EN)", "en")
        self.cmb_lang.addItem("Español (ES)", "es")
        self.cmb_lang.setCurrentIndex(0 if self._lang == "en" else 1)
        self.cmb_lang.currentIndexChanged.connect(self._on_lang_changed)
        lang_row.addWidget(self.lbl_lang)
        lang_row.addWidget(self.cmb_lang)
        right_col.addLayout(lang_row)
        banner_lay.addLayout(right_col)
        outer_lay.addWidget(banner)

        # Tabbed configuration panels (Obsidian & Gold QTabWidget — zero clipping/scrolling)
        self.tabs = QTabWidget(outer)
        outer_lay.addWidget(self.tabs, 3)

        tab_main = QWidget()
        root = QVBoxLayout(tab_main)
        root.setContentsMargins(6, 4, 6, 4)
        root.setSpacing(8)

        tab_art = QWidget()
        art_tab_lay = QVBoxLayout(tab_art)
        art_tab_lay.setContentsMargins(6, 4, 6, 4)
        art_tab_lay.setSpacing(8)

        self.tabs.addTab(tab_main, "")
        self.tabs.addTab(tab_art, "")

        # 1. Paths group (Folder OR File + optional prod.keys + writable Output Bundle)
        self.grp_paths = QGroupBox()
        paths_grid = QGridLayout(self.grp_paths)
        paths_grid.setHorizontalSpacing(10)
        paths_grid.setVerticalSpacing(8)
        paths_grid.setColumnStretch(1, 1)

        self.lbl_game_dir = QLabel()
        self.txt_game_dir = QLineEdit(os.environ.get("DKB_GAME_DIR", ""))
        self.btn_browse_game = QPushButton()
        self.btn_browse_game.clicked.connect(self._browse_game_dir)
        self.btn_browse_game_file = QPushButton()
        self.btn_browse_game_file.clicked.connect(self._browse_game_file)

        self.lbl_keys_file = QLabel()
        default_keys = Path.home() / ".switch" / "prod.keys"
        self.txt_keys_file = QLineEdit(str(default_keys) if default_keys.is_file() else "")
        self.btn_browse_keys = QPushButton()
        self.btn_browse_keys.clicked.connect(self._browse_keys_file)

        self.lbl_title_dir = QLabel()
        self.txt_title_dir = QLineEdit(str(default_title_dir()))
        self.btn_browse_title = QPushButton()
        self.btn_browse_title.clicked.connect(self._browse_title_dir)

        paths_grid.addWidget(self.lbl_game_dir, 0, 0)
        paths_grid.addWidget(self.txt_game_dir, 0, 1)
        paths_grid.addWidget(self.btn_browse_game, 0, 2)
        paths_grid.addWidget(self.btn_browse_game_file, 0, 3)

        paths_grid.addWidget(self.lbl_keys_file, 1, 0)
        paths_grid.addWidget(self.txt_keys_file, 1, 1, 1, 2)
        paths_grid.addWidget(self.btn_browse_keys, 1, 3)

        paths_grid.addWidget(self.lbl_title_dir, 2, 0)
        paths_grid.addWidget(self.txt_title_dir, 2, 1, 1, 2)
        paths_grid.addWidget(self.btn_browse_title, 2, 3)
        root.addWidget(self.grp_paths)

        # 2. Config group
        self.grp_cfg = QGroupBox()
        cfg_grid = QGridLayout(self.grp_cfg)
        cfg_grid.setHorizontalSpacing(12)
        cfg_grid.setVerticalSpacing(8)
        cfg_grid.setColumnStretch(1, 1)
        cfg_grid.setColumnStretch(3, 1)

        self.lbl_res = QLabel()
        self.cmb_res = QComboBox()
        self.cmb_res.addItems(["2560x1440", "1920x1080"])

        self.lbl_hz = QLabel()
        self.cmb_hz = QComboBox()
        self.cmb_hz.addItems(["60", "120"])

        self.lbl_fg = QLabel()
        self.cmb_fg = QComboBox()
        self.cmb_fg.addItem("Off", "off")
        self.cmb_fg.addItem("2x (AMD FSR 3.1)", "fsr3")

        self.lbl_prompts_layout = QLabel()
        self.cmb_prompts_layout = QComboBox()
        self.cmb_prompts_layout.addItem("PS5 Standard (✕ Confirm / ○ Cancel)", "western")
        self.cmb_prompts_layout.addItem("Nintendo Layout (○ Confirm / ✕ Cancel)", "nintendo")

        cfg_grid.addWidget(self.lbl_res, 0, 0)
        cfg_grid.addWidget(self.cmb_res, 0, 1)
        cfg_grid.addWidget(self.lbl_hz, 0, 2)
        cfg_grid.addWidget(self.cmb_hz, 0, 3)
        cfg_grid.addWidget(self.lbl_fg, 1, 0)
        cfg_grid.addWidget(self.cmb_fg, 1, 1)
        cfg_grid.addWidget(self.lbl_prompts_layout, 1, 2)
        cfg_grid.addWidget(self.cmb_prompts_layout, 1, 3)
        root.addWidget(self.grp_cfg)

        # 3. Custom Cover & Logo Artwork group (user-supplied, never bundled; auto-fitted internally)
        self.grp_art = QGroupBox()
        art_grid = QGridLayout(self.grp_art)
        art_grid.setHorizontalSpacing(10)
        art_grid.setVerticalSpacing(10)
        art_grid.setColumnStretch(1, 1)

        self.lbl_cover_img = QLabel()
        self.txt_cover_img = QLineEdit()
        self.btn_browse_cover = QPushButton()
        self.btn_browse_cover.clicked.connect(self._browse_cover_img)

        self.lbl_logo_img = QLabel()
        self.txt_logo_img = QLineEdit()
        self.btn_browse_logo = QPushButton()
        self.btn_browse_logo.clicked.connect(self._browse_logo_img)

        self.lbl_art_auto = QLabel()
        self.lbl_art_auto.setStyleSheet("color: #9e917b; font-size: 11px;")
        self.lbl_art_auto.setWordWrap(True)

        art_grid.addWidget(self.lbl_cover_img, 0, 0)
        art_grid.addWidget(self.txt_cover_img, 0, 1)
        art_grid.addWidget(self.btn_browse_cover, 0, 2)
        art_grid.addWidget(self.lbl_logo_img, 1, 0)
        art_grid.addWidget(self.txt_logo_img, 1, 1)
        art_grid.addWidget(self.btn_browse_logo, 1, 2)
        art_grid.addWidget(self.lbl_art_auto, 2, 0, 1, 2)
        self.btn_artwork = QPushButton()
        self.btn_artwork.setObjectName("primaryBtn")
        self.btn_artwork.clicked.connect(self._run_artwork)
        art_grid.addWidget(self.btn_artwork, 2, 2)
        art_tab_lay.addWidget(self.grp_art)
        art_tab_lay.addStretch(1)

        # 4. FTP group (storage selector + mandatory bundle cleanly deployed with SIZE skip)
        self.grp_ftp = QGroupBox()
        ftp_grid = QGridLayout(self.grp_ftp)
        ftp_grid.setHorizontalSpacing(10)
        ftp_grid.setVerticalSpacing(8)
        ftp_grid.setColumnStretch(1, 2)
        ftp_grid.setColumnStretch(3, 1)

        self.lbl_host = QLabel()
        self.txt_host = QLineEdit(os.environ.get("PS5_HOST", ""))
        self.txt_host.setPlaceholderText("192.168.1.50")
        self.lbl_port = QLabel()
        self.spn_port = QSpinBox()
        self.spn_port.setRange(1, 65535)
        self.spn_port.setValue(2121)
        self.btn_detect_storage = QPushButton()
        self.btn_detect_storage.clicked.connect(self._open_connect_dialog)

        self.lbl_storage = QLabel()
        self.cmb_storage = QComboBox()
        for storage_root, (lbl_es, lbl_en) in STORAGE_LABELS.items():
            self.cmb_storage.addItem(lbl_es if self._lang == "es" else lbl_en, storage_root)
        self.cmb_storage.currentIndexChanged.connect(self._on_storage_changed)

        self.chk_dry_run = QCheckBox()
        self.chk_force = QCheckBox()
        self.lbl_ftp_mandatory = QLabel()
        self.lbl_ftp_mandatory.setStyleSheet("color: #9e917b; font-size: 11px;")
        self.lbl_ftp_mandatory.setWordWrap(True)

        ftp_grid.addWidget(self.lbl_host, 0, 0)
        ftp_grid.addWidget(self.txt_host, 0, 1)
        ftp_grid.addWidget(self.lbl_port, 0, 2)
        ftp_grid.addWidget(self.spn_port, 0, 3)
        ftp_grid.addWidget(self.btn_detect_storage, 0, 4)
        ftp_grid.addWidget(self.lbl_storage, 1, 0)
        ftp_grid.addWidget(self.cmb_storage, 1, 1, 1, 4)
        ftp_grid.addWidget(self.chk_dry_run, 2, 0, 1, 2)
        ftp_grid.addWidget(self.chk_force, 2, 2, 1, 3)
        ftp_grid.addWidget(self.lbl_ftp_mandatory, 3, 0, 1, 5)
        root.addWidget(self.grp_ftp)

        # Action buttons with PlayStation □ △ ○ ✕ icons (always pinned and visible below cards)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.btn_check = QPushButton()
        self.btn_build = QPushButton()
        self.btn_build.setObjectName("primaryBtn")
        self.btn_prompts = QPushButton()
        self.btn_deploy = QPushButton()
        self.btn_deploy.setObjectName("primaryBtn")

        self.btn_check.setIcon(_make_ps_button_icon("square"))
        self.btn_build.setIcon(_make_ps_button_icon("triangle"))
        self.btn_prompts.setIcon(_make_ps_button_icon("circle"))
        self.btn_deploy.setIcon(_make_ps_button_icon("cross"))

        self.btn_check.clicked.connect(self._run_check)
        self.btn_build.clicked.connect(self._run_build)
        self.btn_prompts.clicked.connect(self._run_prompts)
        self.btn_deploy.clicked.connect(self._run_deploy)

        for btn in (self.btn_check, self.btn_build, self.btn_prompts, self.btn_deploy):
            btn.setIconSize(QSize(20, 20))
            btn_row.addWidget(btn)
        outer_lay.addLayout(btn_row)

        # Live log (pinned at bottom)
        self.grp_log = QGroupBox()
        log_layout = QVBoxLayout(self.grp_log)
        log_layout.setContentsMargins(8, 6, 8, 6)
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMinimumHeight(92)
        self.txt_log.setMaximumHeight(160)
        log_layout.addWidget(self.txt_log)
        outer_lay.addWidget(self.grp_log, 1)

    def _on_lang_changed(self) -> None:
        code = self.cmb_lang.currentData()
        if code in UI_STRINGS:
            self.set_language(code)

    def set_language(self, lang: str) -> None:
        """Update all visible labels, titles, and buttons to *lang* (``en`` or ``es``)."""
        self._lang = lang if lang in UI_STRINGS else "en"
        want_idx = 0 if self._lang == "en" else 1
        if self.cmb_lang.currentIndex() != want_idx:
            self.cmb_lang.blockSignals(True)
            self.cmb_lang.setCurrentIndex(want_idx)
            self.cmb_lang.blockSignals(False)
        t = UI_STRINGS[self._lang]
        self.setWindowTitle(t["title"])
        self.lbl_banner_title.setText(t["banner_title"])
        self.lbl_subtitle.setText(t["subtitle"])
        self.lbl_badge.setText(t["badge"])
        self.lbl_lang.setText(t["lang_label"])
        self.tabs.setTabText(0, t["tab_main"])
        self.tabs.setTabText(1, t["tab_art"])
        self.grp_paths.setTitle(t["grp_paths"])
        self.lbl_game_dir.setText(t["game_dir"])
        self.txt_game_dir.setPlaceholderText(t["game_placeholder"])
        self.btn_browse_game.setText(t["browse_folder"])
        self.btn_browse_game_file.setText(t["browse_file"])
        self.lbl_keys_file.setText(t["keys_file"])
        self.txt_keys_file.setPlaceholderText(t["keys_placeholder"])
        self.btn_browse_keys.setText(t["browse"])
        self.lbl_title_dir.setText(t["title_dir"])
        self.btn_browse_title.setText(t["browse"])
        self.grp_cfg.setTitle(t["grp_cfg"])
        self.lbl_res.setText(t["res"])
        self.lbl_hz.setText(t["hz"])
        self.lbl_fg.setText(t["fg"])
        self.cmb_fg.setItemText(0, t["fg_off"])
        self.cmb_fg.setItemText(1, t["fg_fsr3"])
        self.cmb_fg.setToolTip(t["fg_tooltip"])
        self.lbl_prompts_layout.setText(t["prompts_layout"])
        self.cmb_prompts_layout.setItemText(0, t["prompt_western"])
        self.cmb_prompts_layout.setItemText(1, t["prompt_nintendo"])
        self.cmb_prompts_layout.setToolTip(t["prompts_tooltip"])
        self.grp_art.setTitle(t["grp_art"])
        self.lbl_cover_img.setText(t["cover_img"])
        self.btn_browse_cover.setText(t["browse"])
        self.lbl_logo_img.setText(t["logo_img"])
        self.btn_browse_logo.setText(t["browse"])
        self.lbl_art_auto.setText(t["art_auto_note"])
        self.btn_artwork.setText(t["btn_artwork"])
        title_root, data_root = storage_paths(self._current_storage_root())
        self.grp_ftp.setTitle(t["grp_ftp"].format(data_root=data_root))
        self.lbl_host.setText(t["host"])
        self.lbl_port.setText(t["port"])
        self.btn_detect_storage.setText(t["detect_storage"])
        self.lbl_storage.setText(t["storage"])
        cur_storage_idx = self.cmb_storage.currentIndex()
        for i, (_, (lbl_es, lbl_en)) in enumerate(STORAGE_LABELS.items()):
            self.cmb_storage.setItemText(i, lbl_es if self._lang == "es" else lbl_en)
        if cur_storage_idx >= 0:
            self.cmb_storage.setCurrentIndex(cur_storage_idx)
        self.chk_dry_run.setText(t["dry_run"])
        self.chk_force.setText(t["force"])
        self.lbl_ftp_mandatory.setText(
            t["ftp_mandatory_note"].format(title_root=title_root, data_root=data_root)
        )
        self.btn_check.setText(t["btn_check"])
        self.btn_build.setText(t["btn_build"])
        self.btn_prompts.setText(t["btn_prompts"])
        self.btn_deploy.setText(t["btn_deploy"])
        self.grp_log.setTitle(t["grp_log"])

    def _append_log(self, text: str) -> None:
        self.txt_log.appendPlainText(text)

    def _set_busy(self, busy: bool) -> None:
        for btn in (self.btn_check, self.btn_build, self.btn_prompts, self.btn_artwork, self.btn_deploy):
            btn.setEnabled(not busy)

    def _start_worker(self, task: Callable[[Callable[[str], None]], str]) -> None:
        t = UI_STRINGS[self._lang]
        if self._worker is not None and self._worker.isRunning():
            self._append_log(t["busy"])
            return
        self._set_busy(True)
        worker = _BuilderWorker(task)
        worker.log_line.connect(self._append_log)
        worker.finished_ok.connect(self._on_worker_ok)
        worker.finished_err.connect(self._on_worker_err)
        self._worker = worker
        worker.start()

    def _on_worker_ok(self, msg: str) -> None:
        self._set_busy(False)
        self._append_log(f"[OK] {msg or UI_STRINGS[self._lang]['done']}")

    def _on_worker_err(self, err: str) -> None:
        self._set_busy(False)
        self._append_log(f"[ERR] {UI_STRINGS[self._lang]['failed']} {err}")

    def _browse_game_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, UI_STRINGS[self._lang]["game_dir"])
        if chosen:
            self.txt_game_dir.setText(chosen)

    def _browse_game_file(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            UI_STRINGS[self._lang]["game_dir"],
            "",
            "Game Dumps & Archives (*.nup *.nx *.xci *.nsp *.zip *.7z *.tar *.tar.gz *.tgz *.tar.xz *.tar.bz2);;All Files (*)",
        )
        if chosen:
            self.txt_game_dir.setText(chosen)

    def _browse_keys_file(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            UI_STRINGS[self._lang]["keys_file"],
            "",
            "Keys (*.keys);;All Files (*)",
        )
        if chosen:
            self.txt_keys_file.setText(chosen)

    def _browse_title_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, UI_STRINGS[self._lang]["title_dir"])
        if chosen:
            self.txt_title_dir.setText(chosen)

    def _browse_cover_img(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            UI_STRINGS[self._lang]["cover_img"],
            "",
            "Images (*.png *.jpg *.jpeg *.webp);;All Files (*)",
        )
        if chosen:
            self.txt_cover_img.setText(chosen)

    def _browse_logo_img(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            UI_STRINGS[self._lang]["logo_img"],
            "",
            "Images (*.png *.webp);;All Files (*)",
        )
        if chosen:
            self.txt_logo_img.setText(chosen)

    def _current_artwork_options(self) -> ArtworkOptions | None:
        cover_txt = self.txt_cover_img.text().strip()
        logo_txt = self.txt_logo_img.text().strip()
        if not cover_txt and not logo_txt:
            return None
        return ArtworkOptions(
            cover_image=Path(cover_txt) if cover_txt else None,
            logo_image=Path(logo_txt) if logo_txt else None,
        )

    def _current_keys_path(self) -> Path | None:
        txt = self.txt_keys_file.text().strip()
        return Path(txt) if txt else None

    def _current_storage_root(self) -> str:
        return normalize_storage_root(str(self.cmb_storage.currentData() or "/data"))

    def _on_storage_changed(self) -> None:
        t = UI_STRINGS[self._lang]
        title_root, data_root = storage_paths(self._current_storage_root())
        self.grp_ftp.setTitle(t["grp_ftp"].format(data_root=data_root))
        self.lbl_ftp_mandatory.setText(
            t["ftp_mandatory_note"].format(title_root=title_root, data_root=data_root)
        )

    def _open_connect_dialog(self) -> None:
        dlg = _ConnectPs5Dialog(
            self,
            lang=self._lang,
            initial_host=self.txt_host.text().strip(),
            initial_port=int(self.spn_port.value()),
            initial_storage=self._current_storage_root(),
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.selected_host:
                self.txt_host.setText(dlg.selected_host)
            self.spn_port.setValue(dlg.selected_port)
            idx = self.cmb_storage.findData(dlg.selected_storage)
            if idx >= 0:
                self.cmb_storage.setCurrentIndex(idx)
            self._on_storage_changed()

    def _run_artwork(self) -> None:
        title_dir = Path(self.txt_title_dir.text().strip() or str(default_title_dir()))
        opts = self._current_artwork_options()

        def _task(log: Callable[[str], None]) -> str:
            out_dir = title_dir / "sce_sys"
            written = generate_dkb_artwork(out_dir, options=opts)
            log(f"Generated PS5 PNG artwork in {out_dir}: {', '.join(sorted(written.keys()))}")
            log("Encoding 4K DX10 BC7_UNORM DDS covers (pic0.dds, pic1.dds) for PS5 Home Screen...")
            dds_written = generate_ps5_home_dds(out_dir, options=opts)
            log(f"Generated 4K BC7 DDS covers: {', '.join(sorted(dds_written.keys()))}")
            return str(out_dir)

        self._start_worker(_task)

    def _run_check(self) -> None:
        lang = self._lang

        def _task(log: Callable[[str], None]) -> str:
            report, _ = format_check_report(collect_readiness(), lang=lang)
            for line in report.splitlines():
                log(line)
            return UI_STRINGS[lang]["done"]

        self._start_worker(_task)

    def _resolve_aux_dirs(self, title_dir: Path, prompts_layout: str) -> tuple[Path, Path]:
        """Keep generated prompts & shader-cache inside *title_dir* when using a custom output path."""
        custom = title_dir.resolve() != default_title_dir().resolve()
        prompts_name = prompts_dir_name_for_layout(prompts_layout)
        local_prompts = title_dir / prompts_name
        local_shaders = title_dir / "shader-cache"
        prompts_dir = local_prompts if (custom or local_prompts.is_dir()) else default_cli_prompts_dir(prompts_layout)
        shaders_dir = local_shaders if (custom or (local_shaders / "shader-cache.pack").is_file()) else default_shaders_dir()
        return prompts_dir, shaders_dir

    def _run_build(self) -> None:
        t = UI_STRINGS[self._lang]
        game_text = self.txt_game_dir.text().strip()
        if not game_text or not Path(game_text).expanduser().exists():
            self._append_log(f"[ERR] {t['need_game']}")
            return

        game_source = Path(game_text).expanduser()
        title_dir = Path(self.txt_title_dir.text().strip() or str(default_title_dir()))
        keys_path = self._current_keys_path()
        res = self.cmb_res.currentText()
        hz = int(self.cmb_hz.currentText())
        fg = str(self.cmb_fg.currentData() or "off")
        storage_root = self._current_storage_root()
        prompts_layout = str(self.cmb_prompts_layout.currentData() or "western")
        prompts_dir, shaders_dir = self._resolve_aux_dirs(title_dir, prompts_layout)
        artwork_opts = self._current_artwork_options()

        def _task(log: Callable[[str], None]) -> str:
            log(f"Building {TITLE_ID} ({res} @ {hz}Hz, frame_gen={fg}, storage={storage_root}) from {game_source.name}...")
            eboot = run_build_pipeline(
                game_dir=game_source,
                title_dir=title_dir,
                res=res,
                hz=hz,
                frame_gen=fg,
                storage_root=storage_root,
                include_prompts=True,
                prompts_layout=prompts_layout,
                prompts_dir=prompts_dir,
                include_shaders=True,
                shaders_dir=shaders_dir,
                artwork_options=artwork_opts,
                keys_path=keys_path,
                log_cb=log,
            )
            return str(eboot)

        self._start_worker(_task)

    def _run_prompts(self) -> None:
        t = UI_STRINGS[self._lang]
        game_text = self.txt_game_dir.text().strip()
        if not game_text or not Path(game_text).expanduser().exists():
            self._append_log(f"[ERR] {t['need_game']}")
            return
        game_source = Path(game_text).expanduser()
        title_dir = Path(self.txt_title_dir.text().strip() or str(default_title_dir()))
        keys_path = self._current_keys_path()
        layout = str(self.cmb_prompts_layout.currentData() or "western")
        out_dir, _ = self._resolve_aux_dirs(title_dir, layout)

        def _task(log: Callable[[str], None]) -> str:
            upstream_root = resolve_upstream_root()
            effective = game_source
            if effective.is_file() or not (effective / "exefs").is_dir():
                effective = resolve_game_source(
                    effective,
                    work_dir=title_dir.parent / "extracted-dumps",
                    upstream_root=upstream_root,
                    keys_path=keys_path,
                    log_cb=log,
                )
            env = os.environ.copy()
            env["DKB_PS5_SDK_SRC"] = str(resolve_sdk_dir())
            env["DKB_UPSTREAM_SRC"] = str(upstream_root)
            cmd = [
                sys.executable,
                str(PROJECT_ROOT / "scripts" / "gen_ps_prompts.py"),
                "--romfs-dir",
                str(effective),
                "--out-dir",
                str(out_dir),
                "--layout",
                layout,
            ]
            _run_logged(cmd, cwd=writable_work_root(), env=env, log_cb=log)
            return str(out_dir)

        self._start_worker(_task)

    def _run_deploy(self) -> None:
        t = UI_STRINGS[self._lang]
        host = self.txt_host.text().strip()
        dry_run = self.chk_dry_run.isChecked()
        if not dry_run and not host:
            self._append_log(f"[ERR] {t['need_host']}")
            return

        port = int(self.spn_port.value())
        title_dir = Path(self.txt_title_dir.text().strip() or str(default_title_dir()))
        force = self.chk_force.isChecked()
        storage_root = self._current_storage_root()
        prompts_layout = str(self.cmb_prompts_layout.currentData() or "western")
        prompts_dir, shaders_dir = self._resolve_aux_dirs(title_dir, prompts_layout)

        def _task(log: Callable[[str], None]) -> str:
            res = deploy_full_title(
                host=host,
                port=port,
                title_dir=title_dir,
                storage_root=storage_root,
                prompts_dir=prompts_dir,
                prompts_layout=prompts_layout,
                shader_cache_dir=shaders_dir,
                include_shaders=True,
                include_prompts=True,
                include_game=True,
                force=force,
                dry_run=dry_run,
                progress_cb=log,
            )
            return f"uploaded={len(res.uploaded)}, skipped={len(res.skipped)}, dry_run={res.dry_run}"

        self._start_worker(_task)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Launch PS5DkbBuilder PyQt6 desktop GUI.")
    parser.add_argument("--lang", choices=("en", "es"), default="en", help="Initial GUI language (en|es).")
    args = parser.parse_args(argv)

    try:
        _, qt_widgets = _import_pyqt6()
    except ImportError:
        print(UI_STRINGS[args.lang]["missing_pyqt6"], file=sys.stderr)
        return 1

    app = qt_widgets.QApplication.instance() or qt_widgets.QApplication(sys.argv[:1])
    win = PS5DkbBuilderWindow(lang=args.lang)
    win.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
