"""The SMT-LIB 2 text of one function, and the integer operations of Sigil in it.

Every operation here has the exact meaning of the code that `src/codegen/expressions/operators.py` and
`src/codegen/casts.py` emit, on bit vectors of the same width. `tests/e2e/verification/test_exact_operations.py`
compares each one with a compiled program for every pair of `int8`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.analyzer.types import BOOL, BYTE, INT8, INT32, INT64, SemanticType

WIDTHS: dict[SemanticType, int] = {BYTE: 8, INT8: 8, INT32: 32, INT64: 64}
_WORDS = {"+": "sum", "-": "difference", "*": "product"}
_ARITHMETIC = {"+": "bvadd", "-": "bvsub", "*": "bvmul"}
_BITS = {"&": "bvand", "|": "bvor", "^": "bvxor"}
_SHIFTS = {"<<": "bvshl", ">>": "bvlshr"}
OPERATORS = {*_ARITHMETIC, *_BITS, *_SHIFTS, "//", "%"}
COMPARISONS = {"==", "!=", "<", "<=", ">", ">="}


@dataclass(frozen=True, slots=True)
class Value:
    """A value of the program: the name or the literal that has it in the script."""

    kind: SemanticType
    term: str


@dataclass(frozen=True, slots=True)
class Hidden:
    """A value that the solver does not know. Another name is another value, as far as anyone can tell."""

    kind: SemanticType
    name: str


@dataclass(frozen=True, slots=True)
class Sum:
    """A value with cases: the number of its case, and the fields of each case that it can be."""

    kind: SemanticType
    tag: Value
    fields: tuple[tuple[Term, ...] | None, ...]


Term = Value | Sum | Hidden
Fields = tuple[Term, ...]


@dataclass(frozen=True, slots=True)
class Check:
    """What must hold so that an operation does not stop the program."""

    goal: str
    text: str


def limits(kind: SemanticType) -> tuple[int, int]:
    width = WIDTHS[kind]
    return (0, 2**width - 1) if kind == BYTE else (-(2 ** (width - 1)), 2 ** (width - 1) - 1)


def sort(kind: SemanticType) -> str:
    return "Bool" if kind == BOOL else f"(_ BitVec {WIDTHS[kind]})"


def bits(number: int, width: int) -> str:
    return f"(_ bv{number % 2**width} {width})"


def constant(number: int, kind: SemanticType) -> Value:
    return Value(kind, bits(number, WIDTHS[kind]))


def boolean(value: bool) -> Value:
    return Value(BOOL, "true" if value else "false")


def _extend(term: str, more: int, *, signed: bool) -> str:
    return f"((_ {'sign' if signed else 'zero'}_extend {more}) {term})"


def _exact(operator: str, left: int, right: int) -> int:
    if operator == "*":
        return left * right
    return left + right if operator == "+" else left - right


class Script:
    """Declarations, definitions and facts, in the order in which the program makes them."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self._names = 0
        # The bounds of a term that are narrower than its type, as after a conversion to a wider one.
        self._bounds: dict[str, tuple[int, int]] = {}

    def _limits(self, value: Value) -> tuple[int, int]:
        if value.term.startswith("(_ bv"):
            number = int(value.term[5:].split()[0])
            lowest, highest = limits(value.kind)
            return (number - highest + lowest - 1,) * 2 if number > highest else (number, number)
        return self._bounds.get(value.term, limits(value.kind))

    def _name(self, prefix: str) -> str:
        self._names += 1
        return f"{prefix}{self._names}"

    def declare(self, kind: SemanticType) -> Value:
        """Return a value of which only the type is known."""
        name = self._name("v")
        self.lines.append(f"(declare-fun {name} () {sort(kind)})")
        return Value(kind, name)

    def define(self, kind: SemanticType, term: str) -> Value:
        """Give a term a name, so that no text grows with the number of its uses."""
        if not term.startswith("(") or term.startswith("(_ bv"):
            return Value(kind, term)
        name = self._name("t")
        self.lines.append(f"(define-fun {name} () {sort(kind)} {term})")
        return Value(kind, name)

    def add_fact(self, term: str) -> None:
        self.lines.append(f"(assert {term})")

    # Conditions.

    def both(self, left: str, right: str) -> str:
        if "false" in (left, right):
            return "false"
        if left == "true":
            return right
        return left if right == "true" else self.define(BOOL, f"(and {left} {right})").term

    def negated(self, term: str) -> str:
        if term in {"true", "false"}:
            return "false" if term == "true" else "true"
        return self.define(BOOL, f"(not {term})").term

    def either(self, left: str, right: str) -> str:
        if "true" in (left, right):
            return "true"
        if left == "false":
            return right
        return left if right == "false" else self.define(BOOL, f"(or {left} {right})").term

    def hide(self, kind: SemanticType) -> Hidden:
        return Hidden(kind, self._name("h"))

    def choose(self, condition: str, first: Any, second: Any) -> Any:
        """The first value under the condition, else the second one of the same type."""
        if first == second or condition == "true":
            return first
        if condition == "false":
            return second
        if isinstance(first, Hidden) or isinstance(second, Hidden):
            return self.hide(first.kind)
        if isinstance(first, Sum):
            fields = []
            for one, other in zip(first.fields, second.fields, strict=True):
                if one is None or other is None:
                    # Only one of the two can be this case, so only its fields can be read.
                    fields.append(one or other)
                else:
                    fields.append(tuple(self.choose(condition, *pair) for pair in zip(one, other, strict=True)))
            return Sum(first.kind, self.choose(condition, first.tag, second.tag), tuple(fields))
        return self.define(first.kind, f"(ite {condition} {first.term} {second.term})")

    # Integers.

    def widen(self, value: Value, kind: SemanticType) -> Value:
        """Convert an integer to a type that holds every value of its own."""
        if value.kind == kind:
            return value
        result = self.define(kind, _extend(value.term, WIDTHS[kind] - WIDTHS[value.kind], signed=value.kind != BYTE))
        self._bounds[result.term] = self._limits(value)
        return result

    def arithmetic(self, operator: str, left: Value, right: Value) -> tuple[Value, Check]:
        """`+`, `-` and `*`, which stop the program when the result does not fit."""
        kind, width = left.kind, WIDTHS[left.kind]
        more = width if operator == "*" else 1
        signed = kind != BYTE
        name = _ARITHMETIC[operator]
        result = self.define(kind, f"({name} {left.term} {right.term})")
        text = f"this {_WORDS[operator]} fits {kind}"
        ends = [_exact(operator, one, other) for one in self._limits(left) for other in self._limits(right)]
        lowest, highest = limits(kind)
        if lowest <= min(ends) and max(ends) <= highest:
            # It always fits, as a product of two `int32` in `int64`, which is hard for a solver.
            self._bounds[result.term] = min(ends), max(ends)
            return result, Check("true", text)
        exact = " ".join(_extend(side.term, more, signed=signed) for side in (left, right))
        goal = f"(= {_extend(result.term, more, signed=signed)} ({name} {exact}))"
        return result, Check(goal, text)

    def division(self, operator: str, left: Value, right: Value) -> tuple[Value, list[Check]]:
        """`//` and `%` of signed integers, which round the quotient down."""
        kind, width = left.kind, WIDTHS[left.kind]
        zero, minus_one = bits(0, width), bits(-1, width)
        checks = [Check(f"(distinct {right.term} {zero})", "this divisor is not 0")]
        divisor = right
        if operator == "%":
            divisor = self.define(kind, f"(ite (= {right.term} {minus_one}) {bits(1, width)} {right.term})")
        else:
            lowest = bits(-(2 ** (width - 1)), width)
            overflows = f"(and (= {left.term} {lowest}) (= {right.term} {minus_one}))"
            checks.append(Check(f"(not {overflows})", f"this quotient fits {kind}"))
        remainder = self.define(kind, f"(bvsrem {left.term} {divisor.term})").term
        adjust = self.define(
            BOOL,
            f"(and (distinct {remainder} {zero}) (bvslt (bvxor {remainder} {divisor.term}) {zero}))",
        ).term
        if operator == "%":
            result = f"(ite {adjust} (bvadd {remainder} {divisor.term}) {remainder})"
        else:
            quotient = self.define(kind, f"(bvsdiv {left.term} {divisor.term})").term
            result = f"(ite {adjust} (bvsub {quotient} {bits(1, width)}) {quotient})"
        return self.define(kind, result), checks

    def binary(
        self, operator: str, left: Value, right: Value, *, most_shift: int | None = None
    ) -> tuple[Value, list[Check]]:
        """An operation on two values of one type. `most_shift` is the first count that a shift refuses."""
        kind, width = left.kind, WIDTHS[left.kind]
        if operator in _ARITHMETIC:
            result, check = self.arithmetic(operator, left, right)
            return result, [check]
        if operator in {"//", "%"}:
            return self.division(operator, left, right)
        if operator in _SHIFTS:
            most = width if most_shift is None else most_shift
            check = Check(f"(bvult {right.term} {bits(most, width)})", f"this shift count is from 0 to {most - 1}")
            return self.define(kind, f"({_SHIFTS[operator]} {left.term} {right.term})"), [check]
        return self.define(kind, f"({_BITS[operator]} {left.term} {right.term})"), []

    def negate(self, value: Value) -> tuple[Value, Check]:
        lowest = bits(limits(value.kind)[0], WIDTHS[value.kind])
        check = Check(f"(distinct {value.term} {lowest})", f"this negated value fits {value.kind}")
        return self.define(value.kind, f"(bvneg {value.term})"), check

    def complement(self, value: Value) -> Value:
        return self.define(value.kind, f"(bvnot {value.term})")

    def compare(self, operator: str, left: Value, right: Value) -> Value:
        if operator in {"==", "!="}:
            return self.define(BOOL, f"({'=' if operator == '==' else 'distinct'} {left.term} {right.term})")
        name = {"<": "lt", "<=": "le", ">": "gt", ">=": "ge"}[operator]
        sign = "u" if left.kind == BYTE else "s"
        return self.define(BOOL, f"(bv{sign}{name} {left.term} {right.term})")

    def cast(self, value: Value, kind: SemanticType) -> tuple[Value, list[Check]]:
        """An explicit conversion. One to a narrower type drops bits; only one to a byte can stop the program."""
        if value.kind == kind:
            return value, []
        if kind == BOOL:
            return self.define(BOOL, f"(distinct {value.term} {bits(0, WIDTHS[value.kind])})"), []
        width = WIDTHS[kind]
        source = WIDTHS[value.kind]
        checks = []
        if kind == BYTE:
            inside = f"(bvsge {value.term} {bits(0, source)})"
            if source > 8:
                inside = f"(and {inside} (bvslt {value.term} {bits(256, source)}))"
            checks.append(Check(inside, "this value fits byte"))
        if source < width:
            return self.widen(value, kind), checks
        term = value.term if source == width else f"((_ extract {width - 1} 0) {value.term})"
        return self.define(kind, term), checks


__all__ = ["COMPARISONS", "OPERATORS", "WIDTHS", "Check", "Script", "Value", "boolean", "constant", "limits", "sort"]
