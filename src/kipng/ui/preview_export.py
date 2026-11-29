# Copyright (c) 2026 Maxim Pavlov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run preview exports off the GUI thread and deliver their results to the window."""

import logging
from contextlib import suppress
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from typing import Optional, Union

from PySide6.QtCore import QObject, QTimer, Signal

from ..contracts import BoardSnapshot, ModelExporter, PreviewCancelled, PreviewError

LOGGER = logging.getLogger(__name__)
PreviewResult = Optional[Union[BoardSnapshot, str]]


class PreviewExport(QObject):
    """Own the worker and poll its results on the window's Qt thread."""

    finished = Signal(object)

    def __init__(
        self,
        parent: QObject,
        exporter: ModelExporter,
        cancelled: Event,
    ) -> None:
        super().__init__(parent)
        self._exporter = exporter
        self._cancelled = cancelled
        self._results: Queue[PreviewResult] = Queue()
        self.worker: Optional[Thread] = None
        self._poll = QTimer(self, interval=50)
        self._poll.timeout.connect(self._deliver_result)

    @property
    def pending(self) -> bool:
        return self._poll.isActive()

    def start(self, model: Path, *, reloading: bool) -> None:
        self.worker = Thread(
            target=prepare_preview_model,
            args=(self._exporter, model, self._cancelled, self._results, reloading),
            name="board-preview",
        )
        self._poll.start()
        self.worker.start()

    def stop_polling(self) -> None:
        self._poll.stop()

    def join(self) -> None:
        """Wait for the worker after the caller requests cancellation or receives a result."""
        if self.worker is not None:
            self.worker.join()

    def _deliver_result(self) -> None:
        try:
            result = self._results.get_nowait()
        except Empty:
            return
        self.stop_polling()
        self.join()
        self.finished.emit(result)


def discard_model(model: Path) -> None:
    # The application's temporary directory will retry cleanup at shutdown.
    with suppress(OSError):
        model.unlink(missing_ok=True)


def prepare_preview_model(
    exporter: ModelExporter,
    model: Path,
    cancelled: Event,
    results: Queue[PreviewResult],
    reloading: bool,
) -> None:
    """Export off the Qt thread and enqueue the result for the window."""
    LOGGER.info("Exporting board for %s.", "reload" if reloading else "preview")
    try:
        snapshot = exporter(model, cancelled)
    except PreviewCancelled:
        LOGGER.info("Board export cancelled.")
        return
    except PreviewError as error:
        LOGGER.error("Board export failed: %s", error)
        results.put(str(error))
        return
    except Exception:
        LOGGER.exception("Board export failed unexpectedly.")
        results.put("An unexpected preview error occurred.")
        return

    if cancelled.is_set():
        LOGGER.info("Board export cancelled.")
        return
    LOGGER.info("Board export completed.")
    results.put(snapshot)
