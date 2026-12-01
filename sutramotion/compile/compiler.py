from __future__ import annotations
import json
from pathlib import Path
from sutramotion.models.plan import Issue
from .loader import load_project
from .planner import compile_plan


def compile_project(project_dir: Path, *, draft: bool = False) -> tuple[dict[str, object], list[Issue]]:
    project, storyboard, facts, lexicon = load_project(project_dir)
    return compile_plan(project, storyboard, facts, lexicon, project_dir.resolve(), draft=draft)


def write_report(project_dir: Path, plan: dict[str, object], issues: list[Issue]) -> None:
    target = project_dir / "build/compiled"
    target.mkdir(parents=True, exist_ok=True)
    (target / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = ["# Claims report", "", f"Build class: **{plan['build_class']}**", f"Fact snapshot: `{plan['fact_snapshot']}`", "", "## Issues"]
    lines.extend(f"- **{issue.code}** {issue.message} (`{issue.where}`)" for issue in issues)
    if not issues: lines.append("- None")
    (target / "claims_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
