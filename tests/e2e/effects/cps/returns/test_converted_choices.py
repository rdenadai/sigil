"""A `match` or a ternary whose arms have other types than the place that takes the value.

Coverage program: docs/examples/04-expert/20d-effect-clauses.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DECLARATIONS = """type Small = int32 where 0 <= value <= 100
protocol Named:
    fn name(self) -> string:
        ...
class Base:
    pub tag: string
    fn new(self, tag: string) -> None:
        self.tag = tag
    fn name(self) -> string:
        return self.tag
class Derived(Base):
    fn new(self, tag: string) -> None:
        super(tag)
    override fn name(self) -> string:
        return `d{self.tag}`
class Other(Base):
    fn new(self, tag: string) -> None:
        super(tag)
class Solo:
    pub tag: string
    fn new(self, tag: string) -> None:
        self.tag = tag
    fn name(self) -> string:
        return self.tag
record Row:
    text: string
class Held:
    pub row: Row
    pub text: string
    pub small: int32
    pub child: Derived
    pub port: Small
    fn new(self, row: Row, text: string, small: int32, child: Derived, port: Small) -> None:
        self.row = row
        self.text = text
        self.small = small
        self.child = child
        self.port = port
fn hold(s: string) -> Held:
    return Held(Row { text: `{s}!` }, `{s}!`, 7, Derived(s), 5)
fn grow(n: int32) -> int32:
    return n + 1
"""
# For each type: the value for the text `q`, the value for any other text, what shows it as a string, and what each
# one shows. The variable `held` holds the parts of a value, and `s` is the text.
TYPES = {
    "Union[string, int32]": ("held.small", "held.text", "`{v}`", "7", "a!"),
    "Union[string, Row]": ("held.row", "hold(s).text", "`{v}`", "Row { text: q! }", "a!"),
    "Option[Union[string, int32]]": ("held.small", "held.text", "`{v}`", "7", "a!"),
    "Option[string]": ("None", "held.text", "`{v}`", "None", "a!"),
    "Option[Row]": ("None", "hold(s).row", "`{v}`", "None", "Row { text: a! }"),
    "Option[int64]": ("None", "held.small", "`{v}`", "None", "7"),
    "Option[complex]": ("held.small", "2i", "`{v}`", "7+0i", "0+2i"),
    "Result[string, int32]": ("Err(3)", "Ok(held.text)", "`{v}`", "Err(3)", "Ok(a!)"),
    "Result[Union[string, int32], string]": ("Ok(held.small)", "Ok(held.text)", "`{v}`", "Ok(7)", "Ok(a!)"),
    "int64": ("held.small", "9", "`{v}`", "7", "9"),
    "float64": ("held.small", "1.5", "`{v}`", "7", "1.5"),
    "complex": ("held.small", "2i", "`{v}`", "7+0i", "0+2i"),
    "Base": ("held.child", "Other(s)", "v.name()", "dq", "a"),
    "Option[Base]": ("held.child", "Other(s)", "(v?.name() ?? 'no')", "dq", "a"),
    "Option[Named]": ("held.child", "Solo(s)", "(v?.name() ?? 'no')", "dq", "a"),
    "Callable[int32, int32]": ("grow", "(lambda n: int32 -> int32 => n + held.small)", "`{v(1)}`", "2", "8"),
    "Option[Small]": ("None", "held.port", "`{v}`", "None", "5"),
    "tuple[int64, Option[string]]": ("(1, None)", "(held.small, held.text)", "`{v}`", "(1, None)", "(7, a!)"),
    "list[Union[string, int32]]": ("[held.small]", "[held.text, 1]", "`{v}`", "[7]", "[a!, 1]"),
}
FORMS = {
    "match": "(match s:\n            'q' => {0}\n            _ => {1}\n        )",
    "ternary": "(s == 'q' ? {0} : {1})",
    "match in ternary": "(s == 'q' ? {0} : (match s:\n            'q' => {0}\n            _ => {1}\n        ))",
}
# The places that take the value, in a function that performs and in a clause.
BODIES = {
    "return": "let one = perform G.next(s)\n    return {e}",
    "branch": "let one = perform G.next(s)\n    if one == s:\n        return {e}\n    return {e}",
    "let": "let one = perform G.next(s)\n    let k: {t} = {e}\n    let two = perform G.next(s)\n    return k",
    "assign": "let k: {t} = {e}\n    let one = perform G.next(s)\n    k := {e}\n    return k",
    "perform": "return perform G{n}.give({e})",
    "argument": "return same{n}({e}, perform G.next(s))",
    "capture": "let k: {t} = {e}\n    let one = perform G.next(s)\n    return k",
    "finally": "let k: {t} = {e}\n    try:\n        return perform G{n}.give(k)\n    finally:\n        k := {e}",
}
CLAUSES = {
    "clause resume": "return resume {e}",
    "clause abort": "abort {e}",
    "clause return": "return {e}",
    "return after resume": "let k = resume v\n    return {e}",
    "clause let": "let k: {t} = {e}\n    let j = resume k\n    return k",
}


def test_each_arm_becomes_a_value_of_the_place_that_takes_the_choice(tmp_path: Path) -> None:
    source = DECLARATIONS + "effect G:\n    fn next(s: string) -> string:\n        ...\n"
    main, expected = "fn main() -> None:\n", ""
    number = 0
    for n, (kind, (first, other, shown, for_q, for_a)) in enumerate(TYPES.items()):
        choice = FORMS["match"].format(first, other)
        source += f"effect G{n}:\n    fn give(v: {kind}) -> {kind}:\n        ...\n"
        source += f"fn same{n}(v: {kind}, s: string) -> {kind}:\n    return v\n"
        source += f"fn work{n}(s: string) -> {kind} & {{G{n}}}:\n    let held = hold(s)\n"
        source += f"    let one = perform G{n}.give({choice})\n    return perform G{n}.give(one)\n"
        source += f"fn show{n}(v: {kind}) -> string:\n    return {shown}\n"
        for form, template in FORMS.items():
            places = [*BODIES, *CLAUSES] if n in (0, 12) else ["return", "argument", "clause return"]
            for place in places if form != "match in ternary" else ["return", "clause return"]:
                number += 1
                body = (BODIES.get(place) or CLAUSES[place]).replace("{e}", template.format(first, other))
                body = body.replace("{t}", kind).replace("{n}", str(n))
                if place in BODIES:
                    source += f"fn do{number}(s: string) -> {kind} & {{G, G{n}}}:\n    let held = hold(s)\n    {body}\n"
                    source += f"fn run{number}(s: string) -> {kind}:\n    return handle do{number}(s):\n"
                    source += f"        effect G.next(t) => resume t\n        effect G{n}.give(v) => resume v\n"
                else:
                    clause = f"let held = hold(s)\n    {body}".replace("\n", "\n" + " " * 8)
                    source += f"fn run{number}(s: string) -> {kind}:\n    return handle work{n}(s):\n"
                    source += f"        effect G{n}.give(v):\n            {clause}\n"
                main += f"    print(`{place} {form}: {{show{n}(run{number}('q'))}} {{show{n}(run{number}('a'))}}`)\n"
                expected += f"{place} {form}: {for_q} {for_a}\n"
    run_with_asan(tmp_path, source + main, expected)
