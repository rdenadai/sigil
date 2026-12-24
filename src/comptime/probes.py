"""Code generation for a slice: each expression gets a function of its own, so one can fail without the others."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import module_initializer_name
from src.codegen import CodeGenerator
from src.comptime.evaluate import probe_function
from src.comptime.instrument import LAYOUT
from src.comptime.shapes import describe
from src.comptime.slices import PROBE

_INT32 = ir.IntType(32)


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
            symbol = self._analysis["symbols"][f"{PROBE}{index}"]
            description = describe(symbol.type, self._analysis["module_record_symbols"])
            for key, kind in description.structs.items() if description else ():
                self._emit_layout(LAYOUT + key, self._llvm_type(kind))

    def _emit_layout(self, name: str, layout: ir.Type) -> None:
        """Tell the reader of a value the size of a struct and the place of each part."""
        if name in self.module.globals:
            return
        start = ir.Constant(layout.as_pointer(), None)
        places = [start.gep([ir.Constant(_INT32, 1)])]
        places += [start.gep([ir.Constant(_INT32, 0), ir.Constant(_INT32, index)]) for index in range(len(layout))]
        values = [place.ptrtoint(ir.IntType(64)) for place in places]
        table = ir.GlobalVariable(self.module, ir.ArrayType(ir.IntType(64), len(values)), name=name)
        table.global_constant = True
        table.initializer = ir.Constant(table.value_type, values)
