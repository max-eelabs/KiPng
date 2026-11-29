# Copyright (c) 2026 Maxim Pavlov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Data and interfaces shared by the preview UI and KiCad adapters."""

from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Optional, Protocol

from .background import DEFAULT_BACKGROUND, BackgroundSettings
from .colors import BoardColors
from .render import DEFAULT_SHADOW, ShadowSettings

# Qt 6.8's RuntimeLoader drops glTF material names, but retains alphaCutoff.
# KiCad's opaque and blended board layers ignore this cutoff when rendered.
BOARD_MATERIAL_TAGS = {"PCB": 1.125, "soldermask": 1.25, "silkscreen": 1.375}


class PreviewError(Exception):
    """An actionable error to display in the preview window."""


class PreviewCancelled(Exception):
    """The preview closed before preparation completed."""


@dataclass(frozen=True)
class PcbGeometry:
    """PCB body center and longest planar extent in GLB metres."""

    center: tuple[float, float, float]
    span: float


@dataclass(frozen=True)
class BoardSnapshot:
    text: str
    project_dir: Optional[Path]
    project_name: str
    preferred_cli: Optional[str] = None
    board_path: Optional[Path] = None
    pcb_geometry: Optional[PcbGeometry] = None


class BoardSource(Protocol):
    def read(self, cancelled: Event) -> BoardSnapshot:
        """Read the current PCB without saving it."""
        ...


class ModelExporter(Protocol):
    def __call__(self, output: Path, cancelled: Event) -> Optional[BoardSnapshot]:
        """Write the preview model and return its source snapshot when available."""
        ...


@dataclass(frozen=True)
class ViewportCamera:
    """Orbit angles in degrees and camera-space dimensions in GLB units."""

    pitch: float
    yaw: float
    distance: float
    pan_x: float
    pan_y: float
    board_span: float
    frame_half_width: float
    # Assembly pivot relative to the PCB body center, in GLB axes and metres.
    pivot: Optional[tuple[float, float, float]] = None


class ImageRenderer(Protocol):
    def __call__(
        self,
        snapshot: BoardSnapshot,
        camera: ViewportCamera,
        output_dir: Path,
        cancelled: Event,
        *,
        color_scheme: BoardColors,
        output_size: tuple[int, int],
        background: BackgroundSettings = DEFAULT_BACKGROUND,
        shadow: ShadowSettings = DEFAULT_SHADOW,
    ) -> Path:
        """Save a PNG in the selected directory and return its path."""
        ...
