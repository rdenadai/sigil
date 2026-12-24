"""Lemmas: functions that are only a proof. A program has no code of them, so a call of one is a statement that codegen
leaves out, and its arguments may do nothing that the program would miss."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from src.analyzer.contracts.loops import LEAVES, parts_of
from src.analyzer.contracts.names import checked_name, is_again, is_made
from src.lexer import TokenAnnotationTypes
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType

# The name of the pure function that a call of a lemma stands for, before the name of the lemma.
_CALL = "$lemma$"
_STATEMENT = "lemma_statement"
_BLOCKS = {
    ASTType.FUNCTION_DECLARATION,
    ASTType.MAIN_DECLARATION,
    ASTType.CLASS_METHOD,
    ASTType.IF_STATEMENT,
    ASTType.ELSE_IF_STATEMENT,
    ASTType.ELSE_STATEMENT,
    ASTType.LOOP_STATEMENT,
    ASTType.FOR_STATEMENT,
    ASTType.TRY_STATEMENT,
    ASTType.CATCH_CLAUSE,
    ASTType.FINALLY_CLAUSE,
    ASTType.HANDLER_CLAUSE,
}


def is_lemma(symbol: object) -> bool:
    declaration = getattr(symbol, "declaration", None)
    return isinstance(declaration, ASTNode) and getattr(declaration.value, "is_lemma", False)


def called_lemma(name: str) -> str | None:
    """The lemma whose call a function stands for."""
    return name.removeprefix(_CALL) if name.startswith(_CALL) else None


def _blocks(body: list[ASTNode]) -> Iterator[list[ASTNode]]:
    """The statements of every block, each time as the list that the tree has."""
    pending: list[Any] = [body]
    while pending:
        item = pending.pop()
        if isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, ASTNode):
            if item.type in _BLOCKS:
                yield item.children
                if isinstance(item.value, list):
                    yield item.value
            pending.append(item.children)
            if isinstance(item.value, (list, ASTNode)):
                pending.append(item.value)


def _call_in(statement: ASTNode) -> ASTNode | None:
    """The call that a statement is, also of a function of another module."""
    while statement.type == ASTType.CLASS_MEMBER_ACCESS and statement.children:
        statement = statement.children[0]
    return statement if statement.type == ASTType.CALL_EXPRESSION else None


class LemmaAnalyzerMixin:
    def _mark_statements(self: Any) -> None:
        """Mark the calls that can be the call of a lemma, when the program has one."""
        lemmas = any(getattr(node.value, "is_lemma", False) for node in self._ast.get("contracts", ()))
        if not lemmas and not any(map(is_lemma, self._imported_symbols())):
            return
        for block in _blocks(self._ast.get("body", [])):
            for statement in block:
                if (call := _call_in(statement)) is not None:
                    call.metadata[_STATEMENT] = True

    def _imported_symbols(self: Any) -> Iterator[object]:
        for module in self.modules.values():
            yield from module.members.values()

    def _check_lemma_call(self: Any, node: ASTNode, symbol: object) -> None:
        if not is_lemma(symbol):
            return
        name = str(symbol.name)  # type: ignore[attr-defined]
        if is_made(name) and not is_again(name):
            return  # The code of the lemma itself.
        name = checked_name(name)
        if _STATEMENT not in node.metadata:
            self._raise_error(
                f"The call of the lemma '{name}' is not a statement of its own",
                node,
                code="E0436",
                help="Write it on a line of a function, before the code that needs what it proves",
            )
        for argument in node.children:
            for part in parts_of(argument):
                if part.type in LEAVES:
                    self._raise_error(
                        f"The call of the lemma '{name}' never runs, so {LEAVES[part.type]} cannot be in it",
                        part if part.token is not None else node,
                        code="E0436",
                        help="Do this work before the call, and give the lemma the value",
                    )
        function = ASTFunctionDeclaration(f"{_CALL}{name}", [], TokenAnnotationTypes.NONE, is_pure=True)
        node.metadata["lemma_call"] = function
        self._require_pure(function, node)

    def _reject_call_only_value(self: Any, symbol: object, node: ASTNode) -> None:
        super()._reject_call_only_value(symbol, node)  # type: ignore[misc]
        if is_lemma(symbol):
            self._raise_error(
                f"The lemma '{symbol.name}' can only be called: it is not a value",  # type: ignore[attr-defined]
                node,
                code="E0436",
                help="No program has the code of a lemma",
            )


def erase_lemmas(analyses: dict[str, Any]) -> None:
    """Take the lemmas and their calls out of an analyzed program, before the code generation."""
    if not any(is_lemma(symbol) for analysis in analyses.values() for symbol in analysis["symbols"].values()):
        return

    def is_erased(node: ASTNode) -> bool:
        call = _call_in(node)
        return call is not None and is_lemma(call.metadata.get("resolved_symbol"))

    for analysis in analyses.values():
        symbols = analysis["symbols"]
        lemmas = {name for name, symbol in symbols.items() if is_lemma(symbol)}
        body = [
            node
            for node in analysis["body"]
            if node.type != ASTType.FUNCTION_DECLARATION or checked_name(node.value.name) not in lemmas
        ]
        for name in [name for name in symbols if checked_name(name) in lemmas]:
            del symbols[name]
        for block in _blocks(body):
            block[:] = [statement for statement in block if not is_erased(statement)]
        analysis["body"][:] = body


__all__ = ["LemmaAnalyzerMixin", "called_lemma", "erase_lemmas", "is_lemma"]
