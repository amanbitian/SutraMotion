from __future__ import annotations
from datetime import datetime
from typing import Literal
from .base import Strict


class BundleFile(Strict):
    role: Literal["video", "captions", "cover", "manifest_public"]
    path: str
    sha256: str
    bytes: int


class Bundle(Strict):
    id: str
    project_id: str
    format: Literal["youtube", "reel"]
    build_class: Literal["draft", "release"]
    files: list[BundleFile]
    state: Literal["candidate", "qc_passed", "approved", "published", "superseded"]
    created_at: datetime
    qc_report_sha256: str | None = None
