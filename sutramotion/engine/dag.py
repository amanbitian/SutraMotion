from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable, Any
from sutramotion.engine.hashing import stable_hash


@dataclass(frozen=True)
class Node:
    name: str
    inputs: dict[str, Any]
    deps: tuple[str, ...] = ()
    run: Callable[[dict[str, Any]], dict[str, Any]] | None = field(default=None, compare=False)

    def key(self, upstream: dict[str, str]) -> str:
        return stable_hash({"node": self.name, "inputs": self.inputs, "upstream": {d: upstream[d] for d in self.deps}})


class DAG:
    def __init__(self, nodes: list[Node]) -> None:
        self.nodes={node.name:node for node in nodes}
        if len(self.nodes)!=len(nodes): raise ValueError("node names must be unique")
        for node in nodes:
            missing=set(node.deps)-self.nodes.keys()
            if missing: raise ValueError(f"{node.name} has missing dependencies: {sorted(missing)}")
        self.order=self._topological()

    def _topological(self) -> list[str]:
        done:set[str]=set(); active:set[str]=set(); result:list[str]=[]
        def visit(name:str)->None:
            if name in active: raise ValueError("DAG contains a cycle")
            if name in done:return
            active.add(name)
            for dep in self.nodes[name].deps: visit(dep)
            active.remove(name);done.add(name);result.append(name)
        for name in self.nodes:visit(name)
        return result

    def keys(self) -> dict[str,str]:
        result={}
        for name in self.order: result[name]=self.nodes[name].key(result)
        return result
