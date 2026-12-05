# dkb-ps5-recomp — Portable Windows GUI launcher entry point for PS5DkbBuilder.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Entry point appended inside the distlib portable Windows GUI launcher."""

from __future__ import annotations

import ctypes
import os
import traceback
from pathlib import Path


def main() -> int:
    app_name = "PS5DkbBuilder"
    env_prefix = "DKB"
    try:
        from builder import APP_NAME, ENV_PREFIX

        app_name = APP_NAME
        env_prefix = ENV_PREFIX
    except Exception:
        pass

    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    folder = local / app_name
    try:
        os.environ.setdefault(f"{env_prefix}_DESKTOP_OUTPUT", str(folder))
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{app_name}.Desktop")
        from builder.gui import launch_gui

        return launch_gui()
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        if isinstance(exc, ModuleNotFoundError):
            message += "\n\nExtract the entire ZIP into one folder and open PS5DkbBuilder there."
        try:
            folder.mkdir(parents=True, exist_ok=True)
            report = folder / "startup-error.log"
            report.write_text(traceback.format_exc(), encoding="utf-8")
            message += f"\n\nDiagnostic details are in {report}"
        except OSError:
            pass
        ctypes.windll.user32.MessageBoxW(
            None,
            message,
            f"{app_name} could not start",
            0x10,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
