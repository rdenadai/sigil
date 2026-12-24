"""The definition of a function in a specification: what one call of it returns, besides what its contract says.

Everywhere else a call is known by its contract only. In a clause that is not enough for a function whose meaning is its
own body, as a recursive sum: there one step of it is read too, and the calls in that step have their contracts.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from typing import Any

from src.analyzer.contracts.names import is_again, is_clause, is_made
from src.parser.schema import ASTNode, ASTType
from src.verification.program import Source, nodes_of
from src.verification.script import Term

_LOOPS = {ASTType.LOOP_STATEMENT, ASTType.FOR_STATEMENT}
# Each call of a function is compared with so many earlier ones, because the solver has to look at every pair.
_MOST_RELATED = 12


class DefinitionsMixin:
    # Set while a clause of a loop is read, whose code is a part of the function.
    _specifying: bool
    # Set while a definition is read: the calls in it have only their contracts.
    _defining: bool

    @contextmanager
    def _specification(self) -> Iterator[None]:
        specifying, self._specifying = self._specifying, True
        try:
            yield
        finally:
            self._specifying = specifying

    def _in_clause(self: Any) -> bool:
        return self._trusting or any(is_clause(item.value.name) for item in self._open)

    def _relate(self: Any, key: tuple[Source, tuple[Term, ...]], result: Term) -> None:
        """Add that a pure function gives equal results for equal arguments, which can be written in different ways."""
        source, arguments = key
        if self._can_hold_list(result.kind):
            return
        call = self._open[-1]

        def relate(known: tuple[Term, ...], found: Term) -> None:
            same = "true"
            for one, other in zip(arguments, known, strict=True):
                if one != other:
                    if self._can_hold_list(one.kind):
                        return  # Two lists are equal only when all their elements are.
                    same = self.script.both(same, self._same(one, other, call))
            self._state(self.script.either(self.script.negated(same), self._same(result, found, call)))

        others = [(known, found) for (name, known), (found, _) in self._results.items() if name == source]
        for known, found in others[-_MOST_RELATED:]:
            self._attempt(partial(relate, known, found))  # Two values of an unknown kind cannot be compared.

    def _define(self: Any, call: ASTNode, declaration: ASTNode, returned: Term | None) -> None:
        """Add that a function returned what its body gives. `call` is the one of its body, with the names around it."""
        name = declaration.value.name
        symbol = call.metadata["resolved_symbol"]
        if (
            self._defining
            or returned is None
            or not declaration.value.is_pure
            or is_made(name)
            and not is_again(name)
            or not (self._specifying or self._in_clause())
            or self._can_hold_list(returned.kind)
            or any(node.type in _LOOPS for node in nodes_of(symbol.declaration))
        ):
            return
        arguments = [self._any(argument) for argument in call.children]
        key = (
            self.program.source_of(declaration),
            tuple(map(self._contents, arguments[-len(declaration.value.params) :])),
            self.path,
        )
        if key in self._defined:
            return
        self._defined.add(key)

        def follow() -> None:
            with self._trust():  # The function returned, so nothing in it stopped.
                result = self._inline(symbol.declaration, symbol, arguments)
                if result is not None:
                    self._assume(self._same(returned, result, call))

        self._defining = True
        self._attempt(follow)
        self._defining = False


__all__ = ["DefinitionsMixin"]
