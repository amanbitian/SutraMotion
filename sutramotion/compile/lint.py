from __future__ import annotations
import re

PLACEHOLDER = re.compile(r"\{\{\s*([a-z0-9_]+(?:\.[a-z0-9_]+)+)\s*\}\}")
PARAM_REF = re.compile(r"^@([a-z0-9_]+(?:\.[a-z0-9_]+)+)$")
NUMBER_WORDS = set("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion trillion dozen half twice thrice double triple quarter percent".split())
NUMBER_WORD_ALLOW = [r"\bone of\b", r"\bone by one\b", r"\bno one\b", r"\bsomeone\b", r"\banyone\b", r"\beveryone\b"]
RAW_NUMBER = re.compile(r"\d|%|\b\d+(?:\.\d+)?x\b", re.I)
COMPARISON = re.compile(r"\b(better than|worse than|outperform\w*|beats?|beating|faster than|slower than|state[- ]of[- ]the[- ]art|sota|rivals?|surpass\w*|best[- ]in[- ]class|beats every)\b", re.I)
TENSE_FOR_KIND = {"concept": {"concept", "implemented", "measured", "planned"}, "implemented": {"implemented", "measured"}, "measured": {"measured"}, "target": {"planned"}}
