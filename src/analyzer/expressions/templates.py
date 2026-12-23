"""Semantic checks of string interpolation."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.open_types import is_open
from src.analyzer.symbols import ClassSymbol, FunctionSymbol
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    STRING,
    ClassType,
    FunctionType,
    GenericType,
)
from src.parser.schema import ASTNode, ASTType


def _stringable_signature(method: FunctionSymbol | None) -> FunctionType | None:
    if method is None or method.is_static or not isinstance(method.type, FunctionType):
        return None
    # An instance method may leave `self` implicit; its signature then has no parameters.
    signature = method.type
    return signature if signature.parameter_names in {(), ("self",)} and signature.returns == STRING else None


class StringTemplateAnalyzerMixin(AnalyzerBase):
    def _visit_StringTemplate(self, node: ASTNode) -> ASTNode:
        for child in node.children:
            visited = self._safe_visit(child)
            value_type = self._node_type(visited)
            self._require_known(value_type)
            if value_type in {STRING, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}:
                continue
            class_type = value_type.base if isinstance(value_type, GenericType) else value_type
            if isinstance(class_type, ClassType):
                if child.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                    self._raise_error("string interpolation requires a class identifier", child, code="E0300")
                symbol = self.current_scope.lookup(class_type.name) or self._lookup_symbol_by_codegen_name(
                    class_type.name
                )
                method = self._find_method(symbol, "to_string") if isinstance(symbol, ClassSymbol) else None  # type: ignore[attr-defined]
                signature = _stringable_signature(method)
                if signature is None:
                    self._raise_error(
                        f"class '{class_type.name}' must implement Stringable.to_string() for interpolation",
                        child,
                        code="E0305",
                        help=f"Add 'fn to_string(self) -> string' to class '{class_type.name}'",
                    )
                self._called_methods[id(child)] = method
                self._check_effects(signature.effects, child)  # type: ignore[attr-defined]
                continue
            if is_open(value_type):
                continue  # The empty literal gets the error.
            self._raise_error(f"string interpolation does not support value type {value_type}", child, code="E0300")
        self._record_type(node, STRING)
        return node
