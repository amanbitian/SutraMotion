from __future__ import annotations

import re
import sys
from pathlib import Path

source = Path(__file__).resolve().parents[1] / "Reference_doc/checklist.md"
rows = re.findall(r"^\| \[( |x)\] \| (CK-[A-Z0-9]+-\d+) \| (.*?) \| (.*?) \| (.*?) \| ((?:P[\d.]+|M\d)(?: / (?:P[\d.]+|M\d))?) \|$", source.read_text(encoding="utf-8"), re.M)
phase = sys.argv[1] if len(sys.argv) > 1 else None
totals: dict[str, list[int]] = {}
for done, cid, _requirement, _spec, _verify, phases in rows:
    section = cid.split("-")[1]
    totals.setdefault(section, [0, 0]); totals[section][1] += 1; totals[section][0] += done == "x"
    if phase and phase in [item.split(".")[0] for item in phases.split(" / ")] and done != "x":
        print("OPEN", cid, phases)
for section, (complete, total) in sorted(totals.items()):
    print(f"{section:6} {complete:3}/{total:<3}")
