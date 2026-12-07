from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import cos, pi, sin, tan

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageOps

from sutramotion.services.cinematic.contracts import Actor, Shot

PALETTES = {
    "dusk": ("#131b3e", "#bc647c", "#332e53", "#ed9e82", "#79627f"),
    "moonlight": ("#0d1732", "#42677f", "#192c43", "#91cbd3", "#4a6f82"),
    "daybreak": ("#4f749a", "#f2c0a0", "#55576c", "#ffe1a3", "#a78f91"),
}
COLORS = {"amber": ("#efa655", "#f4dfbb"), "teal": ("#4eb3b4", "#c6f0df")}
FACES = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 4, 7, 3),
         (1, 2, 6, 5), (0, 1, 5, 4), (3, 7, 6, 2))
FACE_INDICES = np.asarray(FACES)
CUBE = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                 [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], dtype=float) * .5
SHADE = (.8, 1.04, .72, .94, .54, 1.2)


@dataclass
class Mesh:
    vertices: np.ndarray
    color: str


def cuboid(center, size, color, angle=0.0):
    rotation = np.array([[cos(angle), 0, sin(angle)], [0, 1, 0], [-sin(angle), 0, cos(angle)]])
    return Mesh((CUBE * size) @ rotation.T + center, color)


def limb(first, last, width, color):
    a, b = np.array(first), np.array(last)
    vertical = b - a
    across = np.cross(vertical, (0, 0, 1))
    if np.linalg.norm(across) < 1e-6:
        across = np.cross(vertical, (1, 0, 0))
    across = across / np.linalg.norm(across)
    depth = np.cross(across, vertical)
    depth = depth / np.linalg.norm(depth)
    basis = np.stack((across * width, vertical, depth * width))
    return Mesh(CUBE @ basis + (a + b) * .5, color)


def position(shot: Shot, index: int, t: float) -> float:
    if index:
        return 1.42
    if shot.action in {"walk", "run"}:
        distance = 3.8 if shot.action == "run" else 2.5
        return (t / shot.seconds - .5) * distance
    return -.68 if len(shot.cast) == 2 else 0.0


def rig(shot: Shot, actor: Actor, index: int, t: float) -> list[Mesh]:
    main, highlight = COLORS[actor]
    pivot = (position(shot, index, t), 0, .05 if index == 0 else .3)
    moving = index == 0 and shot.action in {"walk", "run"}
    wave = index == 0 and shot.action == "wave"
    nod = index == 0 and shot.action == "nod"
    heading = ((t / shot.seconds) * pi * 1.7 if index == 0 and shot.action == "turn"
               else .9 if moving else -.24 if index else .18)
    step = 1.9 if shot.action == "run" else 1.3
    swing = t * pi * 2 * step
    base = .91 + (.035 * abs(cos(swing)) if moving else 0)

    def world(x, y, z):
        return (pivot[0] + cos(heading) * x + sin(heading) * z, y,
                pivot[2] - sin(heading) * x + cos(heading) * z)

    chin = .02 * cos(t * 8) if nod else 0
    armor, joint = "#22263e", "#343c52"
    meshes = [
        cuboid(world(0, base + .23, 0), (.48, .51, .31), main, heading),
        cuboid(world(0, base - .055, 0), (.4, .14, .30), armor, heading),
        cuboid(world(0, base + .27, .17), (.29, .14, .045), highlight, heading),
        cuboid(world(0, base + .57, 0), (.16, .16, .19), joint, heading),
        cuboid(world(0, base + .76 + chin, .04), (.43, .34, .33), main, heading),
        cuboid(world(0, base + .79, .208 + chin), (.32, .12, .045), armor, heading),
        cuboid(world(.075, base + .79, .237 + chin), (.051, .035, .019), highlight, heading),
        cuboid(world(-.075, base + .79, .237 + chin), (.051, .035, .019), highlight, heading),
        limb(world(.12, base + .88, 0), world(.17, base + 1.04, 0), .035, armor),
        cuboid(world(.17, base + 1.04, 0), (.067, .067, .067), highlight, heading),
    ]
    for side in (-1, 1):
        cycle = swing + (pi if side == 1 else 0)
        forward = .26 * cos(cycle) if moving else 0
        elevation = .18 * max(0, sin(cycle)) if moving else 0
        hip = world(.125 * side, base - .09, 0)
        knee = world(.145 * side, .46 + elevation / 2, forward * .35 + .085)
        heel = world(.145 * side, .12 + elevation, forward)
        meshes.extend((limb(hip, knee, .14, main), limb(knee, heel, .125, joint),
                       cuboid(world(.145 * side, .08 + elevation, forward + .08),
                              (.20, .15, .34), armor, heading)))
        shoulder = world(.31 * side, base + .42, 0)
        if wave and side == 1:
            elbow = world(.49, base + .49, .05)
            hand = world(.51 + .11 * sin(t * 9), base + .82, .085)
        else:
            arm = -.16 * cos(cycle) if moving else .035 * sin(t * 2 + side)
            elbow = world(.34 * side, base + .17, arm)
            hand = world(.36 * side, base - .02, arm * 1.6 + .045)
        meshes.extend((limb(shoulder, elbow, .117, main), limb(elbow, hand, .102, joint),
                       cuboid(hand, (.128, .135, .135), highlight, heading)))
    return meshes


@lru_cache(maxsize=18)
def set_meshes(setting, palette):
    _, _, concrete, glow, muted = PALETTES[palette]
    meshes = [cuboid((0, -.20, -1.6), (15, .3, 13), concrete)]
    for x in range(-6, 7):
        meshes.append(cuboid((x, -.042, -1.6), (.016, .006, 10), muted))
    for z in range(-6, 4):
        meshes.append(cuboid((0, -.042, z), (13, .006, .016), muted))
    if setting == "courtyard":
        for x in (-4.5, -2.25, 2.25, 4.5):
            meshes.extend((cuboid((x, 1.15, -2.4), (.32, 2.3, .38), muted),
                           cuboid((x, 2.10, -2.38), (.42, .16, .45), glow)))
        meshes.append(cuboid((0, 2.35, -2.4), (10, .25, .68), concrete))
    elif setting == "station":
        for x in (-4.2, -1.4, 1.4, 4.2):
            meshes.extend((cuboid((x, 1.45, -3), (.22, 2.9, .28), muted),
                           cuboid((x, 2.6, -2.9), (.35, .18, .40), glow)))
        meshes.extend((cuboid((0, 3.07, -3), (10, .34, 1.55), concrete),
                       cuboid((0, .21, -3.4), (12, .18, .6), glow)))
    else:
        for x, y, z, angle in ((-4, .8, -3.1, .38), (-2.9, .44, -4, .65),
                                (2.5, .60, -3.3, .3), (4.4, 1.3, -5, .58)):
            meshes.append(cuboid((x, y, z), (1.5, y * 2, 1.4), muted, angle))
    return meshes + [cuboid((3.1, .29, -.16), (.33, .58, .32), concrete),
                     cuboid((3.1, .62, -.16), (.28, .16, .27), glow)]


@lru_cache(maxsize=12)
def backdrop(size, palette):
    w, h = size
    sky, horizon, ground, glow, _ = PALETTES[palette]
    image = ImageOps.colorize(Image.linear_gradient("L").resize(size), sky, horizon)
    draw = ImageDraw.Draw(image)
    r = min(size) * .115
    x, y = w * .75, h * .24
    draw.ellipse((x-r, y-r, x+r, y+r), fill=glow)
    draw.polygon([(0, h*.56), (w*.16, h*.42), (w*.25, h*.50), (w*.38, h*.35), (w*.51, h*.52),
                  (w*.61, h*.45), (w*.70, h*.52), (w*.85, h*.36), (w, h*.53),
                  (w, h), (0, h)], fill=ground)
    return image


def camera(shot, size, t):
    phase = t / shot.seconds
    follow = position(shot, 0, t) if shot.camera == "tracking" else 0
    angle = -.62 + .98 * phase if shot.camera == "orbit" else .29 if shot.camera == "tracking" else .15
    distance = 5.8 - 1.6 * phase if shot.camera == "dolly" else 5.7
    if size[1] > size[0]:
        distance += 1.25 if len(shot.cast) > 1 else .5
    center = np.array((follow * .78, .92, -.10))
    eye = center + np.array((sin(angle) * distance, 1.24, cos(angle) * distance))
    forward = center - eye
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, (0, 1, 0))
    right /= np.linalg.norm(right)
    return eye, np.stack((right, np.cross(right, forward), forward)).T


@lru_cache(maxsize=512)
def tint(color, face):
    return tuple(min(255, int(value * SHADE[face])) for value in ImageColor.getrgb(color))


def render_frame(shot: Shot, palette: str, size: tuple[int, int], seconds: float) -> Image.Image:
    w, h = size
    canvas = backdrop(size, palette).copy()
    draw = ImageDraw.Draw(canvas)
    eye, view = camera(shot, size, seconds)
    lens = min(w, h) / (2 * tan(pi / 10))
    meshes = list(set_meshes(shot.setting, palette))
    for index, actor in enumerate(shot.cast):
        meshes.extend(rig(shot, actor, index, seconds))
    points = (np.stack([mesh.vertices for mesh in meshes]) - eye) @ view
    faces = points[:, FACE_INDICES]
    origins = faces[:, :, 0]
    normals = np.cross(faces[:, :, 1] - origins, faces[:, :, 2] - origins)
    facing_camera = np.einsum("mfi,mfi->mf", normals, origins) > 0
    in_front = np.min(faces[:, :, :, 2], axis=2) > .2
    mesh_indices, face_indices = np.nonzero(facing_camera & in_front)
    visible = faces[mesh_indices, face_indices]
    depth = visible[:, :, 2].mean(axis=1)
    screen = visible[:, :, :2] / visible[:, :, 2:] * lens * (1, -1) + (w*.5, h*.51)
    for index in np.argsort(-depth, kind="stable"):
        color = tint(meshes[mesh_indices[index]].color, int(face_indices[index]))
        draw.polygon([tuple(point) for point in screen[index]], fill=color)
    return canvas
