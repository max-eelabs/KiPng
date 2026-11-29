# Copyright (c) 2026 Maxim Pavlov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Assemble the preview and own its temporary model directory."""

import logging
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtQuick import QQuickWindow
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from .diagnostics import configure_logging
from .export.exporter import export_board_model
from .export.render import render_board_image
from .ui.taskbar import APP_ID, TaskbarIcon
from .ui.window import PreviewWindow

LOGGER = logging.getLogger(__name__)


def plugin_asset(name: str) -> Path:
    root = Path(__file__).resolve().parent.parent
    installed = root / name
    if installed.is_file():
        return installed
    return root.parent / "plugin" / name


def project_version() -> str:
    """Read the installed version or the checkout's version file."""
    root = Path(__file__).resolve().parents[1]
    if not (root / "plugin.json").is_file():
        root = root.parent
    try:
        return (root / "VERSION").read_text(encoding="ascii").strip() or "unknown"
    except (OSError, UnicodeError):
        return "unknown"


def create_application() -> QApplication:
    """Set KiPng's application identity and default window icon."""
    if sys.platform == "win32":
        from ctypes import windll

        windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)

    app = QApplication(sys.argv)
    app.setApplicationName("KiPng")
    logo = plugin_asset("kipng-logo.svg")
    app.setWindowIcon(dock_icon(logo) if sys.platform == "darwin" else QIcon(str(logo)))
    LOGGER.info("Qt Quick graphics API: %s", QQuickWindow.graphicsApi().name)
    return app


def dock_icon(logo: Path) -> QIcon:
    """Render the square logo with a transparent margin for macOS Dock sizing."""
    renderer = QSvgRenderer(str(logo))
    icon = QIcon()
    for size in (16, 32, 64, 128, 256, 512, 1024):
        canvas = QPixmap(size, size)
        canvas.fill(Qt.GlobalColor.transparent)
        inset = round(size / 10)
        edge = size - 2 * inset
        painter = QPainter(canvas)
        renderer.render(painter, QRectF(inset, inset, edge, edge))
        painter.end()
        icon.addPixmap(canvas)
    return icon


def main() -> int:
    with configure_logging() as log:
        LOGGER.info("Started KiPng %s", project_version())
        try:
            result = run_preview(log)
        except Exception:
            LOGGER.exception("3D Preview stopped unexpectedly.")
            message = f" See {log}." if log is not None else ""
            print(f"KiPng: 3D Preview stopped unexpectedly.{message}", file=sys.stderr)
            return 1
        LOGGER.info("3D Preview closed with exit code %d.", result)
        return result


def run_preview(log: Optional[Path]) -> int:
    app = create_application()
    with TemporaryDirectory(prefix="kipng-") as directory:
        window = PreviewWindow(
            Path(directory) / "board.glb", export_board_model, render_board_image, log=log
        )
        if sys.platform == "win32" and app.platformName() == "windows":
            window.taskbar_icon = TaskbarIcon(window, plugin_asset("kipng-logo.ico"))
        try:
            window.show()
            window.start()
            return app.exec()
        finally:
            # Release the QML scene before the temporary GLB is removed on Windows.
            window.shutdown()
