# Copyright (c) 2026 Maxim Pavlov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Batch KiCad's opaque board faces without altering their vertices."""

import logging
import struct
import sys
from array import array
from dataclasses import dataclass
from mmap import mmap
from typing import Optional

LOGGER = logging.getLogger(__name__)
BOARD_LAYERS = ("PCB", "copper", "pad", "via", "silkscreen")
INDEX_FORMATS = {5121: "B", 5123: "H", 5125: "I"}
VEC3_BYTES = 12


@dataclass(frozen=True)
class Face:
    primitive: dict
    vertices: dict[str, dict]
    index_start: int
    index_count: int
    index_format: str

    @property
    def vertex_count(self) -> int:
        return self.vertices["POSITION"]["count"]


def packed_offset(accessor: dict, views: list[dict], stride: int, size: int) -> Optional[int]:
    """Locate a tightly packed accessor within the original embedded buffer."""
    view_id = accessor.get("bufferView")
    if view_id is None or not 0 <= view_id < len(views):
        return None
    view = views[view_id]
    offset = accessor.get("byteOffset", 0)
    start = view.get("byteOffset", 0) + offset
    length = accessor["count"] * stride
    if (
        view["buffer"] != 0
        or "extensions" in view
        or view.get("byteStride", stride) != stride
        or accessor.get("normalized")
        or "sparse" in accessor
        or "extensions" in accessor
        or offset < 0
        or start < 0
        or length <= 0
        or offset + length > view["byteLength"]
        or start + length > size
    ):
        return None
    return start


def packed_face(primitive: dict, scene: dict, size: int) -> Optional[Face]:
    attributes = primitive.get("attributes", {})
    material = primitive.get("material")
    if (
        primitive.keys() - {"attributes", "indices", "material", "mode"}
        or primitive.get("mode", 4) != 4
        or "indices" not in primitive
        or material is None
        or scene["materials"][material].get("alphaMode", "OPAQUE") != "OPAQUE"
        or "POSITION" not in attributes
        or attributes.keys() - {"POSITION", "NORMAL"}
    ):
        return None

    accessors = scene["accessors"]
    views = scene["bufferViews"]
    vertices = {name: accessors[index] for name, index in attributes.items()}
    position = vertices["POSITION"]
    if "min" not in position or "max" not in position:
        return None
    if any(
        accessor["type"] != "VEC3"
        or accessor["componentType"] != 5126
        or accessor["count"] != position["count"]
        or packed_offset(accessor, views, VEC3_BYTES, size) is None
        for accessor in vertices.values()
    ):
        return None

    indices = accessors[primitive["indices"]]
    index_format = INDEX_FORMATS.get(indices["componentType"])
    if index_format is None or indices["type"] != "SCALAR" or indices["count"] % 3:
        return None
    start = packed_offset(indices, views, struct.calcsize("<" + index_format), size)
    if start is None:
        return None
    return Face(primitive, vertices, start, indices["count"], index_format)


def adjacent(first: Face, second: Face) -> bool:
    if (
        first.primitive["material"] != second.primitive["material"]
        or first.vertices.keys() != second.vertices.keys()
    ):
        return False
    return all(
        accessor["bufferView"] == second.vertices[name]["bufferView"]
        and accessor.get("byteOffset", 0) + first.vertex_count * VEC3_BYTES
        == second.vertices[name].get("byteOffset", 0)
        for name, accessor in first.vertices.items()
    )


def merge_faces(
    faces: list[Face], scene: dict, data: mmap, start: int, size: int, extra: bytearray
) -> dict:
    vertex_count = sum(face.vertex_count for face in faces)
    index_format = "H" if vertex_count <= 65535 else "I"
    merged = array(index_format)
    base = 0
    for face in faces:
        index_start = start + face.index_start
        index_end = index_start + face.index_count * struct.calcsize("<" + face.index_format)
        # Each CAD face indexes its own vertex range. Rebase it into the combined accessor.
        indices = [
            index
            for (index,) in struct.iter_unpack("<" + face.index_format, data[index_start:index_end])
        ]
        if max(indices) >= face.vertex_count:
            raise ValueError("A board face references a vertex outside its accessor.")
        merged.extend(base + index for index in indices)
        base += face.vertex_count

    if sys.byteorder != "little":
        merged.byteswap()
    extra.extend(b"\0" * (-(size + len(extra)) % 4))
    view = len(scene["bufferViews"])
    scene["bufferViews"].append(
        {
            "buffer": 0,
            "byteOffset": size + len(extra),
            "byteLength": len(merged) * merged.itemsize,
            "target": 34963,
        }
    )
    extra.extend(merged.tobytes())
    extra.extend(b"\0" * (-(size + len(extra)) % 4))
    accessors = scene["accessors"]
    indices = len(accessors)
    accessors.append(
        {
            "bufferView": view,
            "componentType": 5123 if index_format == "H" else 5125,
            "count": len(merged),
            "type": "SCALAR",
        }
    )

    attributes = {}
    for name, first in faces[0].vertices.items():
        accessor = {**first, "count": vertex_count}
        # All position and normal bytes remain in their existing buffer views.
        for bound, operation in (("min", min), ("max", max)):
            values = [face.vertices[name].get(bound) for face in faces]
            if all(value is not None for value in values):
                accessor[bound] = [operation(axis) for axis in zip(*values)]
            else:
                accessor.pop(bound, None)
        attributes[name] = len(accessors)
        accessors.append(accessor)
    return {**faces[0].primitive, "indices": indices, "attributes": attributes}


def batch_board_faces(scene: dict, board_name: str, data: mmap, start: int, size: int) -> bytearray:
    """Reduce contiguous opaque primitives while retaining material and face order."""
    extra = bytearray()
    before = after = 0
    names = {f"{board_name}_{layer}" for layer in BOARD_LAYERS}
    for mesh in scene.get("meshes", []):
        if mesh.get("name") not in names or len(mesh["primitives"]) < 2:
            continue
        primitives = []
        faces: list[Face] = []

        def flush() -> None:
            if len(faces) > 1:
                primitives.append(merge_faces(faces, scene, data, start, size, extra))
            elif faces:
                primitives.append(faces[0].primitive)
            faces.clear()

        for primitive in mesh["primitives"]:
            face = packed_face(primitive, scene, size)
            if faces and (face is None or not adjacent(faces[-1], face)):
                flush()
            if face is None:
                primitives.append(primitive)
            else:
                faces.append(face)
        flush()
        before += len(mesh["primitives"])
        after += len(primitives)
        mesh["primitives"] = primitives
    if extra:
        LOGGER.info("Batched opaque board geometry from %d to %d primitives.", before, after)
    return extra
