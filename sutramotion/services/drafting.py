from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from sutramotion.compile.loader import load_project, save_yaml
from sutramotion.compile.planner import TEMPLATES, compile_plan
from sutramotion.gpu.gateway import completion
from sutramotion.gpu.gateway import provider as gateway_provider
from sutramotion.models.storyboard import Storyboard


def request_structured(provider, messages: list[dict], schema: type, *, timeout: int = 180, max_tokens: int | None = None,
                       schema_document: dict | None = None, role: str = "writer", include_load_grace: bool = True,
                       metrics: dict | None = None) -> str:
    model = gateway_provider(provider).model
    body = {
        "model": model, "messages": messages, "temperature": 0.4,
        "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {"type": "json_schema", "json_schema": {
            "name": schema.__name__.lower(), "strict": True,
            "schema": schema_document or schema.model_json_schema(by_alias=True),
        }},
    }
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    result = completion(body, timeout=timeout, role=role, **({} if include_load_grace else {"include_load_grace": False}))
    usage = result.get("usage")
    if metrics is not None and isinstance(usage, dict):
        metrics.update({key: usage[key] for key in ("prompt_tokens", "completion_tokens")
                        if isinstance(usage.get(key), int) and usage[key] >= 0})
    try:
        candidate = result["choices"][0]["message"]["content"]
        if not isinstance(candidate, str):
            raise TypeError("completion is not text")
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Dual GPU Studio did not return text") from exc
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
