"""Values with cases, `Option`, `Result` and enums, and the code that makes and reads them.

Such a value is a tag and the fields of each case. A case that the value can never be has no fields. A field that has no
exact translation, as a float, is hidden: a program can carry it around, but whoever reads it is not verified.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import reduce
from typing import Any

from src.analyzer.unary_ternary import signed_integer_literal
from src.analyzer.types import (
    BOOL,
    BYTE,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    EnumType,
    OptionType,
    ResultType,
    SemanticType,
)
from src.analyzer.symbols import source_names
from src.lexer import TokenOperator
from src.parser.schema import ASTNode, ASTType
from src.verification.program import NotModelled, is_list, is_product
from src.verification.script import (
    WIDTHS,
    Fields,
    Hidden,
    Ref,
    Script,
    Seq,
    Sum,
    Term,
    Value,
    boolean,
    constant,
    limits,
)
from src.verification.sequences import FROZEN, SHARED

ABSENT, PRESENT = range(2)
# What a value of a type that holds itself, or many others, shows of them.
_MOST_DEPTH = 3
_MOST_CASES = limits(BYTE)[1]


def is_sum(kind: SemanticType) -> bool:
    return isinstance(kind, (OptionType, ResultType, EnumType)) or is_product(kind)


class SumsMixin:
    script: Script
    path: str

    def _declared(self: Any, kind: SemanticType, depth: int = 0, lists: str = SHARED) -> Term:
        """A value of which only the type is known, and the facts that its type gives.

        `lists` tells what its lists are: objects of their own, copies that never change, or parts of another list.
        """
        wide = kind.wide or kind
        if wide == NONE:
            return Hidden(NONE, "none")
        if is_product(wide):
            value: Term = Sum(wide, constant(0, BYTE), (self._fields(wide, constant(0, BYTE), 0, depth, FROZEN),))
            self._assume_invariant(wide, value)
        elif is_sum(wide) and depth < _MOST_DEPTH:
            known = self.program.cases(wide)
            if len(known) > _MOST_CASES:
                raise NotModelled("an enum with that many variants")
            tag = self.script.declare(BYTE)
            self._assume(self.script.compare("<", tag, constant(len(known), BYTE)).term)
            fields = tuple(self._fields(wide, tag, index, depth + 1, lists) for index in range(len(known)))
            value = Sum(wide, tag, fields)
        elif wide == BOOL or wide in WIDTHS:
            value = self.script.declare(wide)
        elif is_list(wide):
            value = self._unknown_list(wide, lists)
        elif wide == STRING:
            value = self._unknown_text()
        else:
            return self.script.hide(wide)
        self._assume_refinement(kind, value)
        return value

    def _fields(self: Any, kind: SemanticType, tag: Value, index: int, depth: int = 0, lists: str = SHARED) -> Fields:
        """Unknown fields of one case. What their types say of them holds only in that case."""
        path = self.path
        self.path = self.script.both(path, self._is_case(tag, index))
        fields = tuple(
            self._declared(part, depth, FROZEN if isinstance(kind, EnumType) else lists)
            for part in self.program.cases(kind)[index][1].values()
        )
        self.path = path
        return fields

    def _assume_invariant(self: Any, kind: SemanticType, value: Term) -> None:
        """What the `invariant` of a record says of every value of it."""
        symbol = self.program.record(kind)
        declaration = symbol.declaration if symbol is not None else None
        check = declaration.metadata.get("contract_check_symbol") if isinstance(declaration, ASTNode) else None
        if check is None:
            return
        if not self.program.follows(check) or check.type_parameters:
            raise NotModelled(f"the invariant of {source_names(str(kind))}")
        frame = getattr(self, "frame", None)
        with self._trust():
            self._enter(check.declaration, check, [value])
            for child in check.declaration.children:
                if "contract" in child.metadata:
                    self._assume(self._boolean(child.children[0]))
        if frame is not None:
            self.frame = frame

    def _is_case(self, tag: Value, index: int) -> str:
        if tag.term.startswith("(_ bv"):
            return boolean(tag == constant(index, BYTE)).term
        return self.script.compare("==", tag, constant(index, BYTE)).term

    def _built(self: Any, kind: SemanticType, index: int, fields: Fields) -> Sum:
        others = len(self.program.cases(kind))
        return Sum(kind, constant(index, BYTE), tuple(fields if case == index else None for case in range(others)))

    def _outcome(self: Any, node: ASTNode) -> Sum:
        """`Ok(...)` or `Err(...)`."""
        kind = self._kind(node)
        if not isinstance(kind, ResultType) or len(node.children) != 1:
            raise NotModelled(f"the call of '{node.value}'", node)
        index = 0 if node.value == "Ok" else 1
        payload = self._part(node.children[0], kind.success if index == 0 else kind.error)
        return self._built(kind, index, (payload,))

    def _optional(self: Any, value: Term, kind: OptionType, node: ASTNode) -> Sum:
        """A value in a place that may be empty."""
        return self._built(kind, PRESENT, (self._widened(value, self._modelled(kind.inner, node), node),))

    def _present(self: Any, value: Term, node: ASTNode) -> tuple[str, Term]:
        """Whether an `Option` has a value, and that value."""
        if not isinstance(value, Sum) or not isinstance(value.kind, OptionType):
            raise NotModelled(self._name(node), node)
        fields = value.fields[PRESENT] or self._fields(value.kind, value.tag, PRESENT)
        return self._is_case(value.tag, PRESENT), fields[0]

    def _narrowed(self: Any, value: Term, node: ASTNode, kind: SemanticType | None = None) -> Term:
        """The value of an `Option` where the program already knows that there is one."""
        has_value, inner = self._present(value, node)
        if inner.kind != (kind or self._kind(node)):
            raise NotModelled(self._name(node), node)
        self._oblige(has_value, "this value is not None", node)
        return inner

    def _coalesce(self: Any, node: ASTNode) -> Term:
        has_value, inner = self._present(self._any(node.children[0]), node)
        kind = self._kind(node)
        first, second = self._branch(
            has_value,
            lambda: self._widened(inner, kind, node),
            lambda: self._convert(node.children[1], kind),
        )
        return self._merged(has_value, first, second, node)

    def _merged(self: Any, condition: str, first: Term | None, second: Term | None, node: ASTNode) -> Term:
        """The value of a branch. A way that is never taken has none."""
        found = first or second
        if found is None:
            raise NotModelled(self._name(node), node)
        return self._choose(condition, first or found, second or found)

    def _type_test(self: Any, node: ASTNode) -> Value:
        """`value is int32` on an `Option[int32]`."""
        value = self._any(node.children[0])
        has_value, _ = self._present(value, node)
        if str(node.metadata.get("union_select")) != str(value.kind.inner) or node.value != "is":
            raise NotModelled("a test of a type", node)
        return Value(BOOL, has_value)

    def _same(self: Any, left: Term, right: Term, node: ASTNode) -> str:
        """Whether two values are equal: the same case, with the same fields."""
        if left.kind != right.kind:
            optional, held = (left, right) if isinstance(left.kind, OptionType) else (right, left)
            if not isinstance(optional.kind, OptionType) or isinstance(held.kind, OptionType):
                raise NotModelled("a comparison of different types", node)
            left, right = optional, self._widened(held, optional.kind, node)
        if isinstance(left, Value) and isinstance(right, Value):
            return self.script.compare("==", left, right).term
        if isinstance(left, Ref | Seq) and isinstance(right, Ref | Seq):
            return self._same_lists(self._contents(left), self._contents(right), node)
        if not isinstance(left, Sum) or not isinstance(right, Sum):
            if left.kind == NONE:
                return "true"
            raise NotModelled(f"a comparison of values that hold a {left.kind}", node)
        result = "true" if left.tag == right.tag else self.script.compare("==", left.tag, right.tag).term
        for index, (one, other) in enumerate(zip(left.fields, right.fields, strict=True)):
            here = self._is_case(left.tag, index)
            for first, second in zip(one or (), other or ()):
                same = self._same(first, second, node)
                result = self.script.both(result, self.script.either(self.script.negated(here), same))
        return result

    # Matching.

    def _match(self: Any, node: ASTNode, *, has_value: bool) -> Term | None:
        subject = self._unpacked(node.value)
        kind = self._kind(node) if has_value else None

        def with_names(names: dict[str, Term], follow: Callable[[], Any]) -> Any:
            self.frame.scopes.append({})
            for name, value in names.items():
                self._declare(name, value)
            result = follow()
            self.frame.scopes.pop()
            return result

        def arm(index: int) -> Term | None:
            pattern, *guard, body = node.children[index].children
            condition, names = self._pattern(pattern, subject)
            names = self._named(names)
            if guard:
                matched = condition
                condition = self._lazily(
                    matched, lambda: with_names(names, lambda: self._boolean(guard[0])), stops_with=False
                ).term
            result = (lambda: self._convert(body, kind)) if kind is not None else (lambda: self._expression(body))
            if index + 1 == len(node.children):
                self._oblige(condition, "this match covers every value", node)
                return with_names(names, result)
            first, second = self._branch(condition, lambda: with_names(names, result), lambda: arm(index + 1))
            return None if kind is None else self._merged(condition, first, second, node)

        return arm(0)

    def _pattern(self: Any, pattern: ASTNode, value: Term) -> tuple[str, dict[str, Term]]:
        """The condition under which a pattern matches, and the values that it names then."""
        selected = pattern.metadata.get("union_select")
        if selected is not None and isinstance(value, Sum) and isinstance(value.kind, OptionType):
            has_value, inner = self._present(value, pattern)
            if str(selected) != str(value.kind.inner):
                raise NotModelled("a pattern for a part of a type", pattern)
            condition, names = self._pattern(pattern, inner)
            return self.script.both(has_value, condition), names
        if "option_absent" in pattern.metadata:
            has_value, _ = self._present(value, pattern)
            return self.script.negated(has_value), {}
        if "enum_variant" in pattern.metadata or pattern.type == ASTType.STRUCT_PATTERN:
            return self._variant_pattern(pattern, value)
        match pattern.type:
            case ASTType.TUPLE_PATTERN:
                return self._tuple_pattern(pattern, value)
            case ASTType.WILDCARD_PATTERN:
                return "true", {}
            case ASTType.IDENTIFIER_PATTERN:
                return "true", {str(pattern.value): value}
            case ASTType.TYPE_PATTERN if selected is not None:
                return self._pattern(pattern.children[0], value)
            case ASTType.BINDING_PATTERN:
                condition, names = self._pattern(pattern.children[0], value)
                return condition, {**names, str(pattern.value): value}
            case ASTType.OR_PATTERN:
                return reduce(self._either_pattern, [self._pattern(child, value) for child in pattern.children])
            case ASTType.RESULT_PATTERN if isinstance(value, Sum) and isinstance(value.kind, ResultType):
                return self._case_pattern(value, 0 if pattern.value == "Ok" else 1, {0: pattern.children[0]})
            case ASTType.RANGE_PATTERN if isinstance(value, Value) and value.kind in {INT8, INT32, INT64}:
                first, last = (signed_integer_literal(end) for end in pattern.children)
                if first is None or last is None:
                    raise NotModelled("this range", pattern)
                operator = "<=" if pattern.value == TokenOperator.RANGE_INCLUSIVE else "<"
                above = self.script.compare("<=", constant(first, value.kind), value).term
                return self.script.both(
                    above, self.script.compare(operator, value, constant(last, value.kind)).term
                ), {}
            case ASTType.STRING_LITERAL:
                return self._same(value, self._literal(pattern), pattern), {}
            case ASTType.INTEGER_LITERAL | ASTType.BOOLEAN_LITERAL | ASTType.BYTE_LITERAL | ASTType.UNARY_EXPRESSION:
                return self._same(value, self._value(pattern), pattern), {}
        raise NotModelled("this pattern", pattern)

    def _either_pattern(
        self: Any, first: tuple[str, dict[str, Term]], second: tuple[str, dict[str, Term]]
    ) -> tuple[str, dict[str, Term]]:
        condition, names = first
        other, others = second
        merged = {name: self._choose(condition, value, others[name]) for name, value in names.items()}
        return self.script.either(condition, other), merged

    def _variant_pattern(self: Any, pattern: ASTNode, value: Term) -> tuple[str, dict[str, Term]]:
        if (
            not isinstance(value, Sum)
            or not isinstance(value.kind, EnumType)
            and self.program.record(value.kind) is None
        ):
            raise NotModelled("this pattern", pattern)
        name = pattern.metadata.get("enum_variant", "")
        index, fields = next(
            (index, list(parts)) for index, (case, parts) in enumerate(self.program.cases(value.kind)) if case == name
        )
        inner = {}
        for child in pattern.children:
            if child.type != ASTType.REST_PATTERN:
                inner[fields.index(str(child.value))] = child.children[0]
            elif child.value != "_":
                raise NotModelled("the rest of a record", child)
        return self._case_pattern(value, index, inner)

    def _case_pattern(self: Any, value: Sum, index: int, inner: dict[int, ASTNode]) -> tuple[str, dict[str, Term]]:
        condition = self._is_case(value.tag, index)
        # A case that the value can never be has no fields, but the names in its pattern still need values.
        fields = value.fields[index] or self._fields(value.kind, value.tag, index)
        names: dict[str, Term] = {}
        for position, pattern in inner.items():
            matched, found = self._pattern(pattern, fields[position])
            condition = self.script.both(condition, matched)
            names |= found
        return condition, names


__all__ = ["SumsMixin", "is_sum"]
