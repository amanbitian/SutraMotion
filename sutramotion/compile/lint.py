from __future__ import annotations
import re

PLACEHOLDER = re.compile(r"\{\{\s*([a-z0-9_]+(?:\.[a-z0-9_]+)+)\s*\}\}")
PARAM_REF = re.compile(r"^@([a-z0-9_]+(?:\.[a-z0-9_]+)+)$")
NUMBER_WORDS = set("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion trillion dozen half twice thrice double triple quarter percent".split())
NUMBER_WORD_ALLOW = [r"\bone of\b", r"\bone by one\b", r"\bno one\b", r"\bsomeone\b", r"\banyone\b", r"\beveryone\b",
                     r"\bone another\b", r"\b(?:each|every|this|that|which|the next|the last|the other) one\b",
                     r"\bone (?:[a-z]+ )?at a time\b"]
RAW_NUMBER = re.compile(r"\d|%|\b\d+(?:\.\d+)?x\b", re.I)
# Digits that belong to a name, such as T5, GPT-4 or 3D, are not figures that need a source.
NAME_WITH_DIGITS = re.compile(r"\b(?:[A-Z][A-Za-z]*-?\d+(?:\.\d+)?[a-z]?|[23]D)\b")
COMPARISON = re.compile(r"\b(better than|worse than|outperform\w*|beats?|beating|faster than|slower than|state[- ]of[- ]the[- ]art|sota|rivals?|surpass\w*|best[- ]in[- ]class|beats every)\b", re.I)
TENSE_FOR_KIND = {"concept": {"concept", "implemented", "measured", "planned"}, "implemented": {"implemented", "measured"}, "measured": {"measured"}, "target": {"planned"}}
