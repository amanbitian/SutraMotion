"""Borrow a Dual GPU Studio lane for local voice and face models, then give it back.

The chat model on that lane is unloaded (Dual GPU Studio lets running requests finish first), the lane is
leased so nothing loads there meanwhile, and afterwards the same model is loaded again. Inside ``keep()``
(one worker job) the lane is borrowed once and returned when the job ends, so a film with many scenes
does not reload the chat model between them.
"""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event, Thread

from sutramotion.gpu import gateway, model_contract

HOLDER = "sutramotion-presenter"
TTL = 180.0
_held: dict[str, dict] = {}
_job: ContextVar[bool] = ContextVar("presenter_job", default=False)


def _status() -> dict:
    return gateway._request("/api/status", 10, role="presenter")


def _serving(lane: str) -> tuple[str | None, int | None, str | None]:
    """Capture the running model and its original deployment selector before unloading."""
    status = _status()
    for server in status.get("servers") or []:
        if lane in (server.get("lane_keys") or []) and server.get("alive"):
            model = server.get("model")
            profile = status.get("profile") or {}
            entries = profile.get("models") or ([profile["model"]] if isinstance(profile.get("model"), dict) else [])
            source = next((item["model"] for item in entries if isinstance(item, dict)
                           and item.get("lane") == lane and isinstance(item.get("model"), str) and item["model"]), model)
            return model, server.get("context_window"), source
    return None, None, None


def _renew(lane: str) -> None:
    held = _held[lane]
    while not held["stop"].wait(TTL / 3):
        try:
            gateway._request(f"/api/leases/{held['lease']}/renew", 10, role="presenter",
                             payload={"token": held["token"], "ttl_s": TTL})
        except RuntimeError as exc:  # The next admission check reports a lost lease.
            print(f"[presenter] could not renew the {lane} lease: {exc}", file=sys.stderr, flush=True)


def _borrow(lane: str) -> None:
    model, context, source = _serving(lane)
    if model:
        # Conditional on that model still serving the lane; waits for running requests to finish.
        gateway._request("/api/unload", 300, role="presenter", payload={"lane": lane, "model": model})
    try:
        lease = gateway._request("/api/leases", 10, role="presenter", payload={
            "holder": HOLDER, "lanes": [lane], "kind": "presenter", "ttl_s": TTL, "pid": os.getpid()})
    except RuntimeError:
        _restore(lane, model, context, source)
        raise
    stop = Event()
    _held[lane] = {"lease": lease["id"], "token": lease["token"], "model": model, "context": context, "source": source,
                   "stop": stop}
    _held[lane]["thread"] = Thread(target=_renew, args=(lane,), daemon=True)
    _held[lane]["thread"].start()


def _restore(lane: str, model: str | None, context: int | None, source: str | None) -> None:
    if not model:
        return
    try:
        # Through the contract, so the model comes back in coding-agent mode (reasoning budget -1), not the
        # studio's default of budget 0, which makes it reject every chat request.
        model_contract.deploy(model, lane, context or model_contract.MIN_CONTEXT, source=source or model)
    except RuntimeError as exc:
        # Not fatal: the video is done. Dual GPU Studio can load it again on the next chat request.
        print(f"[presenter] could not reload {model} on {lane}: {exc}", file=sys.stderr, flush=True)


def _give_back(lane: str) -> None:
    held = _held.pop(lane, None)
    if not held:
        return
    held["stop"].set()
    held["thread"].join(timeout=5)
    try:
        gateway._request(f"/api/leases/{held['lease']}", 10, role="presenter", method="DELETE",
                         payload={"token": held["token"]})
    except RuntimeError as exc:
        print(f"[presenter] could not release the {lane} lease: {exc}", file=sys.stderr, flush=True)
    _restore(lane, held["model"], held["context"], held["source"])


def holds(lane: str) -> bool:
    return lane in _held


@contextmanager
def borrowed(lane: str):
    """Hold ``lane`` for the duration; inside ``keep()`` it is kept until the job ends."""
    if lane in _held:
        yield
        return
    _borrow(lane)
    try:
        yield
    finally:
        if not _job.get():
            _give_back(lane)


@contextmanager
def keep():
    """One worker job: lanes borrowed inside are returned once, when it ends."""
    token = _job.set(True)
    try:
        yield
    finally:
        _job.reset(token)
        for lane in list(_held):
            _give_back(lane)
