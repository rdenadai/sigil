"""`decreases` of a function: a value that gets smaller in each call that the function makes to itself.

    fn sum(n: int32) -> int32:      fn sum$contract$body(measure: int64, n: int32) -> int32:
        requires n >= 0                 return n == 0 ? 0 : n + sum$contract$again(measure, n - 1)
        decreases n                 fn sum$contract$kept(n: int32) -> int32:
        return n == 0 ? 0 : n           let measure = sum$contract$decreases2(n)
            + sum(n - 1)                assert measure >= 0
                                        return sum$contract$body(measure, n)
                                    fn sum$contract$again(caller: int64, n: int32) -> int32:
                                        assert sum$contract$requires1(n)
                                        assert sum$contract$decreases2(n) < caller
                                        return sum$contract$kept(n)
                                    fn sum(n: int32) -> int32:
                                        assert sum$contract$requires1(n)
                                        return sum$contract$kept(n)

Functions that call each other compare their values, so each of them needs a `decreases`. Only a call that names the
function takes part. The measure of a call reaches the next one as an argument, so a task, a handler or a thread that
runs another call at the same time does not change it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from copy import deepcopy
from dataclasses import replace
from typing import Any

from src.analyzer.contracts.names import again_name, body_name, clause_name, kept_name
from src.analyzer.shadowing import DECLARATIONS, PATTERNS
from src.lexer import TokenAnnotationTypes, TokenLiteral, TokenOperator
from src.parser.schema import (
    ASTClassMethod,
    ASTDeclaration,
    ASTFunctionDeclaration,
    ASTNode,
    ASTType,
    ASTTypeValue,
)

_CALLER = ".contract.caller"


def _measure(function: str) -> str:
    return f".contract.measure.{function}"


def _parts(*roots: ASTNode) -> Iterator[ASTNode]:
    """Every node of some code, also in local functions."""
    pending: list[Any] = [*roots]
    while pending:
        item = pending.pop()
        if isinstance(item, ASTNode):
            yield item
            pending.extend((item.value, *item.children, *item.metadata.values()))
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
        elif isinstance(item, ASTFunctionDeclaration):
            pending.extend(parameter.default for parameter in item.params)
        elif isinstance(item, ASTClassMethod):
            pending.append(item.fn)


def _calls_by_name(node: ASTNode) -> Iterator[ASTNode]:
    """The calls in the body of a function that can be a part of its recursion.

    A method, a key of a map and a function of a module can have the name of a function. A lambda can run after the
    function that made it returned, so a call in it starts a recursion of its own.
    """
    skipped: set[int] = set()
    for part in _parts(*node.children):  # Not of its clauses, which run outside of the body.
        if part.type in {ASTType.CLASS_MEMBER_ACCESS, ASTType.SAFE_MEMBER_EXPRESSION}:
            skipped.update(map(id, part.children[-1:]))
        elif part.type == ASTType.LAMBDA_EXPRESSION:
            skipped.update(map(id, _parts(part)))
    for part in _parts(*node.children):
        if part.type == ASTType.CALL_EXPRESSION and id(part) not in skipped:
            yield part


def _local_names(function: ASTNode) -> set[str]:
    """The names that something inside of a function takes, so a call of them can be another function."""
    names = set()
    for node in _parts(function):
        if node is not function and node.type in DECLARATIONS:
            names.add(str(node.value.name))
        elif node.type in PATTERNS:
            names.add(str(node.value))
        elif node.type == ASTType.FOR_STATEMENT:
            names.update(str(variable.value) for variable in node.value)
        elif node.type == ASTType.HANDLER_CLAUSE:
            names.update(map(str, node.value[2]))
        if isinstance(node.value, ASTFunctionDeclaration):
            names.update(parameter.name for parameter in node.value.params)
    return names


class RecursionContractMixin:
    def _bind_measures(self: Any, declared: list[ASTNode]) -> None:
        """Send each call that has to get smaller to the function that checks it, before contracts are lowered."""
        measured = {
            id(node): node
            for node in declared
            if node.type == ASTType.FUNCTION_DECLARATION
            and any(clause.value == "decreases" for clause in node.metadata.get("contract", ()))
        }
        if not measured:
            return
        # A call of a decorated function runs what the decorator returned.
        functions = {node.value.name: node for node in self._ast["body"] if node.type == ASTType.FUNCTION_DECLARATION}
        for item in self._ast["body"]:
            if item.type == ASTType.DECORATOR and id(node := self._decorated_declaration(item)) in measured:
                self._reject_measure(node, "A decorated function")
        calls: dict[str, list[ASTNode]] = {}
        for name, node in functions.items():
            local = _local_names(node)
            calls[name] = [part for part in _calls_by_name(node) if part.value in functions and part.value not in local]
        reached = {name: self._reached(name, calls) for name in functions}
        for node in measured.values():
            name = node.value.name
            clause = self._measure_clause(node)
            if functions.get(name) is not node:
                # Its functions would need each other, and a local function sees only those before it.
                self._reject_measure(node, "A local function")
            group = {other for other in reached[name] if name in reached[other]}
            for other in sorted(group):
                if id(functions[other]) not in measured:
                    self._raise_error(
                        f"'{other}' needs a `decreases` too",
                        functions[other],
                        code="E0432",
                        note=f"'{name}' has one, and the two functions call each other",
                        help="Give it a value that can be compared with the other one, and that gets smaller in "
                        "each call",
                    )
            mine = [part for part in calls[name] if part.value in group]
            if not mine:
                self._raise_error(
                    f"'{name}' has a `decreases` and does not call itself",
                    clause,
                    code="E0433",
                    note="Only a call that names the function counts, not one through a value, a method, a pipe, or a lambda",
                    help="Remove the clause",
                )
            for call in mine:
                call.metadata["measured"] = call.value, name
        for node in measured.values():
            for call in _parts(*node.children):
                if "measured" in call.metadata:
                    called, caller = call.metadata.pop("measured")
                    call.value = again_name(called)
                    call.children.insert(0, ASTNode(ASTType.IDENTIFIER, _measure(caller), token=call.token))

    @staticmethod
    def _reached(name: str, calls: dict[str, list[ASTNode]]) -> set[str]:
        found: set[str] = set()
        pending = [name]
        while pending:
            for call in calls[pending.pop()]:
                if call.value not in found:
                    found.add(str(call.value))
                    pending.append(str(call.value))
        return found

    def _measure_clause(self: Any, node: ASTNode) -> ASTNode:
        first, *others = [clause for clause in node.metadata["contract"] if clause.value == "decreases"]
        if others:
            self._contract_error("A function takes one `decreases`", others[0])
        return first

    def _reject_measure(self: Any, node: ASTNode, what: str) -> None:
        for clause in node.metadata.get("contract", ()):
            if clause.value == "decreases":
                self._contract_error(
                    f"{what} takes no `decreases`",
                    clause,
                    "Move the recursion to a function at the top of the file, and call it here",
                )

    def _take_measure(self: Any, node: ASTNode) -> tuple[int, ASTNode] | None:
        """Take the `decreases` out of a contract, with its number."""
        clauses = node.metadata["contract"]
        for number, clause in enumerate(clauses, start=1):
            if clause.value == "decreases":
                node.metadata["contract"] = tuple(other for other in clauses if other is not clause)
                return number, clause
        return None

    def _lower_measured_function(
        self: Any,
        node: ASTNode,
        measure: tuple[int, ASTNode],
        entries: list[ASTNode],
        call: Callable[[str, list[ASTNode]], ASTNode],
    ) -> list[ASTNode]:
        """Give a function with a `decreases` its checks, and return the functions that they call."""
        number, clause = measure
        function = node.value
        token = clause.token
        name = function.name
        names = [parameter.name for parameter in function.params]
        measured = _measure(name)
        integer = TokenAnnotationTypes.INT64

        def variable(value: str) -> ASTNode:
            return ASTNode(ASTType.IDENTIFIER, value, token=token)

        def arguments() -> list[ASTNode]:
            return [variable(item) for item in names]

        def declare(value: ASTFunctionDeclaration, children: list[ASTNode], **metadata: Any) -> ASTNode:
            return ASTNode(ASTType.FUNCTION_DECLARATION, value, children, node.token, metadata)

        entry = self._entry(clause, clause_name(name, "decreases", number), {item: None for item in names})
        entry.metadata |= {"blame": "function", "can_stop": False}

        def check(operator: Any, left: ASTNode, right: ASTNode, reason: str) -> ASTNode:
            holds = ASTNode(ASTType.LOGICAL_EXPRESSION, operator, [left, right], replace(token, type=operator))
            said = ASTNode(entry.type, entry.value, token=token, metadata={**entry.metadata, "message": reason})
            return ASTNode(ASTType.ASSERT_STATEMENT, "assert", [holds], token, {"contract": said})

        # The function that gives the measure. A stop in it names the clause.
        value = ASTNode(ASTType.CAST_EXPRESSION, integer, [clause.children[0]], token, {"measures": entry})
        returned = ASTNode(ASTType.RETURN_STATEMENT, "return", [value], token, {"contract_clause": "decreases"})
        parameters = [replace(parameter, default=None) for parameter in function.params]
        reads = declare(
            replace(
                function,
                name=entry.metadata["check"],
                params=parameters,
                return_type=integer,
                return_type_name=None,
                return_type_node=None,
                effects=(),
                is_async=False,
                is_pure=True,
            ),
            [returned],
        )

        def holder(parameter: str) -> ASTTypeValue:
            return ASTTypeValue(parameter, integer, has_annotation=True)

        moved = {"finishes": node.metadata["finishes"]} if "finishes" in node.metadata else {}
        body = declare(
            replace(function, name=body_name(name), params=[holder(measured), *parameters]), node.children, **moved
        )
        requires = [item for item in entries if item.value == "requires"]
        ensures = [item for item in entries if item.value == "ensures"]
        run = call(body_name(name), [variable(measured), *arguments()])
        checked = self._checked_body(node, function, ensures, run, call)
        zero = ASTNode(ASTType.INTEGER_LITERAL, "0", token=replace(token, type=TokenLiteral.INTEGER, value="0"))
        kept = declare(
            replace(function, name=kept_name(name), params=list(parameters)),
            [
                ASTNode(
                    ASTType.VARIABLE_DECLARATION,
                    ASTDeclaration(measured, integer),
                    [call(entry.metadata["check"], arguments())],
                    token,
                ),
                check(TokenOperator.GREATER_EQUAL, variable(measured), zero, "the value is negative"),
                *checked,
            ],
        )

        def start(more: list[ASTNode]) -> list[ASTNode]:
            children = self._checked_body(node, function, requires, call(kept_name(name), arguments()), call)
            children[len(requires) : len(requires)] = more
            return children

        smaller = check(
            TokenOperator.LESS,
            call(entry.metadata["check"], arguments()),
            variable(_CALLER),
            "the value did not get smaller",
        )
        smaller.metadata["smaller"] = True
        checks = start([smaller])
        checks[0].metadata["takes_call"] = True
        # What a call can break before it runs, with the names of its arguments.
        needed = [
            ASTNode(
                item.type,
                item.value,
                token=item.token,
                metadata={**item.metadata, "names": (_CALLER, *item.metadata["names"])},
            )
            for item in (*requires, smaller.metadata["contract"])
        ]
        again = declare(
            replace(function, name=again_name(name), params=[holder(_CALLER), *deepcopy(function.params)]),
            checks,
            requires=tuple(needed),
        )
        node.children = start([])
        return [reads, body, kept, again]

    def _visit_ReturnStatement(self: Any, node: ASTNode) -> None:
        if node.metadata.get("contract_clause") == "decreases":
            value = node.children[0]
            value.children[0] = self._safe_visit(value.children[0])
            self._require_integer_measure(self._node_type(value.children[0]), node, value)
        super()._visit_ReturnStatement(node)  # type: ignore[misc]


__all__ = ["RecursionContractMixin"]
