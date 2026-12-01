from __future__ import annotations

from math import ceil, cos, pi

from sutramotion.nodes.delivery_graphics import Colors, Illustration
from sutramotion.nodes.visual import Rect


def _document(g: Illustration, x: int, y: int, title: str, *, marked: bool = False) -> None:
    c = g.colors
    g.box((x, y, x + 163, y + 211), c.cream, stroke=c.ink, radius=14)
    g.box((x + 13, y + 14, x + 150, y + 52), c.rose, radius=7)
    g.word(title, (x + 17, y + 17, x + 146, y + 49), size=17)
    for i, width in enumerate((103, 115, 83, 94, 66)):
        start = y + 73 + i * 23
        if marked and i == 1:
            g.box((x + 16, start - 7, x + 135, start + 11), c.gold, radius=4)
        g.line(((x + 22, start), (x + 22 + width, start)), c.ink if i == 1 else c.line, width=3)


def _link(g: Illustration, start: tuple[int, int], end: tuple[int, int], progress: float) -> None:
    c = g.colors
    g.line((start, end), c.line, width=5)
    x = start[0] + (end[0] - start[0]) * progress
    y = start[1] + (end[1] - start[1]) * progress
    g.line((start, (x, y)), c.red, width=5)
    g.dot(x, y, 7, c.red)


def _checklist(g: Illustration, title: str, labels: tuple[str, ...], active: int) -> None:
    c = g.colors
    g.box((123, 33, 517, 354), c.cream, stroke=c.ink, radius=18)
    g.word(title, (145, 55, 495, 111), c.red, size=28)
    for i, label in enumerate(labels):
        row = 128 + i * 66
        g.box((146, row, 494, row + 52), c.rose if i <= active else c.paper, radius=8)
        g.dot(183, row + 26, 14, c.red if i <= active else c.line)
        if i <= active:
            g.tick(183, row + 26, c.cream, .64)
        g.word(label, (216, row + 4, 477, row + 49), size=19)


def _attention(g: Illustration, pattern: list[str], active: int, motion: float) -> None:
    c = g.colors
    g.word("TRANSFORMER LAYERS", (86, 23, 554, 76), c.ink, size=25)
    row_height = min(40, 194 // ceil(len(pattern) / 6))
    for index, layer in enumerate(pattern):
        row, column = divmod(index, 6)
        x, y = 104 + column * 74, 101 + row * row_height
        global_layer = layer == "global"
        color = c.red if global_layer else c.rose
        g.box((x, y, x + 57, y + row_height - 7), color, radius=5,
              stroke=c.ink if index == active else None)
        if global_layer:
            g.dot(x + 29 + 4 * cos(2 * pi * motion), y + (row_height - 7) // 2, 3, c.cream)
    for x, color, name in ((122, c.rose, "LOCAL"), (324, c.red, "GLOBAL")):
        g.box((x, 324, x + 31, 347), color, radius=3)
        g.word(name, (x + 43, 316, x + 162, 356), size=20)


def draw_recruiting(draw, box: Rect, motif: str, progress: float, motion: float,
                    *, surface: str, ink: str, accent: str, line: str,
                    attention_pattern: list[str] | None = None) -> None:
    c = Colors(surface, ink, accent, line, rose="#C6DFD7", cream="#F7FBF3",
               gold="#F4D18D", teal=accent)
    g = Illustration(draw, box, c)
    active = min(2, int(progress * 3))
    if motif == "recruiting_open":
        g.oval((117, 46, 530, 354), c.rose)
        _link(g, (187, 194), (458, 194), progress)
        _document(g, 71, 88, "JOB BRIEF")
        _document(g, 402, 88, "RÉSUMÉ", marked=True)
        g.dot(320, 194, 47, c.red)
        g.tick(320, 194, c.cream, 1.7)
        g.word("FIND EVIDENCE", (207, 307, 433, 348), c.red, size=19)
    elif motif == "recruiting_tasks":
        _document(g, 85, 87, "RÉSUMÉ")
        _link(g, (249, 191), (397, 116), progress)
        _link(g, (249, 191), (397, 267), progress)
        for y, title in ((72, "EXTRACT FIELDS"), (223, "SCORE RELEVANCE")):
            g.box((397, y, 586, y + 87), c.rose, stroke=c.red, radius=11)
            g.word(title, (408, y + 9, 576, y + 78), c.ink, size=18)
    elif motif == "recruiting_brief":
        _checklist(g, "BACKEND ROLE", ("Python services", "Production API", "Relational database"), active)
    elif motif == "recruiting_evidence":
        _document(g, 68, 75, "SKILL LIST")
        _document(g, 391, 75, "PROJECT DETAIL", marked=True)
        _link(g, (240, 192), (377, 192), progress)
        g.word("KEYWORD", (56, 305, 247, 339), size=19)
        g.word("CONTEXT", (369, 305, 574, 339), c.red, size=19)
    elif motif == "recruiting_profile":
        _checklist(g, "EXAMPLE PROFILE", ("Role", "Technical skills", "Employment dates"), active)
    elif motif == "recruiting_tokens":
        g.word("ILLUSTRATIVE TOKEN SPLIT", (74, 45, 566, 109), c.ink, size=25)
        tokens = ("Built", "Python", "API", "s", ".")
        for i, token in enumerate(tokens):
            x = 45 + i * 110
            color = c.red if progress * len(tokens) >= i + 1 else c.rose
            g.box((x, 150, x + 105, 223), color, radius=10)
            g.word(token, (x + 5, 158, x + 100, 215), c.cream if color == c.red else c.ink, size=23)
            g.line(((x + 53, 229), (x + 53, 268)), c.line, width=4)
            g.dot(x + 53, 283, 7, c.red)
    elif motif == "recruiting_attention" and attention_pattern:
        _attention(g, attention_pattern, min(len(attention_pattern) - 1,
                                            int(len(attention_pattern) * progress)), motion)
    elif motif == "recruiting_context":
        g.word("CONTEXT WINDOW", (67, 65, 573, 130), c.ink, size=29)
        for i, label in enumerate(("INSTRUCTIONS", "JOB BRIEF", "RÉSUMÉ")):
            x = 73 + 168 * i
            g.box((x, 170, x + 156, 243), c.rose if i > active else c.red, radius=12)
            g.word(label, (x + 7, 177, x + 149, 236), c.cream if i <= active else c.ink, size=16)
        g.line(((74, 262), (74, 283), (566, 283), (566, 262)), c.red, width=4)
        g.word("INPUT READ TOGETHER", (119, 307, 517, 347), c.red, size=20)
    elif motif == "recruiting_training":
        g.word("THE TRAINING LOOP", (70, 53, 570, 115), c.ink, size=25)
        for i, label in enumerate(("TEXT", "PREDICT", "UPDATE")):
            x = 59 + i * 177
            g.box((x, 157, x + 160, 242), c.red if i == active else c.rose, radius=13)
            g.word(label, (x + 6, 168, x + 154, 230), c.cream if i == active else c.ink, size=20)
        g.line(((509, 253), (509, 292), (139, 292), (139, 252)), c.red, width=5)
        g.dot(509 - 370 * motion, 292, 7, c.red)
    elif motif == "recruiting_scores":
        _document(g, 63, 91, "JOB + RÉSUMÉ")
        _link(g, (237, 194), (367, 194), progress)
        g.box((371, 74, 586, 311), c.cream, stroke=c.red, radius=17)
        g.word("MODEL OUTPUT", (389, 96, 568, 142), c.red, size=18)
        for row, label in ((157, "RELEVANT"), (221, "NOT RELEVANT")):
            g.box((392, row, 565, row + 47), c.rose, radius=6)
            g.word(label, (401, row + 4, 556, row + 43), size=17)
    elif motif == "recruiting_evaluation":
        _checklist(g, "EVALUATION", ("Held-out examples", "Judge agreement", "Human labels needed"), min(active, 1))
    else:
        _checklist(g, "HUMAN REVIEW", ("Open the résumé", "Check the evidence", "Record the decision"), active)
