"""Calls: a function with a contract is known by that contract, and the body of any other one is followed."""

from __future__ import annotations

from dataclasses import dataclass
from functools import reduce
from typing import Any

from src.analyzer.contracts.names import body_name, checked_name, is_again, is_check
from src.analyzer.symbols import source_names
from src.analyzer.types import BOOL, BYTE, NONE, STRING
from src.parser.schema import ASTNode, ASTType
from src.verification.lemmas import is_lemma_call
from src.verification.program import NotModelled, contract_code
from src.verification.script import Seq, Sum, Term, constant


@dataclass(frozen=True, slots=True)
class CallShown:
    """A call that is known by its contract only, for the counterexample."""

    name: str
    arguments: tuple[Term, ...]
    result: Term
    path: str


def is_contract(node: ASTNode, *kinds: str) -> bool:
    clause = node.metadata.get("contract") if node.type == ASTType.ASSERT_STATEMENT else None
    return clause is not None and clause.value in kinds


def is_measure(node: ASTNode) -> bool:
    """Whether a statement keeps the value of the `decreases` of a function."""
    return node.type == ASTType.VARIABLE_DECLARATION and str(node.value.name).startswith(".contract.measure.")


def written(function: str) -> str:
    """The name of a function, or of the type that it checks, as the source has it."""
    return checked_name(source_names(function))


def effects_of(symbol: Any) -> str:
    """The effects of a function in the words of a message, or nothing when it has none."""
    names = sorted(source_names(name) for name in symbol.type.effects)
    return f"the effect{'s' if len(names) > 1 else ''} {', '.join(names)}" if names else ""


BEFORE = ("requires", "where", "invariant")


class CallsMixin:
    _site: ASTNode | None

    # Calls.

    def _call(self: Any, node: ASTNode) -> Term | None:
        if "assert_comparison" in node.metadata:
            holds = self._boolean(node.metadata["assert_comparison"])
            self._oblige(holds, f"`{node.metadata['source_text']}`", node)
            return None
        symbol: Any = node.metadata.get("resolved_symbol")
        if any(child.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} for child in node.children):
            raise NotModelled("a call with a named or a spread argument", node)
        if getattr(symbol, "is_builtin", False):
            return self._builtin(node)
        name = written(str(node.value))
        if not self.program.follows(symbol):
            raise NotModelled(f"the call of '{name}'", node)
        declaration = symbol.declaration
        function = declaration.value
        if is_lemma_call(declaration) and node is not self._lemma_call:
            self._call_lemma(node, declaration)
            return None
        if effects := effects_of(symbol):
            raise NotModelled(f"the call of '{name}', which has {effects}", node)
        if function.is_async or function.type_parameters:
            raise NotModelled(f"the call of '{name}'", node)
        arguments = []
        defaults = node.metadata["bound_argument_defaults"]
        kinds = symbol.type.parameters
        for argument, omitted, kind in zip(node.metadata["bound_arguments"], defaults, kinds, strict=True):
            if omitted:
                raise NotModelled(f"the call of '{name}' without an argument that has a default", node)
            arguments.append(self._convert(argument, self._modelled(kind, argument)))
        site = self._site
        is_part = self._is_own(declaration) and not self._calls_again(declaration)
        if site is None and not is_part:
            self._site = node
        try:
            has_contract = any("contract" in child.metadata for child in contract_code(declaration))
            if has_contract or is_lemma_call(declaration) or not is_part and self.program.calls_itself(declaration):
                result = self._by_contract(node, declaration, symbol, arguments)
            else:
                result = self._inline(declaration, symbol, arguments)
        except NotModelled as gap:
            if self._site is not node or gap.node is node:
                raise
            # The verified function has only the call; the code that has no translation is in another function.
            reason = gap.reason if name in gap.reason else f"{gap.reason}, in '{name}'"
            raise NotModelled(reason, node) from None
        self._site = site
        return result

    def _calls_again(self: Any, declaration: ASTNode) -> bool:
        """Whether a call starts the verified function again, or another one of its recursion."""
        return is_again(declaration.value.name) or bool(self._open) and declaration is self._open[0]

    def _is_own(self: Any, declaration: ASTNode) -> bool:
        """Whether a function was made from the verified one: its body, or a clause of its contract."""
        own = self._open[0] if self._open else None
        return (
            own is not None
            and checked_name(declaration.value.name) == own.value.name
            and self.program.types(declaration) is self.program.types(own)
        )

    def _builtin(self: Any, node: ASTNode) -> Term | None:
        name = str(node.value)
        if name == "print" and len(node.children) == 1:
            self._printed(node.children[0])
            return None
        if name in {"Ok", "Err"}:
            return self._outcome(node)
        if name == "len" and len(node.children) == 1:
            length = self._contents(self._any(node.children[0]))
            if isinstance(length, Seq):
                return length.length
            if isinstance(length, Sum) and length.kind == STRING:
                return self._text_length(length)
        if name not in {"abs", "min", "max"}:
            raise NotModelled(f"the call of '{name}'", node)
        kind = self._kind(node)
        values = [self._value(child) for child in node.children]
        if kind == BOOL or any(value.kind != kind for value in values) or len(values) != 1 + (name != "abs"):
            raise NotModelled(f"the call of '{name}'", node)
        if name != "abs":
            first = self.script.compare("<" if name == "min" else ">", *values).term
            return self.script.choose(first, *values)
        if kind == BYTE:
            return values[0]
        negated, check = self.script.negate(values[0])
        self._oblige(check.goal, f"the absolute value fits {kind}", node, trap=check.trap)
        return self.script.choose(self.script.compare("<", values[0], constant(0, kind)).term, negated, values[0])

    def _printed(self: Any, node: ASTNode) -> None:
        """Follow what `print` shows. Text itself cannot stop the program."""
        if node.type == ASTType.STRING_TEMPLATE:
            for part in node.children:
                self._printed(part)
        elif node.type != ASTType.STRING_LITERAL:
            if not self.program.runs_no_method(self.frame.types.get(id(node))):
                raise NotModelled("text that a method of the program can write", node)
            self._any(node)

    def _inline(self: Any, declaration: ASTNode, symbol: Any, arguments: list[Term]) -> Term | None:
        """Follow the body of a function in place of its call."""
        if any(declaration is item for item in self._open):
            raise NotModelled(f"'{written(declaration.value.name)}', which calls itself", self._site or declaration)
        looped = self.loops
        frame, path = self.frame if hasattr(self, "frame") else None, self.path
        self._open.append(declaration)
        self._enter(declaration, symbol, arguments)
        self._statements(declaration.children)
        results = self.frame.results
        returns = self.frame.returns
        self._open.pop()
        if frame is not None:
            self.frame = frame
        ways = [taken for taken, *_ in results]
        if returns == NONE:
            ways.append(self.path)
        ends = [(taken, cells) for taken, _, cells in results]
        if self.path != "false" or not ends:
            ends.append((self.path, self.cells))
        # A check that fails stops the program, so whoever gets here took one of the ways out.
        self.path = path
        if self._unrun:
            self.path = reduce(self.script.either, ways, "false")
        elif looped != self.loops:
            left = reduce(self.script.either, ways, "false")
            self._assume(left)
            if left == "false":  # It only loops, so the call does not come back.
                self.path = "false"
                return None if returns == NONE else self._declared(returns)
        # A call can change a list on each of its ways out. The last way is the one when no other was taken.
        *others, (_, self.cells) = ends
        values: list[Term | None] = [found for _, found, _ in results] if returns != NONE else [None] * len(ends)
        if not values or returns != NONE and values[-1] is None:
            raise NotModelled(f"'{written(declaration.value.name)}', which does not return", self._site or declaration)
        value = values[-1]
        for (taken, cells), other in zip(reversed(others), reversed(values[:-1]), strict=True):
            if value is not None and other is not None:
                value = self._choose(taken, other, value, cells, self.cells)
            for cell in self.objects & cells.keys():
                mine = self.cells.get(cell)
                self.cells[cell] = cells[cell] if mine is None else self.script.choose(taken, cells[cell], mine)
        return value

    def _by_contract(self: Any, node: ASTNode, declaration: ASTNode, symbol: Any, arguments: list[Term]) -> Term | None:
        """Use the contract of a function in place of its body: the caller keeps `requires`, and gets `ensures`."""
        name = written(declaration.value.name)
        is_lemma = is_lemma_call(declaration)
        called = self.program.source_of(declaration)
        if self._unrun and not is_lemma and not is_check(declaration.value.name):
            self._rest_on(called)
        if not is_lemma and self.program.may_not_end(declaration):
            if self._in_clause():
                raise NotModelled(f"'{name}' in a condition, which may not end", node)
            self.partial = True
        # The conditions of a type are followed at each conversion, and `_call_lemma` notes the lemmas.
        if not is_lemma and not is_check(declaration.value.name):
            for check in self._watching:
                check.uses.add(called)
            self.uses.add(called)
        frame = self.frame
        site = self._site or node
        is_direct = self._site is node and self._is_code_of_function() and not self._unrun
        self._enter(declaration, symbol, arguments)
        self._open.append(declaration)
        body = body_name(checked_name(declaration.value.name))
        returned: Term | None = None
        asked = len(self.script.lines)
        code = contract_code(declaration)
        if not any("contract" in child.metadata for child in code):
            code, returned = [], self._result(symbol, declaration, arguments)
        for child in code:
            if is_contract(child, *BEFORE):
                with self._watch(node, can_go=is_direct):
                    self._clause(child, site)
                asked = len(self.script.lines)
                continue
            if is_lemma and not self._is_own(declaration):
                self._rest_on(called)
            if "smaller" in child.metadata:
                # The function itself shows that its measure does not stop the program.
                text = f"the value of `{child.metadata['contract'].metadata['source_text']}` gets smaller in this call"
                with self._watch(node, can_go=is_direct):
                    self._oblige(self._trusted(child.children[0]), text, site)
                asked = len(self.script.lines)
            elif is_contract(child, "ensures", "decreases"):
                self._assume(self._trusted(child.children[0]))
            elif is_measure(child):
                with self._trust():
                    self._statement(child)
            elif child.type == ASTType.VARIABLE_DECLARATION or child.type == ASTType.RETURN_STATEMENT:
                source = child.children[0]
                if source.type == ASTType.CALL_EXPRESSION and source.value == body:
                    returned = self._result(symbol, declaration, arguments)
                    self._define(source, declaration, returned)
                else:
                    returned = self._any(source)
                if child.type == ASTType.VARIABLE_DECLARATION and returned is not None:
                    self._declare(child.value.name, returned)
            elif child.type == ASTType.CALL_EXPRESSION and child.value == body:
                self._result(symbol, declaration, arguments)
            else:
                raise NotModelled(f"the call of '{name}'", node)
        self._open.pop()
        self.frame = frame
        if not is_lemma:  # A proven one contradicts nothing.
            self._check_consistency(f"the contract of '{name}'", site, asked)
        return returned

    def _trusted(self: Any, condition: ASTNode) -> str:
        """A condition whose own checks are the business of another function."""
        with self._trust():
            return self._boolean(condition)  # type: ignore[no-any-return]

    def _result(self: Any, symbol: Any, declaration: ASTNode, arguments: list[Term]) -> Term | None:
        """A value of which only the contract is known.

        A pure function gives the same one for the same arguments, unless something that no term shows can have changed.
        """
        returns = symbol.type.returns
        if not declaration.value.is_pure or self._can_hold_list(returns):
            for argument in arguments:
                self._share(argument)
        if not declaration.value.is_pure:
            self._forget_shared(self._site or declaration)
        if (returns.wide or returns) == NONE:
            return None
        if is_again(declaration.value.name):
            arguments = arguments[1:]  # Not the measure of the caller.
        arguments = [self._contents(argument) for argument in arguments]
        key = self.program.source_of(declaration), tuple(arguments)
        known = self._results.get(key) if declaration.value.is_pure else None
        if known is not None:
            result = self._made_again(*known)
            self._assume_refinement(returns, result)
            return result  # type: ignore[no-any-return]
        self._modelled(returns, declaration)
        result = self._declared(returns)
        # Later the program can change the lists in it.
        contents = self._contents(result)
        if all(map(self._is_settled, (contents, *arguments))):
            self._relate(key, result)
            self._results[key] = result, contents
        self.calls.append(CallShown(written(declaration.value.name), tuple(arguments), contents, self.path))
        return result  # type: ignore[no-any-return]


__all__ = ["BEFORE", "CallShown", "CallsMixin", "effects_of", "is_contract", "written"]
