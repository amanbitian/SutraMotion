from __future__ import annotations

from functools import lru_cache
from math import ceil, cos, pi, sin
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from sutramotion.models.motion_style import MotionStyle
from sutramotion.nodes.visual import Rect, _emblem, _text, scene_layout

# Background, surface, ink, accent and radius. Each style also has a different
# background treatment and title presentation.
PALETTES = {
    "swiss": ("#F2EFE9", "#FFFFFF", "#191817", "#BC2F28", 2),
    "whiteboard": ("#FFFDF5", "#FFFEFA", "#1D2C3A", "#2472AA", 13),
    "neon": ("#100D24", "#251D46", "#F5F3FF", "#78DDFF", 14),
    "soft_shapes": ("#F7E6D8", "#FFF3DF", "#3D2527", "#A63D5D", 28),
    "ink": ("#ECE3D2", "#F4ECDC", "#2D2220", "#A3422B", 3),
    "blueprint": ("#102B45", "#1A3F5D", "#EDFBFF", "#7BDAE8", 2),
    "paper_cut": ("#E8CCAD", "#F7E7C6", "#39251E", "#A3373F", 12),
    "pixel": ("#271D41", "#302856", "#F7EEE2", "#FBAD38", 0),
    "platformer": ("#5C94FC", "#FFF4D6", "#1F1A38", "#D8352A", 0),
    "math_dark": ("#14161C", "#1F232C", "#ECEFF4", "#58C4DD", 6),
}


def _rgb(color: str) -> tuple[int, ...]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _mix(a: str, b: str, fraction: float) -> str:
    return "#" + "".join(f"{round(x + (y - x) * fraction):02x}" for x, y in zip(_rgb(a), _rgb(b)))


def _luminance(color: str) -> float:
    values = [value / 255 for value in _rgb(color)]
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in values]
    return sum(weight * value for weight, value in zip((0.2126, 0.7152, 0.0722), linear))


def _readable(color: str, surface: str, ink: str) -> str:
    a, b = sorted((_luminance(color), _luminance(surface)))
    return color if (b + 0.05) / (a + 0.05) >= 4.5 else ink


@lru_cache(maxsize=24)
def _serif(size: int):
    return ImageFont.truetype("DejaVuSerif-Bold.ttf", size)


def _header(draw, title: str, box: Rect, u: int, ink: str, preset: str) -> None:
    if preset == "ink" and "\n" not in title:
        size = max(22, u // 12)
        try:
            font = _serif(size)
            x0, y0, x1, y1 = draw.textbbox((0, 0), title, font=font)
        except OSError:
            pass
        else:
            if x1 - x0 < box.width and y1 - y0 < box.height:
                draw.text((box.left - x0, box.center[1] - (y1 + y0) // 2), title, font=font, fill=ink)
                return
    _text(draw, title, box, max(22, u // 13), bold=True, color=ink)


def _illustrate(draw, box: Rect, motif: str, phase: float, accent: str, line: str,
                ink: str, character: bool, surface: str, motion: float = 0) -> None:
    cx, cy = box.center
    radius = min(box.width, box.height) * .34
    pulse = (1 - cos(motion * 2 * pi)) / 2
    stroke = max(3, round(radius / 25))
    offset = radius * .2 if character else 0
    cx -= offset

    def point(x, y):
        return round(cx + x * radius), round(cy + y * radius)

    def dot(x, y, r, fill):
        draw.ellipse((*point(x - r, y - r), *point(x + r, y + r)), fill=fill)

    if motif == "orbit":
        for size in (.42, .78, 1.06):
            draw.ellipse((*point(-size, -size * .66), *point(size, size * .66)),
                         outline=line, width=stroke)
        dot(0, 0, .21, ink)
        angle = phase * pi * 1.6 + motion * 2 * pi
        dot(.78 * cos(angle), .51 * sin(angle), .12, accent)
        dot(1.06 * cos(angle + 2.5), .7 * sin(angle + 2.5), .085, accent)
    elif motif == "network":
        nodes = [(-.86, -.42), (-.58, .55), (0, 0), (.63, -.56), (.87, .45)]
        active = round(phase * 4)
        for index, node in enumerate(nodes):
            draw.line((*point(*nodes[2]), *point(*node)), fill=accent if index <= active else line, width=stroke)
        for index, node in enumerate(nodes):
            size = .12 if index != 2 else .21
            wave = (1 - cos((motion - index / len(nodes)) * 2 * pi)) / 2
            dot(*node, size + .035 * wave, accent if index <= active else ink)
    elif motif in {"path", "signal", "growth"}:
        points = {
            "path": [(-.94, .43), (-.62, .3), (-.44, -.33), (-.04, -.55), (.47, -.21), (.9, -.58)],
            "signal": [(-.9, .13), (-.60, .13), (-.4, -.56), (-.08, .54), (.23, -.39), (.50, .12), (.9, .12)],
            "growth": [(-.93, .56), (-.6, .4), (-.22, .31), (.1, .05), (.47, -.25), (.92, -.66)],
        }[motif]
        draw.line([point(*end) for end in points], fill=line, width=stroke, joint="curve")
        index = min(len(points) - 2, int(phase * (len(points) - 1)))
        fraction = phase * (len(points) - 1) - index
        x, y = points[index]
        nx, ny = points[index + 1]
        marker = (x + (nx - x) * fraction, y + (ny - y) * fraction)
        draw.line([point(*end) for end in [*points[:index + 1], marker]], fill=accent,
                  width=stroke * 2, joint="curve")
        dot(*marker, .11 + .045 * pulse, ink)
    elif motif == "spark":
        for index in range(8):
            angle = index * pi / 4
            base = .25 + .24 * phase
            end = .53 + .39 * phase + .10 * pulse
            draw.line((*point(base * cos(angle), base * sin(angle)),
                       *point(end * cos(angle), end * sin(angle))), fill=accent, width=stroke * 2)
        dot(0, 0, .18 + .09 * phase + .06 * pulse, ink)
    if character:
        # A recurring original guide, drawn as a small astronaut with a visor.
        gear = min(radius * .47, box.width * .17)
        x = box.right - gear - stroke
        y = box.bottom - gear * 1.25 - stroke - gear * .16 * pulse
        draw.rounded_rectangle((x - gear * .67, y, x + gear * .67, y + gear * 1.19),
                               radius=round(gear / 3), fill=ink)
        draw.ellipse((x - gear, y - gear, x + gear, y + gear), fill=surface, outline=ink, width=stroke)
        draw.rounded_rectangle((x - gear * .73, y - gear * .45, x + gear * .73, y + gear * .35),
                               radius=round(gear / 4), fill=ink)
        for dx in (-.34, .34):
            draw.ellipse((x + gear * (dx - .12), y - gear * .20, x + gear * (dx + .12),
                          y + gear * .05), fill=accent)


def _restaurant(draw, box: Rect, *, response: bool, progress: float, motion: float,
                surface: str, ink: str, accent: str, line: str) -> None:
    """Show a restaurant order as a ticket travelling between the app and kitchen."""
    cx, cy = box.center
    scale = min(box.width / 6, box.height / 4)
    stroke = max(2, round(scale / 17))

    def rect(x1, y1, x2, y2):
        return (round(cx + x1 * scale), round(cy + y1 * scale),
                round(cx + x2 * scale), round(cy + y2 * scale))

    def point(x, y):
        return round(cx + x * scale), round(cy + y * scale)

    def edge(x1, y1, x2, y2, color=ink):
        draw.line(rect(x1, y1, x2, y2), fill=color, width=stroke)

    draw.ellipse(rect(-2.55, .66, 2.6, 1.06), fill=_mix(surface, accent, .13))
    edge(-1.29, -.03, 1.06, -.03, line)
    direction = -1 if response else 1
    arrow = -1.24 if response else 1.04
    draw.polygon([point(arrow, -.03),
                  point(arrow - .19 * direction, -.14),
                  point(arrow - .19 * direction, .08)], fill=accent)

    draw.rounded_rectangle(rect(-2.49, -1.16, -1.32, .85), radius=round(scale * .17),
                           fill=ink)
    draw.rounded_rectangle(rect(-2.40, -1.04, -1.41, .68), radius=round(scale * .1),
                           fill=_mix(surface, accent, .09))
    draw.rounded_rectangle(rect(-2.25, -.94, -1.56, -.59), radius=round(scale * .06),
                           fill=accent)
    edge(-2.23, -.40, -1.63, -.40)
    edge(-2.23, -.17, -1.78, -.17)
    draw.rounded_rectangle(rect(-2.23, .43, -1.59, .55), radius=round(scale * .06),
                           fill=accent)

    draw.rounded_rectangle(rect(1.06, .32, 2.55, .85), radius=round(scale * .07),
                           fill=accent)
    draw.rounded_rectangle(rect(1.0, .25, 2.61, .37), radius=round(scale * .05),
                           fill=ink)
    draw.pieslice(rect(1.24, -.51, 2.38, 1.03), start=180, end=360,
                  fill=_mix(surface, accent, .27), outline=ink, width=stroke)
    draw.ellipse(rect(1.73, -.63, 1.90, -.46), fill=ink)
    for index in range(3):
        x = 1.55 + index * .26
        drift = .055 * sin(2 * pi * (motion + index / 3))
        draw.arc(rect(x + drift - .10, -1.15, x + drift + .11, -.70),
                 start=85, end=260, fill=line, width=stroke)
    for label, bounds in (("APP", (-2.48, 1.12, -1.33, 1.51)),
                          ("KITCHEN", (1.0, 1.12, 2.61, 1.51))):
        _text(draw, label, Rect(*rect(*bounds)), round(scale * .22), color=ink, bold=True, center=True)

    ticket = direction * (-.92 + 1.84 * progress)
    lift = -.17 * sin(pi * progress)
    draw.rounded_rectangle(rect(ticket - .27, lift - .25, ticket + .27, lift + .24),
                           radius=round(scale * .06), fill=surface, outline=accent, width=stroke)
    if response:
        draw.line([point(ticket - .12, lift), point(ticket - .03, lift + .08),
                   point(ticket + .13, lift - .08)], fill=accent, width=stroke)
    else:
        edge(ticket - .12, lift - .07, ticket + .12, lift - .07, accent)
        edge(ticket - .12, lift + .07, ticket + .06, lift + .07, accent)


def film_panel(graphic: Rect, width: int, height: int) -> tuple[Rect, Rect]:
    gap = max(12, min(width, height) // 36)
    if width < height:
        cut = graphic.top + graphic.height * 54 // 100
        return (Rect(graphic.left, graphic.top, graphic.right, cut),
                Rect(graphic.left, cut + gap, graphic.right, graphic.bottom))
    cut = graphic.left + graphic.width * 56 // 100
    return (Rect(graphic.left, graphic.top, cut, graphic.bottom),
            Rect(cut + gap, graphic.top, graphic.right, graphic.bottom))


@lru_cache(maxsize=8)
def _backdrop(width: int, height: int, title: str, draft: bool, logo, preset: str,
              bg: str, ink: str, accent: str, line: str, line_width: int,
              area: Rect, heading: Rect) -> Image.Image:
    label_accent = _readable(accent, bg, ink)
    image = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(image)
    u = min(width, height)
    if preset in {"neon", "blueprint", "math_dark"}:
        spacing = max(16, u // (14 if preset == "neon" else 27))
        grid = _mix(bg, accent, 0.13)
        for x in range(area.left, area.right, spacing):
            draw.line((x, heading.bottom, x, area.bottom), fill=grid)
        for y in range(heading.bottom, area.bottom, spacing):
            draw.line((area.left, y, area.right, y), fill=grid)
    elif preset == "whiteboard":
        spacing = max(14, u // 36)
        for x in range(area.left, area.right, spacing):
            for y in range(heading.bottom, area.bottom, spacing):
                draw.ellipse((x, y, x + 1, y + 1), fill=line)
    elif preset == "paper_cut":
        spacing = max(8, u // 75)
        for row, y in enumerate(range(heading.bottom, area.bottom, spacing)):
            for x in range(area.left + row % 4 * 3, area.right, spacing):
                draw.line((x, y, x + 2, y), fill=line)
    elif preset == "pixel":
        side = max(5, u // 55)
        for row in range(3):
            for col in range(9):
                if (row + col) % 2:
                    x = area.right - (col + 1) * side
                    y = heading.bottom + row * side
                    draw.rectangle((x, y, x + side - 1, y + side - 1), fill=accent)
    elif preset == "platformer":
        # A row of brick and question blocks, like a side-scroller's overhead platform.
        side = max(8, u // 40)
        for col in range(10):
            x = area.right - (col + 1) * side
            y = heading.bottom
            draw.rectangle((x, y, x + side - 1, y + side - 1), fill="#FBAD38" if col % 3 == 1 else "#B5481E", outline=ink)
    elif preset == "ink":
        draw.line((area.left, area.top, area.right, area.top), fill=ink, width=1)
        draw.line((area.left, area.bottom, area.right, area.bottom), fill=ink, width=1)
    badge_h = max(14, heading.top - area.top - 8)
    brand_start = area.left
    if logo:
        emblem = _emblem(logo, badge_h)
        image.paste(emblem, (area.left, area.top), emblem)
        brand_start += badge_h + 12
    brand_end = area.right - (u // 8 if draft else 0)
    _text(draw, "SUTRAMOTION", Rect(brand_start, area.top, brand_end, heading.top - 5), u // 43,
          color=label_accent, bold=True)
    if draft:
        _text(draw, "DRAFT", Rect(brand_end, area.top, area.right, heading.top - 5), u // 47,
              color=ink, center=True)
    _header(draw, title, heading, u, ink, preset)
    draw.line((area.left, heading.bottom, area.right, heading.bottom), fill=accent, width=line_width)
    return image


@lru_cache(maxsize=4)
def _still_photo(path, modified: int, width: int, height: int) -> Image.Image:
    with Image.open(path) as original:
        return ImageOps.fit(original.convert("RGB"), (width, height), method=Image.Resampling.LANCZOS)


def _paint_illustration(image: Image.Image, panel: Rect, params: dict, cfg: dict, preset: str,
                        phase: float, cue: str, progress: float, motion: float,
                        surface: str, ink: str, accent: str, line: str) -> None:
    u = min(image.size)
    draw = ImageDraw.Draw(image)
    motif = params.get("illustration", "none")
    photo = cfg.get("film_photo")
    if photo:
        inset = max(6, u // 90)
        w, h = panel.width - 2 * inset, panel.height - 2 * inset
        source = Path(photo)
        shot = _still_photo(source, source.stat().st_mtime_ns, round(w * 1.04), round(h * 1.04))
        zoom = 1 + .015 * (1 - cos(motion * 2 * pi))
        crop_w, crop_h = shot.width / zoom, shot.height / zoom
        x, y = (shot.width - crop_w) / 2, (shot.height - crop_h) / 2
        image.paste(shot.resize((w, h), Image.Resampling.BICUBIC, box=(x, y, x + crop_w, y + crop_h)),
                    (panel.left + inset, panel.top + inset))
    elif motif.startswith("delivery_"):
        from sutramotion.nodes.delivery_graphics import draw_delivery

        draw_delivery(draw, panel, motif, phase, motion,
                      surface=surface, ink=ink, accent=accent, line=line)
    elif motif.startswith("recruiting_"):
        from sutramotion.nodes.recruiting_graphics import draw_recruiting

        draw_recruiting(draw, panel, motif, phase, motion,
                        surface=surface, ink=ink, accent=accent, line=line,
                        attention_pattern=params.get("attention_pattern"))
    elif diagram := params.get("math_diagram"):
        from sutramotion.nodes.math_graphics import draw_math_diagram

        draw_math_diagram(draw, panel, diagram, phase, motion,
                          surface=surface, ink=ink, accent=accent, line=line)
    elif motif in {"restaurant_request", "restaurant_response"}:
        travel = 0. if cue == "establish" else progress
        _restaurant(draw, panel, response=motif == "restaurant_response", progress=travel,
                    motion=motion, surface=surface, ink=ink, accent=accent, line=line)
    else:
        if preset == "pixel":
            mini = (max(16, panel.width // 13), max(16, panel.height // 13))
            pixels = Image.new("RGB", mini, surface)
            _illustrate(ImageDraw.Draw(pixels), Rect(1, 1, *mini), motif, phase, accent, line, ink,
                        params.get("character", False), surface, motion)
            image.paste(pixels.resize((panel.width - 4, panel.height - 4), Image.Resampling.NEAREST),
                        (panel.left + 2, panel.top + 2))
        else:
            _illustrate(draw, panel, motif, phase, accent, line, ink, params.get("character", False), surface, motion)


def _callout(cards: list[str], beats: list[dict], cue: str, position: float) -> tuple[str, float]:
    if not cue:
        return cards[0], 1.
    if not beats:
        beats = [{"cue": "establish", "at": 0., "text": cards[0]}]
        beats.extend({"cue": "explain", "at": index / max(1, len(cards) - 1), "text": text}
                     for index, text in enumerate(cards[1:]))
    active = None
    for beat in beats:
        if beat["cue"] == cue:
            if beat["at"] > position:
                break
            active = beat
        elif cue == "explain":
            active = beat
        else:
            break
    if active is None:
        return cards[0], 1.
    fade = min(1., max(0., (position - active["at"]) / .045))
    return active["text"], fade if active["cue"] == cue and active["at"] > 0 else 1.


@lru_cache(maxsize=8)
def _editorial_backdrop(size: tuple[int, int], area: Rect, title_box: Rect, title: str,
                       logo, draft: bool, background: str, foreground: str,
                       marker: str, layout: str) -> Image.Image:
    image = Image.new("RGB", size, background)
    draw = ImageDraw.Draw(image)
    unit = min(size)
    bar = max(30, unit // 20)
    offset = 0
    if logo:
        emblem = _emblem(logo, round(bar * .68))
        image.paste(emblem, (area.left, area.top + (bar - emblem.height) // 2), emblem)
        offset = emblem.width + max(8, unit // 95)
    _text(draw, "SUTRAMOTION", Rect(area.left + offset, area.top, area.right, area.top + bar),
          unit // 50, color=foreground, bold=True)
    if draft:
        _text(draw, "DRAFT", Rect(area.right - unit // 9, area.top, area.right, area.top + bar),
              unit // 53, color=foreground, bold=True, center=True)
    draw.line((area.left, area.top + bar + 2, area.right, area.top + bar + 2),
              fill=_mix(background, foreground, .35), width=max(1, unit // 380))
    if layout != "focus":
        marker_bottom = title_box.top - max(4, unit // 120)
        draw.rounded_rectangle((title_box.left, marker_bottom - max(3, unit // 150),
                                title_box.left + unit // 14, marker_bottom), radius=2, fill=marker)
    _text(draw, title, title_box, unit // (17 if layout == "focus" else 10), color=foreground, bold=True)
    return image


def _editorial_frame(title: str, width: int, height: int, cfg: dict, scene: dict, cue: str, progress: float,
                     draft: bool, logo, has_avatar: bool, motion: float, cue_position: float, preset: str,
                     bg: str, surface: str, ink: str, accent: str, line: str) -> Image.Image:
    area, _, _ = scene_layout(width, height, cfg, has_avatar=has_avatar)
    u = min(width, height)
    params = scene["params"]
    if params.get("math_diagram") and (not cfg.get("film_photo") or cfg.get("cutaway_frames")):
        return _math_frame(title, width, height, area, params, cfg, cue, progress, draft, logo,
                           motion, cue_position, bg, ink, accent)
    layout = params["layout"]
    hero = layout == "hero"
    background = _mix(accent, "#351520", .48) if hero else bg
    foreground = "#FFF6E9" if hero else ink
    marker = "#F2BF6D" if hero else accent
    margin = max(16, u // 30)
    first = area.top + max(30, u // 20) + margin
    if width < height:
        title_box = Rect(area.left, first, area.right, first + area.height * 21 // 100)
        panel = Rect(area.left, title_box.bottom + margin // 2, area.right, area.bottom - area.height * 17 // 100)
        caption = Rect(area.left, panel.bottom + margin // 3, area.right, area.bottom)
    elif layout == "focus":
        title_box = Rect(area.left, first, area.right, first + area.height * 14 // 100)
        inset = area.width // 12
        panel = Rect(area.left + inset, title_box.bottom + margin // 3, area.right - inset,
                     area.bottom - area.height * 13 // 100)
        caption = Rect(area.left, panel.bottom + margin // 3, area.right, area.bottom)
    else:
        split = area.left + area.width * 40 // 100
        title_box = Rect(area.left, first + area.height // 9, split - margin, area.bottom - area.height * 37 // 100)
        panel = Rect(split, first, area.right, area.bottom)
        caption = Rect(area.left, title_box.bottom + margin // 2, split - margin, area.bottom - margin)
    image = _editorial_backdrop((width, height), area, title_box, title, logo, draft, background,
                                foreground, marker, layout).copy()
    draw = ImageDraw.Draw(image)
    stage = _mix(bg, accent, .065 if not hero else .095)
    draw.rounded_rectangle(panel.bounds, radius=max(16, u // 26), fill=stage,
                           outline=_mix(stage, ink, .15), width=max(1, u // 260))
    phase = progress * .35 if cue == "establish" else .35 + progress * .65
    _editorial_art(image, panel, params, cfg, preset, phase, cue, progress, motion, cue_position,
                   stage, ink, accent, line)
    label, fade = _callout(params["cards"], params.get("visual_beats", []), cue, cue_position)
    if caption.height > 0 and caption.width > 0:
        color = _mix(background, _readable(marker, background, foreground), .28 + .72 * fade)
        bar_x = caption.left + max(3, u // 200)
        bar_h = min(caption.height // 2, u // 15)
        draw.rounded_rectangle((caption.left, caption.center[1] - bar_h // 2,
                                bar_x, caption.center[1] + bar_h // 2), radius=2, fill=marker)
        _text(draw, label, Rect(bar_x + max(9, u // 50), caption.top, caption.right, caption.bottom),
              u // 21, color=color, bold=True)
    return image


@lru_cache(maxsize=6)
def _math_backdrop(width, height, area, title, logo, draft, bg, ink, accent):
    image = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(image)
    u = min(width, height)
    for y in range(height):
        draw.line((0, y, width, y), fill=_mix(bg, "#000000", .28 * y / height))
    header = area.top + max(22, u // 28)
    offset = 0
    if logo:
        emblem = _emblem(logo, max(16, u // 39))
        image.paste(emblem, (area.left, area.top), emblem)
        offset = emblem.width + max(7, u // 100)
    _text(draw, "SUTRAMOTION", Rect(area.left + offset, area.top, area.right, header),
          u // 55, color=ink, bold=True)
    if draft:
        _text(draw, "DRAFT", Rect(area.right - u // 12, area.top, area.right, header),
              u // 57, color=ink, center=True)
    top = header + u // 32
    bottom = area.top + area.height * 25 // 100
    draw.rounded_rectangle((area.left, top, area.left + u // 19, top + max(3, u // 220)),
                           radius=2, fill=accent)
    title_box = Rect(area.left, top + u // 55, area.right, bottom)
    _header(draw, title, title_box, u, ink, "ink")
    footer = max(35, area.height * 11 // 100)
    panel = Rect(area.left, bottom, area.right, area.bottom - footer)
    surface = _mix(bg, ink, .045)
    edge = _mix(bg, ink, .18)
    draw.rounded_rectangle(panel.bounds, max(9, u // 60), fill=surface, outline=edge, width=max(1, u // 400))
    tick = max(14, u // 36)
    draw.point([(x, y) for x in range(panel.left + tick, panel.right - tick // 2, tick)
                for y in range(panel.top + tick, panel.bottom - tick // 2, tick)], fill=edge)
    return image, panel, surface, edge


def _diagram_phase(params, cue, progress, position):
    anchors = [(beat["at"], beat["focus"]) for beat in params.get("visual_beats", [])
               if beat["cue"] == cue and beat.get("focus") is not None]
    baseline = progress * .35 if cue == "establish" else .35 + progress * .65
    if not anchors:
        return baseline
    previous = [beat["focus"] for beat in params["visual_beats"]
                if cue == "explain" and beat["cue"] == "establish" and beat.get("focus") is not None]
    value = previous[-1] if previous else (0 if cue == "establish" else .35)
    for at, focus in anchors:
        if position < at:
            break
        t = min(1., (position - at) / .025)
        value += (focus - value) * (t * t * (3 - 2 * t))
    return value


def _math_frame(title, width, height, area, params, cfg, cue, progress, draft, logo,
                motion, position, bg, ink, accent):
    backdrop, panel, surface, edge = _math_backdrop(width, height, area, title, logo, draft, bg, ink, accent)
    image = backdrop.copy()
    draw = ImageDraw.Draw(image)
    u = min(width, height)
    phase = _diagram_phase(params, cue, progress, position)
    _editorial_art(image, panel, params, cfg, "blueprint", phase, cue, progress, motion, position,
                   surface, ink, accent, edge)
    label, fade = _callout(params["cards"], params.get("visual_beats", []), cue, position)
    _text(draw, label, Rect(area.left, panel.bottom + u // 85, area.right, area.bottom),
          u // 30, color=_mix(ink, accent, .30 + .65 * fade), bold=True)
    return image


def _editorial_art(image, panel, params, cfg, preset, phase, cue, progress, motion, position,
                   surface, ink, accent, edge):
    frames = cfg.get("cutaway_frames")
    paint_config = {**cfg, "film_photo": None} if frames else cfg
    _paint_illustration(image, panel, params, paint_config, preset, phase, cue, progress, motion,
                        surface, ink, accent, edge)
    if not frames or cue != "explain":
        return
    elapsed = position * max(1, frames - 1)
    delay = min(36, frames * .1)
    duration = min(120, frames * .6)
    envelope = min(1., (elapsed - delay) / 8, (delay + duration - elapsed) / 8)
    if envelope <= 0.:
        return
    margin = max(6, min(image.size) // 90)
    region = Rect(panel.left + margin, panel.top + margin, panel.right - margin, panel.bottom - margin)
    source = Path(cfg["film_photo"])
    original = _still_photo(source, source.stat().st_mtime_ns, region.width, region.height)
    zoom = 1 + .045 * (elapsed - delay) / duration
    x, y = region.width / 2, region.height / 2
    photograph = original.resize(original.size, Image.Resampling.BICUBIC,
                                 box=(x - x / zoom, y - y / zoom, x + x / zoom, y + y / zoom))
    image.paste(Image.blend(image.crop(region.bounds), photograph, envelope), (region.left, region.top))


def draw_film_frame(title: str, body: str, width: int, height: int, cfg: dict,
                    scene: dict, cue: str, progress: float, draft: bool, logo,
                    has_avatar: bool = False, motion: float = 0.0,
                    cue_position: float = 1.0) -> Image.Image:
    style = MotionStyle.model_validate(cfg["motion_style"])
    preset = style.preset
    bg, surface, ink, accent, radius = PALETTES[preset]
    if style.background:
        bg = style.background
        light = _luminance(bg) > 0.22
        ink = "#191817" if light else "#F5F3FF"
        surface = _mix(bg, "#FFFFFF" if light else "#AAAAFF", 0.18 if light else 0.12)
    accent = style.accent or accent
    line = _mix(bg, ink, 0.3)
    if abs(_luminance(accent) - _luminance(surface)) < .06:
        accent = _mix(accent, ink, .58)
    if (scene.get("params", {}).get("layout") in {"hero", "focus", "split"}
            and not scene.get("source_clips")):
        return _editorial_frame(title, width, height, cfg, scene, cue, progress, draft, logo, has_avatar,
                                motion, cue_position, preset, bg, surface, ink, accent, line)
    area, heading, graphic = scene_layout(width, height, cfg, has_avatar=has_avatar)
    u = min(width, height)
    line_width = max(2, u // 250)
    image = _backdrop(width, height, title, draft, logo, preset, bg, ink, accent,
                      line, line_width, area, heading).copy()
    draw = ImageDraw.Draw(image)
    cards = scene.get("params", {}).get("cards", [])
    if not cards:
        _text(draw, body, graphic, u // 20, color=ink)
        return image

    params = scene["params"]
    layout = params.get("layout", "sequence")
    phase = progress * .35 if cue == "establish" else .35 + progress * .65
    motif = params.get("illustration", "none")
    photo = cfg.get("film_photo")
    illustrated = (photo or params.get("character") or motif != "none"
                   or params.get("math_diagram") or scene.get("source_clips"))
    if illustrated:
        panel, graphic = film_panel(graphic, width, height)
        draw.rounded_rectangle(panel.bounds, radius=radius, fill=surface, outline=line, width=line_width)
        _editorial_art(image, panel, params, cfg, preset, phase, cue, progress, motion, cue_position,
                       surface, ink, accent, line)
    count = len(cards)
    if width < height or (illustrated and layout != "compare"):
        columns = 1
    else:
        columns = min(3 if layout == "sequence" else 2, count)
    rows = ceil(count / columns)
    gap = max(10, u // 34)
    cell_w = (graphic.width - gap * (columns - 1)) // columns
    cell_h = (graphic.height - gap * (rows - 1)) // rows
    # Keep geometry fixed. Progress changes color and contrast instead of popping cards into place.
    strengths = [1.]
    for index in range(1, count):
        entry = .22 if layout == "compare" else index / count * .78
        t = max(0., min(1., (progress - entry) / .26)) if cue != "establish" else 0.
        strengths.append(t * t * (3 - 2 * t))
    for i, (text, strength) in enumerate(zip(cards, strengths)):
        row, col = divmod(i, columns)
        left = graphic.left + col * (cell_w + gap)
        top = graphic.top + row * (cell_h + gap)
        inset = max(6, u // 60)
        box = Rect(left, top, left + cell_w - 4, top + cell_h - 4)
        if preset in {"soft_shapes", "paper_cut"}:
            shadow = Rect(box.left + 4, box.top + 4, box.right + 4, box.bottom + 4)
            draw.rounded_rectangle(shadow.bounds, radius=radius, fill=_mix(bg, line, strength))
        fill = _mix(bg, surface, strength)
        edge = _mix(line, accent, strength * .75)
        draw.rounded_rectangle(box.bounds, radius=radius, fill=fill, outline=edge, width=line_width)
        if strength == 0:
            continue
        marker_color = _mix(fill, accent, strength)
        marker = min(cell_h // 4, max(12, u // 30))
        if preset in {"swiss", "ink", "blueprint", "pixel", "platformer"}:
            draw.rectangle((left + inset, top + inset, left + inset + marker, top + inset + line_width), fill=marker_color)
        else:
            draw.ellipse((left + inset, top + inset, left + inset + marker, top + inset + marker), fill=marker_color)
        text_box = Rect(left + inset * 2 + marker, top + inset, box.right - inset, box.bottom - inset)
        _text(draw, text, text_box, u // 20, bold=True, color=_mix(fill, ink, strength))
    if layout == "sequence":
        for index, strength in enumerate(strengths[1:], 1):
            if strength == 0:
                continue
            color = _mix(bg, accent, strength)
            row, col = divmod(index, columns)
            if columns == 1:
                x = graphic.center[0]
                y = graphic.top + index * (cell_h + gap) - gap
                dy = max(4, gap // 4)
                draw.line((x, y + dy, x, y + 3 * dy), fill=color, width=line_width)
                draw.polygon((x, y + 3 * dy, x - dy, y + 2 * dy, x + dy, y + 2 * dy), fill=color)
            elif col:
                x = graphic.left + col * (cell_w + gap) - gap
                y = graphic.top + row * (cell_h + gap) + cell_h // 2
                dx = max(3, gap // 4)
                draw.line((x + dx, y, x + 3 * dx, y), fill=color, width=line_width)
                draw.polygon((x + 3 * dx, y, x + 2 * dx, y - dx, x + 2 * dx, y + dx), fill=color)
    return image
