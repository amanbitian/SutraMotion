from __future__ import annotations

import base64
import json
from math import atan, pi, sqrt, tan
from pathlib import Path

import numpy as np
from PIL import ImageColor

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.services.cinematic.contracts import FPS, Shot
from sutramotion.services.cinematic.staging import CUBE, FACES, camera, rig, set_meshes


def rotation(matrix):
    """Convert an orthonormal box or camera basis to a glTF quaternion."""
    m = matrix
    trace = float(np.trace(m))
    if trace > 0:
        s = sqrt(trace + 1) * 2
        return [(m[2, 1]-m[1, 2])/s, (m[0, 2]-m[2, 0])/s, (m[1, 0]-m[0, 1])/s, s/4]
    index = int(np.argmax(np.diag(m)))
    j, k = (index+1) % 3, (index+2) % 3
    s = sqrt(1 + m[index, index] - m[j, j] - m[k, k]) * 2
    q = [0.0] * 4
    q[index], q[j], q[k] = s/4, (m[j, index]+m[index, j])/s, (m[k, index]+m[index, k])/s
    q[3] = (m[k, j]-m[j, k])/s
    return q


def transform(vertices):
    corners = vertices[[1, 3, 4]] - vertices[0]
    scale = np.linalg.norm(corners, axis=1)
    return {"translation": vertices.mean(axis=0).tolist(),
            "rotation": rotation((corners / scale[:, None]).T), "scale": scale.tolist()}


def export_scene(shot: Shot, palette: str, size: tuple[int, int], output: Path) -> None:
    data = bytearray()
    document = {"asset": {"version": "2.0", "generator": "SutraMotion"}, "scene": 0, "scenes": [],
                "buffers": [], "bufferViews": [], "accessors": [], "meshes": [], "materials": [],
                "nodes": [], "animations": [], "cameras": []}

    def accessor(samples, kind, scalar_type=5126, bounds=False):
        array = np.asarray(samples, dtype="<f4" if scalar_type == 5126 else "<u2")
        data.extend(bytes((-len(data)) % 4))
        index = len(document["bufferViews"])
        document["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": array.nbytes})
        data.extend(array.tobytes())
        record = {"bufferView": index, "componentType": scalar_type, "count": len(array), "type": kind}
        if bounds:
            record.update(min=np.atleast_1d(array.min(axis=0)).tolist(),
                          max=np.atleast_1d(array.max(axis=0)).tolist())
        document["accessors"].append(record)
        return len(document["accessors"]) - 1

    positions = accessor(CUBE, "VEC3", bounds=True)
    triangles = [index for a, b, c, d in FACES for index in (a, b, c, a, c, d)]
    indices = accessor(triangles, "SCALAR", 5123)
    materials = {}

    def add_mesh(mesh, label):
        if mesh.color not in materials:
            rgb = [value / 255 for value in ImageColor.getrgb(mesh.color)]
            slot = len(materials)
            materials[mesh.color] = slot
            document["materials"].append({
                "pbrMetallicRoughness": {"baseColorFactor": [*rgb, 1], "metallicFactor": 0, "roughnessFactor": .85},
            })
            document["meshes"].append({"primitives": [{"attributes": {"POSITION": positions}, "indices": indices,
                                                        "material": slot}]})
        document["nodes"].append({"name": label, "mesh": materials[mesh.color], **transform(mesh.vertices)})

    for index, mesh in enumerate(set_meshes(shot.setting, palette), 1):
        add_mesh(mesh, f"Set part {index}")
    moving_start = len(document["nodes"])
    for index, actor in enumerate(shot.cast):
        for part, mesh in enumerate(rig(shot, actor, index, 0), 1):
            add_mesh(mesh, f"{actor.title()} part {part}")

    width, height = size
    fov = 2 * atan(tan(pi/10) * height / min(size))
    document["cameras"].append({"name": "Shot camera", "type": "perspective",
                                "perspective": {"yfov": fov, "aspectRatio": width / height, "znear": .1, "zfar": 80}})
    eye, basis = camera(shot, size, 0)
    camera_node = len(document["nodes"])
    document["nodes"].append({"name": "Camera", "camera": 0, "translation": eye.tolist(),
                              "rotation": rotation(basis @ np.diag((1, 1, -1)))})
    document["scenes"].append({"name": shot.title, "nodes": list(range(len(document["nodes"])))})

    frame_times = [frame / FPS for frame in range(0, shot.seconds * FPS + 1, 2)]
    clock = accessor(frame_times, "SCALAR", bounds=True)
    samples = [[] for _ in range(camera_node - moving_start + 1)]
    for current in frame_times:
        checkpoint()
        meshes = [mesh for index, actor in enumerate(shot.cast) for mesh in rig(shot, actor, index, current)]
        eye, basis = camera(shot, size, current)
        for track, mesh in zip(samples, meshes):
            track.append(transform(mesh.vertices))
        samples[-1].append({"translation": eye.tolist(), "rotation": rotation(basis @ np.diag((1, 1, -1)))})

    animation = {"name": shot.title, "channels": [], "samplers": []}
    for index, track in enumerate(samples, moving_start):
        for channel in track[0]:
            coords = [frame[channel] for frame in track]
            if channel == "rotation":
                for i in range(1, len(coords)):
                    if np.dot(coords[i-1], coords[i]) < 0:
                        coords[i] = [-value for value in coords[i]]
            sampler = len(animation["samplers"])
            animation["samplers"].append({"input": clock,
                "output": accessor(coords, "VEC4" if channel == "rotation" else "VEC3"), "interpolation": "LINEAR"})
            animation["channels"].append({"sampler": sampler, "target": {"node": index, "path": channel}})
    document["animations"].append(animation)
    document["buffers"].append({"byteLength": len(data), "uri": "data:application/octet-stream;base64," +
                                base64.b64encode(data).decode("ascii")})
    output.write_text(json.dumps(document, separators=(",", ":")), encoding="utf-8")
