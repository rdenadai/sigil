"""The type that a match with equalities must have, for each place and each way to use its value.

For docs/examples/03-advanced/15h-gadts.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import run_with_asan

HEAD = """effect Log:
    fn note(text: string) -> int32:
        ...
enum Fixed[T]:
    A { v: int32 } -> Fixed[int32]
    B
enum Some[T]:
    A { v: int32 } -> Some[int32]
    L { items: list[T] } -> Some[list[T]]
    B
fn ok[X](x: X) -> Result[X, string]:
    return Ok(x)
fn same[X](x: X) -> X:
    return x
fn second[X](x: X, y: X) -> X:
    return y
"""
HANDLED = "\n        effect Log.note(text):\n            return resume 1\n"


def match(*arms: str) -> str:
    return "(match e:\n" + "".join(f"        {arm}\n" for arm in arms) + "    )"


# In a match that is only a part of the value, the type of the place says nothing about the arms.
NUMBER = match("A { v } => v", "B => 2")
CONCRETE = {
    "direct": NUMBER,
    "left": f"{NUMBER} + 2",
    "right": f"2 + {NUMBER}",
    "minus": f"-{NUMBER}",
    "cast": f"int64({NUMBER} + 1)",
    "whole cast": f"int64({NUMBER})",
    "try": f"try {match('A { v } => ok(v)', 'B => ok(2)')}",
    "handle": f"handle {NUMBER}:{HANDLED}",
    "ternary": f"true ? {NUMBER} : 7",
    "fallback": f"absent ?? {NUMBER}",
    "not": f"not {match('A { v } => v == 4', 'B => false')}",
    "equal": f"{NUMBER} == 2",
    "chain": f"1 < {NUMBER} < 3",
}
# What each form gives for `A { v: 4 }` and for `B`; the others give these two numbers.
RESULTS = {
    "left": (6, 4),
    "right": (6, 4),
    "minus": (-4, -2),
    "cast": (5, 3),
    "not": ("false", "true"),
    "equal": ("false", "true"),
    "chain": ("false", "true"),
}
PLACES = {
    "return": "    return Ok({})\n",
    "typed let": "    let a: {kind} = {}\n    return Ok(a)\n",
    "let": "    let a = {}\n    return Ok(a)\n",
    "assignment": "    let a: {kind} = {start}\n    a := {}\n    return Ok(a)\n",
    "argument": "    return Ok(second({start}, {}))\n",
    "element": "    let a: list[{kind}] = [{}]\n    return Ok(a.get(0))\n",
}


def fill(place: str, value: str, kind: str, start: str) -> str:
    return PLACES[place].replace("{kind}", kind).replace("{start}", start).replace("{}", value)


@pytest.mark.parametrize("kind", ["int32", "int64", "Option[int32]", "Union[int32, string]"])
def test_a_place_with_a_type_of_its_own(tmp_path: Path, kind: str) -> None:
    functions, calls, expected = "", "", ""
    for place in PLACES:
        for index, (form, value) in enumerate(CONCRETE.items()):
            of_place = "bool" if form in {"not", "equal", "chain"} else "int64" if "cast" in form else "int32"
            if place == "argument" and kind != of_place or kind != "int64" and of_place == "int64" and place != "let":
                continue
            wanted = of_place if of_place == "bool" or place == "let" else kind
            start = {"int64": "int64(5)", "bool": "true"}.get(wanted, "5")
            name = f"f{list(PLACES).index(place)}_{index}"
            functions += f"fn {name}[T](e: Fixed[T], absent: Option[int32]) -> Result[{wanted}, string]:\n"
            functions += fill(place, value, wanted, start)
            calls += f"    print('{form}')\n    print({name}(Fixed.A {{ v: 4 }}, None))\n"
            calls += f"    print({name}(Fixed[string].B, None))\n"
            first, last = RESULTS.get(form, (4, 2))
            expected += f"{form}\nOk({first})\nOk({last})\n"
    run_with_asan(tmp_path, f"{HEAD}{functions}fn main() -> None:\n{calls}", expected)


OPEN = {
    "direct": match("A { v } => v", "L { items } => items", "B => x"),
    "try": f"try {match('A { v } => Ok(v)', 'L { items } => ok(items)', 'B => Ok(x)')}",
    "handle": f"handle {match('A { v } => v', 'L { items } => items', 'B => x')}:{HANDLED}",
    "ternary": f"true ? {match('A { v } => v', 'L { items } => items', 'B => x')} : x",
    "nested": match(
        "B => x", "_ => match e:\n            A { v } => v\n            L { items } => items\n            B => x"
    ),
}


@pytest.mark.parametrize(("kind", "wrapped"), [("T", False), ("Option[T]", True)])
def test_a_place_that_names_a_type_parameter(tmp_path: Path, kind: str, wrapped: bool) -> None:
    functions, calls, expected = "", "", ""
    for place in PLACES:
        for index, (form, value) in enumerate(OPEN.items()):
            if place == "let" or form == "try" and wrapped or place == "argument" and wrapped:
                continue
            name = f"f{list(PLACES).index(place)}_{index}"
            functions += f"fn {name}[T](e: Some[T], x: T) -> Result[{kind}, string]:\n{fill(place, value, kind, 'x')}"
            calls += f"    print({name}(Some.A {{ v: 4 }}, 5))\n"
            calls += f"    print({name}(Some.L {{ items: ['a'] }}, ['b']))\n    print({name}(Some[bool].B, true))\n"
            expected += "Ok(4)\nOk([a])\nOk(true)\n"
    run_with_asan(tmp_path, f"{HEAD}{functions}fn main() -> None:\n{calls}", expected)


def test_a_match_that_is_an_operand_keeps_the_width_of_its_arms(tmp_path: Path) -> None:
    source = f"""{HEAD}fn wide[T](e: Fixed[T]) -> int64:
    let total: int64 = 1
    total += int64({match("A => 2147483647", "B => 2")})
    return total + int64({match("A { v } => v", "B => 2")} + 1)
fn untyped[T](e: Fixed[T]) -> Result[int32, string]:
    let a = try {match("A { v } => ok(v)", "B => ok(2)")}
    let s = handle {NUMBER}:{HANDLED}
    return Ok(a + s)
fn main() -> None:
    print(wide(Fixed.A {{ v: 1 }}))
    print(wide(Fixed[string].B))
    print(untyped(Fixed.A {{ v: 1 }}))
"""
    run_with_asan(tmp_path, source, "2147483650\n6\nOk(2)\n")
