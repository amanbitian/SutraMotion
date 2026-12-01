from __future__ import annotations

from dataclasses import dataclass
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.media.ffmpeg import run_ffmpeg, stream_rgb_frames
from sutramotion.models.cuemap import CueMap

BG = "#100D24"
SURFACE = "#1B1537"
EDGE = "#423860"
ACCENT = "#FFAA45"
BLUE = "#62BBFF"
MINT = "#73E2C0"
WHITE = "#F5F3FF"
MUTED = "#B8B0D1"


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.width // 2, self.top + self.height // 2)

    @property
    def bounds(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.right, self.bottom)


_fit_samples: ContextVar[list[tuple[Rect, int]] | None] = ContextVar("fit_samples", default=None)


@lru_cache(maxsize=128)
def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    preferred = "Montserrat-Bold.ttf" if bold else "Inter-Regular.ttf"
    fallback = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    root = Path(__file__).resolve().parents[2]
    for path in (root / "assets/fonts" / preferred, Path("/usr/share/fonts/truetype/dejavu") / fallback):
        try:
            return ImageFont.truetype(str(path), size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> str:
    lines, current = [], ""
    for word in text.split():
        addition = f"{current} {word}" if current else word
        if current and draw.textlength(addition, font=font) > width:
            lines.append(current)
            addition = word
        current = addition
    if current:
        lines.append(current)
    return "\n".join(lines)


def _text(draw: ImageDraw.ImageDraw, text: str, box: Rect, size: int,
          *, color: str = WHITE, bold: bool = False, center: bool = False) -> None:
    """Fit wrapped text to its own box, accounting for glyph bearings."""
    if not text or box.width <= 0 or box.height <= 0:
        return
    while size > 0:
        font = _font(size, bold)
        value = _wrap(draw, text, font, box.width)
        spacing = max(2, size // 6)
        x0, y0, x1, y1 = draw.multiline_textbbox((0, 0), value, font=font, spacing=spacing)
        if x1 - x0 <= box.width and y1 - y0 <= box.height:
            x = box.left + ((box.width - (x1 - x0)) // 2 if center else 0)
            y = box.top + (box.height - (y1 - y0)) // 2
            draw.multiline_text((x - x0, y - y0), value, font=font, fill=color,
                                spacing=spacing, align="center" if center else "left")
            if (samples := _fit_samples.get()) is not None:
                samples.append((Rect(x, y, x + x1 - x0, y + y1 - y0), size))
            return
        size -= max(1, size // 10)
    if (samples := _fit_samples.get()) is not None:
        samples.append((box, 0))


def audit_layout(scene, body, settings, draft, logo, has_avatar):
    """Check representative styled frames for cramped labels and text collisions."""
    width, height = settings["width"], settings["height"]
    warning_types = set()
    for cue, progress in (("establish", .35), ("explain", .8)):
        samples = []
        token = _fit_samples.set(samples)
        try:
            draw_card(scene["title"], body, width, height, draft, scene, logo=logo, config=settings,
                      cue=cue, progress=progress, has_avatar=has_avatar, cue_position=progress)
        finally:
            _fit_samples.reset(token)
        for index, (box, size) in enumerate(samples):
            if size < max(12, min(width, height) // 65):
                warning_types.add("a label needs a larger text area")
            if not (0 <= box.left <= box.right <= width and 0 <= box.top <= box.bottom <= height):
                warning_types.add("text extends past the frame")
            if any(min(box.right, other.right) - max(box.left, other.left) > 2
                   and min(box.bottom, other.bottom) - max(box.top, other.top) > 2
                   for other, _ in samples[:index]):
                warning_types.add("text areas overlap")
    return [f"{scene['id']}: {warning} in a sampled frame." for warning in sorted(warning_types)]


def scene_layout(width: int, height: int, config: dict | None = None,
                 *, has_avatar: bool = False) -> tuple[Rect, Rect, Rect]:
    config = config or {}
    safe = config.get("safe", {})
    u = min(width, height)
    pad = max(8, u // 28)
    top, bottom = config.get("content_band", (safe.get("top", pad), height - safe.get("bottom", pad)))
    left = safe.get("left", pad) + pad
    right = width - safe.get("right", pad) - pad
    if has_avatar and not config.get("avatar_band"):
        # Both landscape avatar placements sit below this limit. Keep the
        # graphics full width so three-step diagrams are still readable.
        bottom = min(bottom, height - min(400, height // 3) - 42)
    area = Rect(left, top, right, bottom)
    title = Rect(left, top + 2 * pad, right, top + int(area.height * 0.27))
    graphic = Rect(left, title.bottom + pad, right, bottom - pad)
    return area, title, graphic


def _rounded(draw, box: Rect, fill: str, outline: str = EDGE, radius: int = 16) -> None:
    draw.rounded_rectangle(box.bounds, radius=radius, fill=fill, outline=outline, width=2)


def _stack(draw, params: dict, area: Rect, cue: str, progress: float, unit: int) -> None:
    total = int(params["total_layers"])
    local = int(params["local_layers"])
    global_layers = int(params["global_layers"])
    if local + global_layers != total:
        raise ValueError("local and global layer counts must equal total")
    highlight = {"highlight_local": "L", "highlight_global": "G"}.get(cue)
    explicit = params.get("pattern")
    pattern = explicit or [
        "G" if (i + 1) * global_layers // total > i * global_layers // total else "L"
        for i in range(total)
    ]
    legend = max(26, unit // 16)
    headline = (f"{local} local layers · nearby tokens" if highlight == "L" else
                f"{global_layers} global layers · across the sequence" if highlight == "G" else
                f"{total} transformer layers")
    center, _ = area.center
    graph_top = area.top + legend
    graph_height = max(1, area.height - legend * 2)
    _text(draw, headline, Rect(area.left, area.top, area.right, graph_top), unit // 26, bold=True)
    count = min(total, max(1, graph_height // 4))
    reveal = max(1, round(count * progress)) if cue == "reveal_stack" else count
    for index in range(reveal):
        start = index * total // count
        end = (index + 1) * total // count
        band = pattern[start:end]
        y = graph_top + index * graph_height // count
        y2 = graph_top + (index + 1) * graph_height // count - 2
        a = area.left + area.width // 14
        b = area.right - area.width // 14
        split = a + round((b - a) * band.count("L") / len(band))
        for kind, begin, finish in (("L", a, split), ("G", split, b)):
            if begin != finish:
                color = BLUE if kind == "L" else ACCENT
                if highlight and highlight != kind:
                    color = EDGE
                draw.rectangle((begin, y, finish - 1, y2), fill=color)
    bottom = graph_top + graph_height
    _text(draw, f"{local} local  /  {global_layers} global" + ("" if explicit else "  ·  schematic"),
          Rect(area.left, bottom + 2, area.right, area.bottom), unit // 31, color=MUTED)


def token_label(token: str) -> str:
    return (token.replace(" ", " [space] ").replace("\t", " [tab] ")
            .replace("\n", " [line break] ")).strip() or "[empty]"


def _tokens(draw, params: dict, area: Rect, cue: str, progress: float, unit: int) -> None:
    if not params["synthetic"]:
        raise ValueError("Tokenization requires a synthetic example")
    badge = max(28, unit // 16)
    _text(draw, "SYNTHETIC EXAMPLE", Rect(area.left, area.top, area.right, area.top + badge),
          unit // 38, color=ACCENT, bold=True)
    top = area.top + badge + 8
    if cue == "show_text":
        box = Rect(area.left, top, area.right, area.bottom)
        _rounded(draw, box, SURFACE)
        _text(draw, params["sentence"], Rect(box.left + 16, box.top, box.right - 16, box.bottom),
              unit // 17, bold=True, center=True)
        return
    tokens = params["tokens"]
    ids = params.get("token_ids")
    if not tokens:
        return
    columns = min(len(tokens), 4 if area.width < 1000 else 6)
    rows = (len(tokens) + columns - 1) // columns
    gap = min(max(4, unit // 65), max(1, (area.bottom - top) // (rows * 5)))
    width = (area.width - gap * (columns - 1)) // columns
    height = (area.bottom - top - gap * (rows - 1)) // rows
    if width <= 4 or height <= 4:
        return
    count = max(1, round(len(tokens) * progress)) if cue == "split_tokens" else len(tokens)
    for index, original in enumerate(tokens[:count]):
        row, column = divmod(index, columns)
        x, y = area.left + column * (width + gap), top + row * (height + gap)
        box = Rect(x, y, x + width, y + height)
        _rounded(draw, box, SURFACE, BLUE if cue == "split_tokens" and index + 1 == count else EDGE)
        label = token_label(original)
        split = y + height * 3 // 5
        _text(draw, label, Rect(x + 5, y, x + width - 5, split if cue != "split_tokens" else y + height),
              unit // 31, bold=True, center=True)
        if cue == "show_ids":
            text = str(ids[index]) if ids is not None else "ID"
            _text(draw, text, Rect(x + 5, split, x + width - 5, y + height - 2),
                  unit // 37, color=MINT, center=True)
        elif cue == "to_vectors":
            for cell in range(5):
                a = x + width // 7 + cell * width // 7
                intensity = (index * 7 + cell * 3) % 5
                draw.rectangle((a, split, a + max(1, width // 10), y + height - max(4, height // 6)),
                               fill=(EDGE, "#525B98", "#3C7BB3", BLUE, MINT)[intensity])


def _cards(draw, area: Rect, items: list[tuple[str, str]], active: int | None, unit: int,
           progress: float) -> None:
    if not items:
        return
    gap = max(8, unit // 42)
    vertical = area.width < 1000 or len(items) > 3
    for i, (title, detail) in enumerate(items):
        if vertical:
            y0 = area.top + i * area.height // len(items)
            y1 = area.top + (i + 1) * area.height // len(items) - gap
            box = Rect(area.left, y0, area.right, y1)
        else:
            x0 = area.left + i * area.width // len(items)
            x1 = area.left + (i + 1) * area.width // len(items) - gap
            box = Rect(x0, area.top, x1, area.bottom)
        if box.height <= gap or box.width <= gap:
            continue
        selected = active == i
        _rounded(draw, box, "#32234A" if selected else SURFACE, ACCENT if selected else EDGE)
        middle = box.top + box.height * 3 // 5 if detail else box.bottom
        _text(draw, title, Rect(box.left + gap, box.top + 2, box.right - gap, middle),
              unit // 24, bold=True, center=not vertical)
        if detail:
            _text(draw, detail, Rect(box.left + gap, middle, box.right - gap, box.bottom - 2),
                  unit // 32, color=ACCENT if selected else MUTED, center=not vertical)
        if selected and progress > 0:
            x = box.left + gap
            draw.line((x, box.bottom - 6, x + round((box.width - 2 * gap) * progress), box.bottom - 6),
                      fill=ACCENT, width=3)


@lru_cache(maxsize=12)
def _emblem(path: Path, size: int) -> Image.Image:
    with Image.open(path) as image:
        emblem = image.convert("RGBA")
    emblem.thumbnail((size, size), Image.Resampling.LANCZOS)
    return emblem


def draw_card(title: str, body: str, width: int, height: int, draft: bool = False,
              scene: dict | None = None, *, safe: dict | None = None, logo: Path | None = None,
              config: dict | None = None, cue: str = "", progress: float = 1.0,
              has_avatar: bool = False, motion: float = 0.0,
              cue_position: float = 1.0) -> Image.Image:
    config = config or {"safe": safe or {}}
    if config.get("motion_style"):
        from sutramotion.nodes.film_graphics import draw_film_frame

        return draw_film_frame(title, body, width, height, config, scene or {}, cue, progress,
                               draft, logo, has_avatar, motion, cue_position)
    image = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(image)
    area, title_box, graphic = scene_layout(width, height, config, has_avatar=has_avatar)
    unit = min(width, height)
    pad = max(10, unit // 40)
    header = Rect(area.left, area.top + 2, area.right, title_box.top - 5)
    emblem_size = max(18, min(unit // 22, header.height - 4))
    logo_offset = 0
    if logo:
        emblem = _emblem(logo, emblem_size)
        image.paste(emblem, (area.left, header.top + (header.height - emblem.height) // 2), emblem)
        logo_offset = emblem_size + max(5, pad // 2)
    _text(draw, "SUTRAMOTION", Rect(header.left + logo_offset, header.top, header.right, header.bottom),
          unit // 40, color=ACCENT, bold=True)
    if draft:
        width_badge = min(area.width // 4, unit // 8)
        badge = Rect(area.right - width_badge, header.top + 3, area.right, header.bottom - 3)
        _rounded(draw, badge, "#473037", "#A36E48", radius=10)
        _text(draw, "DRAFT", badge, unit // 48, color=ACCENT, bold=True, center=True)
    draw.line((area.left, title_box.bottom, area.right, title_box.bottom), fill=EDGE, width=2)
    if cue == "title_in":
        shifted = round((1 - progress) * max(4, unit // 42))
        title_box = Rect(title_box.left, title_box.top + shifted, title_box.right, title_box.bottom)
    _text(draw, title, title_box, unit // 16, bold=True)
    template = (scene or {}).get("template", "TitleCard")
    params = (scene or {}).get("params", {})
    if template == "TransformerStack":
        _stack(draw, params, graphic, cue, progress, unit)
    elif template == "Tokenization":
        _tokens(draw, params, graphic, cue, progress, unit)
    elif template == "TrainingLoop":
        items = [("Predict", "Guess the next token"), ("Measure loss", "Compare with the actual token"),
                 ("Update weights", "Adjust and repeat")]
        active = {"predict": 0, "measure_loss": 1, "update_weights": 2}.get(cue)
        _cards(draw, graphic, items, active, unit, progress)
    elif template == "Roadmap":
        items = [(item.get("text", "Next step"), item.get("status", "planned").title())
                 for item in params["items"]]
        next_index = next((i for i, item in enumerate(params["items"]) if item.get("status") == "next"), None)
        _cards(draw, graphic, items, next_index if cue == "emphasise_next" else None, unit, progress)
    elif template == "ModelScale":
        items = []
        for item in params["items"]:
            value = item.get("value", "")
            detail = f'{value:,} {item.get("unit", "")}'.strip() if isinstance(value, (int, float)) else str(value)
            items.append((str(item.get("label", "Model")), detail))
        active = next((i for i, (label, _) in enumerate(items) if label == params["highlight"]), None)
        _cards(draw, graphic, items, active if cue == "highlight_ours" else None, unit, progress)
    else:
        text_box = Rect(graphic.left + pad, graphic.top + pad, graphic.right - pad, graphic.bottom - pad)
        _rounded(draw, graphic, SURFACE)
        _text(draw, body, text_box, unit // 20, color=MUTED, bold=True)
    return image


def _frame_states(cuemap: CueMap | None, frames: int, reveal_frames: int = 24):
    if not cuemap or not cuemap.segments:
        yield from (("", 12) for _ in range(frames))
        return
    segments = cuemap.segments
    index = 0
    for frame in range(frames):
        while index + 1 < len(segments) and frame >= segments[index + 1].start:
            index += 1
        segment = segments[index]
        # The reveal finishes near the start of its narration cue. Quantizing
        # to twelve steps lets the renderer reuse identical PNG frames.
        step = min(12, int(12 * max(0, frame - segment.start) / max(1, min(reveal_frames, segment.frames))))
        yield segment.cue, step


def _film_frame_states(cuemap: CueMap, frames: int, *, upbeat: bool = False,
                       paced: bool = False):
    """Ease each narration reveal while keeping a continuous scene clock."""
    cues = iter(cuemap.segments)
    segment = next(cues)
    following = next(cues, None)
    for frame in range(frames):
        while following is not None and frame >= following.start:
            segment, following = following, next(cues, None)
        reveal_frames = round(segment.frames * .78) if paced else (30 if upbeat else 44)
        duration = min(segment.frames, max(1, reveal_frames))
        t = min(1., max(0., (frame - segment.start) / max(1, duration - 1)))
        progress = t * t * (3 - 2 * t)
        cue_position = min(1., max(0., (frame - segment.start) / max(1, segment.frames - 1)))
        yield segment.cue, progress, (frame % 150) / 150, cue_position


def _footage_video_filters(scene: dict, settings: dict, cuemap: CueMap, fade: str) -> str:
    from sutramotion.nodes.film_graphics import film_panel

    width, height = settings["width"], settings["height"]
    _, _, graphic = scene_layout(width, height, settings)
    panel, _ = film_panel(graphic, width, height)
    screen = settings.get("screen_video")
    inset = max(6, min(width, height) // 90)
    main = Rect(panel.left + inset, panel.top + inset, panel.right - inset, panel.bottom - inset)
    views = [(2 if screen else 1, main, bool(screen))]
    if screen:
        if band := settings.get("avatar_band"):
            handheld = Rect(width // 4, band[0] + 6, width * 3 // 4, band[1] - 6)
        else:
            w, h = main.width // 3, main.height // 3
            handheld = Rect(main.right - w - inset, main.bottom - h - inset,
                            main.right - inset, main.bottom - inset)
        views.append((1, handheld, False))
    ops = ["[0:v]setpts=N/(30*TB)[base]"]
    previous = "base"
    for input_index, box, use_letterbox in views:
        streams = [f"input{input_index}_{idx}" for idx in range(len(cuemap.segments))]
        ops.append(f"[{input_index}:v]tpad=stop_mode=clone:stop_duration=120,split={len(streams)}"
                   + "".join(f"[{name}]" for name in streams))
        w, h = box.width // 2 * 2, box.height // 2 * 2
        fit = (f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
               if use_letterbox else
               f"scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2,crop={w}:{h}")
        for idx, (source, segment, stream) in enumerate(zip(scene["source_clips"], cuemap.segments, streams)):
            layer = f"shot{input_index}_{idx}"
            next_layer = f"mix{input_index}_{idx}"
            start = source["start"]
            end = start + segment.frames
            ops.append(f"[{stream}]trim=start_frame={start}:end_frame={end},{fit},"
                       f"setsar=1,setpts=N/(30*TB)+{segment.start}/(30*TB)[{layer}]")
            last = segment.start + segment.frames - 1
            ops.append(f"[{previous}][{layer}]overlay={box.left}:{box.top}:"
                       f"eof_action=pass:repeatlast=0:enable='between(n,{segment.start},{last})'[{next_layer}]")
            previous = next_layer
    ops.append(f"[{previous}]format=yuv420p{fade}[v]")
    return ";".join(ops)


def render_scene(scene: dict, body: str, fmt: dict, frames: int, out: Path, draft: bool,
                 *, avatar: Path | None = None, logo: Path | None = None,
                 cuemap: CueMap | None = None) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    still = out.with_suffix(".png")
    width, height = fmt["width"], fmt["height"]
    cue_text = {segment["cue"]: segment["display_text"] for segment in scene.get("segments", [])}
    if fmt.get("film_photo") and cuemap and scene.get("params", {}).get("artwork_layout") == "cutaway":
        spans = [entry.frames for entry in cuemap.segments if entry.cue == "explain"]
        if spans:
            fmt = {**fmt, "cutaway_frames": spans[0]}

    def paint(cue: str, progress: float, motion: float = 0.0, cue_position: float = 1.0) -> Image.Image:
        return draw_card(scene["title"], cue_text.get(cue, body), width, height, draft, scene,
                         logo=logo, config=fmt, cue=cue, progress=progress, has_avatar=avatar is not None,
                         motion=motion, cue_position=cue_position)

    styled_scene = bool(fmt.get("motion_style") and cuemap and cuemap.segments
                        and scene.get("template") in {"Explainer", "FootageExplainer"})
    fade_frames = 0 if styled_scene else min(6, frames // 3)
    fade = f",fade=t=in:s=0:n={fade_frames},fade=t=out:s={frames-fade_frames}:n={fade_frames}" if fade_frames else ""
    filters = ["-vf", f"format=yuv420p{fade}"]
    if fmt.get("presenter_video") and scene.get("source_clips") and cuemap:
        filters = ["-filter_complex_threads", "2", "-filter_complex",
                   _footage_video_filters(scene, fmt, cuemap, fade), "-map", "[v]"]
    elif avatar:
        if band := fmt.get("avatar_band"):
            position = f"x=(W-w)/2:y={band[0]}"
        else:
            position = ("x=W-w-48:y=H-h-35" if scene["avatar_mode"] == "corner"
                        else "x=(W-w)/2:y=H-h-35")
        filters = ["-filter_complex_threads", "2", "-filter_complex",
                   (f"[1:v]setpts=N/(30*TB)[a];[0:v][a]overlay={position}:"
                    f"eof_action=repeat,format=yuv420p{fade}[v]"), "-map", "[v]"]

    sources = []
    if fmt.get("presenter_video") and scene.get("source_clips"):
        sources.extend(["-i", str(fmt["presenter_video"])])
        if screen := fmt.get("screen_video"):
            sources.extend(["-i", str(screen)])
    elif avatar:
        sources.extend(["-i", str(avatar)])
    output = [
        "-frames:v", str(frames), *filters, "-an", "-c:v", "libx264",
        "-profile:v", "high", "-preset", "veryfast", "-crf", "18", "-g", "30",
        "-threads", "4", "-movflags", "+faststart", str(out),
    ]
    params = scene.get("params", {})
    if styled_scene:
        paint(cuemap.segments[-1].cue, 1.).save(still)
        timeline = _film_frame_states(cuemap, frames, upbeat=params.get("upbeat", False),
                                      paced=params.get("paced", False))
        stream_rgb_frames((paint(*state).tobytes() for state in timeline),
                          width, height, [*sources, *output])
        return

    with TemporaryDirectory(prefix=".motion-", dir=out.parent) as directory:
        if cuemap:
            path = Path(directory)
            images = {}
            for index, (cue, step) in enumerate(_frame_states(cuemap, frames, 15 if params.get("upbeat") else 24)):
                checkpoint()
                if cue not in {"title_in", "reveal_stack", "split_tokens", "predict", "measure_loss",
                               "update_weights", "emphasise_next", "highlight_ours", "establish", "explain"}:
                    step = 12
                key = cue, step
                if key not in images:
                    source = path / f"state-{len(images)}.png"
                    paint(cue, step / 12).save(source, compress_level=1)
                    images[key] = source
                (path / f"frame-{index:06}.png").hardlink_to(images[key])
            representative = cuemap.segments[-1].cue if cuemap.segments else ""
            paint(representative, 1.).save(still)
            inputs = ["-framerate", "30", "-i", str(path / "frame-%06d.png")]
        else:
            paint("", 1.).save(still)
            inputs = ["-loop", "1", "-framerate", "30", "-i", str(still)]
        run_ffmpeg([*inputs, *sources, *output])


def render_brand_clip(kind: str, fmt: dict, frames: int, out: Path, draft: bool,
                      logo: Path | None, brand: dict) -> None:
    title = brand["name"] if kind == "intro" else brand["tagline"]
    body = brand["tagline"] if kind == "intro" else "Follow for more stories."
    render_scene({"title": title, "template": "TitleCard"}, body, fmt, frames, out, draft, logo=logo)
