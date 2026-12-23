"""The check of `linear` and `affine` variables, which reads a function once after its types are known."""

from __future__ import annotations

from typing import Any

from src.analyzer.ownership.bodies import BodyWalker
from src.analyzer.ownership.marks import finished_parameter
from src.parser.schema import ASTNode


class OwnershipAnalyzerMixin:
    def _follow_ownership(self: Any, node: ASTNode) -> None:
        """Note that the function around a `linear` or `affine` declaration has to be checked."""
        if not self._function_body_stack:
            self._raise_error(
                f"'{node.metadata['ownership']}' needs a function, and '{node.value.name}' is a variable of the module",
                node,
                code="E0371",
                note="The paths of a module variable go through the whole program, so they cannot be followed",
            )
        body = self._function_body_stack[0]
        self._owning_bodies[id(body)] = body

    def _check_ownership(self: Any) -> None:
        for body in self._owning_bodies.values():
            self.diagnostics.extend(BodyWalker(self).run(body))


__all__ = ["OwnershipAnalyzerMixin", "finished_parameter"]
