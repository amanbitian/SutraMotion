"""The shared Dual GPU Studio gateway owns every language-model request."""
from __future__ import annotations

import ipaddress
import json
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.models.project import ProviderRef

DEFAULT_URL = "http://127.0.0.1:8090/v1"
# Used until another model is chosen in the studio or set in the environment.
DEFAULT_MODEL = "Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002"
# The gateway address and model chosen in the studio. The web server and the worker both read it per request.
SETTINGS = Path(__file__).resolve().parents[2] / "data" / "llm.json"
# A named model that is not loaded yet is loaded by the gateway before it answers.
LOAD_SECONDS = 300


_video: ContextVar[tuple[str, str] | None] = ContextVar("video", default=None)


@contextmanager
def counting(video: str, task: str = "Script"):
    """Log every model request made inside this block against one video."""
    previous = _video.set((video, task))
    try:
        yield
    finally:
        _video.reset(previous)


def _usage_log() -> Path:
    return SETTINGS.with_name("llm_usage.jsonl")


def _count(result: dict, *, model: str = "", seconds: float = 0.0) -> None:
    current, usage = _video.get(), result.get("usage")
    if not current or not isinstance(usage, dict):
        return
    try:
        line = json.dumps({"video": current[0], "task": current[1], "at": datetime.now(UTC).isoformat(),
                           "model": model, "seconds": round(seconds, 2),
                           "input": int(usage.get("prompt_tokens") or 0),
                           "output": int(usage.get("completion_tokens") or 0)})
        _usage_log().parent.mkdir(parents=True, exist_ok=True)
        with _usage_log().open("a", encoding="utf-8") as log:
            log.write(line + "\n")
    except (OSError, TypeError, ValueError):
        pass  # A missing count must never lose a finished answer.


def request_log() -> list[dict]:
    """Every logged model request, oldest first."""
    try:
        lines = _usage_log().read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return []
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
            entries.append({"video": str(entry["video"]), "task": str(entry.get("task") or "Script"),
                            "at": str(entry.get("at") or ""), "model": str(entry.get("model") or ""),
                            "seconds": float(entry.get("seconds") or 0),
                            "input": int(entry["input"]), "output": int(entry["output"])})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return entries


def tokens() -> dict[str, dict[str, int]]:
    """Requests and tokens so far, by video."""
    totals: dict[str, dict[str, int]] = {}
    for entry in request_log():
        total = totals.setdefault(entry["video"], {"requests": 0, "input": 0, "output": 0})
        total["requests"] += 1
        total["input"] += entry["input"]
        total["output"] += entry["output"]
    return totals


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def saved() -> dict[str, str]:
    try:
        stored = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return {key: stored[key] for key in ("url", "model") if isinstance(stored.get(key), str) and stored[key]}
    except (OSError, ValueError, AttributeError):
        return {}


def save(url: str, model: str) -> None:
    """Remember the studio's choice. An empty value goes back to the environment setting or the default."""
    url, model = url.strip().rstrip("/"), model.strip()
    if url:
        url = check_url(url if url.endswith("/v1") else url + "/v1")
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    partial = SETTINGS.with_suffix(".tmp")
    partial.write_text(json.dumps({"url": url, "model": model}), encoding="utf-8")
    partial.replace(SETTINGS)


def endpoint() -> str:
    return check_url(saved().get("url") or os.environ.get("SUTRAMOTION_DUAL_GPU_URL", DEFAULT_URL))


def check_url(url: str) -> str:
    url = url.strip().rstrip("/")
    parsed = urlsplit(url)
    host = parsed.hostname
    try:
        local = host == "localhost" or bool(host and ipaddress.ip_address(host).is_loopback)
        port = parsed.port
    except ValueError:
        local, port = False, None
    if (parsed.scheme not in {"http", "https"} or not local or port is None or parsed.path != "/v1"
            or parsed.username is not None or parsed.query or parsed.fragment):
        raise ValueError("Use the address of Dual GPU Studio on this computer, such as " + DEFAULT_URL)
    return url


def provider(selection: ProviderRef | None = None, *, model_env: str = "SUTRAMOTION_LLM_MODEL") -> ProviderRef:
    # A project's model, then a model set for this one job, then the studio's choice, the general setting, the default.
    special = os.environ.get(model_env) if model_env != "SUTRAMOTION_LLM_MODEL" else None
    model = ((selection.model if selection else None) or special or saved().get("model")
             or os.environ.get("SUTRAMOTION_LLM_MODEL") or DEFAULT_MODEL)
    return ProviderRef(name="dual_gpu", base_url=endpoint(), model=model)


def _reason(error: HTTPError) -> str:
    """The gateway's own explanation, for example how much GPU memory is short."""
    try:
        body = json.loads(error.read(4000))
        detail = body.get("error") or body.get("detail") or body.get("message")
        if isinstance(detail, dict):
            detail = detail.get("message")
        return " " + " ".join(str(detail).split())[:300] if detail else ""
    except (OSError, ValueError, AttributeError, KeyError):
        return ""


def _request(path: str, timeout: float, *, payload: dict | None = None, role: str = "studio",
             url: str | None = None, method: str | None = None) -> dict:
    headers = {"X-DGPU-Project": "SutraMotion", "X-DGPU-Agent-Role": role, "X-DGPU-No-History": "true",
               "Accept": "application/json"}
    if method == "DELETE":
        # Dual GPU Studio reads a lease token from this header when releasing; DELETE carries no body.
        token = (payload or {}).get("token")
        if token:
            headers["X-Lease-Token"] = str(token)
        payload = None
    lane = os.environ.get("SUTRAMOTION_DUAL_GPU_LANE")
    if lane and payload is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", lane):
            raise ValueError("SUTRAMOTION_DUAL_GPU_LANE must be a Dual GPU Studio lane key")
        headers["X-DGPU-Target"] = lane
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    base = url or endpoint()
    if path.startswith("/api/"):
        base = base.removesuffix("/v1")
    request = Request(base + path, data, headers, method=method)
    checkpoint()
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=timeout) as response:
            raw = response.read(4_000_001)
    except HTTPError as exc:
        if exc.code in {409, 429, 503}:
            raise RuntimeError(f"Dual GPU Studio cannot serve the model right now (HTTP {exc.code}). Check model placement and available VRAM.{_reason(exc)}") from exc
        reason = _reason(exc)
        raise RuntimeError(f"Dual GPU Studio rejected the {role} request (HTTP {exc.code})."
                           + (reason or " Check the model and gateway configuration.")) from exc
    except (URLError, OSError) as exc:
        raise RuntimeError("Dual GPU Studio is unavailable or timed out. Start its gateway and check the model.") from exc
    checkpoint()
    try:
        if len(raw) > 4_000_000:
            raise ValueError("response size")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise TypeError("response shape")
        return result
    except (TypeError, ValueError) as exc:
        raise RuntimeError("Dual GPU Studio returned an invalid JSON response") from exc


def _confirm_gateway(role: str) -> None:
    health = _request("/api/health", 5, role=role)
    identity = health.get("network")
    if health.get("service") != "dual-gpu-studio" or not isinstance(identity, dict) or "bind_host" not in identity:
        raise RuntimeError("The configured endpoint is not the Dual GPU Studio gateway")


def status() -> dict:
    """What the studio screen shows: whether the gateway answers, its chat models and the saved choice."""
    choice = saved()
    result = {"url": choice.get("url") or os.environ.get("SUTRAMOTION_DUAL_GPU_URL", DEFAULT_URL),
              "model": choice.get("model") or os.environ.get("SUTRAMOTION_LLM_MODEL") or DEFAULT_MODEL,
              "connected": False, "models": [], "error": ""}
    try:
        _confirm_gateway("studio")
        listing = [item for item in _request("/models", 10).get("data", [])
                   if isinstance(item, dict) and isinstance(item.get("id"), str)]
    except (RuntimeError, ValueError) as exc:
        result["error"] = str(exc)
        return result
    # Catalog entries say whether they are loaded. Without on-demand loading only the running lanes are listed.
    catalog = [item for item in listing if "loaded" in item]
    models = {item["id"]: bool(item.get("loaded", True)) for item in catalog or listing
              if "whisper" not in item["id"].lower()}
    result.update(connected=True, models=[{"id": name, "loaded": loaded} for name, loaded in models.items()])
    return result


def completion(payload: dict, *, timeout: int, role: str, include_load_grace: bool = True) -> dict:
    requested_at = monotonic()
    _confirm_gateway(role)
    started = monotonic()
    remaining = timeout + LOAD_SECONDS if include_load_grace else max(.05, timeout - (started - requested_at))
    result = _request("/chat/completions", remaining, payload=payload, role=role)
    _count(result, model=str(payload.get("model") or ""), seconds=monotonic() - started)
    return result
