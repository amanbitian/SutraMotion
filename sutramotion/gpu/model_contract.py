"""The chat model SutraMotion needs, and the check that Dual GPU Studio is really serving it that way.

Dual GPU Studio rejects every chat request unless the loaded model runs in coding-agent mode (reasoning
auto, budget -1). A model reloaded without saying so comes back with budget 0 and reasoning off, so every
film then fails at the script step. This module declares what is needed, compares it with what is loaded,
loads it properly when it is not, and proves it with a one-word chat request.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from sutramotion.gpu import gateway

MIN_CONTEXT = 32768
REASONING_BUDGET = -1
WORKLOAD = "coding_agent"
DEFAULT_LANE = "r9700"
LOAD_SECONDS = 900      # a large model takes minutes to load
LANE_WAIT_SECONDS = 600  # how long to wait for a presenter lease to release the lane
POLL_SECONDS = 3.0
_verified: set[tuple] = set()  # (model, lane, context) combinations already proven by a probe


@dataclass(frozen=True)
class Contract:
    model: str                 # the name the studio is asked for and reports
    source: str                # catalog id or file path Dual GPU Studio can load
    lane: str
    context_window: int = MIN_CONTEXT
    reasoning_budget: int = REASONING_BUDGET
    workload_kind: str = WORKLOAD


@dataclass
class Report:
    contract: Contract
    loaded: dict | None = None
    mismatches: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.mismatches


def _status() -> dict:
    return gateway._request("/api/status", 10, role="studio")


def _servers(status: dict) -> list[dict]:
    return [server for server in status.get("servers") or [] if isinstance(server, dict) and server.get("alive")]


def _catalog() -> tuple[list[dict], list[dict]]:
    try:
        catalog = gateway._request("/api/bootstrap", 20, role="studio").get("catalog") or {}
    except RuntimeError:
        return [], []
    return catalog.get("models") or [], catalog.get("lanes") or []


def _source(model: str, models: list[dict]) -> str:
    for entry in models:
        if model in {entry.get("id"), entry.get("name")}:
            return entry.get("id") or entry.get("path") or model
    return model


def _find(model: str, servers: list[dict]) -> dict | None:
    return next((server for server in servers if server.get("model") == model), None)


def contract(status: dict | None = None) -> Contract:
    """The declared contract: the model chosen in the studio (data/llm.json), where it lives, and how it runs."""
    model = gateway.provider().model
    models, lanes = _catalog()
    status = status if status is not None else _status()
    servers = _servers(status)
    loaded = _find(model, servers)
    lane = os.environ.get("SUTRAMOTION_DUAL_GPU_LANE") or ((loaded or {}).get("lane_keys") or [None])[0] \
        or next((item.get("key") for item in lanes if item.get("auto_use", True) and item.get("key")), DEFAULT_LANE)
    # A bigger window that is already configured is kept, never shrunk.
    context = max(MIN_CONTEXT, int((loaded or {}).get("context_window") or 0))
    return Contract(model=model, source=_source(model, models), lane=lane, context_window=context)


def inspect(status: dict | None = None, wanted: Contract | None = None) -> Report:
    """What is loaded against the contract, with each difference in plain words."""
    status = status if status is not None else _status()
    wanted = wanted or contract(status)
    server = _find(wanted.model, _servers(status))
    if server is None:
        others = ", ".join(sorted({str(item.get("model")) for item in _servers(status)})) or "nothing"
        return Report(wanted, None, [f"{wanted.model} is not loaded (loaded: {others})"])
    problems = []
    if wanted.lane not in (server.get("lane_keys") or [wanted.lane]):
        problems.append(f"it is on {', '.join(server['lane_keys'])}, not {wanted.lane}")
    if int(server.get("context_window") or 0) < MIN_CONTEXT:
        problems.append(f"its context window is {server.get('context_window')}, below {MIN_CONTEXT}")
    # An older studio that does not report these is not blamed for them.
    if "reasoning_budget" in server and server["reasoning_budget"] != wanted.reasoning_budget:
        problems.append(f"its reasoning budget is {server['reasoning_budget']}, not {wanted.reasoning_budget}")
    if server.get("reasoning_mode") == "off":
        problems.append("its reasoning mode is off")
    return Report(wanted, server, problems)


def _holder(lane: str) -> str | None:
    """Who other than the model itself holds the lane, such as a voice or face model lease."""
    try:
        held = (gateway._request("/api/leases", 10, role="studio").get("lane_holders") or {}).get(lane)
    except RuntimeError:
        return None
    if not isinstance(held, dict) or str(held.get("lease_id") or "").startswith("inference:"):
        return None
    return str(held.get("holder") or "another job")


def _wait_for_lane(lane: str) -> None:
    deadline = time.monotonic() + LANE_WAIT_SECONDS
    while (who := _holder(lane)):
        if time.monotonic() > deadline:
            raise RuntimeError(f"The {lane} GPU lane is still in use by {who}, so the language model cannot be loaded. "
                               "Try again when that job has finished.")
        time.sleep(POLL_SECONDS)


def deploy(model: str, lane: str, context_window: int, source: str | None = None) -> None:
    """Load ``model`` on ``lane`` in coding-agent mode. This stops whatever else the studio had loaded."""
    gateway._request("/api/deploy", LOAD_SECONDS, role="studio", payload={
        "mode": "single_gpu", "workload_kind": WORKLOAD,
        "model": {"model": source or _source(model, _catalog()[0]), "lane": lane,
                  "context_window": max(MIN_CONTEXT, int(context_window or 0)), "reasoning_budget": REASONING_BUDGET}})


def _probe(wanted: Contract) -> None:
    try:
        gateway.completion({"model": wanted.model, "max_tokens": 8, "temperature": 0,
                            "messages": [{"role": "user", "content": "Reply with the word OK."}],
                            "chat_template_kwargs": {"enable_thinking": False}}, timeout=120, role="writer")
    except RuntimeError as exc:
        raise RuntimeError(f"The language model {wanted.model} is loaded but Dual GPU Studio rejects chat requests "
                           f"to it. Reload it in Coding agent mode (reasoning auto, budget -1). {exc}") from exc


def ensure_loaded() -> Report:
    """Make sure the contract holds before any writing starts. Never reloads a model that already satisfies it."""
    report = inspect()
    wanted = report.contract
    if report.ok:
        key = (wanted.model, wanted.lane, int(report.loaded.get("context_window") or 0), report.loaded.get("pid"))
        if key not in _verified:  # Proved once per loaded process; a reload changes the pid.
            _probe(wanted)
            _verified.add(key)
        return report
    _wait_for_lane(wanted.lane)
    deploy(wanted.model, wanted.lane, wanted.context_window, wanted.source)
    deadline = time.monotonic() + LOAD_SECONDS
    while True:
        report = inspect(wanted=wanted)
        if report.ok:
            break
        if time.monotonic() > deadline:
            raise RuntimeError(f"Loading {wanted.model} did not finish correctly: " + "; ".join(report.mismatches) + ".")
        time.sleep(POLL_SECONDS)
    _probe(wanted)
    _verified.add((wanted.model, wanted.lane, int(report.loaded.get("context_window") or 0), report.loaded.get("pid")))
    return report
