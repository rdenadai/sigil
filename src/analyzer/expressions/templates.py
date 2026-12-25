"""Semantic checks of string interpolation."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.expressions.text import base_type, stringable_signature
from src.analyzer.open_types import is_open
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
)
from src.parser.schema import ASTNode, ASTType


class StringTemplateAnalyzerMixin(AnalyzerBase):
    def _visit_StringTemplate(self, node: ASTNode) -> ASTNode:
        for child in node.children:
            visited = self._safe_visit(child)
            value_type = self._node_type(visited)
            self._require_known(value_type)
            if value_type in {STRING, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}:
                continue
            if is_open(value_type):
                continue  # The empty literal gets the error.
            method = self._text_method(value_type)  # type: ignore[attr-defined]
            signature = stringable_signature(method)
            if signature is not None and isinstance(base_type(value_type), ClassType):
                if child.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                    self._called_methods[id(child)] = method
                    self._check_effects(signature.effects, child)  # type: ignore[attr-defined]
                    continue
                if self._render_effectful_text(child, value_type):  # type: ignore[attr-defined]
                    continue
            if not self._depends_on_type_parameter(value_type):  # type: ignore[attr-defined]
                self._require_text(  # type: ignore[attr-defined]
                    value_type, child, f"string interpolation does not support value type {value_type}", "E0300", child
                )
            self._wrap_text(child, value_type)  # type: ignore[attr-defined]
        self._record_type(node, STRING)
        return node
