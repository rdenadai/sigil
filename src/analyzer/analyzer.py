"""Public semantic analyzer facade."""

from __future__ import annotations

from typing import Any

from src.analyzer.base import AnalyzerBase
from src.analyzer.collections import CollectionAnalyzerMixin
from src.analyzer.patterns import PatternAnalyzerMixin
from src.analyzer.expressions import ExpressionAnalyzerMixin
from src.analyzer.statements import StatementAnalyzerMixin
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ModuleSymbol
from src.analyzer.types import (
    CALLABLE,
    INT32,
    NONE,
    ClassType,
    FunctionType,
)
from src.parser.schema import ASTType


class SemanticAnalyzer(
    CollectionAnalyzerMixin,
    PatternAnalyzerMixin,
    ExpressionAnalyzerMixin,
    StatementAnalyzerMixin,
    AnalyzerBase,
):
    """Analyze a parsed AST and return a mapping-compatible result."""

    def __init__(self, ast: dict[str, Any]):
        super().__init__(ast)

    def _register_builtins(self) -> None:
        self.current_scope.define(
            "print",
            FunctionSymbol("print", FunctionType("print", parameters=(CALLABLE,), returns=NONE)),
        )
        self.current_scope.define(
            "Ok",
            FunctionSymbol("Ok", FunctionType("Ok", parameters=(CALLABLE,), returns=CALLABLE)),
        )
        self.current_scope.define(
            "Err",
            FunctionSymbol("Err", FunctionType("Err", parameters=(CALLABLE,), returns=CALLABLE)),
        )
        for module_name in ("stdlib.math", "math", "app.math"):
            module = ModuleSymbol(module_name, CALLABLE)
            module.members["sqrt"] = FunctionSymbol(
                "sqrt", FunctionType("sqrt", parameters=(CALLABLE,), returns=CALLABLE)
            )
            module.members["pow"] = FunctionSymbol(
                "pow", FunctionType("pow", parameters=(CALLABLE, CALLABLE), returns=CALLABLE)
            )
            self.modules[module_name] = module

    def _predeclare_functions(self) -> None:
        """Register top-level function signatures before analysis."""
        for node in self._ast.get("body", []):
            if node.type not in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}:
                continue
            name = node.value.name
            if self.current_scope.contains_local(name):
                self._raise_error(f"Function '{name}' already declared", node)
            type_parameters = self._type_parameter_names(node.value.type_parameters, node)
            self._push_type_parameters(type_parameters)
            params = tuple(
                self._type_from_ast(param.declared_type)
                if param.declared_type is not None
                else self._annotation_type(param.value, param.type_name)
                for param in node.value.params
            )
            returns = (
                self._type_from_ast(node.value.return_type_node)
                if node.value.return_type_node is not None
                else self._annotation_type(node.value.return_type, node.value.return_type_name)
            )
            self._pop_type_parameters()
            if node.type == ASTType.MAIN_DECLARATION:
                returns = INT32
            self.current_scope.define(
                name,
                FunctionSymbol(
                    name,
                    FunctionType(
                        name,
                        params,
                        returns,
                        tuple(param.name for param in node.value.params),
                        tuple(param.default for param in node.value.params),
                    ),
                    node,
                    type_parameters=type_parameters,
                ),
            )

    def _predeclare_classes(self) -> None:
        for node in self._ast.get("body", []):
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            if self.current_scope.contains_local(node.value):
                self._raise_error(f"Class '{node.value}' already declared", node)
            type_parameters = self._type_parameter_names(node.metadata.get("type_parameters", ()), node)
            bases = tuple(node.metadata.get("bases", ()))
            self.current_scope.define(
                node.value,
                ClassSymbol(node.value, ClassType(node.value, bases), bases=bases, type_parameters=type_parameters),
            )
        self._validate_class_mro()

    def _validate_class_mro(self) -> None:
        classes = {
            name: symbol for name, symbol in self.current_scope.symbols.items() if isinstance(symbol, ClassSymbol)
        }
        nodes = {node.value: node for node in self._ast.get("body", []) if node.type == ASTType.CLASS_DECLARATION}
        resolving: set[str] = set()

        def linearize(name: str) -> tuple[str, ...]:
            symbol = classes[name]
            if symbol.mro:
                return symbol.mro
            if name in resolving:
                self._raise_error(f"Inheritance cycle involving '{name}'", nodes[name])
            resolving.add(name)
            parent_mros: list[list[str]] = []
            for base in symbol.bases:
                if base not in classes:
                    self._raise_error(f"Unknown base class '{base}'", nodes[name])
                parent_mros.append(list(linearize(base)))
            parent_mros.append(list(symbol.bases))
            result = [name]
            while any(parent_mros):
                candidate = next(
                    (
                        item
                        for sequence in parent_mros
                        if sequence
                        for item in [sequence[0]]
                        if all(item not in other[1:] for other in parent_mros)
                    ),
                    None,
                )
                if candidate is None:
                    self._raise_error(f"Inconsistent method resolution order for '{name}'", nodes[name])
                result.append(candidate)
                for sequence in parent_mros:
                    if sequence and sequence[0] == candidate:
                        sequence.pop(0)
            resolving.remove(name)
            symbol.mro = tuple(result)
            return symbol.mro

        for name in classes:
            linearize(name)

    def analyze(self):
        self._register_builtins()
        self._predeclare_classes()
        self._predeclare_functions()
        return super().analyze()


__all__ = ["SemanticAnalyzer"]
