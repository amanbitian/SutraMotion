from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pydantic import ValidationError

from sutramotion.compile.loader import load_project, save_yaml
from sutramotion.compile.planner import TEMPLATES, compile_plan
from sutramotion.models.storyboard import Storyboard


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _endpoint(provider) -> tuple[str, str]:
    url = provider.base_url or os.environ.get("SUTRAMOTION_LLM_URL")
    model = provider.model or os.environ.get("SUTRAMOTION_LLM_MODEL")
    if not url or not model:
        raise ValueError("Set SUTRAMOTION_LLM_URL and SUTRAMOTION_LLM_MODEL to use a local drafting model")
    parsed = urlsplit(url)
    host = parsed.hostname
    try:
        is_loopback = host == "localhost" or bool(host and ipaddress.ip_address(host).is_loopback)
    except ValueError:
        is_loopback = False
    if parsed.scheme not in {"http", "https"} or not is_loopback or parsed.username or parsed.query or parsed.fragment:
        raise ValueError("the drafting endpoint must be a loopback HTTP URL")
    return url, model


def request_structured(provider, messages: list[dict], schema: type, *, timeout: int = 180, max_tokens: int | None = None,
                       schema_document: dict | None = None) -> str:
    url, model = _endpoint(provider)
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    body = {
        "model": model, "messages": messages, "temperature": 0.4,
        "response_format": {"type": "json_schema", "json_schema": {
            "name": schema.__name__.lower(), "strict": True,
            "schema": schema_document or schema.model_json_schema(by_alias=True),
        }},
    }
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    request = Request(url.rstrip("/") + "/chat/completions", json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    try:
        with opener.open(request, timeout=timeout) as reply:
            result = json.loads(reply.read(2_000_000))
        candidate = result["choices"][0]["message"]["content"]
    except (URLError, OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Local drafting endpoint did not return a valid completion") from exc
    if not isinstance(candidate, str):
        raise RuntimeError("Local drafting endpoint returned no storyboard text")
    return candidate.rsplit("</think>", 1)[-1].strip()


def draft_storyboard(project_dir: Path, topic: str, *, scenes: int = 4, seconds: int = 30,
                     destination: Path | None = None) -> dict:
    if not topic.strip() or len(topic) > 2000 or not 1 <= scenes <= 20 or not 5 <= seconds <= 600:
        raise ValueError("provide a topic, 1–20 scenes and a duration of 5–600 seconds")
    project, _, facts, lexicon = load_project(project_dir)
    prompt = {
        "topic": topic, "scene_count": scenes, "seconds": seconds, "word_budget": round(seconds * 2.5),
        "facts": [{"id": fact.id, "display": fact.display, "kind": fact.kind}
                  for fact in facts.facts if fact.visibility == "public" and fact.status == "approved"],
        "templates": {name: {"params": schema.model_json_schema(), "cues": cues}
                      for name, (schema, cues) in TEMPLATES.items()},
    }
    messages = [
        {"role": "system", "content": "Return a storyboard only. Use {{fact_id}} for numbers in narration, "
         "match the fact kind to its tense, use every cue in order, and use only synthetic examples. "
         "Avoid comparisons, private data, source URLs and dataset details."},
        {"role": "user", "content": json.dumps(prompt)},
    ]
    target = destination or project_dir / "storyboard.draft.yaml"
    if target.resolve() == (project_dir / "storyboard.yaml").resolve():
        raise ValueError("cannot overwrite the production storyboard")
    for _ in range(3):
        candidate = request_structured(project.providers.llm, messages, Storyboard, timeout=90)
        try:
            storyboard = Storyboard.model_validate_json(candidate)
            _, issues = compile_plan(project, storyboard, facts, lexicon, project_dir)
            reasons = [f"{issue.code}: {issue.where}" for issue in issues if issue.severity == "error"]
            if len(storyboard.scenes) != scenes:
                reasons.append(f"Use exactly {scenes} scenes.")
            if not reasons:
                target.parent.mkdir(parents=True, exist_ok=True)
                document = storyboard.model_dump(mode="json", by_alias=True, exclude_none=True)
                save_yaml(target, document)
                return {"status": "drafted", "storyboard": document, "issues": [i.model_dump() for i in issues]}
        except ValidationError as exc:
            reasons = ["Invalid storyboard field: " + ".".join(map(str, error["loc"])) for error in exc.errors()]
        messages.extend([
            {"role": "assistant", "content": candidate},
            {"role": "user", "content": "Return a corrected storyboard. " + "; ".join(reasons)},
        ])
    raise ValueError("the model did not produce a storyboard that passes validation: " + "; ".join(reasons))
