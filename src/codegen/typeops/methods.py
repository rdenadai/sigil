"""Which values reach a method that a class declares when the runtime shows, compares or hashes them."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.core_methods import core_methods
from src.analyzer.expressions.text import base_type, text_parts
from src.analyzer.types import ClassType, JunctionType, ProtocolType, SemanticType


class MethodTypeOpsCodegenMixin:
    """Find the user methods behind an operation of the runtime."""

    def _program_calls(self: Any, method: str) -> bool:
        """Report whether a class of the program declares a core method, in any module."""
        known = self._analysis.get("core_methods")
        if known is None:
            known = self._analysis["core_methods"] = core_methods(self._analysis["symbols"].values())
        return method in known

    def _calls_method(self: Any, kind: SemanticType, method: str, seen: set[SemanticType] | None = None) -> bool:
        """Report whether an operation on a value runs a core method of a class.

        Such a method can drop the value from the variable that holds it, so the operation keeps a reference.
        """
        if not self._program_calls(method):
            return False
        base = base_type(kind)
        if isinstance(base, ProtocolType):
            return True
        if isinstance(base, ClassType):
            if base.name == "PipelineError":
                return False
            layout, candidates = self._class_layout_candidates(kind)
            return any(
                symbol is not None and method in core_methods((symbol,))
                for symbol in map(self._layout_symbol, (layout, *candidates))
            )
        seen = set() if seen is None else seen
        if kind in seen:
            return False
        seen.add(kind)
        # A record and an enum cannot hold an object.
        parts = kind.members if isinstance(kind, JunctionType) else text_parts(kind) or ()
        return any(self._calls_method(part, method, seen) for part in parts)

    def _layout_symbol(self: Any, layout: str) -> Any:
        return self._class_symbol_by_name(layout.split(".", 1)[0])

    def _hold_value(self: Any, builder: ir.IRBuilder, kind: SemanticType, address: ir.Value, *, release: bool) -> None:
        callback = self._emit_type_ops_callbacks(kind)[2 if release else 1]
        builder.call(callback, (builder.bitcast(address, ir.IntType(8).as_pointer()),))
