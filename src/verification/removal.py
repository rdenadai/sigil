"""Take the proven checks out of a program (`--verify=remove`).

A fact that a proof uses is a check that ran before, or one that another proof made superfluous. So a check goes only when
its proof holds without anything that is not proven, and a clause goes only when all the code that runs in it is proven to
end and never to stop.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from src.analyzer.contracts.names import is_again, is_kept, proven_name
from src.analyzer.contracts.writes import targets
from src.analyzer.symbols import FunctionSymbol
from src.parser.schema import ASTNode, ASTType
from src.verification.calls import BEFORE, is_contract
from src.verification.conditions import NO_KEY, Conditions, Key, Obligation, Removable, conditions
from src.verification.program import Program, Source, Subject, contract_code, nodes_of

# What the analysis says of each argument of a call.
_ARGUMENTS = ("bound_arguments", "bound_argument_names", "bound_argument_defaults", "bound_argument_types")


def _changes(condition: ASTNode) -> bool:
    return any(targets(part) for part in nodes_of(condition))


def _clauses(check: ASTNode) -> list[ASTNode]:
    """The clauses that a check tests, as the source has them: for a call, those that the called function requires."""
    if check.type == ASTType.CALL_EXPRESSION:
        symbol: Any = check.metadata["resolved_symbol"]
        clauses = symbol.declaration.metadata.get("requires", ())
    else:
        clauses = [check.metadata.get("contract") or check.metadata.get("measures")]
    return [clause.metadata["condition"] for clause in clauses if clause is not None]


def _place(condition: ASTNode) -> tuple[object, ...]:
    token = condition.token
    return (token.filename, token.line, token.column) if token is not None else (id(condition),)


class Removal:
    def __init__(
        self, program: Program, holds: Callable[[Conditions, Obligation], bool], proven: frozenset[Source]
    ) -> None:
        self._program = program
        self._holds = holds
        self._proven = proven
        self._removed = 0
        # The checks of contracts with a proof, which go when the functions that they call can neither stop nor hang.
        self._waiting: list[Removable] = []
        # The functions with a complete proof, with those of which it uses the contract.
        self._complete: dict[Source, set[Source]] = {}
        self._entries: dict[Source, FunctionSymbol] = {}

    def add(self, module: str, subject: Subject, found: Conditions, refused: set[Key]) -> None:
        """Remove what is proven of a function and needs no other one, and keep the rest for `apply`.

        After a check without a proof the rest took it for a fact, as the program stops there. The proofs that count
        here do not use such facts, so the function is followed again without them until everything it uses is proven.
        """
        if not refused and not found.partial and subject.symbol is not None:
            self._complete[self._program.source_of(subject.node)] = found.uses
        if subject.symbol is not None and subject.node.value.is_lemma:
            return  # No check of it is in the program.
        while refused and NO_KEY not in refused:
            found = conditions(self._program, module, subject, frozenset(refused), self._proven)
            asked = [item for item in found.obligations if item.key not in refused]
            more = {item.key for item in asked if not self._holds(found, item)}
            if not more:
                break
            refused = refused | more
        if NO_KEY in refused:
            return  # The assumptions may contradict each other, so a proof would mean nothing.
        for (_, trap), (node, needs) in found.traps.items():
            if not needs & refused:
                node.metadata.setdefault("proven_traps", set()).add(trap)
                self._removed += 1
        if not found.partial:
            self._waiting += [check for check in found.checks.values() if not check.needs & refused]

    def apply(self) -> int:
        """Remove the checks of contracts, and return how many checks the program goes without."""
        while incomplete := [name for name, uses in self._complete.items() if not uses <= self._complete.keys()]:
            for name in incomplete:
                del self._complete[name]
        # A clause that changes a value stays, with every other check of it: a `decreases` has more than one.
        kept = {_place(clause) for check in self._waiting for clause in _clauses(check.node) if _changes(clause)}
        for check in self._waiting:
            node = check.node
            if any(_place(clause) in kept for clause in _clauses(node)):
                continue
            if node.type == ASTType.ASSERT_STATEMENT and "contract" not in node.metadata:
                # Its condition can change a variable, and a function in it can stop or print.
                condition = node.children[0]
                runs = _changes(condition) or any(part.type == ASTType.CALL_EXPRESSION for part in nodes_of(condition))
                node.metadata["proven_check"] = "result" if runs else "whole"
            elif not check.uses <= self._complete.keys():
                continue
            elif node.type == ASTType.CALL_EXPRESSION:
                self._redirect(node, check.member)
            else:
                node.metadata["proven_check"] = "whole"
                if node.type != ASTType.ASSERT_STATEMENT:
                    continue  # The value of a `decreases`, which is no check of its own.
            self._removed += 1
        return self._removed

    def _redirect(self, call: ASTNode, member: ASTNode | None) -> None:
        """Let a call run the function without its `requires`. Every other call of it keeps them."""
        symbol: Any = call.metadata["resolved_symbol"]
        if is_again(symbol.declaration.value.name):
            del call.children[0]  # The value to compare with.
            for name in _ARGUMENTS:
                if name in call.metadata:
                    call.metadata[name] = call.metadata[name][1:]
            indices = call.metadata["bound_argument_source_indices"]
            call.metadata["bound_argument_source_indices"] = [index and index - 1 for index in indices[1:]]
        entry = self._entry(symbol)
        call.value = entry.name
        call.metadata |= {
            "resolved_symbol": entry,
            "codegen_name": entry.codegen_name,
            "function_declaration_id": id(entry.declaration),
            "specialized_signature": entry.type,
        }
        call.metadata.pop("contract_call", None)
        if member is not None:
            member.metadata["codegen_name"] = entry.codegen_name

    def _entry(self, symbol: FunctionSymbol) -> FunctionSymbol:
        """The function that runs what comes after the `requires` of another one."""
        declaration: ASTNode = symbol.declaration
        last = declaration.children[-1]
        call = last.children[0] if last.type == ASTType.RETURN_STATEMENT and last.children else last
        if is_kept(str(call.value)):
            return call.metadata["resolved_symbol"]  # type: ignore[return-value]
        source = self._program.source_of(declaration)
        if source not in self._entries:
            analysis = self._program.analysis(declaration)
            own: FunctionSymbol = analysis["symbols"][declaration.value.name]
            name = proven_name(declaration.value.name)
            made = ASTNode(
                declaration.type,
                replace(declaration.value, name=name),
                [child for child in contract_code(declaration) if not is_contract(child, *BEFORE)],
                declaration.token,
                dict(declaration.metadata),
            )
            entry = replace(own, name=name, codegen_name=proven_name(str(own.codegen_name)), declaration=made)
            entry.c_function = None
            analysis["symbols"][name] = entry
            analysis["body"].append(made)
            self._entries[source] = entry
        return self._entries[source]


__all__ = ["Removal"]
