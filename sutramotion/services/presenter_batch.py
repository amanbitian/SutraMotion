"""Queue personalized explainer videos from a CSV and a script template."""
from __future__ import annotations

import csv
import io
import re
import uuid
from contextlib import closing

from sutramotion.jobs.queue import JobQueue
from sutramotion.services.explainers import Brief, check_length

FIELD = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}")
MAX_ROWS = 50


def prepare(title: str, template: str, csv_text: str, output_format: str) -> list[Brief]:
    if len(csv_text) > 500_000 or len(template) > 50_000:
        raise ValueError("CSV or script is too large")
    if not title.strip() or not template.strip():
        raise ValueError("Enter a title and script template")
    result = []
    for number, row in enumerate(csv_rows([title, template], csv_text), 1):
        brief = Brief(idea=substitute(title, row), script=substitute(template, row), format=output_format,
                      voice="am_michael", audio="voice", renderer="classic", render_now=True)
        if not 1 <= len(brief.idea.strip()) <= 100:
            raise ValueError(f"CSV row {number} must produce a title of 1–100 characters")
        check_length(brief)
        result.append(brief)
    return result


def substitute(value: str, row: dict[str, str]) -> str:
    return FIELD.sub(lambda match: row[match.group(1)], value)


def csv_rows(fields: list[str], csv_text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(csv_text, newline=""), strict=True)
    try:
        headers = reader.fieldnames or []
    except csv.Error as exc:
        raise ValueError("CSV header could not be parsed") from exc
    if not headers or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or "") for name in headers):
        raise ValueError("CSV headers must be names using letters, digits and underscores")
    if len(set(headers)) != len(headers):
        raise ValueError("CSV column names must be unique")
    needed = {key for field in fields for key in FIELD.findall(field)}
    if not needed or needed - set(headers):
        raise ValueError("Add at least one {{column}} placeholder and include every placeholder in the CSV header")
    result = []
    try:
        for number, row in enumerate(reader, 1):
            if number > MAX_ROWS:
                raise ValueError(f"A batch can contain at most {MAX_ROWS} rows")
            if None in row or any(row[key] is None for key in headers):
                raise ValueError(f"CSV row {number} has the wrong number of columns")
            if any(not row[key].strip() for key in needed):
                raise ValueError(f"CSV row {number} has an empty value for a required placeholder")
            result.append(row)
    except csv.Error as exc:
        raise ValueError("CSV could not be parsed: " + str(exc)) from exc
    if not result:
        raise ValueError("CSV must contain at least one data row")
    return result


def enqueue(queue: JobQueue, briefs: list[Brief]) -> list[dict]:
    """Enqueue all videos atomically, so invalid batches never become partial batches."""
    items = []
    with closing(queue.connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            for brief in briefs:
                project_id = f"film_{uuid.uuid4().hex[:12]}_1"
                formats = ["youtube", "reel"] if brief.format == "both" else [brief.format]
                job_id = queue.enqueue(project_id, formats, brief.model_dump(mode="json"),
                                       kind="explainer_create", transaction=db)
                items.append({"id": project_id, "job_id": job_id, "title": brief.idea})
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
    return items
