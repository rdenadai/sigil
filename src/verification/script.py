"""The SMT-LIB 2 text of one function, and the integer operations of Sigil in it.

Every operation here has the exact meaning of the code that `src/codegen/expressions/operators.py` and
`src/codegen/casts.py` emit, on bit vectors of the same width. `tests/e2e/verification/test_exact_operations.py`
compares each one with a compiled program for every pair of `int8`.

The same function is written a second time with the integers of mathematics, where a product is easy for a solver and
hard for it on bits. Every number is the one that its bits mean, and an operation that would not fit stopped the
program before. A few operations on bits have no such form, and give a number of which only the type is known.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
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


# More elements than a process can hold: its addresses have 48 bits at most, and an element takes a byte or more.
MOST_LENGTH = 2**48


@dataclass(frozen=True, slots=True)
class Ref:
    """A list or an array that several names can share. The cell has its elements."""

    kind: SemanticType
    cell: int


@dataclass(frozen=True, slots=True)
class Seq:
    """The elements of a list or an array at some moment."""

    kind: SemanticType
    length: Value
    shape: Shape


@dataclass(eq=False, slots=True)
class Unknown:
    """Elements that nobody knows: the ones that were read, with their indices, and what is true for each index."""

    length: Value
    reads: list[tuple[Value, Term]] = field(default_factory=list)
    laws: list[Callable[[Value], None]] = field(default_factory=list)


@dataclass(eq=False, frozen=True, slots=True)
class Items:
    items: tuple[Term, ...]


@dataclass(eq=False, frozen=True, slots=True)
class Changed:
    """The same elements but one, which can be right after the last."""

    base: Seq
    index: Value
    value: Term


@dataclass(eq=False, frozen=True, slots=True)
class Chosen:
    condition: str
    first: Seq
    second: Seq


@dataclass(eq=False, frozen=True, slots=True)
class Joined:
    first: Seq
    second: Seq


Shape = Unknown | Items | Changed | Chosen | Joined
Term = Value | Sum | Hidden | Ref | Seq
Fields = tuple[Term, ...]


@dataclass(frozen=True, slots=True)
class Check:
    """What must hold so that an operation does not stop the program."""

    goal: str
    text: str
    # What a build can leave out when this always holds: "overflow", "zero", "quotient" or "shift".
    trap: str = ""


def limits(kind: SemanticType) -> tuple[int, int]:
    width = WIDTHS[kind]
    return (0, 2**width - 1) if kind == BYTE else (-(2 ** (width - 1)), 2 ** (width - 1) - 1)


def sort(kind: SemanticType) -> str:
    return "Bool" if kind == BOOL else f"(_ BitVec {WIDTHS[kind]})"


def bits(number: int, width: int) -> str:
    return f"(_ bv{number % 2**width} {width})"


def constant(number: int, kind: SemanticType) -> Value:
    return Value(kind, bits(number, WIDTHS[kind]))


def number(value: Value) -> int | None:
    """The number that a literal stands for."""
    if not value.term.startswith("(_ bv") or value.kind == BOOL:
        return None
    lowest, highest = limits(value.kind)
    found = int(value.term[5:].split()[0])
    return found - highest + lowest - 1 if found > highest else found


def whole(value: Value | int) -> str:
    """A value as an integer of mathematics."""
    known = value if isinstance(value, int) else number(value)
    if known is None:
        assert isinstance(value, Value)
        return value.term
    return str(known) if known >= 0 else f"(- {-known})"


def _within(term: str, lowest: int, highest: int) -> str:
    return f"(and (<= {whole(lowest)} {term}) (<= {term} {whole(highest)}))"


def parts(value: Term) -> list[Value]:
    """The numbers and truth values that two equal values have in common."""
    if isinstance(value, Sum):
        return [value.tag, *(part for fields in value.fields for item in fields or () for part in parts(item))]
    if isinstance(value, Seq):
        return [value.length]
    return [value] if isinstance(value, Value) else []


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
        # The same lines with integers of mathematics. A line is empty when nothing there needs its name.
        self.whole_lines: list[str] = []
        # The first line with a value that they do not know, with a product, and with one of two values that nobody knows.
        self.first_unknown: int | None = None
        self.first_product: int | None = None
        self.first_hard_product: int | None = None
        self._names = 0
        # The number of each string of the source, with the empty one first.
        self.texts = {"": 0}
        # The bounds of a term that are narrower than its type, as after a conversion to a wider one.
        self._bounds: dict[str, tuple[int, int]] = {}

    def _limits(self, value: Value) -> tuple[int, int]:
        if (known := number(value)) is not None:
            return known, known
        return self._bounds.get(value.term, limits(value.kind))

    def _name(self, prefix: str) -> str:
        self._names += 1
        return f"{prefix}{self._names}"

    @property
    def names(self) -> int:
        """The number of the last name."""
        return self._names

    def _add(self, line: str, whole_line: str) -> None:
        self.lines.append(line)
        self.whole_lines.append(whole_line)

    @staticmethod
    def _declaration(name: str, kind: SemanticType) -> str:
        return f"(declare-fun {name} () Int) (assert {_within(name, *limits(kind))})"

    def declare(self, kind: SemanticType) -> Value:
        """Return a value of which only the type is known."""
        name = self._name("v")
        line = f"(declare-fun {name} () {sort(kind)})"
        self._add(line, line if kind == BOOL else self._declaration(name, kind))
        return Value(kind, name)

    def define(self, kind: SemanticType, term: str, exact: str | None = None) -> Value:
        """Give a term a name, so that no text grows with the number of its uses.

        `exact` is the term with integers of mathematics, or nothing when the name has no use there. Without it a truth
        value has the same text, and a number is not known.
        """
        if not term.startswith("(") or term.startswith("(_ bv"):
            return Value(kind, term)
        name = self._name("t")
        if exact is None and kind != BOOL:
            self.first_unknown = len(self.lines) if self.first_unknown is None else self.first_unknown
            second = self._declaration(name, kind)
        else:
            text = term if exact is None else exact
            second = f"(define-fun {name} () {'Bool' if kind == BOOL else 'Int'} {text})" if text else ""
        self._add(f"(define-fun {name} () {sort(kind)} {term})", second)
        return Value(kind, name)

    def add_fact(self, term: str) -> None:
        self._add(f"(assert {term})", f"(assert {term})")

    def _check(self, goal: str, exact: str, text: str, trap: str = "") -> Check:
        return Check(self.define(BOOL, goal, exact).term, text, trap)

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
        if isinstance(first, Seq):
            length = self.choose(condition, first.length, second.length)
            same = first.shape is second.shape
            return Seq(first.kind, length, first.shape if same else Chosen(condition, first, second))
        if isinstance(first, Sum):
            fields = []
            for one, other in zip(first.fields, second.fields, strict=True):
                if one is None or other is None:
                    # Only one of the two can be this case, so only its fields can be read.
                    fields.append(one or other)
                else:
                    fields.append(tuple(self.choose(condition, *pair) for pair in zip(one, other, strict=True)))
            return Sum(first.kind, self.choose(condition, first.tag, second.tag), tuple(fields))
        exact = f"(ite {condition} {whole(first)} {whole(second)})"
        return self.define(first.kind, f"(ite {condition} {first.term} {second.term})", exact)

    # Integers.

    def widen(self, value: Value, kind: SemanticType) -> Value:
        """Convert an integer to a type that holds every value of its own."""
        if value.kind == kind:
            return value
        if (known := number(value)) is not None:
            return constant(known, kind)
        result = self.define(
            kind, _extend(value.term, WIDTHS[kind] - WIDTHS[value.kind], signed=value.kind != BYTE), whole(value)
        )
        self._bounds[result.term] = self._limits(value)
        return result

    def arithmetic(self, operator: str, left: Value, right: Value) -> tuple[Value, Check]:
        """`+`, `-` and `*`, which stop the program when the result does not fit."""
        kind, width = left.kind, WIDTHS[left.kind]
        more = width if operator == "*" else 1
        signed = kind != BYTE
        name = _ARITHMETIC[operator]
        if operator == "*":
            if self.first_product is None:
                self.first_product = len(self.lines)
            if self.first_hard_product is None and number(left) is None and number(right) is None:
                self.first_hard_product = len(self.lines)
        exact = f"({operator} {whole(left)} {whole(right)})"
        result = self.define(kind, f"({name} {left.term} {right.term})", exact)
        text = f"this {_WORDS[operator]} fits {kind}"
        ends = [_exact(operator, one, other) for one in self._limits(left) for other in self._limits(right)]
        lowest, highest = limits(kind)
        if lowest <= min(ends) and max(ends) <= highest:
            # It always fits, as a product of two `int32` in `int64`, which is hard for a solver.
            self._bounds[result.term] = min(ends), max(ends)
            return result, Check("true", text, "overflow")
        sides = " ".join(_extend(side.term, more, signed=signed) for side in (left, right))
        goal = f"(= {_extend(result.term, more, signed=signed)} ({name} {sides}))"
        return result, self._check(goal, _within(result.term, lowest, highest), text, "overflow")

    def division(self, operator: str, left: Value, right: Value) -> tuple[Value, list[Check]]:
        """`//` and `%` of signed integers, which round the quotient down."""
        kind, width = left.kind, WIDTHS[left.kind]
        zero, minus_one = bits(0, width), bits(-1, width)
        checks = [
            self._check(
                f"(distinct {right.term} {zero})", f"(distinct {whole(right)} 0)", "this divisor is not 0", "zero"
            )
        ]
        divisor = right
        if operator == "%":
            divisor = self.define(kind, f"(ite (= {right.term} {minus_one}) {bits(1, width)} {right.term})", "")
        else:
            lowest = bits(-(2 ** (width - 1)), width)
            overflows = f"(and (= {left.term} {lowest}) (= {right.term} {minus_one}))"
            edge = f"(not (and (= {whole(left)} {whole(limits(kind)[0])}) (= {whole(right)} (- 1))))"
            checks.append(self._check(f"(not {overflows})", edge, f"this quotient fits {kind}", "quotient"))
        remainder = self.define(kind, f"(bvsrem {left.term} {divisor.term})", "").term
        adjust = self.define(
            BOOL,
            f"(and (distinct {remainder} {zero}) (bvslt (bvxor {remainder} {divisor.term}) {zero}))",
            "",
        ).term
        if operator == "%":
            result = f"(ite {adjust} (bvadd {remainder} {divisor.term}) {remainder})"
        else:
            quotient = self.define(kind, f"(bvsdiv {left.term} {divisor.term})", "").term
            result = f"(ite {adjust} (bvsub {quotient} {bits(1, width)}) {quotient})"
        rounded = self.define(kind, result, self._rounded(operator, left, right))
        if operator == "%" and number(right) is None:
            # What is true of every remainder. A solver finds it only after a long search.
            above = f"(and (bvsle {zero} {rounded.term}) (bvslt {rounded.term} {right.term}))"
            below = f"(and (bvsle {rounded.term} {zero}) (bvslt {right.term} {rounded.term}))"
            bound = f"(ite (bvsgt {right.term} {zero}) {above} (or (= {right.term} {zero}) {below}))"
            self._add(f"(assert {bound})", "")
        return rounded, checks

    @staticmethod
    def _rounded(operator: str, left: Value, right: Value) -> str:
        """`div` and `mod` of the solver round down when the divisor is positive."""
        up = f"({'div' if operator == '//' else 'mod'} {whole(left)} {whole(right)})"
        down = f"(div (- {whole(left)}) (- {whole(right)}))"
        if operator == "%":
            down = f"(- (mod (- {whole(left)}) (- {whole(right)})))"
        known = number(right)
        if known is None:
            return f"(ite (> {right.term} 0) {up} {down})"
        return up if known > 0 else down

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
            check = self._check(
                f"(bvult {right.term} {bits(most, width)})",
                _within(whole(right), 0, most - 1),
                f"this shift count is from 0 to {most - 1}",
                "shift",
            )
            return self.define(kind, f"({_SHIFTS[operator]} {left.term} {right.term})"), [check]
        return self.define(kind, f"({_BITS[operator]} {left.term} {right.term})"), []

    def negate(self, value: Value) -> tuple[Value, Check]:
        lowest = bits(limits(value.kind)[0], WIDTHS[value.kind])
        edge = f"(distinct {whole(value)} {whole(limits(value.kind)[0])})"
        check = self._check(
            f"(distinct {value.term} {lowest})", edge, f"this negated value fits {value.kind}", "overflow"
        )
        return self.define(value.kind, f"(bvneg {value.term})", f"(- {whole(value)})"), check

    def complement(self, value: Value) -> Value:
        return self.define(value.kind, f"(bvnot {value.term})", f"(- (- {whole(value)}) 1)")

    def compare(self, operator: str, left: Value, right: Value) -> Value:
        if operator in {"==", "!="}:
            name = "=" if operator == "==" else "distinct"
            return self.define(BOOL, f"({name} {left.term} {right.term})", f"({name} {whole(left)} {whole(right)})")
        name = {"<": "lt", "<=": "le", ">": "gt", ">=": "ge"}[operator]
        sign = "u" if left.kind == BYTE else "s"
        exact = f"({operator} {whole(left)} {whole(right)})"
        return self.define(BOOL, f"(bv{sign}{name} {left.term} {right.term})", exact)

    def step(self, value: Value, change: int) -> Value:
        """The next value of a range. Whoever uses it knows that it fits."""
        term = f"(bvadd {value.term} {bits(change, WIDTHS[value.kind])})"
        return self.define(value.kind, term, f"(+ {whole(value)} {whole(change)})")

    def cast(self, value: Value, kind: SemanticType) -> tuple[Value, list[Check]]:
        """An explicit conversion. One to a narrower type drops bits; only one to a byte can stop the program."""
        if value.kind == kind:
            return value, []
        if kind == BOOL:
            return self.compare("!=", value, constant(0, value.kind)), []
        width = WIDTHS[kind]
        source = WIDTHS[value.kind]
        checks = []
        if kind == BYTE:
            inside = f"(bvsge {value.term} {bits(0, source)})"
            if source > 8:
                inside = f"(and {inside} (bvslt {value.term} {bits(256, source)}))"
            checks.append(self._check(inside, _within(whole(value), 0, 255), "this value fits byte"))
        if source < width:
            return self.widen(value, kind), checks
        term = value.term if source == width else f"((_ extract {width - 1} 0) {value.term})"
        exact = whole(value)
        if kind != BYTE:
            half = 2 ** (width - 1)
            exact = f"(- (mod (+ {exact} {half}) {2 * half}) {half})"
        return self.define(kind, term, exact), checks


__all__ = [
    "COMPARISONS",
    "MOST_LENGTH",
    "OPERATORS",
    "WIDTHS",
    "Check",
    "Script",
    "Value",
    "boolean",
    "constant",
    "limits",
    "number",
    "sort",
]
