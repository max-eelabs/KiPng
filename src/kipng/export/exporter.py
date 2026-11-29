# Copyright (c) 2026 Maxim Pavlov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Prepare a temporary GLB from the board open in the PCB Editor."""

import logging
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
from typing import Optional

from ..contracts import BoardSnapshot, BoardSource, PcbGeometry, PreviewCancelled, PreviewError
from .board import KiCadBoardSource, stage_board
from .cli import Cancellation, find_cli, run_cli
from .glb import prepare_preview_materials
from .vrml import footprint_materials

EXPORT_TIMEOUT_SECONDS = 120
PARALLEL_PLOTS = sys.platform == "darwin"
LOGGER = logging.getLogger(__name__)


class ExportCancellation:
    """Stop the paste subprocess when either the export or its caller cancels."""

    def __init__(self, cancelled: Event) -> None:
        self.cancelled = cancelled
        self.stopped = Event()

    def is_set(self) -> bool:
        return self.cancelled.is_set() or self.stopped.is_set()


def export_board_model(
    output: Path, cancelled: Event, *, source: Optional[BoardSource] = None
) -> BoardSnapshot:
    board_source = source if source is not None else KiCadBoardSource()
    started = monotonic()
    snapshot = board_source.read(cancelled)
    LOGGER.info("Read board snapshot in %.2fs.", monotonic() - started)
    geometry = export_snapshot_model(snapshot, output, cancelled)
    return replace(snapshot, pcb_geometry=geometry)


def export_snapshot_model(
    snapshot: BoardSnapshot, output: Path, cancelled: Event
) -> Optional[PcbGeometry]:
    """Write the preview GLB and return its PCB body bounds when available."""
    if cancelled.is_set():
        raise PreviewCancelled
    started = monotonic()
    cli = find_cli(snapshot.preferred_cli, cancelled)
    LOGGER.info("Located KiCad CLI in %.2fs.", monotonic() - started)

    with stage_board(snapshot, output.parent) as board_path:
        try:
            with TemporaryDirectory(prefix="paste-", dir=output.parent) as directory:
                plots = export_board_files(
                    cli, snapshot, board_path, output, Path(directory), cancelled
                )
                if cancelled.is_set():
                    raise PreviewCancelled
                started = monotonic()
                materials = footprint_materials(snapshot, cancelled)
                geometry = prepare_preview_materials(
                    output,
                    board_name=board_path.stem,
                    paste_plots=plots,
                    component_materials=materials,
                )
                LOGGER.info(
                    "Prepared preview geometry and materials in %.2fs.", monotonic() - started
                )
                return geometry
        except (OSError, ValueError, struct.error) as error:
            raise PreviewError(f"Could not read the exported board model.\n\n{error}") from error


def export_board_files(
    cli: Path, snapshot: BoardSnapshot, board: Path, glb: Path, plots: Path, cancelled: Event
) -> dict[str, Path]:
    if not PARALLEL_PLOTS:
        export_glb(cli, board, glb, cancelled)
        if cancelled.is_set():
            raise PreviewCancelled
        return export_paste_plots(cli, board, plots, cancelled)

    # KiCad can write local project settings. Give each process its own board copy.
    stop = ExportCancellation(cancelled)
    with stage_board(snapshot, glb.parent) as paste_board, ThreadPoolExecutor(1) as worker:
        paste = worker.submit(export_paste_plots, cli, paste_board, plots, stop)
        try:
            export_glb(cli, board, glb, cancelled)
            return paste.result()
        finally:
            stop.stopped.set()


def export_glb(cli: Path, board: Path, output: Path, cancelled: Event) -> None:
    started = monotonic()
    try:
        run_cli(
            [
                str(cli),
                "pcb",
                "export",
                "glb",
                "--output",
                str(output),
                "--subst-models",
                "--include-tracks",
                "--include-pads",
                "--include-zones",
                "--include-silkscreen",
                "--include-soldermask",
                str(board),
            ],
            cancelled,
            EXPORT_TIMEOUT_SECONDS,
        )
    except OSError as error:
        raise PreviewError(f"Could not start the KiCad model exporter.\n\n{error}") from error
    LOGGER.info("Exported board GLB in %.2fs.", monotonic() - started)


def export_paste_plots(
    cli: Path, board: Path, output: Path, cancelled: Cancellation
) -> dict[str, Path]:
    # Keep board coordinates in millimetres by using the original page at scale 1.
    started = monotonic()
    run_cli(
        [
            str(cli),
            "pcb",
            "export",
            "svg",
            "--layers",
            "F.Paste,B.Paste",
            "--mode-multi",
            "--page-size-mode",
            "1",
            "--scale",
            "1",
            "--exclude-drawing-sheet",
            "--black-and-white",
            "--drill-shape-opt",
            "0",
            "--output",
            str(output),
            str(board),
        ],
        cancelled,
        EXPORT_TIMEOUT_SECONDS,
    )
    LOGGER.info("Plotted solder paste in %.2fs.", monotonic() - started)
    plots = {
        side: output / f"{board.stem}-{layer}_Paste.svg"
        for side, layer in (("front", "F"), ("back", "B"))
    }
    return {side: path for side, path in plots.items() if path.is_file()}
