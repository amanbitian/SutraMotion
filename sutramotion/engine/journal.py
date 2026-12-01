from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def append(path: Path, event: str, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True,exist_ok=True)
    record={"at":datetime.now(timezone.utc).isoformat(),"event":event,"payload":payload}
    with path.open("a",encoding="utf-8") as stream:stream.write(json.dumps(record,sort_keys=True)+"\n")
