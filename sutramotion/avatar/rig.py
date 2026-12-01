from __future__ import annotations
from pathlib import Path
from PIL import Image
from ruamel.yaml import YAML

def validate_rig(path:Path)->dict:
    doc=YAML(typ="safe").load((path/"rig.yaml").read_text(encoding="utf-8"));expected=tuple(doc["canvas"]);checked=[]
    for layer in doc["layers"]:
        names=[layer["file"]] if "file" in layer else ([f"{layer['set']}_{state}.png" for state in []])
        if "set" in layer:
            prefix=layer["set"]
            names=([f"eyes_{name}.png" for name in ("open","half","closed")] if prefix=="eyes" else [f"brows_{name}.png" for name in ("neutral","raised","focused")] if prefix=="brows" else [f"mouth_{name}.png" for name in "ABCDEFGHX"])
        for name in names:
            file=path/name
            if not file.is_file():raise ValueError(f"missing rig layer: {name}")
            with Image.open(file) as im:
                if im.mode!="RGBA" or im.size!=expected:raise ValueError(f"rig layer {name} must be RGBA {expected}")
            checked.append(name)
    return {"canvas":expected,"layers":checked,"approved":doc.get("approved",False)}
