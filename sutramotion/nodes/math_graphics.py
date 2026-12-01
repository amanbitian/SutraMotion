"""Code-native diagrams for narrated mathematical explainers."""
from __future__ import annotations

from math import cos, log, pi, sin

from sutramotion.nodes.visual import Rect, _text


def _arrow(draw, x0, y0, x1, y1, color, width):
    dx, dy = x1 - x0, y1 - y0
    length = max(1.0, (dx * dx + dy * dy) ** .5)
    ux, uy = dx / length, dy / length
    tip = 3 * width
    draw.line((x0, y0, x1, y1), fill=color, width=width)
    draw.polygon([(x1, y1), (x1 - tip * ux - tip * uy / 2, y1 - tip * uy + tip * ux / 2),
                  (x1 - tip * ux + tip * uy / 2, y1 - tip * uy - tip * ux / 2)], fill=color)


def _box(draw, box, label, background, outline, ink, font_size, stroke):
    draw.rounded_rectangle(box.bounds, radius=max(4, stroke * 3), fill=background,
                           outline=outline, width=stroke)
    inset = max(7, stroke * 3)
    _text(draw, label, Rect(box.left + inset, box.top, box.right - inset, box.bottom),
          font_size, color=ink, center=True, bold=True)


def _routes(draw, area, diagram, phase, motion, surface, ink, accent, amber, line):
    from sutramotion.nodes.film_graphics import _mix

    unit = min(area.width, area.height)
    gap = max(8, unit // 38)
    stroke = max(2, unit // 155)
    lane_height = (area.height - 2 * gap) // 3
    left_width = area.width * 24 // 100
    lane_left = area.left + area.width * 51 // 100
    input_label, core, *labels = diagram["labels"]
    head = Rect(area.left, area.top, area.left + left_width, area.top + area.height * 25 // 100)
    model = Rect(area.left, area.top + area.height * 37 // 100, head.right, area.bottom - area.height * 18 // 100)
    for item, label, hue in ((head, input_label, line), (model, core, accent)):
        draw.rounded_rectangle(item.bounds, radius=gap, fill=_mix(surface, hue, .12), outline=hue, width=stroke)
        _text(draw, label, Rect(item.left + gap, item.top + gap, item.right - gap, item.bottom - gap),
              unit // 14, color=ink, center=True, bold=True)
    _arrow(draw, head.center[0], head.bottom, model.center[0], model.top - gap // 3, accent, stroke)
    for index, (label, detail) in enumerate(zip(labels, diagram["details"])):
        yy = area.top + index * (lane_height + gap)
        box = Rect(lane_left, yy, area.right, yy + lane_height)
        hue = (accent, "#A9B9FF", amber)[index]
        if ink != "#F5F3FF" and index == 1:
            hue = "#465FA6"
        entry = (.05, .25, .46)[index]
        strength = max(0., min(1., (phase - entry) * 6))
        path_color = _mix(line, hue, strength)
        center_y = box.center[1]
        elbow = model.right + (lane_left - model.right) // 2
        draw.line((model.right, model.center[1], elbow, model.center[1], elbow, center_y),
                  fill=path_color, width=stroke)
        _arrow(draw, elbow, center_y, lane_left - stroke * 3, center_y, path_color, stroke)
        if strength > .2:
            cx = elbow + (lane_left - elbow - stroke * 4) * motion
            draw.ellipse((cx - stroke * 2, center_y - stroke * 2, cx + stroke * 2, center_y + stroke * 2),
                         fill=path_color)
        draw.rounded_rectangle(box.bounds, radius=gap, fill=_mix(surface, hue, .08 + strength * .09),
                               outline=path_color, width=stroke)
        mark_size = min(lane_height // 2, (box.width - 3 * gap) // 7)
        mark_x, mark_y = box.left + gap + mark_size // 2, center_y
        radius = mark_size // 2
        draw.ellipse((mark_x-radius, mark_y-radius, mark_x+radius, mark_y+radius), outline=hue, width=stroke)
        mark = ("✓", "{ }", "≡")[index]
        _text(draw, mark, Rect(mark_x-radius, mark_y-radius, mark_x+radius, mark_y+radius),
              max(14, radius), color=hue, bold=True, center=True)
        x = mark_x + radius + gap
        _text(draw, label, Rect(x, yy + gap // 3, box.right - gap, center_y),
              unit // 14, color=ink, bold=True)
        _text(draw, detail, Rect(x, center_y, box.right - gap, box.bottom - gap // 3),
              unit // 21, color=_mix(ink, surface, .24))


def _attention_grid(draw, bounds, ink, accent, amber, line, p, stroke):
    n = 12
    row = min(n - 1, int(p * n))
    y0 = bounds.top + bounds.height // 8
    cell = max(3, min(bounds.height * 3 // 5 // n, bounds.width // (3 * n)))
    for index, (title, window) in enumerate((("Causal local", 4), ("Causal global", n))):
        x0 = bounds.left + bounds.width * (2 * index + 1) // 4 - n * cell // 2
        for i in range(n):
            for j in range(n):
                allowed = j <= i and i - j < window
                color = amber if allowed and i == row else accent if allowed and i < row else line
                x, y = x0 + cell * j, y0 + cell * i
                draw.rectangle((x, y, x + cell - 2, y + cell - 2), fill=color)
        draw.line((x0 - 6, y0 + row * cell, x0 - 6, y0 + (row + 1) * cell - 2),
                  fill=amber, width=stroke)
        _text(draw, title, Rect(x0 - cell, y0 + cell * n + 8, x0 + cell * (n + 1), bounds.bottom),
              max(13, cell), color=ink, bold=True, center=True)


def _rotating_pairs(draw, area, ink, accent, amber, line, phase, stroke):
    r = min(area.width // 7, area.height * 7 // 20)
    for idx, (title, scale) in enumerate((("Local · base 10,000", 1.0), ("Global · base 1,000,000", .55))):
        cx = area.left + area.width * (2 * idx + 1) // 4
        cy = area.center[1] - r // 5
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=line, width=stroke)
        draw.line((cx - r, cy, cx + r, cy), fill=line, width=1)
        draw.line((cx, cy - r, cx, cy + r), fill=line, width=1)
        common_turn = max(0., phase - .35) * 2 * pi * scale
        relative_turn = min(.35, phase) * pi * scale
        for label, color, angle in (("Q", accent, -.4 + common_turn),
                                    ("K", amber, .9 + common_turn + relative_turn)):
            x1, y1 = cx + cos(angle) * r * .78, cy - sin(angle) * r * .78
            _arrow(draw, cx, cy, x1, y1, color, stroke)
            x, y = round(cx + cos(angle) * r * .93), round(cy - sin(angle) * r * .93)
            label_radius = r // 7
            _text(draw, label, Rect(x - label_radius, y - label_radius, x + label_radius, y + label_radius),
                  max(14, r // 6), color=color, bold=True, center=True)
        _text(draw, title, Rect(cx - r * 2, cy + r + 6, cx + r * 2, area.bottom), max(16, r // 5),
              color=ink, bold=True, center=True)


def draw_math_diagram(draw, panel, diagram, phase, motion, *, surface, ink, accent, line):
    """Place bounded diagram elements, then animate the highlighted quantities."""
    labels, kind = diagram["labels"], diagram["kind"]
    unit = min(panel.width, panel.height)
    stroke = max(2, unit // 175)
    gap = max(9, unit // 30)
    pad = min(panel.width // 12, unit // 12)
    area = Rect(panel.left + pad, panel.top + pad, panel.right - pad, panel.bottom - pad)
    amber = "#FFD489" if ink == "#F5F3FF" else "#9A541F"
    count = len(labels)
    letter = max(13, min(unit // 12, area.width // max(count, 3) // 6))
    position = max(0., min(1., phase))
    active = min(count - 1, int(position * count))
    reveal = min(1., position / .78)
    cx, cy = area.center

    if kind == "routes":
        _routes(draw, area, diagram, position, motion, surface, ink, accent, amber, line)
        return
    if kind == "grid":
        _attention_grid(draw, area, ink, accent, amber, line, position, stroke)
        return
    if kind == "rotation":
        _rotating_pairs(draw, area, ink, accent, amber, line, position, stroke)
        return
    if kind in {"bars", "loss"}:
        if kind == "loss":
            left, right = area.left + gap * 3, area.left + area.width * 7 // 12
            top, bottom = area.top + gap, area.bottom - gap * 3
            draw.line((left, top, left, bottom, right, bottom), fill=line, width=stroke)
            points = [(left + (right - left) * i / 100,
                       bottom + (bottom - top) * log(.05 + .95 * i / 100) / 3)
                      for i in range(101)]
            draw.line(points, fill=accent, width=stroke * 2)
            p = min(90, 13 + round(67 * position))
            x, y = points[p]
            draw.line((x, y, x, bottom), fill=amber, width=stroke)
            draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill=amber)
            _text(draw, "Probability of the target token", Rect(left, bottom + gap, right, area.bottom),
                  letter, color=ink, center=True)
            for i, label in enumerate(labels):
                height = area.height // count
                _text(draw, label, Rect(right + 2 * gap, area.top + i * height, area.right,
                                        area.top + (i + 1) * height), letter, color=ink, bold=True)
            return
        values = diagram["values"]
        highest = max(values)
        label_width = area.width * 30 // 100
        number_width = area.width // 8
        left, right = area.left + label_width, area.right - number_width
        step = area.height // count
        for i, (label, value) in enumerate(zip(labels, values)):
            y = area.top + i * step
            _text(draw, label, Rect(area.left, y, left - gap, y + step), letter, color=ink, bold=True)
            lo, hi = y + step // 4, y + step * 3 // 4
            draw.rounded_rectangle((left, lo, right, hi), radius=6, fill=line)
            amount = max(1, round((right - left) * value / highest * (.12 + .88 * reveal)))
            draw.rounded_rectangle((left, lo, left + amount, hi), radius=6,
                                   fill=amber if i == active else accent)
            _text(draw, f"{value:g}", Rect(right + gap // 2, y, area.right, y + step),
                  letter, color=ink, center=True)
        return

    if kind == "stack":
        col = max(7, area.width // 33)
        start = cx - col * 15
        for i in range(30):
            x = start + i * col
            global_layer = i % 6 == 5
            color = (amber if global_layer else accent) if i <= int(30 * (.18 + .82 * reveal)) else line
            draw.rounded_rectangle((x, cy - area.height // 4, x + col - max(2, col // 6), cy),
                                   radius=3, fill=color)
            if global_layer:
                draw.arc((start, cy - area.height // 2, x + col - 2, cy - area.height // 9),
                         start=185, end=355, fill=color, width=stroke)
        y = cy + gap * 2
    elif kind == "matrix":
        matrix_h = area.height // 2
        rows, cols = 8, 15
        cell = max(5, min(area.width // 34, matrix_h // rows))
        left, top = cx - cols * cell // 2, area.top + gap
        scan_row = min(rows - 1, int(position * rows))
        for row in range(rows):
            for column in range(cols):
                x, yy = left + column * cell, top + row * cell
                color = (amber if column >= 10 else accent) if row == scan_row else line
                draw.rounded_rectangle((x, yy, x + cell - 2, yy + cell - 2), radius=2, fill=color)
        y = cy + matrix_h // 6 + gap
    elif kind == "cache":
        r = min(area.width // 10, area.height // 5)
        lx, rx, yy = area.left + area.width // 4, area.right - area.width // 4, cy - r // 3
        for i in range(12):
            angle = 2 * pi * i / 12
            x, v = lx + cos(angle) * r, yy + sin(angle) * r
            d = max(4, r // 12)
            draw.ellipse((x - d, v - d, x + d, v + d),
                         fill=amber if i == int(motion * 12) else accent)
            x = rx + (i - 5.5) * r / 3
            draw.rectangle((x - d, yy - d * 2, x + d, yy + d * 2),
                           fill=accent if i <= round(reveal * 11) else line)
        y = cy + r + gap
    elif kind == "groups":
        lx, rx = cx - area.width // 8, cx + area.width // 8
        yy = cy - area.height // 6
        for group, x in enumerate((lx, rx)):
            color = accent if group == 0 else amber
            target = x + (-1 if group == 0 else 1) * area.width // 7
            for i in range(4):
                qx = x + (i - 1.5) * gap
                draw.line((qx, yy - gap * 2, target, yy + gap * 2), fill=color, width=stroke)
                draw.ellipse((qx - gap / 4, yy - gap * 2.25, qx + gap / 4, yy - gap * 1.75), fill=color)
            draw.ellipse((target - gap / 2, yy + gap * 1.5, target + gap / 2, yy + gap * 2.5), fill=color)
        y = cy + gap
    else:
        y = cy - area.height // 8

    box_h = max(area.height // 5, min(area.bottom - y, area.height // 3))
    step = area.width / count
    previous = None
    for i, label in enumerate(labels):
        x0 = round(area.left + i * step)
        x1 = round(area.left + (i + 1) * step - gap)
        y0 = y + (gap * (i % 2) if kind == "fork" else 0)
        y1 = min(area.bottom, y0 + box_h)
        current = Rect(x0, y0, x1, y1)
        color = amber if i == active else accent if i < active else line
        _box(draw, current, label, surface, color, ink, letter, stroke)
        if previous:
            _arrow(draw, previous.right + 2, previous.center[1], current.left - 2, current.center[1],
                   color, stroke)
            if i == active:
                travel = (1 - cos(motion * pi)) / 2
                x = previous.right + gap * travel
                y_dot = previous.center[1] + (current.center[1] - previous.center[1]) * travel
                radius = stroke * 2
                draw.ellipse((x - radius, y_dot - radius, x + radius, y_dot + radius), fill=ink)
        if kind == "tokens":
            x = current.center[0]
            draw.line((x, y1 + gap // 3, x, y1 + gap), fill=color, width=stroke)
        previous = current
