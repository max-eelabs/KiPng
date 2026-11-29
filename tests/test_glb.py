# Copyright (c) 2026 Maxim Pavlov
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import struct
from copy import deepcopy

import pytest

from kipng.contracts import BOARD_MATERIAL_TAGS
from kipng.export.glb import prepare_preview_materials


def test_preview_materials_keep_geometry_and_unify_copper(tmp_path, write_glb):
    # Build a model with both PCB finishes, translucent layers, and component materials.
    board_copper = {
        "baseColorFactor": [0.7, 0.61, 0, 1],
        "metallicFactor": 1,
        "roughnessFactor": 0.4,
    }
    pad = {**board_copper, "baseColorFactor": [0.5, 0.5, 0.5, 1]}
    unrelated_metal = {**board_copper, "baseColorFactor": [0.1, 0.2, 0.3, 1]}
    silkscreen = {"baseColorFactor": [1, 1, 1, 0.9], "metallicFactor": 0, "roughnessFactor": 0.9}
    mask = {**silkscreen, "baseColorFactor": [0.1, 0.3, 0.1, 0.83], "roughnessFactor": 0.6}
    step_color = {"baseColorFactor": [0.2, 0.2, 0.2, 1]}
    named_finishes = {
        "board copper": board_copper,
        "pad": pad,
        "unrelated metal": unrelated_metal,
        "silkscreen": silkscreen,
        "solder mask": mask,
        "STEP color": step_color,
    }
    materials = [
        {"name": name, "pbrMetallicRoughness": finish} for name, finish in named_finishes.items()
    ]
    for material in materials:
        if material["name"] in ("silkscreen", "solder mask"):
            material["alphaMode"] = "BLEND"
    original = {material["name"]: deepcopy(material) for material in materials}
    model = tmp_path / "board.glb"
    binary_chunk = write_glb(model, materials)

    # Prepare the model and verify that the GLB header and geometry survived the rewrite.
    prepare_preview_materials(model)
    result = model.read_bytes()
    magic, version, length, json_size, tag = struct.unpack("<4sIII4s", result[:20])
    assert (magic, version, length, tag) == (b"glTF", 2, len(result), b"JSON")
    assert result[20 + json_size :] == binary_chunk
    scene = json.loads(result[20 : 20 + json_size])
    updated = {material["name"]: material for material in scene["materials"]}

    # Both PCB copper materials get the same finish.
    expected_finish = {
        **board_copper,
        "baseColorFactor": [0.66, 0.54, 0.30, 1],
        "roughnessFactor": 0.65,
    }
    assert updated["board copper"]["pbrMetallicRoughness"] == expected_finish
    assert updated["pad"]["pbrMetallicRoughness"] == expected_finish

    # Opaque silkscreen remains legible above the translucent solder mask.
    assert updated["silkscreen"]["alphaMode"] == "OPAQUE"
    assert updated["silkscreen"]["pbrMetallicRoughness"]["baseColorFactor"][3] == 1
    assert updated["solder mask"] == original["solder mask"]

    # Preserve explicit component metals and supply a default for STEP colors.
    assert updated["unrelated metal"] == original["unrelated metal"]
    assert updated["STEP color"]["pbrMetallicRoughness"]["metallicFactor"] == 0

    # Preparing the same model again leaves identical bytes and no temporary files.
    prepare_preview_materials(model)
    assert model.read_bytes() == result
    assert list(tmp_path.iterdir()) == [model]


def test_preview_tags_both_mask_faces_for_viewport_palettes(tmp_path, write_glb):
    # Give both solder-mask meshes and an unrelated component the same starting opacity.
    names = ["board_soldermask", "board_soldermask", "component"]
    materials = [
        {
            "alphaMode": "BLEND",
            "pbrMetallicRoughness": {
                "baseColorFactor": [0.08, 0.2, 0.14, 0.83],
                "metallicFactor": 0,
                "roughnessFactor": 0.6,
            },
        }
        for _ in names
    ]
    meshes = [
        {"name": name, "primitives": [{"material": index}]} for index, name in enumerate(names)
    ]
    model = tmp_path / "board.glb"
    write_glb(model, materials, meshes)

    # Mark both mask faces for live recoloring without changing their GLB finishes.
    prepare_preview_materials(model, board_name="board")
    data = model.read_bytes()
    size = struct.unpack_from("<I", data, 12)[0]
    updated = json.loads(data[20 : 20 + size])["materials"]
    for original, material in zip(materials[:2], updated[:2]):
        assert material == {**original, "alphaCutoff": BOARD_MATERIAL_TAGS["soldermask"]}
    assert updated[2] == materials[2]

    # Preparing an already tagged model leaves its bytes unchanged.
    prepare_preview_materials(model, board_name="board")
    assert model.read_bytes() == data


def test_invalid_glb_is_rejected_without_overwriting_it(tmp_path):
    # Write a GLB header with an unsupported version.
    model = tmp_path / "invalid.glb"
    invalid = struct.pack("<4sIII4s", b"glTF", 1, 20, 0, b"JSON")
    model.write_bytes(invalid)

    # Reject the file and preserve its original bytes.
    with pytest.raises(ValueError, match="GLB 2.0"):
        prepare_preview_materials(model)
    assert model.read_bytes() == invalid


def test_batches_opaque_board_faces_without_changing_vertices_or_transparency(tmp_path):
    # Store three faces in contiguous vertex ranges, each indexed from its own first vertex.
    vertices = [
        (x, y, 0.0) for offset in (0, 2, 4) for x, y in ((offset, 0), (offset, 1), (offset + 1, 0))
    ]
    position_data = b"".join(struct.pack("<3f", *point) for point in vertices)
    index_data = struct.pack("<9H", *([0, 2, 1] * 3)) + b"\0\0"
    binary = position_data + index_data
    positions = [
        {
            "bufferView": 0,
            "byteOffset": 36 * face,
            "componentType": 5126,
            "count": 3,
            "type": "VEC3",
            "min": [2 * face, 0, 0],
            "max": [2 * face + 1, 1, 0],
        }
        for face in range(3)
    ]
    indices = [
        {
            "bufferView": 1,
            "byteOffset": 6 * face,
            "componentType": 5123,
            "count": 3,
            "type": "SCALAR",
        }
        for face in range(3)
    ]
    primitives = [
        {"material": int(face == 2), "attributes": {"POSITION": face}, "indices": 3 + face}
        for face in range(3)
    ]
    scene = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteLength": len(position_data)},
            {"buffer": 0, "byteOffset": len(position_data), "byteLength": len(index_data)},
        ],
        "accessors": positions + indices,
        "materials": [{}, {"alphaMode": "BLEND"}],
        "meshes": [{"name": "board_copper", "primitives": primitives}],
    }
    scene_data = json.dumps(scene).encode("utf-8")
    scene_data += b" " * (-len(scene_data) % 4)
    model = tmp_path / "board.glb"
    header = struct.pack(
        "<4sIII4s", b"glTF", 2, 28 + len(scene_data) + len(binary), len(scene_data), b"JSON"
    )
    model.write_bytes(header + scene_data + struct.pack("<I4s", len(binary), b"BIN\0") + binary)

    # The two opaque faces now share a draw primitive, with their original winding and positions.
    prepare_preview_materials(model, board_name="board")
    result = model.read_bytes()
    json_size = struct.unpack_from("<I", result, 12)[0]
    updated = json.loads(result[20 : 20 + json_size])
    merged, transparent = updated["meshes"][0]["primitives"]
    assert transparent == primitives[2]
    assert merged["material"] == primitives[0]["material"]
    accessor = updated["accessors"][merged["attributes"]["POSITION"]]
    assert accessor == {**positions[0], "count": 6, "max": [3, 1, 0]}
    index_accessor = updated["accessors"][merged["indices"]]
    index_view = updated["bufferViews"][index_accessor["bufferView"]]
    assert index_accessor["count"] == 6
    assert index_view["byteOffset"] == len(binary)
    updated_binary = result[28 + json_size :]
    assert updated_binary[: len(binary)] == binary
    assert struct.unpack("<6H", updated_binary[len(binary) :]) == (0, 2, 1, 3, 5, 4)

    # Reprocessing the already batched scene leaves its bytes unchanged.
    prepare_preview_materials(model, board_name="board")
    assert model.read_bytes() == result


def test_preview_neutralizes_white_led_housing_and_preserves_lens_colors(tmp_path, write_glb):
    # Use the linear RGB exported for KiCad's LED housing, amber diffuser, and blue lens.
    housing = [0.777554274, 0.769720018, 0.626096785, 1.0]
    amber = [0.708704174, 0.504022241, 0.210357457, 1.0]
    blue = [0.016753944, 0.134274319, 0.487405360, 1.0]
    materials = [
        {"pbrMetallicRoughness": {"baseColorFactor": color, "metallicFactor": 0}}
        for color in (housing, amber, blue)
    ]
    materials.append(
        {
            "pbrMetallicRoughness": {
                "baseColorFactor": housing,
                "baseColorTexture": {"index": 0},
                "metallicFactor": 0,
            }
        }
    )
    model = tmp_path / "led.glb"
    write_glb(model, materials)

    # Update the housing in the preview GLB and read back the serialized materials.
    prepare_preview_materials(model)
    result = model.read_bytes()
    json_size = struct.unpack_from("<I", result, 12)[0]
    updated = json.loads(result[20 : 20 + json_size])["materials"]

    # Restore neutral white without changing either lens or the textured material.
    white = (housing[0] + housing[1]) / 2
    assert updated[0]["pbrMetallicRoughness"]["baseColorFactor"] == [white, white, white, 1.0]
    assert updated[1:] == materials[1:]
