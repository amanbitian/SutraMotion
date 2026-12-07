"""Which narration word names each part of a diagram, so the part can light up as it is spoken."""
from __future__ import annotations

import re

from sutramotion.compile.lint import NUMBER_WORDS

FILLER = {"the", "a", "an", "of", "and", "or", "to", "in", "on", "for", "with", "by", "vs", "is", "are", "as", "at"}


def _parts(text: str) -> list[str]:
    """Comparable words: letters only, lower case, without a plural ending."""
    found = [word.lower() for word in re.findall(r"[^\W\d_]+", text)]
    return [word[:-1] if len(word) > 3 and word.endswith("s") else word for word in found if word not in FILLER]


def _same(first: str, second: str) -> bool:
    """The same word, or two forms of it such as encode and encoding."""
    if first == second:
        return True
    shortest = min(len(first), len(second))
    prefix = next((i for i in range(shortest) if first[i] != second[i]), shortest)
    return prefix >= max(4, shortest - 2)


def find(labels: list[str], words: list[str]) -> list[int | None]:
    """For each label, the position of the narration word that names it, or None."""
    spoken = [_parts(word) for word in words]
    taken: set[int] = set()
    found: list[int | None] = []
    for label in labels:
        wanted = _parts(label)
        best, best_score = None, 0
        for start, here in enumerate(spoken):
            if start in taken or not any(_same(part, word) for part in wanted for word in here):
                continue
            nearby = [word for group in spoken[start:start + len(wanted) + 1] for word in group]
            score = sum(any(_same(part, word) for word in nearby) for part in wanted)
            if score > best_score:
                best, best_score = start, score
        if best is not None and best_score * 2 >= len(wanted):
            taken.add(best)
            found.append(best)
        else:
            found.append(None)
    return found


def unheard(labels: list[str], text: str) -> list[str]:
    """Labels the narration never says. A label of symbols only cannot be said, so it is not asked for.

    A label drawn twice, such as two normalisation steps, only has to be said once. Narration may not contain
    number words, so a label such as "Step two" is satisfied by "step".
    """
    once = list({tuple(_parts(label)): " ".join(word for word in label.split() if word.lower() not in NUMBER_WORDS)
                 for label in labels}.values())
    return [label for label, at in zip(once, find(once, text.split())) if at is None and any(len(part) > 1 for part in _parts(label))]


def marks(labels: list[str], words: list[tuple[str, int]], start: int, end: int) -> list[int]:
    """The frame at which each label is reached. Labels that are never said share out the time around the others."""
    found = [None if at is None else words[at][1] for at in find(labels, [text for text, _ in words])]
    known = [(-1, start - (end - start) / max(1, len(labels))), *((i, at) for i, at in enumerate(found) if at is not None),
             (len(labels), end)]
    for (first, low), (last, high) in zip(known, known[1:]):
        for index in range(first + 1, last):
            share = (index - first) / (last - first)
            found[index] = round(max(start, low + (max(low, high) - low) * share))
    return found
