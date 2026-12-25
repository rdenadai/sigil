"""The calls of `T.from_json(value)`, `T.from_row(row)` and `value.to_json()` for a type that is no class: each has a function."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.json_methods import json_function
from src.analyzer.types import JSON, FunctionType, SemanticType
from src.parser.schema import ASTNode


class JsonCodegenMixin:
    def _emit_to_json(self: Any, node: ASTNode, value: ir.Value, kind: SemanticType) -> ir.Value:
        function = self._json_function(kind, "to_json", FunctionType("to_json", (kind,), JSON))
        result = self._builder.call(function, (self._null_environment(), value), name="to_json")
        return self._mark_owned_typeops_result(node, result)

    def _emit_from_json(self: Any, node: ASTNode, call: ASTNode, kind: SemanticType) -> ir.Value:
        signature = self._substitute_type(call.metadata["specialized_signature"], self._type_substitutions)
        function = self._json_function(kind, str(call.value), signature)
        arguments, temporaries = self._emit_call_arguments(
            call.children,
            call.metadata.get("bound_arguments"),
            call.metadata.get("bound_argument_names"),
            call.metadata.get("bound_argument_defaults"),
            argument_types=call.metadata.get("bound_argument_types"),
            source_indices=call.metadata.get("bound_argument_source_indices"),
        )
        result = self._builder.call(function, (self._null_environment(), *arguments), name=str(call.value))
        self._release_call_temporaries(temporaries)
        return self._mark_owned_typeops_result(node, result)

    def _json_function(self: Any, kind: SemanticType, method: str, signature: FunctionType) -> ir.Function:
        target = json_function(kind, method)
        assert target is not None
        name = self._specialized_function_name(*target) if target[1] else target[0]
        function = self.module.globals.get(name)
        if function is None:
            function = ir.Function(self.module, self._callable_function_type(signature), name=name)
        return function


__all__ = ["JsonCodegenMixin"]
