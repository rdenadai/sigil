"""Who releases a value that goes to `perform`, `resume`, `abort`, a result or a `finally` block.

A field of a new object leaves the object to release, besides the field itself.
Coverage program: docs/examples/04-expert/20d-effect-clauses.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DECLARATIONS = """record Row:
    name: string
    tags: list[string]
record Outer:
    row: Row
    note: string
record Large:
    first: Option[Row]
    page: Pages
record Pages:
    a: Outer
    b: Outer
    c: Outer
    d: Outer
    e: Outer
    f: Outer
class Box:
    pub text: string
    pub row: Row
    fn new(text: string, row: Row):
        self.text = text
        self.row = row
    fn make(self) -> Row:
        return Row { name: self.text, tags: [self.text] }
effect Ask:
    fn ask(s: string) -> string:
        ...
    fn maybe(s: Option[string]) -> Option[string]:
        ...
    fn two(a: string, b: string) -> string:
        ...
    fn tell(s: string) -> None:
        ...
fn mk(s: string) -> Row:
    return Row { name: `{s}!`, tags: [`{s}!`, s] }
fn outer(s: string) -> Outer:
    return Outer { row: mk(s), note: `{s}n` }
fn large(s: string) -> Large:
    let o = outer(s)
    return Large { first: mk(s), page: Pages { a: o, b: o, c: o, d: o, e: o, f: o } }
fn pair(s: string) -> tuple[string, Row]:
    return (`{s}!`, mk(s))
fn box(s: string) -> Box:
    return Box(`{s}!`, mk(s))
fn some(s: string) -> Option[Row]:
    if s == 'none':
        return None
    return mk(s)
fn res(s: string) -> Result[Row, string]:
    return Ok(mk(s))
fn both(a: string, b: string) -> string:
    return `{a}{b}`
fn same(s: string) -> string:
    return s
fn asks() -> string & {Ask}:
    let one = perform Ask.ask('s')
    return both(one, perform Ask.ask('s'))
"""
# Expressions that give `s!` for the text `s` of the variable `s`.
PRODUCERS = {
    "call field": "mk(s).name",
    "deep field": "outer(s).row.name",
    "large field": "large(s).page.d.row.name",
    "list of a field": "mk(s).tags.get(0)",
    "tuple element": """(match pair(s):
                (a, _) => a
            )""",
    "tuple record": """(match pair(s):
                (_, r) => r.name
            )""",
    "method": "box(s).make().name",
    "object field": "box(s).text",
    "object record": "box(s).row.name",
    "coalesce": "(some(s)?.name ?? 'no')",
    "coalesce field": "((some(s) ?? mk('z')).name)",
    "ternary": "(s == 'q' ? 'no' : mk(s).name)",
    "match": """(match s:
                'q' => 'no'
                _ => mk(s).name
            )""",
    "template": "`{mk(s).name}`",
    "list": "[mk(s).name, s].get(0)",
    "list record": "[mk(s)].get(0).name",
    "spread": "Row { ...mk(s), tags: [] }.name",
    "argument": "same(mk(s).name)",
    "held": "held.name",
    "held list": "held.tags.get(0)",
    "held deep": "wide.page.a.row.name",
}
# Bodies of a function that performs, and their results for the value {0}.
BODIES = {
    "perform": ("return perform Ask.ask({e})", "{0}"),
    "perform let": (
        """let x = perform Ask.ask({e})
return x""",
        "{0}",
    ),
    "perform twice": ("return both(perform Ask.ask({e}), perform Ask.ask({e}))", "{0}{0}"),
    "perform two": ("return perform Ask.two({e}, {e})", "{0}{0}"),
    "perform maybe": ("return (perform Ask.maybe({e})) ?? 'no'", "{0}"),
    "perform tell": (
        """perform Ask.tell({e})
return 'told'""",
        "told",
    ),
    "perform nested": ("return perform Ask.ask(perform Ask.ask({e}))", "{0}"),
    "perform loop": (
        """let o = ''
for i in 0..2:
    o := both(o, perform Ask.ask({e}))
return o""",
        "{0}{0}",
    ),
    "return": (
        """let x = perform Ask.ask('k')
return {e}""",
        "{0}",
    ),
    "capture": (
        """let k = {e}
let x = perform Ask.ask('k')
return both(k, x)""",
        "{0}k",
    ),
    "later perform": ("return both({e}, perform Ask.ask('k'))", "{0}k"),
    "earlier perform": ("return both(perform Ask.ask('k'), {e})", "k{0}"),
    "record": (
        """let r = Row { name: perform Ask.ask({e}), tags: [{e}] }
return both(r.name, r.tags.get(0))""",
        "{0}{0}",
    ),
}
# Bodies of a clause of `asks`, which performs two times.
CLAUSES = {
    "resume return": ("return resume {e}", "{0}{0}"),
    "resume let": (
        """let r = resume {e}
return r""",
        "{0}{0}",
    ),
    "resume twice": (
        """let a = resume {e}
let b = resume {e}
return both(a, b)""",
        "{0}{0}{0}{0}{0}{0}{0}{0}",
    ),
    "resume captured": (
        """let k = {e}
let r = resume {e}
return both(k, r)""",
        "{0}{0}{0}{0}",
    ),
    "resume later": ("return both({e}, resume {e})", "{0}{0}{0}{0}"),
    "resume compared": ("return (resume {e}) == 'x' ? 'no' : 'yes'", "yes"),
    "abort": ("abort {e}", "{0}"),
    "abort return": ("return abort {e}", "{0}"),
    "never": ("return {e}", "{0}"),
    "never tell": (
        """let k = {e}
return 'end'""",
        "end",
    ),
    "resume then abort": (
        """let r = resume {e}
return abort {e}""",
        "{0}",
    ),
}
# Statements of a `finally` block, which runs for a resumed copy and for the original. Each prints the value.
CLEANUPS = {
    "let": """let q = {e}
print(q)""",
    "let option": """let q: Option[string] = {e}
print(q ?? 'no')""",
    "call": "print({e})",
    "discard": """same({e})
print('s!')""",
    "assign": """let q = 'q'
q := {e}
print(q)""",
    "method": """log.add({e})
print(log.lines.get(0))""",
    "if": """if {e} == 's!':
    print({e})
else:
    print('no')""",
    "match": """match {e}:
    's!' => print({e})
    _ => print('no')""",
    "for": """for i in 0..1:
    let q = {e}
    print(q)""",
    "loop": """let i = 0
loop i < 1 and {e} == 's!':
    i += 1
    print({e})""",
    "assert": """assert {e} == 's!'
print('s!')""",
    "destructure": """let Row { name, tags } = Row { name: {e}, tags: [{e}] }
print(name)""",
    "try": """try:
    let q = {e}
    print(q)
finally:
    let z = {e}""",
    "field": """let q = Box({e}, mk(s))
q.text := {e}
print(q.text)""",
}
HELD = "    let held = mk(s)\n    let wide = large(s)\n"
REPLIES = """        effect Ask.maybe(s) => resume s
        effect Ask.two(a, b) => resume both(a, b)
        effect Ask.tell(s) => resume print(s)
"""


def block(statements: str, expression: str, indent: int) -> str:
    lines = statements.replace("\n", "\n" + " " * indent).replace("{e}", expression)
    return " " * indent + lines + "\n"


def cells(consumers: dict, common: str) -> list[tuple[str, str]]:
    """Each consumer with a field of a call and with a match, and one consumer with each producer."""
    return [(name, producer) for name in consumers for producer in ("call field", "match")] + [
        (common, producer) for producer in PRODUCERS if producer not in {"call field", "match"}
    ]


def test_each_value_is_released_once(tmp_path: Path) -> None:
    source, main, expected = DECLARATIONS, "fn main() -> None:\n", ""
    for index, (name, producer) in enumerate([*cells(BODIES, "perform"), *cells(CLAUSES, "resume return")]):
        expression = PRODUCERS[producer]
        if name in BODIES:
            body, result = BODIES[name]
            source += f"fn do{index}(s: string) -> string & {{Ask}}:\n{HELD}{block(body, expression, 4)}"
            source += f"fn run{index}(s: string) -> string:\n    return handle do{index}(s):\n"
            source += f"        effect Ask.ask(s) => resume s\n{REPLIES}"
        else:
            body, result = CLAUSES[name]
            source += f"fn run{index}(s: string) -> string:\n    return handle asks():\n        effect Ask.ask(s):\n"
            source += HELD.replace("    ", " " * 12) + block(body, expression, 12) + REPLIES
        main += f"    print(`{name} of {producer}: {{run{index}('s')}}`)\n"
        expected += "s!\n" if name == "perform tell" else ""
        expected += f"{name} of {producer}: {result.format('s!')}\n"
    run_with_asan(tmp_path, source + main, expected)


def test_a_finally_block_releases_what_its_statements_own(tmp_path: Path) -> None:
    source, main, expected = DECLARATIONS, "fn main() -> None:\n", ""
    source += "class Log:\n    pub lines: list[string] = []\n    fn add(self, s: string) -> None:\n"
    source += "        self.lines.append(s)\n"
    for index, (name, producer) in enumerate(cells(CLEANUPS, "let")):
        if producer.startswith("tuple"):  # A match of a tuple has no lowering in a `finally` block.
            continue
        source += f"fn do{index}(s: string) -> string & {{Ask}}:\n{HELD}    let log = Log()\n    try:\n"
        source += "        return perform Ask.ask('k')\n    finally:\n"
        source += block(CLEANUPS[name], PRODUCERS[producer], 8)
        for clause, result, runs in (
            ("let r = resume s\n            return r", "k", 2),
            ("return abort 'end'", "end", 1),
        ):
            call = f"do{index}_{runs}"
            source += f"fn {call}s(s: string) -> string:\n    return handle do{index}(s):\n"
            source += f"        effect Ask.ask(s):\n            {clause}\n{REPLIES}"
            main += f"    print(`{name} of {producer}: {{{call}s('s')}}`)\n"
            expected += "s!\n" * runs + f"{name} of {producer}: {result}\n"
    run_with_asan(tmp_path, source + main, expected)


def test_a_converted_argument_moves_into_the_new_value(tmp_path: Path) -> None:
    source = """record Wave:
    tone: complex
    name: string
effect Give:
    fn tone(v: Option[complex]) -> Option[complex]:
        ...
    fn name(v: Option[string]) -> Option[string]:
        ...
fn wave(s: string) -> Wave:
    return Wave { tone: 2i, name: `{s}!` }
fn tones(s: string) -> Option[complex] & {Give}:
    let first = perform Give.tone(wave(s).tone)
    return perform Give.tone(match s:
        'q' => 1i
        _ => wave(s).tone
    )
fn names(s: string) -> Option[string] & {Give}:
    let first = perform Give.name(wave(s).name)
    return perform Give.name(match s:
        'q' => s
        _ => wave(s).name
    )
fn main() -> None:
    let s = `a{1}`
    print(handle tones(s):
        effect Give.tone(v) => resume wave(s).tone
        effect Give.name(v) => resume None
    )
    print(handle tones(s):
        effect Give.tone(v) => abort wave(s).tone
        effect Give.name(v) => resume None
    )
    print(handle names(s):
        effect Give.tone(v) => resume None
        effect Give.name(v):
            let first = resume wave(s).name
            return resume match s:
                'q' => s
                _ => wave(s).name
    )
    print(handle names(s):
        effect Give.tone(v) => resume None
        effect Give.name(v) => abort wave(s).name
    )
"""
    run_with_asan(tmp_path, source, "0+2i\n0+2i\na1!\na1!\n")
