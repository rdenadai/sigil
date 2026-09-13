"""Mapping-compatible result returned by semantic analysis."""

from __future__ import annotations

from typing import Any


class AnalysisResult(dict[str, Any]):
    """Analyzed AST plus semantic metadata.

    The AST keys remain at the top level so existing parser/codegen callers
    can continue using ``result["body"]``.
    """

    def __init__(
        self,
        ast: dict[str, Any],
        *,
        node_types: dict[int, Any],
        symbols: dict[str, Any],
        scopes: list[Any],
        diagnostics: list[Any],
    ) -> None:
        super().__init__(ast)
        self["node_types"] = node_types
        self["symbols"] = symbols
        self["scopes"] = scopes
        self["diagnostics"] = diagnostics


__all__ = ["AnalysisResult"]
