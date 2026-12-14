"""Reviewed data-only motion templates and presentation previews."""
from __future__ import annotations

from functools import lru_cache
from html import escape
from math import cos, pi, sin
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from sutramotion.services.ai_editor.motion import Color
from sutramotion.services.ai_editor.timeline import Clock, Strict

CATALOG = {
    "animated-title": ("Animated title", "Typography", "text"),
    "lower-third": ("Lower third", "Typography", "text"),
    "subtitle-highlight": ("Subtitle highlight", "Typography", "words"),
    "word-reveal": ("Word-by-word reveal", "Typography", "words"),
    "kinetic-type": ("Kinetic typography", "Typography", "words"),
    "text-callout": ("Text callout", "Typography", "text"),
    "shape": ("Shape", "Graphics", "shape"),
    "arrow": ("Arrow", "Graphics", "shape"),
    "icon": ("Icon", "Graphics", "shape"),
    "progress": ("Progress indicator", "Graphics", "numeric"),
    "counter": ("Numeric counter", "Graphics", "numeric"),
    "timeline": ("Timeline", "Graphics", "diagram"),
    "comparison": ("Comparison cards", "Graphics", "diagram"),
    "info-panel": ("Information panel", "Graphics", "text"),
    "bars": ("Bar chart", "Data visualization", "data"),
    "line": ("Line chart", "Data visualization", "data"),
    "scatter": ("Scatter plot", "Data visualization", "data"),
    "donut": ("Donut chart", "Data visualization", "data"),
    "table": ("Table", "Data visualization", "data"),
    "route": ("Geographic route", "Data visualization", "route"),
    "flowchart": ("Flowchart", "Technical explanation", "diagram"),
    "network": ("Network diagram", "Technical explanation", "diagram"),
    "transformer": ("Transformer architecture", "Technical explanation", "diagram"),
    "architecture": ("Software architecture", "Technical explanation", "diagram"),
    "tokens": ("Tokenization", "Technical explanation", "diagram"),
    "math": ("Mathematical expression", "Technical explanation", "text"),
    "science": ("Scientific process", "Technical explanation", "diagram"),
    "animated-frame": ("Animated frame", "Video composition", "shape"),
    "presenter-callout": ("Presenter callout", "Video composition", "text"),
}
ADAPTERS = {
    "picture-in-picture": ("Picture-in-picture", "Video composition", "layout"),
    "split-screen": ("Split screen", "Video composition", "layout"),
    "screen-layout": ("Screen recording layout", "Video composition", "layout"),
    "image-overlay": ("Image overlay", "Video composition", "layout"),
    "rotation": ("Rotating object", "3D", "threejs"),
    "exploded-view": ("Exploded view", "3D", "threejs"),
    "camera": ("Camera choreography", "3D", "threejs"),
    "particles": ("Particles", "3D", "threejs"),
    "isometric": ("Isometric scene", "3D", "programmable"),
    "simulation": ("Approved simulation", "3D", "programmable"),
}

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Number = Annotated[float, Field(strict=True, ge=-1e12, le=1e12)]


class Part(Strict):
    text: Label
    time_ms: Clock


class Component(Strict):
    template: str = Field(max_length=40)
    version: Literal[1] = 1
    text: str = Field(default="", max_length=200)
    labels: list[Label] = Field(default_factory=list, max_length=12)
    values: list[Number] = Field(default_factory=list, max_length=12)
    points: list[tuple[Number, Number]] = Field(default_factory=list, max_length=64)
    edges: list[tuple[int, int]] = Field(default_factory=list, max_length=24)
    words: list[Part] = Field(default_factory=list, max_length=32)
    color: Color = "#f4af66"

    @model_validator(mode="after")
    def inputs(self):
        if self.template in ADAPTERS:
            raise ValueError("This entry uses its native engine or the editor's existing media layout tools")
        if self.template not in CATALOG:
            raise ValueError("Unknown reviewed motion component")
        kind = CATALOG[self.template][2]
        if kind == "text" and not self.text.strip():
            raise ValueError("Supply approved text")
        if kind == "words" and (not self.words or any(a.time_ms >= b.time_ms for a, b in zip(self.words, self.words[1:]))):
            raise ValueError("Supply approved words with strictly increasing timeline times")
        if self.template == "scatter" and (not self.points or len(self.points) != len(self.labels) or len(self.points) > 12):
            raise ValueError("Scatter points must correspond to the supplied labels")
        if kind == "data" and self.template != "scatter" and (not self.values or len(self.values) != len(self.labels)):
            raise ValueError("Chart values must correspond to the supplied labels")
        if self.template == "donut" and (min(self.values) < 0 or not sum(self.values)):
            raise ValueError("Donut data must have a positive total and nonnegative values")
        if kind == "route" and (len(self.points) < 2 or any(abs(x) > 180 or abs(y) > 90 for x, y in self.points)):
            raise ValueError("Supply at least two valid longitude / latitude points")
        if kind == "diagram" and (not self.labels or any(min(a, b) < 0 or max(a, b) >= len(self.labels) or a == b for a, b in self.edges)):
            raise ValueError("Supply node labels and valid distinct edge endpoints")
        if kind == "numeric" and len(self.values) != 1:
            raise ValueError("Supply one numeric value")
        if self.template == "progress" and not 0 <= self.values[0] <= 100:
            raise ValueError("Progress must be in the range 0–100")
        return self


def example(template):
    kind = CATALOG[template][2]
    options = {
        "text": {"text": "Motion study"},
        "words": {"words": [{"text": word, "time_ms": i * 200} for i, word in enumerate(("Frame", "by", "frame"))]},
        "shape": {},
        "numeric": {"values": [72]},
        "data": {"labels": ["Sample A", "Sample B", "Sample C", "Sample D"], "values": [16, 28, 22, 35]},
        "route": {"points": [(10, 20), (18, 28), (26, 24), (34, 42), (48, 36)]},
        "diagram": {"labels": ["Input", "Process", "Output"], "edges": [(0, 1), (1, 2)]},
    }
    values = options[kind]
    if template == "scatter":
        values = {"labels": values["labels"], "points": [(4, 8), (9, 22), (12, 18), (15, 35)]}
    return Component(template=template, **values)


def registry():
    return [{"id": key, "version": 1, "name": name, "category": category, "renderer": "hyperframes",
             "editable": True, "preview": f"/api/ai-editor/motion-components/{key}/preview",
             "budget": {"labels": 12, "route_points": 64, "words": 32}, "example": example(key).model_dump(mode="json")}
            for key, (name, category, _) in CATALOG.items()] + [
        {"id": key, "version": 1, "name": name, "category": category, "renderer": engine, "editable": engine == "layout",
         "preview": "/web/assets/gallery/v1/threejs-math_dark-enhanced.webp" if engine == "threejs" else
                    "/web/assets/gallery/v1/programmable-isometric_simulation-1.0.0.webp" if engine == "programmable"
                    else f"/api/ai-editor/motion-components/{key}/preview",
         "detail": "Use the existing picture layer controls" if engine == "layout" else "Native render, then import a verified intermediate"}
        for key, (name, category, engine) in ADAPTERS.items()]


@lru_cache(maxsize=256)
def _shapes(payload: str) -> str:
    item = Component.model_validate_json(payload)
    kind = CATALOG[item.template][2]
    accent = item.color
    color = f'fill="{accent}" style="fill:var(--motion-color,{accent})"'

    def text(x, y, value, *, size=17, anchor="middle"):
        return f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" fill="#f9edef">{escape(str(value))}</text>'

    def points(values):
        xs, ys = zip(*values, strict=True)
        return [(32 + (x - min(xs)) / (max(xs) - min(xs) or 1) * 416,
                 154 - (y - min(ys)) / (max(ys) - min(ys) or 1) * 124) for x, y in values]

    if kind == "text":
        position = 126 if item.template == "lower-third" else 64
        rendered = f'<rect x="26" y="{position}" width="428" height="56" rx="10" fill="#262038"/>'
        rendered += f'<rect x="30" y="{position+6}" width="4" height="44" rx="2" {color}/>'
        rendered += text(46, position + 35, item.text, size=min(24, 650 // max(len(item.text), 1)), anchor="start")
    elif kind == "words":
        rows = [item.words[i:i + 6] for i in range(0, len(item.words), 6)]
        rendered = ""
        for row, words in enumerate(rows):
            rest = 420 / len(words)
            for index, word in enumerate(words):
                x, y = 30 + index * rest, 24 + row * 27
                rendered += f'<g data-motion-word="{word.time_ms}" data-motion-word-mode="{item.template}"><rect x="{x:.2f}" y="{y}" width="{rest-4:.2f}" height="24" rx="5" {color} opacity=".42"/>'
                rendered += text(round(x + (rest - 4) / 2), y + 16, word.text, size=11) + "</g>"
    elif kind == "shape":
        shapes = {
            "arrow": '<path d="M78 76H310V42L408 100L310 158V121H78Z"',
            "icon": '<path d="M242 21L270 72L328 80L286 121L296 178L242 151L188 178L198 121L156 80L214 72Z"',
            "animated-frame": f'<rect x="40" y="24" width="400" height="152" rx="18" fill="none" stroke="{accent}" stroke-width="8"',
        }
        default = '<rect x="76" y="36" width="328" height="128" rx="28"'
        rendered = f'{shapes.get(item.template, default)} {color}/>' if item.template != "animated-frame" else shapes[item.template] + "/>"
    elif kind == "numeric":
        value = item.values[0]
        if item.template == "progress":
            rendered = '<rect x="40" y="80" width="400" height="32" rx="16" fill="#332a46"/>'
            rendered += f'<rect x="40" y="80" width="{value*4:g}" height="32" rx="16" {color} data-motion-bar="1"/>'
            rendered += text(240, 142, f"{value:g}%")
        else:
            rendered = f'<text x="240" y="114" text-anchor="middle" font-size="52" {color} data-motion-counter="{value:g}">{value:g}</text>'
    elif kind == "diagram":
        coords = [(70 + (index % 4) * 112, 35 + (index // 4) * 61) for index in range(len(item.labels))]
        links = item.edges or (list(zip(range(len(coords) - 1), range(1, len(coords)))) if item.template in {"timeline", "tokens", "science"} else [])
        rendered = "".join(f'<path d="M{coords[a][0]} {coords[a][1]}L{coords[b][0]} {coords[b][1]}" stroke="{accent}" stroke-width="3"/>' for a, b in links)
        for n, (label, (x, y)) in enumerate(zip(item.labels, coords, strict=True)):
            rendered += f'<g data-motion-part="{n/max(1,len(coords)):.4f}"><rect x="{x-45}" y="{y-16}" width="90" height="34" rx="8" fill="#342940" stroke="{accent}"/>'
            rendered += text(x, y + 4, label, size=min(12, 130 // len(label))) + "</g>"
    elif kind == "route":
        line = points(item.points)
        rendered = f'<polyline points="{" ".join(f"{x:.2f},{y:.2f}" for x,y in line)}" fill="none" stroke="{accent}" stroke-width="4" pathLength="1" data-motion-line="1"/>'
    elif item.template == "table":
        rendered = ""
        for index, (label, value) in enumerate(zip(item.labels, item.values, strict=True)):
            column, row = divmod(index, 6)
            x, y = 24 + 230 * column, 30 + 26 * row
            rendered += f'<rect x="{x}" y="{y-14}" width="208" height="23" rx="3" fill="#33283e"/>'
            rendered += text(x + 9, y, label, size=min(12, 120 // len(label)), anchor="start")
            rendered += text(x + 198, y, f"{value:g}", size=12, anchor="end")
    elif item.template == "donut":
        rendered, angle = "", -pi / 2
        for index, (label, value) in enumerate(zip(item.labels, item.values, strict=True)):
            sweep = 2 * pi * value / sum(item.values)
            if sweep:
                end = angle + min(sweep, 2 * pi - 1e-6)
                positions = [f"{140+64*cos(a):.3f} {100+64*sin(a):.3f}" for a in (angle, end)]
                rendered += (f'<path d="M{positions[0]} A64 64 0 {int(sweep>pi)} 1 {positions[1]}" fill="none" '
                             f'stroke="{accent}" stroke-opacity="{1-index/max(1,len(item.values)+1):.2f}" stroke-width="28" pathLength="1" data-motion-line="1"/>')
            rendered += text(248, 21 + index * 14, f"{label}  {value:g}", size=10, anchor="start")
            angle += sweep
    elif item.template == "bars":
        low, high = min(0, *item.values), max(0, *item.values)
        step, span = 420 / len(item.values), high - low or 1
        baseline = 158 + low / span * 120
        rendered = f'<path d="M28 {baseline:.3f}H452" stroke="#9d91ac"/>'
        for index, (label, value) in enumerate(zip(item.labels, item.values, strict=True)):
            x = 30 + index * step
            height = abs(value) * 120 / span
            rendered += f'<rect x="{x+4:.3f}" y="{baseline-(height if value>=0 else 0):.3f}" width="{step-8:.3f}" height="{height:.3f}" rx="4" {color} data-motion-bar="1"/>'
            rendered += text(round(x + step / 2), 181, label, size=min(11, max(5, round((step - 5) / len(label)))))
            rendered += text(round(x + step / 2), round(baseline - height - 5 if value >= 0 else baseline + height + 11),
                             f"{value:g}", size=10)
    else:
        scatter = item.template == "scatter"
        plot = points(item.points if scatter else list(enumerate(item.values)))
        rendered = '<path d="M24 24V158H456" fill="none" stroke="#9d91ac"/>'
        if item.template == "line":
            rendered += f'<polyline points="{" ".join(f"{x:.2f},{y:.2f}" for x,y in plot)}" fill="none" stroke="{accent}" stroke-width="3" pathLength="1" data-motion-line="1"/>'
        quantities = [f"{x:g}, {y:g}" for x, y in item.points] if scatter else [f"{value:g}" for value in item.values]
        for index, ((x, y), label, value) in enumerate(zip(plot, item.labels, quantities, strict=True)):
            rendered += f'<g data-motion-part="{index/max(1,len(plot)):.4f}"><circle cx="{x:.2f}" cy="{y:.2f}" r="5" {color}/>'
            rendered += text(round(x), 176, label, size=min(11, 36 // len(label) + 5))
            rendered += text(round(x), round(y - 9), value, size=10) + "</g>"
    return rendered


def svg(component: Component, *, cover=False):
    background = '<rect width="480" height="200" rx="14" fill="#171323"/>' if cover else ""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 200" width="100%" height="100%" '
            'font-family="Arial,sans-serif">' + background + _shapes(component.model_dump_json()) + "</svg>")


def layout_svg(template):
    if template == "split-screen":
        boxes = [(20, 35, 210, 135), (250, 35, 210, 135)]
    elif template == "screen-layout":
        boxes = [(20, 24, 330, 152), (362, 68, 98, 88)]
    else:
        boxes = [(20, 24, 440, 152), (323, 94, 120, 66)]
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 200">'
            '<rect width="480" height="200" rx="14" fill="#171323"/>' +
            "".join(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{color}"/>'
                    for (x, y, w, h), color in zip(boxes, ("#463659", "#f4af66"), strict=True)) + "</svg>")
