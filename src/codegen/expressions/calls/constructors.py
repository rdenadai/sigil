"""The parts of a class instance that its constructor call builds."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import SemanticType


class ConstructorCallsCodegenMixin:
    """Lowers the construction of an object."""

    def _emit_implicit_class_constructor(
        self, class_name: str, symbol: ClassSymbol, substitutions: dict[str, SemanticType]
    ) -> None:
        class_type = self._class_types[class_name]
        constructor = ir.Function(self.module, ir.FunctionType(class_type.as_pointer(), ()), name=f"{class_name}.new")
        state_names = (
            "_builder",
            "_locals",
            "_local_semantic_types",
            "_list_locals",
            "_set_locals",
            "_map_locals",
            "_class_locals",
            "_option_locals",
            "_expression_temporaries",
            "_closure_locals",
            "_loop_targets",
            "_is_constructor",
            "_is_main",
            "_current_class",
            "_current_return_type",
            "_type_substitutions",
        )
        missing = object()
        state = {name: getattr(self, name, missing) for name in state_names}
        self._builder = ir.IRBuilder(constructor.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._option_locals = []
        self._expression_temporaries = []
        self._closure_locals = {}
        self._loop_targets = []
        self._is_constructor = False
        self._is_main = False
        self._current_class = symbol.name
        self._current_return_type = symbol.type
        self._type_substitutions = substitutions
        try:
            instance = self._emit_empty_class_instance(class_name, class_type.as_pointer())
            self._drain_expression_temporaries()  # type: ignore[attr-defined]
            self._builder.ret(instance)
        finally:
            for name, value in state.items():
                if value is missing:
                    delattr(self, name)
                else:
                    setattr(self, name, value)


__all__ = ["ConstructorCallsCodegenMixin"]
