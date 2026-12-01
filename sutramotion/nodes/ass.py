from __future__ import annotations

from sutramotion.nodes.captions import group_words


def ass_time(frame: int) -> str:
    centiseconds = round(frame / 30 * 100)
    hours, centiseconds = divmod(centiseconds, 360000)
    minutes, centiseconds = divmod(centiseconds, 6000)
    seconds, centiseconds = divmod(centiseconds, 100)
    return f"{hours}:{minutes:02}:{seconds:02}.{centiseconds:02}"


def bgr_to_ass(hex_rgb: str) -> str:
    value = hex_rgb.lstrip("#")
    if len(value) != 6:
        raise ValueError("expected six-digit RGB color")
    int(value, 16)
    return f"&H00{value[4:6]}{value[2:4]}{value[0:2]}&".upper()


def render_ass(words: list[dict], *, width: int, height: int, color: str = "#F58A07",
               band: list[int] | None = None, animate_scale: bool = True) -> str:
    band = band or [round(height * 0.68), round(height * 0.9)]
    bottom = height - band[1] + 12
    font = min(64, round(width * 0.056), (band[1] - band[0]) // 4)
    header = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: sutramotion_pop, Montserrat, {font}, &H00FFFFFF, {bgr_to_ass(color)}, "
        f"&H4D2B0A12, &H4D2B0A12, -1, 0, 3, 8, 0, 2, 80, 80, {bottom}, 1\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    style = bgr_to_ass(color)
    events = []
    for group in group_words(words):
        tokens = [item["text"].translate(str.maketrans("{}\\", "｛｝＼")) for item in group]
        for index, word in enumerate(group):
            start = group[0]["start"] if index == 0 else word["start"]
            end = group[index + 1]["start"] if index + 1 < len(group) else word["end"]
            frames = min(6, end - start)
            if frames <= 0:
                continue
            parts = tokens.copy()
            scale = ""
            if animate_scale:
                pop_ms = round(frames / 30 * 1000)
                scale = rf"\fscx112\fscy112\t(0,{pop_ms},\fscx100\fscy100)"
            parts[index] = rf"{{\c{style}{scale}}}" + tokens[index] + r"{\r}"
            text = " ".join(parts)
            if len(text) > 0:
                events.append(
                    f"Dialogue: 0,{ass_time(start)},{ass_time(end)},sutramotion_pop,,0,0,0,,{text}"
                )
    return header + "\n".join(events) + "\n"
