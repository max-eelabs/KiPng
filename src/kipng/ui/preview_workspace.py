# Copyright (c) 2026 Maxim Pavlov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Lay out the preview viewport and its controls."""

from PySide6.QtWidgets import QFrame, QHBoxLayout, QWidget

from .controls.panel import ControlsPanel
from .viewport.pane import BoardViewport


class PreviewWorkspace(QWidget):
    def __init__(self, controls: ControlsPanel) -> None:
        super().__init__()
        self.controls = controls
        self._split = QHBoxLayout(self)
        self._split.setContentsMargins(0, 0, 0, 0)
        self._split.setSpacing(0)

        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.VLine)
        self._split.addStretch(1)
        self._split.addWidget(separator)
        self._split.addWidget(controls)

    def mount_viewport(self, viewport: BoardViewport) -> None:
        """Replace the initial stretch with the window's viewport."""
        self._split.takeAt(0)
        self._split.insertWidget(0, viewport, 1)

    def replace_controls(self, controls: ControlsPanel) -> None:
        previous = self.controls
        self.controls = controls
        self._split.replaceWidget(previous, controls)
        previous.hide()
        previous.deleteLater()

    def refresh_layout(self) -> None:
        """Apply the current workspace geometry before fitting the board."""
        self._split.invalidate()
        self._split.activate()
