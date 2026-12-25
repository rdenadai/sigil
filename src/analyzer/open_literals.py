"""Empty literals whose type comes from what is around them.

`[]` and `{}` have an open type until a declaration, another arm, or another element decides it. The type is known
only after all of them were visited, so it is written into the literal then; nothing is visited twice.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from src.analyzer.base import COLLECTION_LITERALS, INSTANCE_MARK, JOINED_VALUES, AnalyzerBase
from src.analyzer.conversions import arms_of
from src.analyzer.expressions.comparisons import is_protocol_value
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.open_types import close_type, common_types, is_open, open_parameters
from src.analyzer.types import (
    ArrayType,
    NONE,
    ClassType,
    CollectionType,
    EnumType,
    GenericType,
    JunctionType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
    can_assign,
    takes_junction,
)
from src.analyzer.type_parts import component_types
from src.analyzer.type_system.rows import is_row_type
from src.parser.schema import ASTNode, ASTType


def _is_partial(kind: ResultType) -> bool:
    """Report whether only one half of a Result is known, as in `Ok(1)`."""
    return isinstance(kind.success, UnknownType) or isinstance(kind.error, UnknownType)


def _whole_result(kinds: Sequence[ResultType]) -> ResultType:
    """Return the type of the arms that say both halves, else the common type of what each arm says."""
    whole = [kind for kind in kinds if not _is_partial(kind)]
    if whole:
        return whole[0]
    sides = zip(*((kind.success, kind.error) for kind in kinds), strict=True)
    known = [([part for part in side if not isinstance(part, UnknownType)], side[0]) for side in sides]
    return ResultType(*(common_types(parts) if parts else unknown for parts, unknown in known))


class OpenLiteralAnalyzerMixin(AnalyzerBase):
    """Joins the types of arms and gives open literals the type that was found."""

    def _join_arms(self, arms: list[ASTNode], kinds: list[SemanticType]) -> SemanticType:
        """Return the type of a `match` or a ternary whose arms have the types `kinds`.

        An arm that is `None` makes the result an `Option` of the others. A call that returns None is not such an
        arm: it has no value to hold.
        """
        results = [kind for kind in kinds if isinstance(kind, ResultType)]
        if len(results) == len(kinds) and any(map(_is_partial, results)):
            target = _whole_result(results)
            if _is_partial(target):
                return target  # Each arm is `Ok(...)`, or each is `Err(...)`: what is around them can complete it.
            for arm in arms:
                self._complete_result(arm, target)
            kinds = [self._node_type(arm) for arm in arms]
        entered = self._enter_place(arms, kinds, self._expected_expression_type)
        if entered is not None:
            return entered
        absent = [arm.type == ASTType.NONE_LITERAL for arm in arms]
        present = [kind for kind, none in zip(kinds, absent, strict=True) if not none]
        if not any(absent) or not present:
            return common_types(kinds)
        result = common_types(present)
        members = result.members if isinstance(result, UnionType) else (result,)
        holds_none = any(member == NONE or isinstance(member, OptionType) for member in members)
        return result if holds_none else OptionType(result)

    def _complete_result(self, node: ASTNode, target: ResultType) -> None:
        """Give an arm such as `Ok(1)` the error type of the other arms, and one such as `Err('a')` their success type."""
        kind = self._node_type(node)
        if not isinstance(kind, ResultType) or not _is_partial(kind):
            return
        if choices := arms_of(node):
            for choice in choices:
                self._complete_result(choice, target)
            if all(self._node_type(choice) == target for choice in choices):
                self._record_type(node, target)
        elif node.type == ASTType.CALL_EXPRESSION and node.value in {"Ok", "Err"}:
            payload, place = node.children[0], target.success if node.value == "Ok" else target.error
            self._contextualize_literal(payload, place)  # type: ignore[attr-defined]
            actual = self._placed_type(payload, place)  # type: ignore[attr-defined]
            if not self._is_assignable(place, actual, payload):
                self._raise_error(
                    f"{node.value} payload {actual} is not assignable to {place}",
                    payload,
                    TypeMismatchError,
                    code="E0307",
                    note=f"The other arms have the type {target}",
                )
            self._convert_storage(payload, place)
            self._record_type(node, target)

    def _reject_open_result(self, node: ASTNode) -> None:
        """Report an `Ok(...)` whose error type nothing gave, or an `Err(...)` with no success type."""
        if self._contains_unknown(self._node_type(node)):
            missing = "error" if node.value == "Ok" else "success"
            self._raise_error(
                f"Cannot infer the {missing} type of '{node.value}'",
                node,
                code="E0373",
                help=f"Give the value a Result type, such as `let value: Result[int32, string] = {node.value}(...)`",
            )

    def _enter_place(
        self, arms: list[ASTNode], kinds: list[SemanticType], declared: SemanticType | None
    ) -> SemanticType | None:
        """Return the declared type for arms that enter it one by one, since a union cannot hold their values."""
        if declared is None or len(set(kinds)) == 1 or not self._joins_base_values(kinds, declared):
            return None
        fits = all(self._is_assignable(declared, kind, arm) for arm, kind in zip(arms, kinds, strict=True))  # type: ignore[attr-defined]
        return declared if fits else None

    @staticmethod
    def _joins_base_values(kinds: list[SemanticType], declared: SemanticType) -> bool:
        """Tell whether a value that no union holds is beside values of other types, in a place that takes both.

        It is a junction, or a value of the protocol or generic class of the place.
        """
        stores_junction = isinstance(declared, (OptionType, UnionType)) and takes_junction(declared)
        if stores_junction and any(isinstance(kind, JunctionType) for kind in kinds):
            return True
        place, *arms = (kind.inner if isinstance(kind, OptionType) else kind for kind in (declared, *kinds))
        if is_open(declared) or is_row_type(place):
            return False
        if is_protocol_value(place):
            return any(is_protocol_value(arm) and not is_row_type(arm) for arm in arms)
        return isinstance(place, GenericType) and isinstance(place.base, ClassType) and place in arms

    def _type_empty_literal(self, node: ASTNode, expected: SemanticType) -> None:
        """Give an empty literal its declared type, which stays open where a call has yet to infer it."""
        kind = without_call_parameters(expected)
        if is_open(kind):
            self._empty_literals.append(node)
        self._record_type(node, kind)

    def _expected_literal(self, node: ASTNode, kind: SemanticType, unbound: Iterable[str]) -> SemanticType:
        """Return what a literal is expected to be while the type parameters ``unbound`` are not inferred."""
        literal = (
            node.type in COLLECTION_LITERALS
            or node.type in JOINED_VALUES
            or node.type == ASTType.TUPLE_LITERAL
            or builds_result(node)
            or isinstance(kind, EnumType)
            and _names_variant(node)
        )
        return open_parameters(kind, unbound) if literal else kind

    def _close_literal(self, node: ASTNode, target: SemanticType) -> None:
        """Write the type that `target` gives to the open literals inside a value."""
        if node.type == ASTType.MATRIX_LITERAL:
            self._retype_matrix_literal(node, target)  # type: ignore[attr-defined]
            return
        kind = self._node_type(node)
        if not is_open(kind) or target == kind:
            return
        target = without_call_parameters(target)
        while isinstance(target, OptionType):
            target = target.inner
        if isinstance(target, UnionType):
            # Two lists in a union both fit `[]`, and neither is a better guess.
            fitting = [member for member in target.members if can_assign(member, close_type(kind, member))]
            if len(fitting) != 1:
                return
            target = fitting[0]
        closed = close_type(kind, target)
        record = node.metadata.get("open_record")
        if record is not None and isinstance(closed, (EnumType, GenericType)):
            arguments = record.arguments_in(closed.arguments) if record.enum else closed.arguments
            bindings = dict(zip(record.type_parameters, arguments, strict=True))
            self._type_record_literal(node, record, bindings)  # type: ignore[attr-defined]
            return
        for child, slot in self._open_slots(node, closed):
            self._close_literal(child, slot)
        self._record_type(node, closed)

    @staticmethod
    def _open_slots(node: ASTNode, kind: SemanticType) -> list[tuple[ASTNode, SemanticType]]:
        """The parts that give a value its type, each with the type it has when the value is a `kind`."""
        if node.type == ASTType.TERNARY_EXPRESSION:
            return [(branch, kind) for branch in node.children[1:]]
        if node.type == ASTType.MATCH_EXPRESSION:
            return [(arm.children[-1], kind) for arm in node.children]
        if node.type == ASTType.COALESCE_EXPRESSION:
            return [(node.children[0], OptionType(kind)), (node.children[1], kind)]
        if "spread_index" in node.metadata:  # One element of a tuple that a call spreads.
            source = node.metadata["spread_source"]
            return (
                [(source.children[node.metadata["spread_index"]], kind)] if source.type == ASTType.TUPLE_LITERAL else []
            )
        if node.type in {ASTType.SPREAD_EXPRESSION, ASTType.NAMED_ARGUMENT}:
            return [(node.children[0], kind)]
        if isinstance(kind, TupleType) and node.type == ASTType.TUPLE_LITERAL:
            return list(zip(node.children, kind.elements, strict=False))
        if isinstance(kind, MapType) and node.type == ASTType.MAP_LITERAL:
            return [
                pair
                for entry in node.children
                for pair in ((entry.children[0], kind.key), (entry.children[1], kind.value))
            ]
        if isinstance(kind, CollectionType) and node.type in {ASTType.LIST_LITERAL, ASTType.SET_LITERAL}:
            return [
                (child, kind if child.type == ASTType.SPREAD_EXPRESSION else kind.element) for child in node.children
            ]
        if isinstance(kind, ArrayType) and node.type == ASTType.ARRAY_LITERAL:
            return [(child, kind.element) for child in node.children]
        if isinstance(kind, ResultType) and builds_result(node):
            return [(child, kind.success if node.value == "Ok" else kind.error) for child in node.children]
        return []

    def _report_open_literals(self) -> None:
        """Report the empty literals that got no type, unless another error may be the reason."""
        if self.diagnostics:
            return
        for node in self._empty_literals:
            if is_open(self._node_type(node)):
                self._diagnose_open_literal(node)

    def _diagnose_open_literal(self, node: ASTNode) -> None:
        try:
            self._reject_open_literal(node)
        except SemanticError as error:
            self.diagnostics.append(error)

    def _reject_open_literal(self, node: ASTNode, name: str | None = None) -> None:
        """Raise an error when `node`, the value of `name` if it has one, holds an empty literal without a type."""
        literal = self._open_literal(node)
        if literal is None:
            return
        kind = self._node_type(literal)
        if isinstance(kind, EnumType):
            text = str(literal.value)
            owner, _, variant = text.rpartition(".")
            arguments = ("int32" if is_open(argument) else str(argument) for argument in kind.arguments)
            example = f"{owner}[{', '.join(arguments)}]"
        else:
            text, example = _EMPTY_LITERALS[literal.type]  # type: ignore[index]
        source = "a variant" if isinstance(kind, EnumType) else "an empty literal"
        message = (
            f"Cannot infer the type of '{text if name is None else name}'{'' if name is None else f' from {source}'}"
        )
        advice = f"Give it a type, as in `let empty: {example} = {text}`"
        if isinstance(kind, EnumType) and literal.children:
            advice = f"Give its type arguments: write `{example}.{variant}` in place of `{text}`"
        fitting = literal.metadata.get("fitting_members", ())
        note = f"It fits {' and '.join(map(str, fitting))}" if fitting else None
        self._raise_error(message, literal, code="E0373", help=advice, note=note)

    def _open_literal(self, node: ASTNode) -> ASTNode | None:
        """Find the first empty literal inside a value that still has no type."""
        pending = [node]
        variant = None
        while pending:
            part = pending.pop()
            if part.type in _EMPTY_LITERALS and not part.children and is_open(self._node_type(part)):
                return part
            kind = self._node_type(part)
            if part.type == ASTType.RECORD_LITERAL and isinstance(kind, EnumType) and is_open(kind):
                if not part.children:
                    return part
                variant = variant or part  # A field may hold the literal that leaves the type open.
            pending.extend(reversed(part.children))
        return variant

    def unknown_type_error(self) -> SemanticError | None:
        """Return an error for a value that no other check found to have no type; it cannot be compiled."""
        for identity, kind in self.node_types.items():
            if self._contains_unknown(kind):
                token = self._typed_nodes[identity].token
                return SemanticError(
                    "Cannot infer the type of this value",
                    line=token.line if token else None,
                    column=token.column if token else None,
                    code="E0373",
                    help="Give the variable that holds it a declared type",
                )
        return None


def without_call_parameters(kind: SemanticType) -> SemanticType:
    """Open the parts of ``kind`` that name a type parameter of a call, which the call infers later."""
    names = [
        part.name
        for part in component_types(kind)
        if isinstance(part, TypeParameterType) and INSTANCE_MARK in part.name
    ]
    return open_parameters(kind, names) if names else kind


def builds_result(node: ASTNode) -> bool:
    return node.type == ASTType.CALL_EXPRESSION and node.value in {"Ok", "Err"}


def _names_variant(node: ASTNode) -> bool:
    """Tell whether an expression may be a variant of an enum: `Tree.Node { ... }`, or `Tree.Leaf` before a visit."""
    if node.type == ASTType.RECORD_LITERAL:
        return True
    while node.type == ASTType.CLASS_MEMBER_ACCESS and node.children:
        node = node.children[0]
    return node.type == ASTType.CLASS_MEMBER_ACCESS


# How each empty literal is written, and a type to show for it.
_EMPTY_LITERALS = {
    ASTType.LIST_LITERAL: ("[]", "list[int32]"),
    ASTType.SET_LITERAL: ("{}", "map[string, int32]"),
    ASTType.ARRAY_LITERAL: ("![]", "array[int32, 0]"),
}


__all__ = ["OpenLiteralAnalyzerMixin", "builds_result", "without_call_parameters"]
