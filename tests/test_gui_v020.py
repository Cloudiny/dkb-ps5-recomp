# dkb-ps5-recomp — v0.2.0 offscreen 3-page GUI smoke tests & static undefined-name analysis.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen PyQt6 smoke tests for Universal 3-Page PS5DkbBuilderWindow and static AST check."""

from __future__ import annotations

import ast
import builtins
import os
import py_compile
import re
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUILDER_DIR = PROJECT_ROOT / "builder"


def _collect_assigned_names(target: ast.AST) -> set[str]:
    names: set[str] = set()
    if isinstance(target, ast.Name):
        names.add(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            names.update(_collect_assigned_names(elt))
    elif isinstance(target, ast.Starred):
        names.update(_collect_assigned_names(target.value))
    return names


def _check_module_undefined_names(path: Path) -> list[str]:
    """Static AST scope analyzer verifying zero undefined symbols (NameError risks) in *path*."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    builtin_names = set(dir(builtins)) | {"__name__", "__file__", "__doc__", "__package__", "__spec__"}
    future_annotations = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and any(alias.name == "annotations" for alias in node.names)
        for node in tree.body
    )

    errors: list[str] = []

    def gather_locals(stmts: list[ast.stmt], *, recurse_non_scope: bool = True) -> set[str]:
        defined: set[str] = set()
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defined.add(st.name)
            elif isinstance(st, ast.Import):
                for alias in st.names:
                    defined.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(st, ast.ImportFrom):
                for alias in st.names:
                    if alias.name != "*":
                        defined.add(alias.asname or alias.name)
            elif isinstance(st, ast.Assign):
                for tgt in st.targets:
                    defined.update(_collect_assigned_names(tgt))
            elif isinstance(st, ast.AnnAssign):
                defined.update(_collect_assigned_names(st.target))
            elif isinstance(st, ast.AugAssign):
                defined.update(_collect_assigned_names(st.target))
            elif isinstance(st, (ast.For, ast.AsyncFor)):
                defined.update(_collect_assigned_names(st.target))
                if recurse_non_scope:
                    defined.update(gather_locals(st.body))
                    defined.update(gather_locals(st.orelse))
            elif isinstance(st, ast.While) and recurse_non_scope:
                defined.update(gather_locals(st.body))
                defined.update(gather_locals(st.orelse))
            elif isinstance(st, (ast.With, ast.AsyncWith)):
                for item in st.items:
                    if item.optional_vars is not None:
                        defined.update(_collect_assigned_names(item.optional_vars))
                if recurse_non_scope:
                    defined.update(gather_locals(st.body))
            elif isinstance(st, ast.If) and recurse_non_scope:
                defined.update(gather_locals(st.body))
                defined.update(gather_locals(st.orelse))
            elif isinstance(st, ast.Try) and recurse_non_scope:
                defined.update(gather_locals(st.body))
                for h in st.handlers:
                    if h.name:
                        defined.add(h.name)
                    defined.update(gather_locals(h.body))
                defined.update(gather_locals(st.orelse))
                defined.update(gather_locals(st.finalbody))
            elif isinstance(st, ast.Global):
                defined.update(st.names)
        return defined

    def gather_walrus(node: ast.AST) -> set[str]:
        found: set[str] = set()
        for child in ast.walk(node):
            if isinstance(child, ast.NamedExpr):
                found.add(child.target.id)
        return found

    def visit_block(
        stmts: list[ast.stmt],
        env: list[set[str]],
        *,
        is_class_scope: bool = False,
    ) -> None:
        # Class bodies are not visible as enclosing scopes to nested functions/methods
        fn_env = env[:-1] if is_class_scope else env
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in st.decorator_list:
                    visit_expr(dec, env)
                for d in st.args.defaults:
                    visit_expr(d, env)
                for d in st.args.kw_defaults:
                    if d is not None:
                        visit_expr(d, env)
                if not future_annotations:
                    for arg in (*st.args.posonlyargs, *st.args.args, *st.args.kwonlyargs):
                        if arg.annotation:
                            visit_expr(arg.annotation, env)
                    if st.args.vararg and st.args.vararg.annotation:
                        visit_expr(st.args.vararg.annotation, env)
                    if st.args.kwarg and st.args.kwarg.annotation:
                        visit_expr(st.args.kwarg.annotation, env)
                    if st.returns:
                        visit_expr(st.returns, env)

                arg_names = {a.arg for a in (*st.args.posonlyargs, *st.args.args, *st.args.kwonlyargs)}
                if st.args.vararg:
                    arg_names.add(st.args.vararg.arg)
                if st.args.kwarg:
                    arg_names.add(st.args.kwarg.arg)
                local_names = arg_names | gather_locals(st.body) | gather_walrus(st)
                visit_block(st.body, [*fn_env, local_names], is_class_scope=False)
            elif isinstance(st, ast.ClassDef):
                for dec in st.decorator_list:
                    visit_expr(dec, env)
                for base in st.bases:
                    visit_expr(base, env)
                for kw in st.keywords:
                    visit_expr(kw.value, env)
                cls_names = gather_locals(st.body)
                visit_block(st.body, [*fn_env, cls_names], is_class_scope=True)
            elif isinstance(st, ast.AnnAssign):
                if not future_annotations:
                    visit_expr(st.annotation, env)
                if st.value is not None:
                    visit_expr(st.value, env)
            elif isinstance(st, ast.Try):
                visit_block(st.body, env, is_class_scope=is_class_scope)
                for h in st.handlers:
                    if h.type is not None:
                        visit_expr(h.type, env)
                    h_env = [*env, {h.name}] if h.name else env
                    visit_block(h.body, h_env, is_class_scope=is_class_scope)
                visit_block(st.orelse, env, is_class_scope=is_class_scope)
                visit_block(st.finalbody, env, is_class_scope=is_class_scope)
            else:
                for field_name, child in ast.iter_fields(st):
                    if field_name == "ctx":
                        continue
                    if isinstance(child, list):
                        if all(isinstance(x, ast.stmt) for x in child):
                            visit_block(child, env, is_class_scope=is_class_scope)
                        else:
                            for x in child:
                                if isinstance(x, ast.AST):
                                    visit_node(x, env)
                    elif isinstance(child, ast.AST):
                        visit_node(child, env)

    def visit_node(node: ast.AST, env: list[set[str]]) -> None:
        if isinstance(node, ast.stmt):
            visit_block([node], env)
        else:
            visit_expr(node, env)

    def visit_expr(node: ast.AST, env: list[set[str]]) -> None:
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load):
                if not any(node.id in scope for scope in env) and node.id not in builtin_names:
                    errors.append(f"{path.name}:{node.lineno}: undefined symbol {node.id!r}")
            return
        if isinstance(node, ast.Lambda):
            for d in node.args.defaults:
                visit_expr(d, env)
            for d in node.args.kw_defaults:
                if d is not None:
                    visit_expr(d, env)
            arg_names = {a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}
            if node.args.vararg:
                arg_names.add(node.args.vararg.arg)
            if node.args.kwarg:
                arg_names.add(node.args.kwarg.arg)
            visit_expr(node.body, [*env, arg_names])
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            cur_env = list(env)
            comp_locals: set[str] = set()
            for idx, gen in enumerate(node.generators):
                visit_expr(gen.iter, cur_env)
                comp_locals.update(_collect_assigned_names(gen.target))
                if idx == 0:
                    cur_env.append(comp_locals)
                for cond in gen.ifs:
                    visit_expr(cond, cur_env)
            if isinstance(node, ast.DictComp):
                visit_expr(node.key, cur_env)
                visit_expr(node.value, cur_env)
            else:
                visit_expr(node.elt, cur_env)
            return
        if isinstance(node, ast.NamedExpr):
            visit_expr(node.value, env)
            return
        for child in ast.iter_child_nodes(node):
            visit_expr(child, env)

    mod_names = gather_locals(tree.body) | gather_walrus(tree)
    visit_block(tree.body, [mod_names])
    return errors


def test_all_builder_modules_compile_and_have_no_undefined_names() -> None:
    builder_files = sorted(BUILDER_DIR.glob("*.py"))
    assert builder_files, "Expected builder/*.py modules"
    names = {p.name for p in builder_files}
    for required in (
        "gui.py",
        "cli.py",
        "ffpkg.py",
        "ftp_deploy.py",
        "build_cancel.py",
        "progress_detail.py",
        "bundled_sdk.py",
        "wsl_backend.py",
        "wsl_entry.py",
        "wsl_supervisor.py",
    ):
        assert required in names, f"Missing expected builder module: {required}"
    all_errors: list[str] = []
    for py_file in builder_files:
        py_compile.compile(str(py_file), doraise=True)
        all_errors.extend(_check_module_undefined_names(py_file))
    assert all_errors == [], f"Undefined symbols detected:\n" + "\n".join(all_errors)


def test_gui_v020_3page_decrypted_only_and_foreign_name_hygiene() -> None:
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod

    gui_text = Path(gui_mod.__file__).read_text(encoding="utf-8")
    assert "prod.keys" in gui_text  # only in explanatory hint/error string, zero key input widgets
    assert "QLineEdit" in gui_text
    assert "txt_keys_file" not in gui_text
    assert "QTabWidget" not in gui_text
    assert "allow_encrypted=False" in gui_text
    for forbidden_name in ("Orbitals", "PPSA" + "99201", "EoW", "HWAoI", "To" + "tK", "Zonai", "Tri-Rod"):
        assert not re.search(rf"\b{re.escape(forbidden_name)}\b", gui_text, re.IGNORECASE), (
            f"Foreign port name {forbidden_name!r} found in builder/gui.py"
        )

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)

    assert win.stack.count() == 3
    assert win.stack.currentIndex() == 0
    assert win.log_box.objectName() == "LogBox"
    assert win.progress_bar.objectName() == "BuildProgress"
    assert win.tree_box.objectName() == "TreeBox"
    assert hasattr(gui_mod, "PS5ConnectDialog")
    assert "xci" not in gui_mod.DECRYPTED_FILE_FILTER.lower()
    assert "nsp" not in gui_mod.DECRYPTED_FILE_FILTER.lower()

    # Check PS5ConnectDialog populates storage picker from probe_fn and returns selection
    dlg = gui_mod.PS5ConnectDialog(
        win,
        lang="en",
        host="",
        port=2121,
        probe_fn=lambda _h, _p: [
            ("/data", "SSD Interno (/data)", "Internal SSD (/data)"),
            ("/mnt/ext1", "M.2 NVMe (/mnt/ext1)", "M.2 NVMe (/mnt/ext1)"),
            ("/mnt/usb0", "USB (/mnt/usb0)", "USB (/mnt/usb0)"),
        ],
    )
    assert dlg.ip_edit.text() == ""
    assert dlg.ip_edit.placeholderText() == "192.168.1.50"
    dlg._on_connected(["/data", "/mnt/ext1", "/mnt/usb0"])
    assert dlg.connected is True
    assert dlg.cmb_storage.count() == 3
    assert dlg.cmb_storage.currentData() == "/mnt/ext1"
    dlg.close()

    # TreeBox toggles between .ffpkg and loose FTP and includes per-user save isolation
    assert "PPSA99200.ffpkg" in win.tree_box.toPlainText()
    assert "saves/user_<ps5_uid>/" in win.tree_box.toPlainText()
    win.chk_ffpkg.setChecked(False)
    assert "/data/homebrew/PPSA99200/" in win.tree_box.toPlainText()
    assert "saves/user_<ps5_uid>/" in win.tree_box.toPlainText()
    win.chk_ffpkg.setChecked(True)

    win.close()
    app.processEvents()


def test_gui_v020_set_busy_locks_and_restores_controls() -> None:
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)

    win._set_busy(True, label="Packing .ffpkg...")
    assert not win.stack.isEnabled()
    for btn in (
        win.btn_verify,
        win.btn_ftp_only,
        win.btn_build,
        win.btn_build_deploy,
        win.btn_apply_art,
        win.btn_connect_sb,
        win.btn_lang_es,
        win.btn_lang_en,
        *win._nav_buttons,
    ):
        assert not btn.isEnabled()
    assert win.log_box.isEnabled()
    assert not win.progress_bar.isHidden()

    win._set_busy(False)
    assert win.stack.isEnabled()
    for btn in (
        win.btn_verify,
        win.btn_ftp_only,
        win.btn_build,
        win.btn_build_deploy,
        win.btn_apply_art,
        win.btn_connect_sb,
        win.btn_lang_es,
        win.btn_lang_en,
        *win._nav_buttons,
    ):
        assert btn.isEnabled()
    assert win.progress_bar.isHidden()

    win.close()
    app.processEvents()


def test_gui_v020_rejects_encrypted_input_and_missing_cover_logo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)

    warnings: list[str] = []
    monkeypatch.setattr(
        pyqt6.QMessageBox,
        "warning",
        staticmethod(lambda _parent, _title, msg: warnings.append(str(msg))),
    )
    monkeypatch.setattr(
        gui_mod,
        "run_build_pipeline",
        lambda **_kw: (_ for _ in ()).throw(AssertionError("run_build_pipeline must not be called")),
    )

    # 1. Encrypted .xci and .nsp must be rejected cleanly
    for ext in (".xci", ".nsp"):
        enc_file = tmp_path / f"game{ext}"
        enc_file.write_bytes(b"ENC")
        assert gui_mod.validate_decrypted_input(str(enc_file)) == "err_decrypted_only"
        win.game_edit.setText(str(enc_file))
        win._select_page(2)
        win._on_build(deploy_after=False)
        assert win.stack.currentIndex() == 0
        assert warnings and "Encrypted .xci / .nsp" in warnings[-1]

    # 2. Valid decrypted folder but missing Cover -> blocks build and switches to Page 2 (_select_page(1))
    dec_dir = tmp_path / "dec_game"
    (dec_dir / "exefs").mkdir(parents=True)
    for name in ("main", "sdk", "rtld", "main.npdm"):
        (dec_dir / "exefs" / name).write_bytes(b"OK")
    (dec_dir / "romfs").mkdir(parents=True)
    assert gui_mod.validate_decrypted_input(str(dec_dir)) is None

    win.game_edit.setText(str(dec_dir))
    win.cover_edit.setText("")
    win.logo_edit.setText("")
    win._select_page(0)
    win._on_build(deploy_after=False)
    assert win.stack.currentIndex() == 1
    assert "Cover image is required" in warnings[-1]

    # 3. Cover set, Logo still empty -> Logo is strictly optional (Rule §18.2); build proceeds without warning
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n")
    win.cover_edit.setText(str(cover))
    assert not win.chk_logo_icon.isChecked()
    assert not win.chk_logo_pic0.isChecked()
    warn_count_before = len(warnings)
    seen_art_opts: list[object] = []

    def _ok_pipeline(**kwargs):
        seen_art_opts.append(kwargs.get("artwork_options"))
        tdir = kwargs["title_dir"]
        (tdir / "eboot.bin").parent.mkdir(parents=True, exist_ok=True)
        (tdir / "eboot.bin").write_bytes(b"EBOOT")
        return tdir / "eboot.bin"

    monkeypatch.setattr(gui_mod, "run_build_pipeline", _ok_pipeline)
    win.chk_ffpkg.setChecked(False)
    win.out_edit.setText(str(tmp_path / "out_cover_only"))
    win._select_page(0)
    win._on_build(deploy_after=False)
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()
    assert len(warnings) == warn_count_before
    assert seen_art_opts and seen_art_opts[0].cover_image == cover
    assert seen_art_opts[0].logo_image is None
    assert seen_art_opts[0].overlay_logo_on_icon is False
    assert seen_art_opts[0].overlay_logo_on_pic0 is False

    win.close()
    app.processEvents()


def test_gui_v020_build_and_deploy_worker_wiring(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)

    # Stage decrypted dump, cover, logo, and output dir
    dec_dir = tmp_path / "dec_game"
    (dec_dir / "exefs").mkdir(parents=True)
    for name in ("main", "sdk", "rtld", "main.npdm"):
        (dec_dir / "exefs" / name).write_bytes(b"OK")
    (dec_dir / "romfs").mkdir(parents=True)
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n")
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n")
    title_dir = tmp_path / "out" / "PPSA99200-vulkan"

    win.game_edit.setText(str(dec_dir))
    win.out_edit.setText(str(title_dir))
    win.cover_edit.setText(str(cover))
    win.logo_edit.setText(str(logo))
    win.fg_combo.setCurrentIndex(1)  # fsr3
    win.fps_combo.setCurrentIndex(1)  # 120 Hz
    win.chk_dry_run.setChecked(True)

    recorded: dict[str, object] = {}

    def _fake_pipeline(**kwargs):
        recorded["pipeline"] = kwargs
        (title_dir / "sce_module").mkdir(parents=True, exist_ok=True)
        (title_dir / "sce_sys").mkdir(parents=True, exist_ok=True)
        (title_dir / "eboot.bin").write_bytes(b"EBOOT")
        (title_dir / "dkb.ini").write_text("[display]\n", encoding="utf-8")
        return title_dir / "eboot.bin"

    def _fake_ffpkg(tdir, **kwargs):
        recorded["ffpkg"] = {"title_dir": tdir, **kwargs}
        p = tdir.parent / "PPSA99200.ffpkg"
        p.write_bytes(b"FFPKG")
        return p

    def _fake_deploy_ffpkg(host, port, ffpkg_path, **kwargs):
        recorded["deploy_ffpkg"] = {"host": host, "port": port, "ffpkg_path": ffpkg_path, **kwargs}
        from builder.ftp_deploy import DeployResult

        return DeployResult(uploaded=["/data/homebrew/PPSA99200.ffpkg"], dry_run=True)

    monkeypatch.setattr(gui_mod, "run_build_pipeline", _fake_pipeline)
    monkeypatch.setattr(gui_mod, "build_ffpkg", _fake_ffpkg)
    monkeypatch.setattr(gui_mod, "deploy_ffpkg", _fake_deploy_ffpkg)

    win._on_build(deploy_after=True)
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()

    assert not win._is_busy()
    assert win.stack.isEnabled()
    assert recorded["pipeline"]["frame_gen"] == "fsr3"
    assert recorded["pipeline"]["hz"] == 120
    assert recorded["pipeline"]["keys_path"] is None
    assert recorded["ffpkg"]["storage_root"] == "/data"
    assert recorded["deploy_ffpkg"]["dry_run"] is True
    assert "finished cleanly" in win.log_box.toPlainText()

    win.close()
    app.processEvents()


def test_gui_v030_cancel_button_and_build_cancelled_handling(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod
    from builder.build_cancel import BuildCancelled

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)

    # Idle: btn_cancel must be disabled
    assert not win.btn_cancel.isEnabled()
    assert win.btn_cancel.text() == "Cancel"
    assert win._cancel_req is None

    # Busy: btn_cancel enabled, clicking calls CancelRequest.request() and disables with Cancelling...
    win._set_busy(True, label="Building...")
    assert win.btn_cancel.isEnabled()
    assert win._cancel_req is not None
    req = win._cancel_req
    assert not req.requested()

    win.btn_cancel.click()
    assert req.requested()
    assert not win.btn_cancel.isEnabled()
    assert win.btn_cancel.text() == "Cancelling..."
    assert "Cancellation requested" in win.log_box.toPlainText()

    win._set_busy(False)
    assert not win.btn_cancel.isEnabled()
    assert win.btn_cancel.text() == "Cancel"
    assert win._cancel_req is None

    # BuildCancelled inside worker is handled gracefully without QMessageBox.critical
    monkeypatch.setattr(
        pyqt6.QMessageBox,
        "critical",
        staticmethod(lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("Must not show scary error box"))),
    )
    dec_dir = tmp_path / "dec_game"
    (dec_dir / "exefs").mkdir(parents=True)
    for name in ("main", "sdk", "rtld", "main.npdm"):
        (dec_dir / "exefs" / name).write_bytes(b"OK")
    (dec_dir / "romfs").mkdir(parents=True)
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n")
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n")

    win.game_edit.setText(str(dec_dir))
    win.out_edit.setText(str(tmp_path / "out" / "PPSA99200-vulkan"))
    win.cover_edit.setText(str(cover))
    win.logo_edit.setText(str(logo))

    monkeypatch.setattr(
        gui_mod,
        "run_build_pipeline",
        lambda **_kw: (_ for _ in ()).throw(BuildCancelled("Cancelled cleanly by user.")),
    )

    win._on_build(deploy_after=False)
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()

    assert not win._is_busy()
    assert not win.btn_cancel.isEnabled()
    assert "[cancel] Cancelled cleanly by user." in win.log_box.toPlainText()

    win.close()
    app.processEvents()


def test_gui_v030_detail_progress_bar_indeterminate_and_determinate() -> None:
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)

    assert win.detail_bar.isHidden()
    assert win.detail_label.isHidden()

    win._set_busy(True, label="PS5 Build...")

    # total == 0 -> indeterminate (setRange(0, 0))
    win._on_progress(15, "[3/7] Compiling shaders")
    assert not win.detail_bar.isHidden()
    assert not win.detail_label.isHidden()
    assert win.detail_bar.minimum() == 0
    assert win.detail_bar.maximum() == 0
    assert "Stage 3/7: Compiling shaders" in win.detail_label.text()

    # total > 0 -> determinate (setRange(0, total), setValue(done))
    win._on_progress(45, "[cc] 50/1041 (54s elapsed)")
    assert win.detail_bar.minimum() == 0
    assert win.detail_bar.maximum() == 1041
    assert win.detail_bar.value() == 50
    assert "Cross-compilation" in win.detail_label.text()

    # Very large NUP byte counter (> 2 GiB) scales cleanly without OverflowError
    win._on_progress(10, "[detail] 5368709120/10737418240 NUP extraction & verification: 5.00/10.00 GiB")
    assert win.detail_bar.maximum() > 0
    assert win.detail_bar.value() > 0

    # Reset cleanly when idle
    win._set_busy(False)
    assert win.detail_bar.isHidden()
    assert win.detail_label.isHidden()
    assert win.detail_bar.minimum() == 0
    assert win.detail_bar.maximum() == 100
    assert win.detail_bar.value() == 0

    win.close()
    app.processEvents()


def test_gui_v030_sdk_picker_autodetect_bundled_and_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])

    app_root = tmp_path / "appimage_share"
    bundled_sdk = app_root / "third_party" / "ps5-sdk"
    (bundled_sdk / "kit").mkdir(parents=True)
    (bundled_sdk / "kit" / "kit.json").write_text("{}", encoding="utf-8")
    (bundled_sdk / "tools" / "bin").mkdir(parents=True)
    (bundled_sdk / "tools" / "bin" / "clang").write_text("#!/bin/sh\n", encoding="utf-8")

    monkeypatch.delenv("DKB_PS5_SDK_SRC", raising=False)
    monkeypatch.setenv("DKB_APPIMAGE_ROOT", str(app_root))

    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)
    assert win.sdk_edit.text() == str(bundled_sdk)
    assert win.lbl_sdk_status.text() == "[Bundled]"
    assert os.environ.get("DKB_PS5_SDK_SRC") == str(bundled_sdk)

    # Browsing / changing sdk_edit updates DKB_PS5_SDK_SRC
    custom_sdk = tmp_path / "custom-ps5-kit"
    (custom_sdk / "kit").mkdir(parents=True)
    (custom_sdk / "kit" / "kit.json").write_text("{}", encoding="utf-8")
    (custom_sdk / "tools" / "bin").mkdir(parents=True)
    (custom_sdk / "tools" / "bin" / "clang").write_text("#!/bin/sh\n", encoding="utf-8")

    monkeypatch.setattr(
        pyqt6.QFileDialog,
        "getExistingDirectory",
        staticmethod(lambda *_a, **_kw: str(custom_sdk)),
    )
    win._browse_sdk()
    assert win.sdk_edit.text() == str(custom_sdk)
    assert win.lbl_sdk_status.text() == "[Ready]"
    assert os.environ.get("DKB_PS5_SDK_SRC") == str(custom_sdk)

    win.close()
    app.processEvents()


def test_gui_v030_windows_wsl_backend_dispatch_and_native_ftp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod
    from builder.build_cancel import CancelRequest
    from builder.ftp_deploy import DeployResult

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)

    monkeypatch.setattr(gui_mod.sys, "platform", "win32")

    calls: dict[str, dict[str, object]] = {}

    def _fake_wsl_check(title_dir=None, shader_cache_dir=None, *, sdk_dir=None, progress_cb=None):
        calls["check"] = {"title_dir": title_dir, "shader_cache_dir": shader_cache_dir, "sdk_dir": sdk_dir}
        if progress_cb:
            progress_cb(50, "[WSL2] Checking private distro...")
        return {
            "appimage_mode": False,
            "sdk_dir": str(sdk_dir or "bundled"),
            "sdk_ok": True,
            "headers_bundled": True,
            "headers_ok": True,
            "upstream_root": "third_party/dkb-pc-recomp",
            "upstream_ok": True,
            "caps_ok": True,
            "caps_summary": "NAVI21",
            "runtime_ok": False,
            "runtime_size": 0,
            "xlate_ok": False,
            "xlate_size": 0,
            "eboot_path": "out/PPSA99200-vulkan/eboot.bin",
            "eboot_ok": False,
            "eboot_size": 0,
            "dotnet_ok": True,
            "dotnet_version": "10.0.0",
            "pyqt6_ok": True,
        }

    def _fake_wsl_artwork(title_dir, cover_image, logo_image=None, *, progress_cb=None, **opts):
        calls["artwork"] = {"title_dir": title_dir, "cover": cover_image, "logo": logo_image}
        if progress_cb:
            progress_cb(60, "[art] Encoding 4K BC7...")
        return Path(title_dir) / "sce_sys"

    def _fake_wsl_build(*, progress_cb=None, cancel_request=None, **opts):
        calls["build"] = {"cancel_request": cancel_request, **opts}
        if progress_cb:
            progress_cb(50, "[cc] 5/10 main.c")
        return Path(opts["title_dir"]) / "eboot.bin"

    def _fake_wsl_ffpkg(*, progress_cb=None, cancel_request=None, **opts):
        calls["ffpkg"] = {"cancel_request": cancel_request, **opts}
        if progress_cb:
            progress_cb(85, "Writing cylinder groups... 50%")
        pkg = Path(opts["title_dir"]).parent / "PPSA99200.ffpkg"
        pkg.parent.mkdir(parents=True, exist_ok=True)
        pkg.write_bytes(b"FFPKG")
        return pkg

    def _fake_native_deploy_ffpkg(host, port, ffpkg_path, **opts):
        calls["deploy_ffpkg"] = {"host": host, "port": port, "ffpkg_path": ffpkg_path, **opts}
        return DeployResult(uploaded=["/data/homebrew/PPSA99200.ffpkg"], dry_run=True)

    monkeypatch.setattr(gui_mod.wsl_backend, "collect_readiness", _fake_wsl_check)
    monkeypatch.setattr(gui_mod.wsl_backend, "generate_artwork", _fake_wsl_artwork)
    monkeypatch.setattr(gui_mod.wsl_backend, "run_full_build", _fake_wsl_build)
    monkeypatch.setattr(gui_mod.wsl_backend, "run_ffpkg", _fake_wsl_ffpkg)
    monkeypatch.setattr(gui_mod, "deploy_ffpkg", _fake_native_deploy_ffpkg)

    dec_dir = tmp_path / "dec_game"
    (dec_dir / "exefs").mkdir(parents=True)
    for name in ("main", "sdk", "rtld", "main.npdm"):
        (dec_dir / "exefs" / name).write_bytes(b"OK")
    (dec_dir / "romfs").mkdir(parents=True)
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n")
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n")
    title_dir = tmp_path / "out" / "PPSA99200-vulkan"

    win.game_edit.setText(str(dec_dir))
    win.out_edit.setText(str(title_dir))
    win.cover_edit.setText(str(cover))
    win.logo_edit.setText(str(logo))
    win.chk_dry_run.setChecked(True)

    # 1. Verify Kit routes via wsl_backend.collect_readiness
    win._on_verify()
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()
    assert "check" in calls

    # 2. Artwork routes via wsl_backend.generate_artwork
    win._on_apply_artwork()
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()
    assert calls["artwork"]["cover"] == cover

    # 3. Build + ffpkg routes via wsl_backend + native deploy_ffpkg
    win._on_build(deploy_after=True)
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()
    assert isinstance(calls["build"]["cancel_request"], CancelRequest)
    assert "ffpkg" in calls
    assert calls["deploy_ffpkg"]["dry_run"] is True

    win.close()
    app.processEvents()


def test_gui_win32_resolves_default_and_custom_output_dirs_for_wsl_supervisor(tmp_path: Path) -> None:
    """Issue #10 regression: both default and arbitrary custom output folders must pass wsl_supervisor.prepare_workspace."""
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod
    from builder import TITLE_ID, wsl_supervisor

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)

    # Case 1: Default output path (out/PPSA99200-vulkan) must place shader-cache inside title_dir on win32
    default_title = win._resolve_title_dir(is_win32=True)
    assert default_title.name == f"{TITLE_ID}-vulkan"
    prompts_dir, shaders_dir = win._resolve_aux_dirs(default_title, "western", force_local=True)
    assert shaders_dir == default_title / "shader-cache"
    assert prompts_dir == default_title / "romfs-patches-ps"
    assert shaders_dir.resolve().is_relative_to(default_title.parent.resolve())

    # Case 2: Arbitrary custom folder (e.g. C:\DKB-PS5-Out) appends PPSA99200-vulkan and passes prepare_workspace()
    custom_root = tmp_path / "DKB-PS5-Out"
    win.out_edit.setText(str(custom_root))
    resolved_title = win._resolve_title_dir(is_win32=True)
    assert resolved_title == custom_root / f"{TITLE_ID}-vulkan"
    _, custom_shaders = win._resolve_aux_dirs(resolved_title, "western", force_local=True)
    assert custom_shaders == resolved_title / "shader-cache"
    root, marker, state, _tfiles, _stages, _sstages = wsl_supervisor.prepare_workspace(
        resolved_title, custom_shaders
    )
    assert root == custom_root.resolve()
    assert marker.is_file()
    assert f"{TITLE_ID}-vulkan/shader-cache" in state["owned"]

    win.close()
    app.processEvents()


def test_gui_i18n_parity_github_link_and_cover_first_artwork_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod
    from builder import wsl_entry

    assert set(gui_mod.UI_STRINGS["en"].keys()) == set(gui_mod.UI_STRINGS["es"].keys())

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)

    assert "github.com/Cloudiny/dkb-ps5-recomp" in win.lbl_github_link.text()
    assert win.lbl_github_link.openExternalLinks() is True
    assert not win.chk_logo_icon.isChecked()
    assert not win.chk_logo_pic0.isChecked()

    # Bilingual switch updates all new controls without KeyError
    win.set_language("es")
    assert "icon0.png" in win.chk_logo_icon.text()
    assert "PPSA99200" in win.btn_detect_game.text()
    assert "GitHub" in win.btn_bug_open_gh.text()
    win.set_language("en")

    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n")
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"\x89PNG\r\n\x1a\n")
    title_dir = tmp_path / "out_art" / "PPSA99200-vulkan"
    win.out_edit.setText(str(title_dir))
    win.cover_edit.setText(str(cover))
    win.logo_edit.setText("")

    captured_opts: list[object] = []
    monkeypatch.setattr(gui_mod.sys, "platform", "linux")
    monkeypatch.setattr(gui_mod, "generate_dkb_artwork", lambda _dir, options=None: captured_opts.append(options) or {})
    monkeypatch.setattr(gui_mod, "generate_ps5_home_dds", lambda _dir, options=None: {})

    # Cover-only artwork succeeds without logo
    win._on_apply_artwork()
    assert len(captured_opts) == 1
    assert captured_opts[0].cover_image == cover
    assert captured_opts[0].logo_image is None
    assert captured_opts[0].overlay_logo_on_icon is False
    assert captured_opts[0].overlay_logo_on_pic0 is False

    # Opt-in checkboxes forward flags into ArtworkOptions
    win.logo_edit.setText(str(logo))
    win.chk_logo_icon.setChecked(True)
    win.chk_logo_pic0.setChecked(True)
    win._on_apply_artwork()
    assert len(captured_opts) == 2
    assert captured_opts[1].logo_image == logo
    assert captured_opts[1].overlay_logo_on_icon is True
    assert captured_opts[1].overlay_logo_on_pic0 is True

    # wsl_entry forwards overlay_logo_on_icon / overlay_logo_on_pic0
    wsl_opts = wsl_entry._artwork_options_from_dict(
        {
            "cover_image": cover,
            "logo_image": logo,
            "overlay_logo_on_icon": True,
            "overlay_logo_on_pic0": True,
        }
    )
    assert wsl_opts is not None
    assert wsl_opts.overlay_logo_on_icon is True
    assert wsl_opts.overlay_logo_on_pic0 is True

    win.close()
    app.processEvents()


def test_gui_ps5_detect_incremental_update_save_manager_and_bug_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pyqt6 = pytest.importorskip("PyQt6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import builder.gui as gui_mod
    from builder import TITLE_ID
    from builder.bug_report import BugReportResult
    from builder.ftp_deploy import DeployResult, InstalledTitleInfo
    from builder.save_manager import SaveProfileInfo

    app = pyqt6.QApplication.instance() or pyqt6.QApplication([])
    win = gui_mod.PS5DkbBuilderWindow(lang="en", show_connect_modal=False)
    win.ip_edit.setText("10.0.0.195")
    win.port_spin.setValue(2121)
    title_dir = tmp_path / "PPSA99200-vulkan"
    title_dir.mkdir(parents=True)
    win.out_edit.setText(str(title_dir))

    # 1. Auto-detect installed PPSA99200 + incremental update
    detected = InstalledTitleInfo(
        title_id=TITLE_ID,
        storage_root="/mnt/ext1",
        title_root=f"/mnt/ext1/homebrew/{TITLE_ID}",
        data_root="/mnt/ext1/dkb-ps5",
        has_eboot=True,
        has_param_json=True,
        has_appmeta=True,
        has_ffpkg=False,
        eboot_size=48 * 1024 * 1024,
    )
    monkeypatch.setattr(gui_mod, "detect_installed_title", lambda _h, _p: detected)
    upd_calls: list[dict[str, object]] = []

    def _fake_update(host, port, tdir, **kwargs):
        upd_calls.append({"host": host, "port": port, "title_dir": tdir, **kwargs})
        return DeployResult(uploaded=[f"/mnt/ext1/homebrew/{TITLE_ID}/eboot.bin"])

    monkeypatch.setattr(gui_mod, "deploy_title_update", _fake_update)

    win._on_detect_installed(silent=False)
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()
    assert win._installed_info == detected
    assert win._current_storage_root() == "/mnt/ext1"
    assert f"/mnt/ext1/homebrew/{TITLE_ID}" in win.lbl_detect_status.text()

    win.chk_upd_ini.setChecked(True)
    win._on_push_update()
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()
    assert len(upd_calls) == 1
    assert upd_calls[0]["storage_root"] == "/mnt/ext1"
    assert upd_calls[0]["update_eboot"] is True
    assert upd_calls[0]["update_artwork"] is True
    assert upd_calls[0]["update_ini"] is True
    assert upd_calls[0]["sync_appmeta"] is True

    # 2. Save Manager: scan profiles, export .zip, import with confirmation
    monkeypatch.setattr(
        gui_mod,
        "list_remote_save_profiles",
        lambda _h, _p, storage_root="/data": [
            SaveProfileInfo("user_10000001", f"{storage_root}/dkb-ps5/saves/user_10000001", 2, 4096)
        ],
    )
    win._on_refresh_saves()
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()
    assert win.saves_profile_combo.currentData() == "user_10000001"

    export_zip = tmp_path / "export.zip"
    monkeypatch.setattr(
        pyqt6.QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *_a, **_kw: (str(export_zip), "ZIP Archive (*.zip)")),
    )
    monkeypatch.setattr(
        gui_mod,
        "export_saves_from_ps5",
        lambda _h, _p, out_p, **_kw: {"out_path": str(out_p), "files": 2},
    )
    win._on_export_save()
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()
    assert f"Save exported -> {export_zip}" in win.log_box.toPlainText()

    import_src = tmp_path / "jksv_save"
    import_src.mkdir()
    monkeypatch.setattr(
        pyqt6.QMessageBox,
        "question",
        staticmethod(lambda *_a, **_kw: pyqt6.QMessageBox.StandardButton.Yes),
    )
    import_calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        gui_mod,
        "import_saves_to_ps5",
        lambda _h, _p, src_p, **kw: (
            import_calls.append({"src": src_p, **kw}) or {"remote_dir": "/mnt/ext1/dkb-ps5/saves/user_10000001", "files": 1, "backup_zip": "bk.zip"}
        ),
    )
    win._do_import_save(import_src)
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()
    assert import_calls and import_calls[0]["profile"] == "user_10000001"
    assert import_calls[0]["storage_root"] == "/mnt/ext1"

    # 3. Bug Report card: extract PS5 logs, reveal folder, open pre-filled GitHub Issue URL
    win.bug_title_edit.setText("Crash in Layer 2")
    win.bug_desc_edit.setPlainText("Crashed after banana punch")
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"\x89PNG\r\n\x1a\n")
    win._bug_images.append(shot)

    bug_calls: list[dict[str, object]] = []
    opened_folders: list[Path] = []
    opened_urls: list[str] = []
    info_msgs: list[str] = []

    def _fake_bug_bundle(**kwargs):
        bug_calls.append(kwargs)
        z = Path(kwargs["out_dir"]) / f"bugreport_{TITLE_ID}_test.zip"
        z.parent.mkdir(parents=True, exist_ok=True)
        z.write_bytes(b"PK")
        return BugReportResult(
            zip_path=z,
            issue_url=f"https://github.com/Cloudiny/dkb-ps5-recomp/issues/new?title={TITLE_ID}",
            issue_title=f"[{TITLE_ID}] Crash in Layer 2",
            issue_body="body",
            collected_logs=["mnt_ext1/dkb_ps5.log"],
            attached_images=["shot.png"],
            ps5_connected=True,
        )

    monkeypatch.setattr(gui_mod, "create_bug_report_bundle", _fake_bug_bundle)
    monkeypatch.setattr(gui_mod, "open_folder_in_file_manager", lambda p: opened_folders.append(p) or True)
    monkeypatch.setattr(gui_mod, "open_url_in_browser", lambda u: opened_urls.append(u) or True)
    monkeypatch.setattr(
        pyqt6.QMessageBox,
        "information",
        staticmethod(lambda _p, _t, msg: info_msgs.append(str(msg))),
    )

    win._on_create_bug_report(open_github=True)
    assert win._worker is not None
    win._worker.wait(5000)
    app.processEvents()

    assert len(bug_calls) == 1
    assert bug_calls[0]["ps5_host"] == "10.0.0.195"
    assert bug_calls[0]["storage_root"] == "/mnt/ext1"
    assert bug_calls[0]["images"] == [shot]
    assert opened_folders == [title_dir / "bug_reports"]
    assert opened_urls and opened_urls[0].startswith("https://github.com/Cloudiny/dkb-ps5-recomp/issues/new?")
    assert info_msgs and f"bugreport_{TITLE_ID}_test.zip" in info_msgs[0]

    win.close()
    app.processEvents()
