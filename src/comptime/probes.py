"""Code generation for a slice: each expression gets a function of its own, so one can fail without the others."""

from __future__ import annotations

from typing import Any

from src.analyzer.symbols import module_initializer_name
from src.codegen import CodeGenerator
from src.comptime.evaluate import probe_function
from src.comptime.slices import PROBE


class ProbeGenerator(CodeGenerator):
    def _emit_module_initializer(self) -> None:
        body = self._ast.get("body", [])
        names = [str(getattr(node.value, "name", "")) for node in body]
        others = [node for node, name in zip(body, names, strict=True) if not name.startswith(PROBE)]
        self._emit_initializer_function(module_initializer_name(str(self._module_name)), others)
        # A local constant of expression `n` has the name `$comptime.n.name`.
        probes: dict[str, list[Any]] = {}
        for node, name in zip(body, names, strict=True):
            if name.startswith(PROBE):
                probes.setdefault(name.removeprefix(PROBE).split(".")[0], []).append(node)
        for index, statements in probes.items():
            self._emit_initializer_function(probe_function(index), statements)
