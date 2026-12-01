import re
from pathlib import Path

from sutramotion.compile.planner import _strings
from sutramotion.compile.privacy import scan


def test_builtin_percentage_and_nested_template_labels():
    labels = _strings({"items": [{"label": "secret 30%"}, {"label": "public"}]})
    assert any("percentage mix" in scan(label, root=Path("."), denylist=[]) for label in labels)


def test_denylist_results_do_not_expose_term():
    hits = scan("a confidential name", root=Path("."), denylist=[re.compile("confidential name")])
    assert hits == ["denylist match"]
