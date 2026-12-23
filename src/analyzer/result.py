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
        typed_nodes: dict[int, Any] | None = None,
    ) -> None:
        super().__init__(ast)
        self["node_types"] = node_types
        self["symbols"] = symbols
        self["scopes"] = scopes
        self["diagnostics"] = diagnostics
        # Holds every typed node while the result lives, since node_types is keyed by id(). Not a key: AST walks
        # over the mapping would visit these temporaries.
        self.typed_nodes = {} if typed_nodes is None else typed_nodes
        # Generic functions declared in a body, by id(), with their decorators.
        self.local_generic_functions: dict[int, Any] = {}
        # Whether a function declared in a body has a default, which can name the locals around it.
        self.has_local_defaults = False


__all__ = ["AnalysisResult"]
