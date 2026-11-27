# dkb-ps5-recomp — Bilingual ES/EN PyQt6 GUI for PS5DkbBuilder.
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
from builder.cli import (
    collect_readiness,
    format_check_report,
    run_build_pipeline,
)
from builder.ftp_deploy import (
    DEFAULT_PROMPTS_DIR,
    DEFAULT_SHADER_CACHE_DIR,
    DEFAULT_TITLE_DIR,
    default_prompts_dir,
    deploy_full_title,
)

UI_STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "title": f"Donkey Kong Bananza — PS5DkbBuilder v{__version__} ({TITLE_ID})",
        "subtitle": "Native PS5 Fat/Slim Packager & Save-Safe FTP Deployer",
        "lang_label": "Language:",
        "grp_paths": "1. External Game Dump & Output",
        "game_dir": "External Game Folder:",
        "browse": "Browse...",
        "title_dir": "PS5 Output Bundle:",
        "grp_cfg": "2. Display, Frame Gen & DualSense Prompts",
        "res": "Resolution:",
        "hz": "Refresh Rate (Hz):",
        "fg": "Frame Generation:",
        "prompts_layout": "Prompt Layout:",
        "grp_art": "3. Custom PS5 Cover & Logo Artwork (Optional — Never Bundled)",
        "cover_img": "Cover Image (PNG/JPG):",
        "logo_img": "Logo Image (PNG):",
        "art_fit": "Fit Mode:",
        "art_zoom": "Cover Zoom:",
        "art_pan_y": "Cover Pan Y:",
        "logo_scale": "Logo Scale:",
        "logo_off_y": "Logo Offset Y:",
        "btn_artwork": "Apply Artwork",
        "grp_ftp": "4. PS5 FTP Deployment (Protected: /data/dkb-ps5/saves/)",
        "host": "PS5 IP / Host:",
        "port": "FTP Port:",
        "dry_run": "Dry Run (no network)",
        "force": "Force re-upload (ignore SIZE)",
        "inc_shaders": "Include shader-cache/",
        "inc_prompts": "Include romfs-patches-ps/ (PlayStation prompts)",
        "btn_check": "Check Environment",
        "btn_build": "Build PS5 Bundle",
        "btn_prompts": "Generate PS Prompts",
        "btn_deploy": "Deploy to PS5 (FTP)",
        "grp_log": "Live Build & Deployment Log",
        "need_game": "Select a valid external game folder first.",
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
        "subtitle": "Empaquetador Nativo PS5 Fat/Slim y Despliegue FTP Seguro",
        "lang_label": "Idioma:",
        "grp_paths": "1. Volcado Externo del Juego y Salida",
        "game_dir": "Carpeta Externa del Juego:",
        "browse": "Examinar...",
        "title_dir": "Paquete de Salida PS5:",
        "grp_cfg": "2. Pantalla, Frame Gen y Prompts DualSense",
        "res": "Resolución:",
        "hz": "Frecuencia (Hz):",
        "fg": "Generación de Cuadros:",
        "prompts_layout": "Disposición de Botones:",
        "grp_art": "3. Portada y Logo PS5 Personalizados (Opcional — Nunca Empaquetados)",
        "cover_img": "Imagen de Portada (PNG/JPG):",
        "logo_img": "Imagen de Logo (PNG):",
        "art_fit": "Ajuste:",
        "art_zoom": "Zoom Portada:",
        "art_pan_y": "Desplazamiento Y:",
        "logo_scale": "Escala Logo:",
        "logo_off_y": "Posición Y Logo:",
        "btn_artwork": "Aplicar Portada/Logo",
        "grp_ftp": "4. Despliegue FTP en PS5 (Protegido: /data/dkb-ps5/saves/)",
        "host": "IP / Host de PS5:",
        "port": "Puerto FTP:",
        "dry_run": "Simulación Dry Run (sin red)",
        "force": "Forzar reenvío (ignorar SIZE)",
        "inc_shaders": "Incluir shader-cache/",
        "inc_prompts": "Incluir romfs-patches-ps/ (prompts PlayStation)",
        "btn_check": "Verificar Entorno",
        "btn_build": "Compilar Paquete PS5",
        "btn_prompts": "Generar Prompts PS",
        "btn_deploy": "Desplegar en PS5 (FTP)",
        "grp_log": "Registro de Compilación y Despliegue en Vivo",
        "need_game": "Selecciona primero una carpeta externa válida del juego.",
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

DKB_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0B1210;
    color: #F4F0E0;
    font-family: "Noto Sans", "Segoe UI", sans-serif;
    font-size: 13px;
}
QGroupBox {
    background-color: #13201B;
    border: 1px solid #264236;
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px;
    font-weight: bold;
    color: #F5B700;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
    background-color: #0E1814;
    border: 1px solid #2D4F40;
    border-radius: 5px;
    padding: 5px 8px;
    color: #F4F0E0;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #2EE6A6;
}
QPushButton {
    background-color: #1B3028;
    border: 1px solid #2EE6A6;
    border-radius: 6px;
    padding: 8px 14px;
    color: #2EE6A6;
    font-weight: bold;
}
QPushButton:hover {
    background-color: #234035;
}
QPushButton#primaryBtn {
    background-color: #F5B700;
    border: 1px solid #F5B700;
    color: #0B1210;
}
QPushButton#primaryBtn:hover {
    background-color: #FFC933;
}
QPushButton:disabled {
    opacity: 0.45;
}
"""

try:
    from PyQt6.QtCore import QThread, pyqtSignal
    from PyQt6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QFileDialog,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QPlainTextEdit,
        QPushButton,
        QSpinBox,
        QVBoxLayout,
        QWidget,
    )

    _IMPORT_OK = True
except ImportError:
    _IMPORT_OK = False
    QMainWindow = object  # type: ignore[assignment,misc]
    QThread = object  # type: ignore[assignment,misc]


def _import_pyqt6():
    """Runtime check for PyQt6 availability."""
    from PyQt6 import QtCore, QtWidgets  # noqa: PLC0415

    return QtCore, QtWidgets


if _IMPORT_OK:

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


class PS5DkbBuilderWindow(QMainWindow):
    """Main bilingual ES/EN PyQt6 window for PS5DkbBuilder."""

    def __init__(self, lang: str = "en") -> None:
        if not _IMPORT_OK:
            raise RuntimeError(UI_STRINGS.get(lang, UI_STRINGS["en"])["missing_pyqt6"])
        super().__init__()
        self._lang = lang if lang in UI_STRINGS else "en"
        self._worker: Any | None = None
        self.resize(860, 700)
        self.setStyleSheet(DKB_STYLESHEET)
        self._init_ui()
        self.set_language(self._lang)

    def _init_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(10)

        # Header + Language toggle
        hdr_row = QHBoxLayout()
        self.lbl_subtitle = QLabel()
        self.lbl_subtitle.setStyleSheet("color: #2EE6A6; font-size: 14px; font-weight: bold;")
        hdr_row.addWidget(self.lbl_subtitle, 1)
        self.lbl_lang = QLabel()
        self.cmb_lang = QComboBox()
        self.cmb_lang.addItem("English (EN)", "en")
        self.cmb_lang.addItem("Español (ES)", "es")
        self.cmb_lang.setCurrentIndex(0 if self._lang == "en" else 1)
        self.cmb_lang.currentIndexChanged.connect(self._on_lang_changed)
        hdr_row.addWidget(self.lbl_lang)
        hdr_row.addWidget(self.cmb_lang)
        root.addLayout(hdr_row)

        # 1. Paths group
        self.grp_paths = QGroupBox()
        paths_grid = QGridLayout(self.grp_paths)
        self.lbl_game_dir = QLabel()
        self.txt_game_dir = QLineEdit(os.environ.get("DKB_GAME_DIR", ""))
        self.btn_browse_game = QPushButton()
        self.btn_browse_game.clicked.connect(self._browse_game_dir)

        self.lbl_title_dir = QLabel()
        self.txt_title_dir = QLineEdit(str(DEFAULT_TITLE_DIR))

        paths_grid.addWidget(self.lbl_game_dir, 0, 0)
        paths_grid.addWidget(self.txt_game_dir, 0, 1)
        paths_grid.addWidget(self.btn_browse_game, 0, 2)
        paths_grid.addWidget(self.lbl_title_dir, 1, 0)
        paths_grid.addWidget(self.txt_title_dir, 1, 1, 1, 2)
        root.addWidget(self.grp_paths)

        # 2. Config group
        self.grp_cfg = QGroupBox()
        cfg_grid = QGridLayout(self.grp_cfg)
        self.lbl_res = QLabel()
        self.cmb_res = QComboBox()
        self.cmb_res.addItems(["1920x1080", "2560x1440"])

        self.lbl_hz = QLabel()
        self.cmb_hz = QComboBox()
        self.cmb_hz.addItems(["60", "120"])

        self.lbl_fg = QLabel()
        self.cmb_fg = QComboBox()
        self.cmb_fg.addItems(["off", "fsr3"])

        self.lbl_prompts_layout = QLabel()
        self.cmb_prompts_layout = QComboBox()
        self.cmb_prompts_layout.addItems(["western", "nintendo"])

        cfg_grid.addWidget(self.lbl_res, 0, 0)
        cfg_grid.addWidget(self.cmb_res, 0, 1)
        cfg_grid.addWidget(self.lbl_hz, 0, 2)
        cfg_grid.addWidget(self.cmb_hz, 0, 3)
        cfg_grid.addWidget(self.lbl_fg, 1, 0)
        cfg_grid.addWidget(self.cmb_fg, 1, 1)
        cfg_grid.addWidget(self.lbl_prompts_layout, 1, 2)
        cfg_grid.addWidget(self.cmb_prompts_layout, 1, 3)
        root.addWidget(self.grp_cfg)

        # 3. Custom Cover & Logo Artwork group (user-supplied, never bundled)
        self.grp_art = QGroupBox()
        art_grid = QGridLayout(self.grp_art)
        self.lbl_cover_img = QLabel()
        self.txt_cover_img = QLineEdit()
        self.btn_browse_cover = QPushButton()
        self.btn_browse_cover.clicked.connect(self._browse_cover_img)

        self.lbl_logo_img = QLabel()
        self.txt_logo_img = QLineEdit()
        self.btn_browse_logo = QPushButton()
        self.btn_browse_logo.clicked.connect(self._browse_logo_img)

        self.lbl_art_fit = QLabel()
        self.cmb_art_fit = QComboBox()
        self.cmb_art_fit.addItems(["cover", "contain"])

        self.lbl_art_zoom = QLabel()
        self.spn_art_zoom = QDoubleSpinBox()
        self.spn_art_zoom.setRange(1.0, 2.5)
        self.spn_art_zoom.setSingleStep(0.05)
        self.spn_art_zoom.setValue(1.0)

        self.lbl_art_pan_y = QLabel()
        self.spn_art_pan_y = QDoubleSpinBox()
        self.spn_art_pan_y.setRange(-0.5, 0.5)
        self.spn_art_pan_y.setSingleStep(0.05)
        self.spn_art_pan_y.setValue(0.0)

        self.lbl_logo_scale = QLabel()
        self.spn_logo_scale = QDoubleSpinBox()
        self.spn_logo_scale.setRange(0.25, 1.0)
        self.spn_logo_scale.setSingleStep(0.05)
        self.spn_logo_scale.setValue(0.86)

        self.lbl_logo_off_y = QLabel()
        self.spn_logo_off_y = QDoubleSpinBox()
        self.spn_logo_off_y.setRange(-0.5, 0.5)
        self.spn_logo_off_y.setSingleStep(0.05)
        self.spn_logo_off_y.setValue(0.30)

        art_grid.addWidget(self.lbl_cover_img, 0, 0)
        art_grid.addWidget(self.txt_cover_img, 0, 1, 1, 4)
        art_grid.addWidget(self.btn_browse_cover, 0, 5)
        art_grid.addWidget(self.lbl_logo_img, 1, 0)
        art_grid.addWidget(self.txt_logo_img, 1, 1, 1, 4)
        art_grid.addWidget(self.btn_browse_logo, 1, 5)
        art_grid.addWidget(self.lbl_art_fit, 2, 0)
        art_grid.addWidget(self.cmb_art_fit, 2, 1)
        art_grid.addWidget(self.lbl_art_zoom, 2, 2)
        art_grid.addWidget(self.spn_art_zoom, 2, 3)
        art_grid.addWidget(self.lbl_art_pan_y, 2, 4)
        art_grid.addWidget(self.spn_art_pan_y, 2, 5)
        art_grid.addWidget(self.lbl_logo_scale, 3, 0)
        art_grid.addWidget(self.spn_logo_scale, 3, 1)
        art_grid.addWidget(self.lbl_logo_off_y, 3, 2)
        art_grid.addWidget(self.spn_logo_off_y, 3, 3)
        self.btn_artwork = QPushButton()
        self.btn_artwork.clicked.connect(self._run_artwork)
        art_grid.addWidget(self.btn_artwork, 3, 4, 1, 2)
        root.addWidget(self.grp_art)

        # 4. FTP group
        self.grp_ftp = QGroupBox()
        ftp_grid = QGridLayout(self.grp_ftp)
        self.lbl_host = QLabel()
        self.txt_host = QLineEdit(os.environ.get("PS5_HOST", ""))
        self.txt_host.setPlaceholderText("192.168.1.50")
        self.lbl_port = QLabel()
        self.spn_port = QSpinBox()
        self.spn_port.setRange(1, 65535)
        self.spn_port.setValue(2121)

        self.chk_dry_run = QCheckBox()
        self.chk_force = QCheckBox()
        self.chk_shaders = QCheckBox()
        self.chk_prompts = QCheckBox()
        self.chk_prompts.setChecked(True)

        ftp_grid.addWidget(self.lbl_host, 0, 0)
        ftp_grid.addWidget(self.txt_host, 0, 1)
        ftp_grid.addWidget(self.lbl_port, 0, 2)
        ftp_grid.addWidget(self.spn_port, 0, 3)
        ftp_grid.addWidget(self.chk_dry_run, 1, 0, 1, 2)
        ftp_grid.addWidget(self.chk_force, 1, 2, 1, 2)
        ftp_grid.addWidget(self.chk_shaders, 2, 0, 1, 2)
        ftp_grid.addWidget(self.chk_prompts, 2, 2, 1, 2)
        root.addWidget(self.grp_ftp)

        # Action buttons
        btn_row = QHBoxLayout()
        self.btn_check = QPushButton()
        self.btn_build = QPushButton()
        self.btn_build.setObjectName("primaryBtn")
        self.btn_prompts = QPushButton()
        self.btn_deploy = QPushButton()
        self.btn_deploy.setObjectName("primaryBtn")

        self.btn_check.clicked.connect(self._run_check)
        self.btn_build.clicked.connect(self._run_build)
        self.btn_prompts.clicked.connect(self._run_prompts)
        self.btn_deploy.clicked.connect(self._run_deploy)

        for btn in (self.btn_check, self.btn_build, self.btn_prompts, self.btn_deploy):
            btn_row.addWidget(btn)
        root.addLayout(btn_row)

        # Live log
        self.grp_log = QGroupBox()
        log_layout = QVBoxLayout(self.grp_log)
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        log_layout.addWidget(self.txt_log)
        root.addWidget(self.grp_log, 1)

    def _on_lang_changed(self) -> None:
        code = self.cmb_lang.currentData()
        if code in UI_STRINGS:
            self.set_language(code)

    def set_language(self, lang: str) -> None:
        """Update all visible labels, titles, and buttons to *lang* (``en`` or ``es``)."""
        self._lang = lang if lang in UI_STRINGS else "en"
        t = UI_STRINGS[self._lang]
        self.setWindowTitle(t["title"])
        self.lbl_subtitle.setText(t["subtitle"])
        self.lbl_lang.setText(t["lang_label"])
        self.grp_paths.setTitle(t["grp_paths"])
        self.lbl_game_dir.setText(t["game_dir"])
        self.btn_browse_game.setText(t["browse"])
        self.lbl_title_dir.setText(t["title_dir"])
        self.grp_cfg.setTitle(t["grp_cfg"])
        self.lbl_res.setText(t["res"])
        self.lbl_hz.setText(t["hz"])
        self.lbl_fg.setText(t["fg"])
        self.lbl_prompts_layout.setText(t["prompts_layout"])
        self.grp_art.setTitle(t["grp_art"])
        self.lbl_cover_img.setText(t["cover_img"])
        self.btn_browse_cover.setText(t["browse"])
        self.lbl_logo_img.setText(t["logo_img"])
        self.btn_browse_logo.setText(t["browse"])
        self.lbl_art_fit.setText(t["art_fit"])
        self.lbl_art_zoom.setText(t["art_zoom"])
        self.lbl_art_pan_y.setText(t["art_pan_y"])
        self.lbl_logo_scale.setText(t["logo_scale"])
        self.lbl_logo_off_y.setText(t["logo_off_y"])
        self.btn_artwork.setText(t["btn_artwork"])
        self.grp_ftp.setTitle(t["grp_ftp"])
        self.lbl_host.setText(t["host"])
        self.lbl_port.setText(t["port"])
        self.chk_dry_run.setText(t["dry_run"])
        self.chk_force.setText(t["force"])
        self.chk_shaders.setText(t["inc_shaders"])
        self.chk_prompts.setText(t["inc_prompts"])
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
            fit_mode=self.cmb_art_fit.currentText(),
            cover_zoom=float(self.spn_art_zoom.value()),
            cover_offset_y=float(self.spn_art_pan_y.value()),
            logo_scale=float(self.spn_logo_scale.value()),
            logo_offset_y=float(self.spn_logo_off_y.value()),
        )

    def _run_artwork(self) -> None:
        title_dir = Path(self.txt_title_dir.text().strip() or str(DEFAULT_TITLE_DIR))
        opts = self._current_artwork_options()

        def _task(log: Callable[[str], None]) -> str:
            out_dir = title_dir / "sce_sys"
            written = generate_dkb_artwork(out_dir, options=opts)
            log(f"Generated PS5 artwork in {out_dir}: {', '.join(sorted(written.keys()))}")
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

    def _run_build(self) -> None:
        t = UI_STRINGS[self._lang]
        game_text = self.txt_game_dir.text().strip()
        if not game_text or not Path(game_text).is_dir():
            self._append_log(f"[ERR] {t['need_game']}")
            return

        game_dir = Path(game_text)
        title_dir = Path(self.txt_title_dir.text().strip() or str(DEFAULT_TITLE_DIR))
        res = self.cmb_res.currentText()
        hz = int(self.cmb_hz.currentText())
        fg = self.cmb_fg.currentText()
        inc_prompts = self.chk_prompts.isChecked()
        prompts_layout = self.cmb_prompts_layout.currentText()
        artwork_opts = self._current_artwork_options()

        def _task(log: Callable[[str], None]) -> str:
            log(f"Building {TITLE_ID} ({res} @ {hz}Hz, frame_gen={fg})...")
            eboot = run_build_pipeline(
                game_dir=game_dir,
                title_dir=title_dir,
                res=res,
                hz=hz,
                frame_gen=fg,
                include_prompts=inc_prompts,
                prompts_layout=prompts_layout,
                artwork_options=artwork_opts,
            )
            return str(eboot)

        self._start_worker(_task)

    def _run_prompts(self) -> None:
        t = UI_STRINGS[self._lang]
        game_text = self.txt_game_dir.text().strip()
        if not game_text or not Path(game_text).is_dir():
            self._append_log(f"[ERR] {t['need_game']}")
            return
        layout = self.cmb_prompts_layout.currentText()
        out_dir = default_prompts_dir(layout)

        def _task(log: Callable[[str], None]) -> str:
            cmd = [
                sys.executable,
                str(PROJECT_ROOT / "scripts" / "gen_ps_prompts.py"),
                "--romfs-dir",
                game_text,
                "--out-dir",
                str(out_dir),
                "--layout",
                layout,
            ]
            proc = subprocess.run(cmd, cwd=PROJECT_ROOT, capture_output=True, text=True, check=True)
            if proc.stdout.strip():
                log(proc.stdout.strip())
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
        title_dir = Path(self.txt_title_dir.text().strip() or str(DEFAULT_TITLE_DIR))
        force = self.chk_force.isChecked()
        inc_shaders = self.chk_shaders.isChecked()
        inc_prompts = self.chk_prompts.isChecked()
        prompts_layout = self.cmb_prompts_layout.currentText()
        prompts_dir = default_prompts_dir(prompts_layout)

        def _task(log: Callable[[str], None]) -> str:
            res = deploy_full_title(
                host=host,
                port=port,
                title_dir=title_dir,
                prompts_dir=prompts_dir,
                prompts_layout=prompts_layout,
                shader_cache_dir=DEFAULT_SHADER_CACHE_DIR,
                include_shaders=inc_shaders,
                include_prompts=inc_prompts,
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
