from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from sutramotion.services.story_studio.contracts import Channel, Shot

PALETTES = {
    "dusk": ("#33365c", "#e9a399", "#363152", "#574560", "#ffe0ad"),
    "daylight": ("#5f91ac", "#f1d8a9", "#386066", "#75928c", "#fff5cf"),
    "moonlight": ("#181e44", "#64658e", "#252440", "#373951", "#f2ddae"),
}
OUTLINE = "#252437"


def _scenery(size: tuple[int, int], palette: str, setting: str) -> Image.Image:
    width, height = size
    sky, horizon, foreground, middle, light = PALETTES[palette]
    image = ImageOps.colorize(Image.linear_gradient("L").resize(size), sky, horizon)
    draw = ImageDraw.Draw(image)
    unit = min(size) / 1000
    radius = 84 * unit
    x, y = width * .71, height * .24
    draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=light)
    if setting == "forest":
        draw.polygon([(0, height*.51), (width*.25, height*.22), (width*.54, height*.56),
                      (width*.83, height*.35), (width, height*.53), (width, height), (0, height)], fill=middle)
        for x in (-.02, .12, .91, 1.03):
            x *= width
            draw.polygon([(x, height*.26), (x - 100*unit, height*.78), (x + 110*unit, height*.75)],
                         fill=foreground)
    elif setting in {"market", "rooftop"}:
        for index in range(11):
            x = index * width / 10 - width * .04
            y = height * (.41 + (index * 19 % 17) / 100)
            draw.rectangle((x, y, x+width*.086, height*.79), fill=middle)
            for row in range(3):
                wy = y + (row + 1) * height*.048
                draw.rectangle((x+width*.023, wy, x+width*.042, wy+height*.018), fill=light)
        if setting == "market":
            draw.polygon([(0, height*.11), (width*.43, height*.10), (width*.52, height*.21),
                          (0, height*.22)], fill=foreground)
            for index in range(7):
                x = index*width*.074
                draw.line((x, height*.12, x+width*.05, height*.21), fill=light, width=round(10*unit))
        else:
            draw.line((0, height*.61, width, height*.61), fill=foreground, width=round(13*unit))
            for x in (.04, .28, .72, .96):
                draw.line((width*x, height*.59, width*x, height*.8), fill=foreground, width=round(12*unit))
    else:
        draw.rectangle((width*.05, height*.10, width*.95, height*.69), outline=middle, width=round(22*unit))
        for x in (.27, .74):
            draw.line((width*x, height*.11, width*x, height*.69), fill=middle, width=round(13*unit))
        if setting == "station":
            draw.polygon([(0, 0), (width, 0), (width, height*.13), (0, height*.23)], fill=foreground)
            draw.line((0, height*.57, width, height*.57), fill=middle, width=round(13*unit))
        else:
            draw.rectangle((0, height*.59, width, height*.65), fill=middle)
    draw.polygon([(0, height*.80), (width*.47, height*.70), (width, height*.77),
                  (width, height), (0, height)], fill=foreground)
    return image


def portrait(actor: dict) -> Image.Image:
    image = Image.new("RGBA", (460, 580))
    draw = ImageDraw.Draw(image)
    fur, coat = actor["primary"], actor["wardrobe"]
    species = actor["species"]
    draw.ellipse((54, 310, 406, 620), fill=coat, outline=OUTLINE, width=8)
    draw.polygon([(137, 374), (230, 438), (326, 374), (291, 483), (230, 450), (169, 482)],
                 fill="#eadbc8", outline=OUTLINE, width=5)
    draw.line((230, 454, 230, 580), fill=OUTLINE, width=6)
    draw.ellipse((242, 499, 255, 512), fill="#eadbc8")
    if species == "rabbit":
        for x in (111, 264):
            draw.ellipse((x, 4, x+85, 246), fill=fur, outline=OUTLINE, width=8)
            draw.ellipse((x+25, 32, x+64, 183), fill="#e4a6a8")
    else:
        height = 61 if species == "fox" else 104
        for x in (71, 288):
            draw.polygon([(x, 223), (x+21, height), (x+111, 184)], fill=fur, outline=OUTLINE, width=8)
            draw.polygon([(x+20, 189), (x+28, height+35), (x+78, 173)], fill="#e4a6a8")
    draw.ellipse((61, 147, 399, 404), fill=fur, outline=OUTLINE, width=8)
    if species == "owl":
        for x in (112, 230):
            draw.ellipse((x, 193, x+118, 321), fill="#f2e0c6")
        draw.polygon([(211, 285), (249, 285), (230, 330)], fill="#edac5a", outline=OUTLINE, width=3)
    else:
        draw.ellipse((142, 282, 318, 378), fill="#f2e0c6")
        draw.polygon([(216, 305), (244, 305), (230, 320)], fill=OUTLINE)
        draw.arc((202, 312, 231, 340), 0, 130, fill=OUTLINE, width=4)
        draw.arc((229, 312, 258, 340), 50, 180, fill=OUTLINE, width=4)
    for x in (150, 263):
        draw.ellipse((x, 218, x+48, 286), fill=OUTLINE)
        draw.ellipse((x+13, 224, x+27, 242), fill="white")
        draw.ellipse((x+26, 256, x+34, 264), fill="#b4d2e2")
        draw.line((x-4, 232, x+7, 222), fill=OUTLINE, width=7)
    return image


def keyframe(root: Path, channel: Channel, cast: dict, scene: Shot, size: tuple[int, int], path: Path,
             variant: int = 1):
    width, height = size
    if channel.background == "comfyui":
        from sutramotion.services.comfy_art import _make_image

        viewpoint = "eye-level" if variant == 1 else "slightly raised viewpoint"
        data = _make_image(f"Original hand-painted 2D anime background, empty {scene.setting}, {viewpoint}, "
                           f"{channel.palette} light, no people, no animals, no text, scenery only", root)
        with Image.open(BytesIO(data)) as source:
            image = ImageOps.fit(source.convert("RGB"), size, Image.Resampling.LANCZOS)
    else:
        image = _scenery(size, channel.palette, scene.setting)

    amount = .68 if scene.framing == "close" else .56
    portrait_height = int(min(height * amount, width * (1.0 if len(scene.cast) == 1 else .66)))
    portrait_width = round(portrait_height * 460 / 580)
    centers = (.50,) if len(scene.cast) == 1 else (.28, .72)
    y = round(height * (.83 if height > width else .94)) - portrait_height
    for actor_id, center in zip(scene.cast, centers):
        sprite = portrait(cast[actor_id]).resize((portrait_width, portrait_height), Image.Resampling.LANCZOS)
        image.paste(sprite, (round(width * center - portrait_width / 2), y), sprite)
    image.save(path)
