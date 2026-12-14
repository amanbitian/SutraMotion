"""Draw the original, illustrative workflow covers with Pillow."""
from pathlib import Path

from PIL import Image, ImageDraw

DESTINATION = Path(__file__).resolve().parents[1] / "web/assets/gallery/v1/workflows"
PALETTES = {
    "cinematic": ("#171325", "#52406c", "#ffc195"),
    "fpv": ("#142425", "#356257", "#baf2b0"),
    "podcast": ("#271422", "#713951", "#f8afc5"),
    "anime": ("#22203e", "#645785", "#ffcfaa"),
    "story": ("#2c2030", "#754f66", "#ffe0b1"),
    "demo": ("#12213a", "#355e88", "#9fe4fc"),
    "captions": ("#24182f", "#694c82", "#f5c7ff"),
    "multicam": ("#132833", "#3d6670", "#abebec"),
}


def draw_cover(name, palette):
    dark, middle, bright = palette
    image = Image.new("RGB", (960, 540), dark)
    draw = ImageDraw.Draw(image)
    pale = "#fff3e5"
    for index in range(5):
        x, y = 38 + 18 * index, 30 + 13 * index
        draw.rounded_rectangle((x, y, 960 - x, 540 - y), 60 - index * 5, outline=middle, width=3)

    def panel(bounds, fill=middle, edge=bright, radius=24):
        draw.rounded_rectangle(bounds, radius, fill=fill, outline=edge, width=3)

    def horizon(bounds, sky=middle):
        x, y, right, bottom = bounds
        w, h = right - x, bottom - y
        panel(bounds, sky, bright)
        draw.ellipse((x + w * .62, y + h * .17, x + w * .83, y + h * .17 + w * .21), fill=bright)
        draw.polygon([(x + w * .015, y + .78*h), (x + .34*w, y + .38*h),
                      (x + .56*w, y + .66*h), (x + .73*w, y + .47*h),
                      (right - w * .015, y + .72*h), (right - w * .015, bottom - h * .08),
                      (x + w * .015, bottom - h * .08)], fill=dark)

    if name == "cinematic":
        horizon((230, 101, 730, 405))
        for x in (191, 723):
            for y in (79, 390):
                draw.line((x, y + 52, x, y, x + 46, y), fill=pale, width=5)
        draw.line((295, 440, 665, 440), fill=bright, width=4)
        draw.ellipse((468, 428, 492, 452), fill=bright)
    elif name == "fpv":
        horizon((200, 101, 760, 439))
        path = [(301, 380), (372, 335), (529, 344), (632, 287), (512, 204)]
        draw.line(path, fill=bright, width=9, joint="curve")
        for x, y in path:
            draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill=pale)
        draw.line((488, 204, 536, 204), fill=pale, width=3)
        draw.line((512, 180, 512, 228), fill=pale, width=3)
    elif name == "podcast":
        heights = [24, 60, 36, 119, 170, 94, 145, 215, 156, 82, 108, 56, 30]
        panel((211, 112, 749, 428), dark)
        for i, height in enumerate(heights):
            x = 257 + i * 36
            draw.rounded_rectangle((x, 270 - height / 2, x + 13, 270 + height / 2),
                                   6, fill=bright if 3 < i < 10 else middle)
    elif name == "anime":
        horizon((229, 94, 732, 446))
        draw.polygon([(353, 413), (359, 305), (388, 267), (411, 204), (463, 166),
                      (518, 183), (557, 235), (546, 302), (507, 343), (573, 413)], fill=pale)
        draw.polygon([(379, 265), (416, 190), (472, 155), (526, 181), (560, 239),
                      (489, 216), (447, 264), (414, 241)], fill=dark)
        draw.line((464, 274, 494, 266), fill=dark, width=7)
    elif name == "story":
        for x, y, shade in ((254, 113, dark), (291, 135, middle), (329, 158, dark)):
            panel((x, y, x + 292, y + 228), shade)
        for y, length in ((206, 198), (245, 160), (280, 173), (314, 90)):
            draw.rounded_rectangle((365, y, 365 + length, y + 7), 3, fill=bright)
        draw.ellipse((548, 297, 627, 376), fill=middle, outline=bright, width=4)
        draw.line((569, 337, 583, 350, 609, 322), fill=pale, width=7, joint="curve")
    elif name == "demo":
        panel((197, 113, 765, 424), dark)
        draw.line((197, 174, 765, 174), fill=bright, width=3)
        for x in (241, 264, 287):
            draw.ellipse((x, 139, x + 10, 149), fill=bright)
        panel((234, 202, 398, 388), middle, middle, 13)
        for y, length in ((218, 230), (256, 120), (293, 262), (332, 182)):
            draw.rounded_rectangle((437, y, 437 + length, y + 8), 4, fill=bright if y == 256 else middle)
        draw.polygon([(575, 289), (641, 336), (610, 342), (597, 374)], fill=pale)
    elif name == "captions":
        panel((246, 108, 714, 432), middle)
        draw.ellipse((417, 141, 543, 267), fill=bright)
        draw.rounded_rectangle((344, 244, 616, 376), 66, fill=dark)
        panel((298, 337, 662, 398), dark, bright, 14)
        draw.rounded_rectangle((336, 363, 508, 372), 3, fill=pale)
        draw.rounded_rectangle((524, 363, 622, 372), 3, fill=bright)
    elif name == "multicam":
        for x, y in ((220, 119), (489, 119), (220, 276), (489, 276)):
            panel((x, y, x + 248, y + 136), dark, middle)
            for offset in (69, 124, 178):
                draw.ellipse((x + offset - 10, y + 56, x + offset + 10, y + 76), fill=bright)
            draw.line((x + 48, y + 100, x + 198, y + 100), fill=middle, width=5)
        draw.rounded_rectangle((489, 276, 737, 412), 24, outline=bright, width=4)

    return image.resize((480, 270), Image.Resampling.LANCZOS)


if __name__ == "__main__":
    DESTINATION.mkdir(parents=True, exist_ok=True)
    for name, palette in PALETTES.items():
        draw_cover(name, palette).save(DESTINATION / f"{name}.webp", quality=85, method=6)
