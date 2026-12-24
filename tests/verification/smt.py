"""Run the SMT-LIB 2 definitions of a script as Python functions, which is fast enough for every pair of `int8`.

The meaning of each operator is that of the SMT-LIB theory of bit vectors. `test_exact_operations.py` also compares
these functions with the solver.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

_TOKEN = re.compile(r"[()]|[^\s()]+")
_COMPARE = {"bvslt": "<", "bvsle": "<=", "bvsgt": ">", "bvsge": ">="}
_COMPARE |= {name.replace("bvs", "bvu"): sign for name, sign in _COMPARE.items()}
_WRAPPED = {"bvadd": "+", "bvsub": "-", "bvmul": "*"}
_BITS = {"bvand": "&", "bvor": "|", "bvxor": "^"}


def _read(text: str) -> Any:
    stack: list[list[Any]] = [[]]
    for token in _TOKEN.findall(text):
        if token == "(":
            stack.append([])
        elif token == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(token)
    return stack[0][0]


def _signed(value: int, width: int) -> int:
    return value - (1 << width) if value >> (width - 1) else value


def _divide(left: int, right: int, width: int) -> int:
    one, other = _signed(left, width), _signed(right, width)
    if other == 0:
        return 1 if one < 0 else (1 << width) - 1
    quotient = abs(one) // abs(other)
    return (quotient if (one < 0) == (other < 0) else -quotient) % (1 << width)


def _remainder(left: int, right: int, width: int) -> int:
    one, other = _signed(left, width), _signed(right, width)
    if other == 0:
        return left
    remainder = abs(one) % abs(other)
    return (-remainder if one < 0 else remainder) % (1 << width)


class _Translator:
    def __init__(self, widths: dict[str, int]) -> None:
        self.widths = widths  # A width of 0 is a Bool.

    def term(self, item: Any) -> tuple[str, int]:
        if isinstance(item, str):
            return (item.capitalize(), 0) if item in {"true", "false"} else (item, self.widths[item])
        head, *rest = item
        if head == "_":
            return rest[0].removeprefix("bv"), int(rest[1])
        if isinstance(head, list):
            return self._indexed(head, *self.term(rest[0]))
        parts = [self.term(part) for part in rest]
        codes = [code for code, _ in parts]
        width = parts[0][1]
        mask = (1 << width) - 1
        if head == "ite":
            return f"({codes[1]} if {codes[0]} else {codes[2]})", parts[1][1]
        assert all(part[1] == width for part in parts), item
        if head in {"=", "distinct", "=>", "not", "and", "or"}:
            return {
                "=": lambda: f"({codes[0]} == {codes[1]})",
                "distinct": lambda: f"({codes[0]} != {codes[1]})",
                "=>": lambda: f"(not {codes[0]} or {codes[1]})",
                "not": lambda: f"(not {codes[0]})",
                "and": lambda: f"({' and '.join(codes)})",
                "or": lambda: f"({' or '.join(codes)})",
            }[head](), 0
        if head in _COMPARE:
            sides = [f"_signed({code}, {width})" for code in codes] if head[2] == "s" else codes
            return f"({sides[0]} {_COMPARE[head]} {sides[1]})", 0
        if head in _WRAPPED:
            return f"(({codes[0]} {_WRAPPED[head]} {codes[1]}) & {mask})", width
        if head in _BITS:
            return f"({codes[0]} {_BITS[head]} {codes[1]})", width
        if head == "bvneg":
            return f"(-{codes[0]} & {mask})", width
        if head == "bvnot":
            return f"(~{codes[0]} & {mask})", width
        if head == "bvshl":
            return f"((({codes[0]} << {codes[1]}) & {mask}) if {codes[1]} < {width} else 0)", width
        if head == "bvlshr":
            return f"(({codes[0]} >> {codes[1]}) if {codes[1]} < {width} else 0)", width
        name = {"bvsdiv": "_divide", "bvsrem": "_remainder"}[head]
        return f"{name}({codes[0]}, {codes[1]}, {width})", width

    @staticmethod
    def _indexed(head: list[str], code: str, width: int) -> tuple[str, int]:
        name, *numbers = head[1:]
        first = int(numbers[0])
        if name == "extract":
            assert numbers[1] == "0"
            return f"({code} & {(1 << (first + 1)) - 1})", first + 1
        if name == "zero_extend":
            return code, width + first
        assert name == "sign_extend"
        return f"(_signed({code}, {width}) & {(1 << (width + first)) - 1})", width + first


_WHOLE = {"=": "==", "distinct": "!=", "div": "//", "mod": "%"} | {sign: sign for sign in ("<", "<=", ">", ">=")}


def _whole_term(item: Any) -> str:
    """A term with integers of mathematics. `div` and `mod` are those of Python for the positive divisors here."""
    if isinstance(item, str):
        return item.capitalize() if item in {"true", "false"} else item
    head, *rest = item
    if head == "_":  # Only the result of a function has a literal with its bits.
        return str(rest[0].removeprefix("bv"))
    parts = [_whole_term(part) for part in rest]
    if head == "ite":
        return f"({parts[1]} if {parts[0]} else {parts[2]})"
    if head == "not" or head == "-" and len(parts) == 1:
        return f"({head} {parts[0]})"
    if head == "=>":
        return f"(not {parts[0]} or {parts[1]})"
    return f"({f' {_WHOLE.get(head, head)} '.join(parts)})"


def compile_whole_terms(parameters: list[str], lines: list[str], *terms: str) -> Callable[..., tuple[int, ...]]:
    """The same for definitions with integers of mathematics. A name whose value nobody asks for may divide by 0."""
    source = [f"def run({', '.join(parameters)}):"]
    for line in filter(None, lines):
        _, name, _, _, value = _read(line)
        source += [
            "    try:",
            f"        {name} = {_whole_term(value)}",
            "    except ZeroDivisionError:",
            f"        {name} = 0",
        ]
    results = ", ".join(_whole_term(_read(f"{term} ") if "(" in term else term) for term in terms)
    names: dict[str, Any] = {}
    exec("\n".join((*source, f"    return ({results},)")), names)  # noqa: S102
    return names["run"]


def compile_terms(widths: dict[str, int], lines: list[str], *terms: str) -> Callable[..., tuple[int, ...]]:
    """Return a function of the variables in `widths` that gives the values of `terms`, after the definitions."""
    parameters = ", ".join(widths)
    translator = _Translator(dict(widths))
    body = []
    for line in lines:
        _, name, _, sort, value = _read(line)
        body.append(f"    {name} = {translator.term(value)[0]}")
        translator.widths[name] = 0 if sort == "Bool" else int(sort[2])
    results = ", ".join(translator.term(_read(f"{term} ") if "(" in term else term)[0] for term in terms)
    source = "\n".join((f"def run({parameters}):", *body, f"    return ({results},)"))
    names: dict[str, Any] = {"_signed": _signed, "_divide": _divide, "_remainder": _remainder}
    exec(source, names)  # noqa: S102
    return names["run"]


__all__ = ["compile_terms", "compile_whole_terms"]
