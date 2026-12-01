from __future__ import annotations
from pathlib import Path
from typing import Callable, Any
from sutramotion.engine.cache import Cache
from sutramotion.engine.dag import DAG
from sutramotion.engine.journal import append


def execute(dag: DAG, cache: Cache, work_root: Path, *, journal: Path | None = None, cancel: Callable[[], bool] | None = None) -> dict[str, str]:
    """Run CPU nodes in dependency order; skip verified cache hits and failed dependents."""
    keys=dag.keys(); states:dict[str,str]={}; outputs:dict[str,str]={}
    for name in dag.order:
        if cancel and cancel():
            states[name]="cancelled";continue
        node=dag.nodes[name]
        if any(states.get(dep) not in {"done","cached"} for dep in node.deps):
            states[name]="skipped";continue
        key=keys[name]
        if cache.valid(name,key):
            states[name]="cached";outputs[name]=str(cache.entry(name,key))
            if journal:append(journal,"node.cached",{"node":name,"key":key})
            continue
        if node.run is None:
            states[name]="failed"
            if journal:append(journal,"node.failed",{"node":name,"reason":"no runner registered"})
            continue
        if journal:append(journal,"node.started",{"node":name,"key":key})
        work=work_root/name
        work.mkdir(parents=True,exist_ok=True)
        upstream={dep:outputs[dep] for dep in node.deps}
        try:
            result=node.run(upstream)
            produced=Path(result["work_dir"])
            entry=cache.commit(name,key,produced,result["outputs"],inputs=node.inputs,extra=result.get("meta"))
            outputs[name]=str(entry);states[name]="done"
            if journal:append(journal,"node.finished",{"node":name,"key":key})
        except Exception as exc:
            states[name]="failed"
            if journal:append(journal,"node.failed",{"node":name,"error":str(exc)[-2000:]})
    return states
