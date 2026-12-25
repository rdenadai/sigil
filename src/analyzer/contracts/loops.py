"""Contracts of loops: `invariant` and `decreases` become checks at the start of the body.

    loop i < n:                       let measure = -1
        invariant i <= n              loop i < n:
        decreases n - i                   assert i <= n                                     # before the test
        i += 1                            assert measure < 0 or int64(n - i) < measure      # before the test
                                          measure := int64(n - i)
                                          assert measure >= 0
                                          i += 1

`checks_of` gives the first group, which runs before each test of the loop, so also before the last one. In a `for`
over a range, the variable is then the value of the next iteration.
"""

from copy import deepcopy
from dataclasses import replace
from typing import Any

from src.analyzer.contracts.names import clause_name
from src.analyzer.shadowing import declared_names, uses_variable
from src.analyzer.schema import TypeMismatchError
from src.analyzer.types import BYTE, INT8, INT32, INT64, RangeType, SemanticType, UnknownType
from src.lexer import TokenAnnotationTypes, TokenKeyword, TokenLiteral, TokenOperator
from src.parser.schema import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType

# The number of checks at the start of the body that run before the test.
CHECKS = "loop_checks"
# These checks, while the analysis of a loop keeps them apart from its body.
EARLY_CHECKS = "early_checks"
# What leaves the expression, or waits in it.
LEAVES: dict[Any, str] = {
    ASTType.TRY_EXPRESSION: "`try`",
    ASTType.AWAIT_EXPRESSION: "`await`",
    ASTType.RESUME_EXPRESSION: "`resume`",
    ASTType.ABORT_EXPRESSION: "`abort`",
}


def body_start(loop: ASTNode) -> int:
    """The position of the first child of a loop that belongs to its body."""
    return len(loop.value) + 1 if loop.type == ASTType.FOR_STATEMENT else 0


def checks_of(loop: ASTNode) -> list[ASTNode]:
    """The checks that run before each test of a loop."""
    start = body_start(loop)
    return loop.children[start : start + loop.metadata.get(CHECKS, 0)]


def has_measure(loop: ASTNode) -> bool:
    """Whether a loop has a `decreases`, so that it ends."""
    return any(check.metadata["contract"].value == "decreases" for check in checks_of(loop))


def body_of(loop: ASTNode) -> list[ASTNode]:
    """What an iteration of a loop runs."""
    return loop.children[body_start(loop) + loop.metadata.get(CHECKS, 0) :]


def parts_of(node: ASTNode) -> list[ASTNode]:
    """An expression and its parts, without the bodies of its lambdas."""
    found = [node]
    for item in found:
        if item.type != ASTType.LAMBDA_EXPRESSION:
            parts = [item.value, *item.children, *item.metadata.values()]
            found.extend(child for child in parts if isinstance(child, ASTNode))
    return found


class LoopContractMixin:
    def _lower_loop_contracts(self: Any) -> None:
        if not self._ast.get("loop_contracts"):
            return
        pending: list[list[Any]] = [self._ast["body"]]
        while pending:
            block = pending.pop()
            for index in reversed(range(len(block))):
                node = block[index]
                if not isinstance(node, ASTNode):
                    continue
                pending.append(node.children)
                pending.extend(value for value in (node.value,) if isinstance(value, list))
                if isinstance(node.value, ASTNode):
                    pending.append([node.value])
                if node.type in {ASTType.LOOP_STATEMENT, ASTType.FOR_STATEMENT} and "contract" in node.metadata:
                    block[index:index] = self._lower_loop(node)

    def _lower_loop(self: Any, loop: ASTNode) -> list[ASTNode]:
        """Put the checks of a loop in its body, and return what goes before the loop."""
        before, checks, first = [], [], []
        for clause in loop.metadata.pop("contract"):
            token = clause.token
            condition = clause.children[0]
            for part in parts_of(condition):
                if part.type in LEAVES:
                    self._contract_error(f"{LEAVES[part.type]} cannot be in the `{clause.value}` of a loop", clause)
            if clause.value == "invariant":
                checks.append(self._loop_check(clause, condition))
                continue
            name = f".loop.{token.line}.{token.column}"
            measure = ASTNode(ASTType.IDENTIFIER, name, token=token)
            zero = ASTNode(ASTType.INTEGER_LITERAL, "0", token=token)
            value = ASTNode(ASTType.CAST_EXPRESSION, TokenAnnotationTypes.INT64, [condition], token)

            def compare(operator: Any, left: ASTNode, right: ASTNode) -> ASTNode:
                return ASTNode(ASTType.LOGICAL_EXPRESSION, operator, [left, right], replace(token, type=operator))

            smaller = compare(
                TokenKeyword.OR,
                compare(TokenOperator.LESS, measure, zero),
                compare(TokenOperator.LESS, value, deepcopy(measure)),
            )
            one = ASTNode(ASTType.INTEGER_LITERAL, "1", token=replace(token, type=TokenLiteral.INTEGER, value="1"))
            unset = ASTNode(
                ASTType.UNARY_EXPRESSION,
                TokenOperator.MINUS,
                [one],
                replace(token, type=TokenOperator.MINUS, value="-"),
            )
            before.append(
                ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, TokenAnnotationTypes.INT64), [unset], token)
            )
            checks.append(self._loop_check(clause, smaller, "the value did not get smaller"))
            again = deepcopy(value)
            # An operation that stops in it is reported as one of the clause.
            again.metadata["measures"] = checks[-1].metadata["contract"]
            checks[-1].metadata["measure"] = value, again
            assigned = replace(token, type=TokenOperator.WALRUS, value=":=")
            first.append(ASTNode(ASTType.ASSIGNMENT_EXPRESSION, None, [deepcopy(measure), again], assigned))
            positive = compare(TokenOperator.GREATER_EQUAL, deepcopy(measure), deepcopy(zero))
            first.append(self._loop_check(clause, positive, "the value is negative"))
        start = body_start(loop)
        loop.children[start:start] = [*checks, *first]
        loop.metadata[CHECKS] = len(checks)
        return before

    @staticmethod
    def _loop_check(clause: ASTNode, condition: ASTNode, reason: str | None = None) -> ASTNode:
        entry = ASTNode(
            ASTType.CONTRACT_CLAUSE,
            clause.value,
            token=clause.token,
            metadata={
                **clause.metadata,
                "condition": condition,
                "message": reason or clause.metadata.get("message"),
                "blame": "loop",
            },
        )
        return ASTNode(
            ASTType.ASSERT_STATEMENT, "assert", [condition], clause.token, {"contract": entry, "loop": reason}
        )

    def _visit_AssertStatement(self: Any, node: ASTNode) -> None:
        if "measure" in node.metadata:
            self._check_measure(node)
        super()._visit_AssertStatement(node)  # type: ignore[misc]
        if "loop" in node.metadata:
            name = clause_name("loop", node.metadata["contract"].value, 1)
            function = ASTFunctionDeclaration(name, [], TokenAnnotationTypes.BOOL, is_pure=True)
            node.metadata["clause_function"] = function
            self._require_pure(function, node)

    def _check_named_variables(self: Any, loop: ASTNode, source: SemanticType) -> None:
        """Only a loop over a range has a value for its variable before the first iteration and after the last one."""
        checks = checks_of(loop)
        if not checks:
            return
        variables = {variable.value for variable in loop.value}
        for statement in body_of(loop):  # A pattern of the loop takes one of its variables apart.
            if statement.type == ASTType.DESTRUCTURING_DECLARATION and statement.children[0].value in variables:
                variables.update(declared_names(statement))
        for check in checks:
            condition = check.children[0]
            check.metadata["names_variable"] = any(uses_variable(condition, name) for name in variables)
            if check.metadata["names_variable"] and not isinstance(source, RangeType | UnknownType):
                self._contract_error(
                    f"The `{check.metadata['contract'].value}` of this loop cannot name its variable, which has no "
                    "value before the first iteration and after the last one",
                    check,
                    "Only a loop over a range can do that; keep what you need in a variable outside of the loop",
                )

    def _check_measure(self: Any, node: ASTNode) -> None:
        value, again = node.metadata.pop("measure")
        value.children[0] = self._safe_visit(value.children[0])
        self._require_integer_measure(self._node_type(value.children[0]), node, again)

    def _require_integer_measure(self: Any, kind: SemanticType, node: ASTNode, value: ASTNode) -> None:
        """Report a measure of another type, and leave a number in `value`: one error is enough."""
        if (kind.wide or kind) in {BYTE, INT8, INT32, INT64}:
            return
        value.children[0] = ASTNode(ASTType.INTEGER_LITERAL, "0", token=node.token)
        if not isinstance(kind, UnknownType):
            self._raise_error(f"`decreases` needs an integer, got {kind}", node, TypeMismatchError, code="E0300")


__all__ = ["EARLY_CHECKS", "LoopContractMixin", "body_of", "body_start", "checks_of", "has_measure"]
