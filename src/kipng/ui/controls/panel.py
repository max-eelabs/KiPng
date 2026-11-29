# Copyright (c) 2026 Maxim Pavlov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Assemble the right panel and discover source modules for its control sections."""

import logging
from collections.abc import Callable
from importlib import import_module
from pkgutil import iter_modules
from threading import Event
from typing import Optional

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ...contracts import BoardSnapshot, ImageRenderer
from ..viewport.pane import BoardViewport
from . import sections
from .render import RenderControls

LOGGER = logging.getLogger(__name__)
PREFERRED_PANEL_WIDTH = 240


class ControlsPanel(QWidget):
    def __init__(
        self,
        get_viewport: Callable[[], Optional[BoardViewport]],
        renderer: Optional[ImageRenderer],
        cancelled: Event,
    ) -> None:
        super().__init__()
        self.get_viewport = get_viewport
        self.snapshot: Optional[BoardSnapshot] = None
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.setEnabled(False)

        layout = QVBoxLayout(self)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.body = QWidget()
        section_layout = QVBoxLayout(self.body)
        section_layout.setContentsMargins(0, 0, 0, 0)
        self.scroll.setWidget(self.body)
        layout.addWidget(self.scroll, 1)

        for module in sorted(iter_modules(sections.__path__), key=lambda item: item.name):
            if module.ispkg or module.name.startswith("_"):
                continue
            try:
                factory = import_module(f"{sections.__name__}.{module.name}").create_section
                section_layout.addWidget(factory(get_viewport))
            except Exception:
                LOGGER.exception("Could not load controls section %s", module.name)

        section_layout.addStretch(1)
        self.render_controls = RenderControls(renderer, cancelled) if renderer else None
        if self.render_controls is not None:
            self.render_controls.button.setEnabled(False)
            self.render_controls.button.clicked.connect(self.start_render)
            layout.addWidget(self.render_controls)

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        margins = self.layout().contentsMargins()
        # The scroll area reports its own minimum, which can be narrower than its native controls.
        content_width = self.body.minimumSizeHint().width()
        scrollbar_width = self.scroll.verticalScrollBar().sizeHint().width()
        width = content_width + scrollbar_width + margins.left() + margins.right()
        hint.setWidth(max(PREFERRED_PANEL_WIDTH, hint.width(), width))
        return hint

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        hint.setWidth(self.minimumSizeHint().width())
        return hint

    def set_ready(self, snapshot: Optional[BoardSnapshot]) -> None:
        self.snapshot = snapshot
        self.setEnabled(True)
        if self.render_controls is not None:
            self.render_controls.button.setEnabled(snapshot is not None)

    def start_render(self) -> None:
        view = self.get_viewport()
        if self.render_controls is not None and self.snapshot is not None and view is not None:
            self.render_controls.start(self.snapshot, view)

    def stop_polling(self) -> None:
        if self.render_controls is not None:
            self.render_controls.poll.stop()

    def shutdown(self) -> None:
        if self.render_controls is not None:
            self.render_controls.shutdown()
