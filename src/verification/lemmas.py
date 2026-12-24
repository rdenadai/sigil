"""Calls of lemmas. No code of such a call runs, so none of its checks can stop the program.

So a call gives the `ensures` only when the lemma has a complete proof, and only where its `requires` holds and its
arguments can be computed. A function in the arguments needs a complete proof too, because what its contract says is
not checked there either.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.contracts.names import is_again, is_made
from src.parser.schema import ASTNode
from src.verification.program import NotModelled, Program, Source


class _NoFact(Exception):
    """The call of a lemma rests on something without a complete proof."""


def is_lemma_call(declaration: ASTNode) -> bool:
    """Whether the call of a function is one that the source has of a lemma, not one in the code made for it."""
    function = declaration.value
    return function.is_lemma and (not is_made(function.name) or is_again(function.name))


class LemmasMixin:
    program: Program
    path: str
    proven: frozenset[Source]
    rests: set[Source]
    uses: set[Source]
    _lemma_call: ASTNode | None
    _unrun: bool
    _site: ASTNode | None

    def _rest_on(self, source: Source) -> None:
        self.rests.add(source)
        if source not in self.proven:
            raise _NoFact
        self.uses.add(source)

    def _call_lemma(self: Any, node: ASTNode, declaration: ASTNode) -> None:
        source = self.program.source_of(declaration)
        if not self.program.verifies(declaration):
            raise NotModelled(f"the lemma '{source[1]}' of another package", node)
        self.rests.add(source)
        frame = getattr(self, "frame", None)
        before = self.cells, self._site, self._trusting, list(self._open)
        path, outer, unrun = self.path, self._lemma_call, self._unrun
        self._lemma_call, self._unrun = node, True
        try:
            self._call(node)
        except (_NoFact, NotModelled) as reason:
            if isinstance(reason, NotModelled) and source in self.proven:
                raise
            self.cells, self._site, self._trusting, self._open = before
            if frame is not None:
                self.frame = frame
        finally:
            self.path, self._lemma_call, self._unrun = path, outer, unrun


__all__ = ["LemmasMixin", "is_lemma_call"]
