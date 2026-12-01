from __future__ import annotations

from math import cos, pi, sin
from typing import NamedTuple

from sutramotion.nodes.visual import Rect, _text


class Colors(NamedTuple):
    paper: str
    ink: str
    red: str
    line: str
    rose: str = "#F5C3BE"
    cream: str = "#FFFBF4"
    gold: str = "#EFBC63"
    teal: str = "#22766C"


class Illustration:
    """Draw on a logical canvas fitted inside the panel for either format."""

    def __init__(self, draw, box: Rect, colors: Colors):
        self.draw = draw
        self.colors = colors
        self.scale = min(box.width / 640, box.height / 390)
        cx, cy = box.center
        self.left, self.top = cx - 320 * self.scale, cy - 195 * self.scale

    def point(self, x, y):
        return round(self.left + x * self.scale), round(self.top + y * self.scale)

    def bounds(self, box):
        x1, y1, x2, y2 = box
        return (*self.point(x1, y1), *self.point(x2, y2))

    def size(self, n):
        return max(1, round(n * self.scale))

    def box(self, box, color, *, stroke=None, radius=12, width=3):
        self.draw.rounded_rectangle(self.bounds(box), radius=self.size(radius), fill=color,
                                    outline=stroke, width=self.size(width))

    def oval(self, box, color, stroke=None):
        self.draw.ellipse(self.bounds(box), fill=color, outline=stroke, width=self.size(3))

    def line(self, points, color, width=4):
        self.draw.line([self.point(*point) for point in points], fill=color, width=self.size(width))

    def arc(self, box, start, stop, color, width=4):
        self.draw.arc(self.bounds(box), start, stop, fill=color, width=self.size(width))

    def polygon(self, points, color):
        self.draw.polygon([self.point(*point) for point in points], fill=color)

    def word(self, text, box, color=None, size=19):
        _text(self.draw, text, Rect(*self.bounds(box)), self.size(size),
              bold=True, color=color or self.colors.ink, center=True)

    def tick(self, x, y, color, size=1):
        self.line(((x - 12 * size, y), (x - 3 * size, y + 8 * size),
                   (x + 13 * size, y - 10 * size)), color, width=4)

    def dot(self, x, y, size, color):
        self.oval((x - size, y - size, x + size, y + size), color)


def _shop(g: Illustration, x: int, y: int):
    c = g.colors
    g.box((x - 51, y - 20, x + 51, y + 65), c.cream, stroke=c.ink, radius=6)
    g.box((x - 58, y - 28, x + 58, y - 2), c.red, radius=6)
    for offset in (-38, -10, 18):
        g.box((x + offset, y - 28, x + offset + 14, y - 2), c.rose, radius=3)
    g.box((x - 34, y + 11, x - 4, y + 43), c.gold, stroke=c.ink, radius=4)
    g.box((x + 8, y + 11, x + 32, y + 64), c.paper, stroke=c.ink, radius=4)


def _home(g: Illustration, x: int, y: int):
    c = g.colors
    g.box((x - 46, y - 12, x + 46, y + 63), c.cream, stroke=c.ink, radius=5)
    g.polygon(((x - 57, y - 12), (x, y - 62), (x + 57, y - 12)), c.red)
    g.box((x - 11, y + 14, x + 12, y + 62), c.rose, stroke=c.ink, radius=4)
    g.box((x - 36, y + 5, x - 19, y + 25), c.gold, stroke=c.ink, radius=3)


def _bag(g: Illustration, x: float, y: float, color: str):
    c = g.colors
    g.arc((x - 15, y - 36, x + 15, y - 6), 175, 365, c.ink, 4)
    g.box((x - 26, y - 18, x + 26, y + 27), color, stroke=c.ink, radius=8)
    g.dot(x, y + 5, 5, c.cream)


def _bike(g: Illustration, x: float, y: float):
    c = g.colors
    g.dot(x - 25, y + 12, 11, c.ink)
    g.dot(x + 24, y + 12, 11, c.ink)
    g.dot(x - 25, y + 12, 4, c.cream)
    g.dot(x + 24, y + 12, 4, c.cream)
    g.line(((x - 25, y + 12), (x - 12, y - 4), (x + 13, y - 2), (x + 24, y + 12)),
           c.teal, width=8)
    g.line(((x + 13, y - 2), (x + 11, y - 15), (x + 22, y - 15)), c.ink, width=4)
    g.box((x - 31, y - 25, x - 11, y - 8), c.red, radius=4)


def _phone(g: Illustration, x: int, y: int, *, menu: bool, active: int = 0):
    c = g.colors
    width, height = (124, 202) if menu else (76, 126)
    g.box((x, y, x + width, y + height), c.ink, radius=15)
    g.box((x + 7, y + 8, x + width - 7, y + height - 9), c.cream, radius=10)
    g.line(((x + width / 2 - 10, y + 15), (x + width / 2 + 10, y + 15)), c.ink, width=3)
    if not menu:
        g.box((x + 18, y + 34, x + 57, y + 75), c.rose, radius=8)
        g.tick(x + 38, y + 54, c.red)
        return
    for index in range(3):
        yy = y + 36 + index * 48
        g.box((x + 14, yy, x + width - 14, yy + 41),
              c.rose if index == active else c.paper, radius=5)
        g.dot(x + 32, yy + 18, 10, c.gold if index != active else c.red)
        g.line(((x + 49, yy + 14), (x + 96, yy + 14)), c.ink, width=3)
        g.line(((x + 49, yy + 25), (x + 81, yy + 25)), c.line, width=3)


def _route(g: Illustration, progress: float, motion: float, tracking: bool):
    c = g.colors
    g.box((42, 39, 598, 350), c.cream, stroke=c.line, radius=22)
    for x1, x2 in ((125, 159), (244, 275), (360, 408), (492, 524)):
        g.line(((x1, 58), (x2, 331)), c.rose, width=16)
    for y1, y2 in ((107, 112), (188, 172), (276, 258)):
        g.line(((65, y1), (575, y2)), c.rose, width=16)
    for x, y in ((92, 135), (309, 216), (480, 68), (430, 279)):
        g.box((x, y, x + 28, y + 28), "#C5DBBC", radius=9)
    path = [(112, 267), (208, 263), (198, 182), (327, 177), (318, 104), (533, 110)]
    g.line(path, c.teal, width=9)
    marker = progress * (len(path) - 1)
    index = min(len(path) - 2, int(marker))
    left, right = path[index], path[index + 1]
    within = marker - index
    x = left[0] + (right[0] - left[0]) * within
    y = left[1] + (right[1] - left[1]) * within
    g.dot(112, 267, 15, c.red)
    g.dot(533, 110, 15, c.red)
    g.dot(112, 267, 6, c.cream)
    g.dot(533, 110, 6, c.cream)
    _bike(g, x, y - 15)
    g.word("RESTAURANT" if tracking else "AVAILABLE RIDER", (54, 285, 171, 314), size=15)
    g.word("DOORSTEP" if tracking else "RESTAURANT", (474, 125, 594, 157), size=15)
    if tracking:
        g.box((413, 185, 571, 246), c.cream, stroke=c.teal, radius=10)
        g.dot(438, 216, 10 + 2 * cos(2 * pi * motion), c.teal)
        g.word("ETA UPDATES", (455, 196, 558, 234), c.teal, size=15)


def _biryani(g: Illustration, motion: float):
    c = g.colors
    g.oval((54, 234, 489, 328), "#E4B7A7")
    g.oval((49, 46, 462, 324), "#EEE3D4", c.ink)
    g.oval((76, 64, 436, 302), "#D49A45", c.ink)
    g.oval((94, 78, 414, 286), "#F5D27C")
    for index in range(82):
        angle = index * 2.399963
        radius = ((index + 1) / 84) ** .5
        x, y = 255 + 143 * radius * cos(angle), 181 + 89 * radius * sin(angle)
        grain = ("#FFF1B6", "#EDA650", "#BF5732", "#F8DE99")[index % 4]
        g.line(((x - 3, y + 1), (x + 6 * cos(angle), y + 3 * sin(angle))), grain, width=4)
    for x, y in ((169, 141), (294, 118), (237, 187), (342, 196), (175, 228), (290, 243)):
        g.polygon(((x - 12, y), (x, y - 15), (x + 20, y - 8), (x + 14, y + 8)), "#FEEDC0")
        g.polygon(((x - 12, y), (x + 14, y + 8), (x + 9, y + 20), (x - 15, y + 12)), "#D68D47")
    for x, y in ((198, 118), (335, 153), (270, 220), (208, 247), (132, 175), (365, 227)):
        g.line(((x - 8, y + 7), (x, y), (x + 8, y - 5)), c.teal, width=5)
    for index in range(3):
        x = 221 + 34 * index + 7 * sin(2 * pi * motion + index)
        g.arc((x - 10, 25, x + 12, 83), 78, 256, "#C38368", width=3)
    _phone(g, 474, 102, menu=False)
    _bag(g, 516, 268 - 5 * cos(2 * pi * motion), c.red)


def draw_delivery(draw, box: Rect, motif: str, progress: float, motion: float,
                  *, surface: str, ink: str, accent: str, line: str) -> None:
    c = Colors(surface, ink, accent, line)
    g = Illustration(draw, box, c)
    active = min(2, int(progress * 3))
    glow = (1 - cos(2 * pi * motion)) / 2
    if motif in {"delivery_route", "delivery_tracking"}:
        _route(g, progress, motion, motif == "delivery_tracking")
        return
    if motif == "delivery_intro":
        _biryani(g, motion)
    elif motif == "delivery_network":
        g.line(((126, 204), (514, 204)), c.line, width=9)
        g.line(((126, 204), (126 + 388 * progress, 204)), c.red, width=9)
        for index, (x, label) in enumerate(((130, "CUSTOMER"), (320, "RESTAURANT"), (510, "DELIVERY"))):
            g.dot(x, 190, 75, c.rose if active == index else c.cream)
            g.word(label, (x - 84, 282, x + 84, 312), size=19)
        _phone(g, 92, 127, menu=False)
        _shop(g, 320, 195)
        _bike(g, 510, 195)
    elif motif == "delivery_menu":
        _phone(g, 125, 73, menu=True, active=active)
        g.oval((311, 89, 526, 288), c.cream, c.line)
        g.oval((336, 112, 501, 265), c.gold, c.ink)
        for index, (x, y) in enumerate(((367, 163), (407, 147), (455, 174),
                                        (381, 213), (431, 204), (461, 221))):
            w = (index % 3) * 2 + 9
            g.box((x - w, y - 6, x + w, y + 6), c.red if index % 2 else c.teal, radius=4)
        g.word(("ADDRESS", "MENU", "IN STOCK")[active], (314, 292, 522, 330), size=22)
    elif motif == "delivery_receipt":
        g.box((139, 45, 503, 344), c.cream, stroke=c.ink, radius=14)
        g.word("ORDER TOTAL", (165, 62, 474, 111), c.red, size=31)
        for index, label in enumerate(("FOOD & PACKAGING", "DELIVERY & FEES", "TAXES & DISCOUNTS")):
            y = 134 + index * 58
            g.box((161, y, 482, y + 42), c.rose if index == active else c.paper, radius=6)
            g.word(label, (175, y + 3, 409, y + 39), size=17)
            g.tick(447, y + 20, c.teal if index <= active else c.line, .7)
    elif motif == "delivery_kitchen":
        g.line(((103, 287), (539, 287)), c.ink, width=9)
        g.box((126, 262, 516, 283), c.rose, radius=7)
        g.box((166, 185, 330, 258), c.ink, radius=32)
        g.line(((318, 196), (382, 172)), c.ink, width=12)
        g.oval((164, 178, 330, 209), c.gold, c.ink)
        for index in range(3):
            x = 211 + index * 34 + 6 * cos(2 * pi * motion + index)
            g.arc((x - 13, 101, x + 13, 173), 79, 257, c.red, 4)
        _bag(g, 446, 223 - 8 * glow, c.red if progress > .4 else c.rose)
        g.word("PREPARE", (168, 303, 326, 332), size=20)
        g.word("PACK", (399, 303, 487, 332), size=20)
    elif motif in {"delivery_pickup", "delivery_handoff"}:
        pickup = motif == "delivery_pickup"
        if pickup:
            _shop(g, 161, 181)
        else:
            _home(g, 471, 178)
        _bike(g, 483 if pickup else 151, 225)
        g.line(((110, 261), (527, 261)), c.line, width=6)
        _bag(g, 222 + 198 * progress, 207 - 23 * glow, c.red)
        g.word("RESTAURANT" if pickup else "RIDER", (92, 280, 221, 311), size=18)
        g.word("RIDER" if pickup else "DOORSTEP", (414, 280, 542, 311), size=18)
    elif motif == "delivery_support":
        g.box((154, 53, 486, 327), c.cream, stroke=c.ink, radius=20)
        g.word("ORDER HELP", (168, 72, 470, 115), c.red, size=25)
        for index, (label, x) in enumerate((("Missing item", 178), ("Check order details", 225),
                                            ("Review resolution", 178))):
            y = 128 + index * 60
            g.box((x, y, x + 232, y + 43), c.rose if index <= active else c.paper, radius=12)
            g.word(label, (x + 12, y + 4, x + 215, y + 39), size=18)
    else:
        business = motif == "delivery_business"
        labels = ("SERVICE & ADS", "CUSTOMER FEES", "OPERATING COSTS") if business else (
            "RESTAURANT", "DELIVERY PARTNER", "PLATFORM")
        g.box((203, 57, 437, 130), c.cream, stroke=c.ink, radius=14)
        g.word("REVENUE & COSTS" if business else "CUSTOMER PAYMENT", (216, 68, 425, 118), c.red, 24)
        for index, (x, label) in enumerate(zip((134, 320, 506), labels)):
            g.line(((320, 130), (320, 172), (x, 172), (x, 219)),
                   c.teal if index <= active else c.line, width=5)
            g.box((x - 73, 221, x + 73, 318), c.cream, stroke=c.line, radius=15)
            g.dot(x, 248, 12 + glow if index == active else 12,
                  c.red if index <= active else c.rose)
            g.word(label, (x - 67, 272, x + 67, 310), size=16)
