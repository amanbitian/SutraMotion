from __future__ import annotations

import re
from collections.abc import Iterator

from sutramotion.models.storyboard import (
    Scene,
    Segment,
    Storyboard,
    Thumbnail,
    ThumbSource,
)

SECTION = re.compile(r"^(#{1,3})[ \t]+(.+?)[ \t]*$", re.MULTILINE)
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")
WORDS_PER_SCENE = 68

FOOD_TOPICS = {"restaurant", "zomato", "biryani", "food", "meal", "kitchen"}
FOOD_MOTIFS = (
    ({"refund", "complaint", "missing", "support"}, "delivery_support"),
    ({"payout", "settlement", "revenue", "advertising"}, "delivery_settlement"),
    ({"checkout", "tax", "fees", "discount"}, "delivery_receipt"),
    ({"tracking", "eta", "route", "dispatch"}, "delivery_tracking"),
    ({"doorstep", "handoff", "handover", "pickup"}, "delivery_handoff"),
    ({"cook", "cooking", "packing", "prep"}, "delivery_kitchen"),
    ({"menu", "browse", "stock"}, "delivery_menu"),
)
MOTIFS = (
    ({"orbit", "planet", "solar", "moon", "gravity"}, "orbit"),
    ({"light", "glow", "fireflies", "spark"}, "spark"),
    ({"signal", "wave", "pulse"}, "signal"),
    ({"growth", "grow", "trend"}, "growth"),
    ({"network", "connected", "connections", "api"}, "network"),
)


def _phrase(text: str, limit: int) -> str:
    excerpt = " ".join(text.split()[:limit]).strip(".,;:!?–—")
    return excerpt[:60].rstrip()


def _sections(script: str) -> Iterator[tuple[str, str | None, str]]:
    start = 0
    heading = ""
    chapter = None
    for match in SECTION.finditer(script):
        if body := script[start:match.start()].strip():
            yield heading, chapter, body
        heading = _phrase(match[2], 10)
        if match[1] == "##":
            chapter = match[2].strip()[:100]
        start = match.end()
    if body := script[start:].strip():
        yield heading, chapter, body


def _beats(body: str) -> Iterator[str]:
    for paragraph in re.split(r"\n\s*\n", body):
        current = []
        for sentence in SENTENCE_BREAK.split(" ".join(paragraph.split())):
            words = sentence.split()
            if current and len(current) + len(words) > WORDS_PER_SCENE:
                yield " ".join(current)
                current = []
            while len(words) > WORDS_PER_SCENE:
                yield " ".join(words[:WORDS_PER_SCENE])
                words = words[WORDS_PER_SCENE:]
            current.extend(words)
        if current:
            yield " ".join(current)


def _motif(text: str, food: bool) -> str:
    words = set(re.findall(r"[a-z]+", text.lower()))
    if food:
        return next((motif for keywords, motif in FOOD_MOTIFS if words & keywords), "delivery_network")
    return next((motif for keywords, motif in MOTIFS if words & keywords), "path")


def script_storyboard(title: str, script: str, formats: list[str], *, character: bool, photo: bool) -> Storyboard:
    parts = []
    for heading, chapter, body in _sections(script):
        for beat in _beats(body):
            parts.append((heading, chapter, beat))
            heading = ""
    if len(" ".join(text for _, _, text in parts).split()) < 2:
        raise ValueError("Paste at least two words of narration")

    # Keep short standalone lines in the narration, even when they need to share a scene.
    consolidated = []
    for heading, chapter, beat in parts:
        if consolidated and len(consolidated[-1][2].split()) == 1:
            previous, previous_chapter, intro = consolidated.pop()
            consolidated.append((previous or heading, previous_chapter or chapter, f"{intro} {beat}"))
        else:
            consolidated.append((heading, chapter, beat))
    if len(consolidated[-1][2].split()) == 1:
        _, _, final_word = consolidated.pop()
        heading, chapter, beat = consolidated[-1]
        consolidated[-1] = (heading, chapter, f"{beat} {final_word}")
    food = bool(set(re.findall(r"[a-z]+", title.lower())) & FOOD_TOPICS)
    scenes = []
    for index, (heading, chapter, text) in enumerate(consolidated, 1):
        sentences = SENTENCE_BREAK.split(text)
        if len(sentences) > 1:
            setup, explanation = sentences[0], " ".join(sentences[1:])
        else:
            words = text.split()
            cut = (len(words) + 1) // 2
            setup, explanation = " ".join(words[:cut]), " ".join(words[cut:])
        scene_title = heading or (_phrase(setup, 7) if index > 1 else title)
        cards = list(dict.fromkeys(filter(None, (_phrase(sentence, 5) for sentence in sentences))))[:4]
        scenes.append(Scene(id=f"scene_{index:02}", title=scene_title or title, chapter=chapter, template="Explainer",
                            params={"cards": cards or [title],
                                    "layout": "hero" if index == 1 else ("focus" if index % 2 == 0 else "split"),
                                    "illustration": _motif(f"{heading} {text}", food),
                                    "character": character, "photo": photo and index == 1, "paced": True},
                            segments=[Segment(id="setup", cue="establish", text=setup),
                                      Segment(id="explanation", cue="explain", text=explanation)]))
    return Storyboard(scenes=scenes, thumbnails={
        fmt: Thumbnail.model_validate({"title": title, "from": ThumbSource(scene=scenes[0].id, frame=0)})
        for fmt in formats
    })
