"""Every statement form that the check accepts in the `finally` of a function that performs.

Coverage program: docs/examples/04-expert/20d-effect-clauses.sl.
"""

from __future__ import annotations

from pathlib import Path
from textwrap import indent

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DECLARATIONS = """record Row:
    name: string
    size: int32
    tags: list[string]
enum Shape:
    Dot
    Line { at: int32 }
    Named { text: string, at: int32 }
class Box:
    pub text: string
    pub count: int32 = 0
    pub near: Option[Box] = None
    pub row: Row = Row { name: 'r', size: 1, tags: [] }
    fn new(self, text: string) -> None:
        self.text = text
    fn add(self, n: int32) -> int32:
        self.count += n
        return self.count
fn pair(s: string) -> tuple[string, int32]:
    return (`{s}!`, 2)
fn row(s: string) -> Row:
    return Row { name: `{s}!`, size: 3, tags: [`{s}!`, 'z'] }
fn maybe(s: string) -> Option[string]:
    return `{s}!`
fn safe(n: int32) -> Result[int32, string]:
    if n > 2:
        return Err(`big {n}`)
    return Ok(n)
fn mixed(s: string) -> Union[string, int32]:
    return `{s}!`
fn note(s: string) -> None:
    print(s)
fn twice[A](x: A) -> list[A]:
    return [x, x]
let total = 0
let words = ['w']
let shared = Box('m')
effect G:
    fn next(s: string) -> string:
        ...
"""
LOCALS = """    let n = 2
    let seen = ''
    let items = ['a', 'b', 'c']
    let box = Box(s)
"""
# The statements of a `finally` block where `s` is `a`, and the lines that they print.
FORMS = {
    "let match tuple": (
        """let q = match (s, 1):
    (a, _) => a
print(q)""",
        "a",
    ),
    "let match tuple guard": (
        """let q = match pair(s):
    (a, n) if n > 1 => `{a}{n}`
    (a, _) => a
print(q)""",
        "a!2",
    ),
    "let match record": (
        """let q = match row(s):
    Row { name, size: 3 } => name
    _ => 'no'
print(q)""",
        "a!",
    ),
    "let match name": (
        """let q = match n:
    1 => 'one'
    other if other > 1 => `o{other}`
    _ => 'z'
print(q)""",
        "o2",
    ),
    "let match bind": (
        """let q = match n:
    2..5 as whole => whole
    _ => 0
print(q)""",
        "2",
    ),
    "let match enum": (
        """let q = match Shape.Named { text: s, at: 4 }:
    Dot => 'dot'
    Line { at: k } => `{k}`
    Named { text: t, at: k } => `{t}{k}`
print(q)""",
        "a4",
    ),
    "let match union": (
        """let q = match mixed(s):
    v: string => v
    k: int32 => `{k}`
print(q)""",
        "a!",
    ),
    "let match option": (
        """let q = match maybe(s):
    None => 'none'
    v => v
print(q ?? 'x')""",
        "a!",
    ),
    "let match list": (
        """let q = match items:
    [first, ...rest] => `{first}{rest.len()}`
    _ => 'e'
print(q)""",
        "a2",
    ),
    "let match nested": (
        """let q = match (pair(s), n):
    ((a, b), c) => `{a}{b}{c}`
print(q)""",
        "a!22",
    ),
    "assign match tuple": (
        """let q = ''
q := match pair(s):
    (a, _) => a
print(q)""",
        "a!",
    ),
    "assign outer match": (
        """seen := match pair(s):
    (a, _) => a
print(seen)""",
        "a!",
    ),
    "arg match": (
        """print(match pair(s):
    (a, _) => a
)""",
        "a!",
    ),
    "list of match": (
        """let l = [match pair(s):
    (a, _) => a
, 'k']
print(l.len())""",
        "2",
    ),
    "ternary of match": (
        """let q = n > 1 ? (match pair(s):
    (a, _) => a
) : 'z'
print(q)""",
        "a!",
    ),
    "if match": (
        """if (match pair(s):
    (a, k) => k > 1
):
    print('yes')
else:
    print('no')""",
        "yes",
    ),
    "loop match": (
        """let i = 0
loop (match pair(s):
    (a, k) => i < k
):
    i += 1
print(i)""",
        "2",
    ),
    "assert match": (
        """assert (match pair(s):
    (a, k) => k > 1
)""",
        "",
    ),
    "match stmt guard": (
        """match pair(s):
    (a, k) if k > 5 => print('big')
    (a, k) if a == s => print('same')
    (a, _) => print(a)""",
        "a!",
    ),
    "match stmt enum": (
        """match Shape.Named { text: s, at: 4 }:
    Dot => print('dot')
    Line { at: k } => print(k)
    Named { text: t } => print(t)""",
        "a",
    ),
    "match match": (
        """match (match pair(s):
    (a, _) => a
):
    'q' => print('q')
    t if t != 'k' => print(t)
    _ => print('n')""",
        "a!",
    ),
    "destr match": (
        """let (a, b) = match n:
    1 => ('x', 1)
    _ => pair(s)
print(a)""",
        "a!",
    ),
    "destr nested": (
        """let ((a, b), c) = (pair(s), n)
print(`{a}{b}{c}`)""",
        "a!22",
    ),
    "destr outer": (
        """(seen, n) := pair(s)
print(`{seen}{n}`)""",
        "a!2",
    ),
    "for match break": (
        """for t in items:
    let q = match (t, 1):
        (a, _) => a
    print(q)""",
        "a|b|c",
    ),
    "for each match src": (
        """for t in (match pair(s):
    (a, _) => [a]
):
    print(t)""",
        "a!",
    ),
    "for nested": (
        """for t in items:
    for i in 0..2:
        if i == 1:
            break
        print(`{t}{i}`)""",
        "a0|b0|c0",
    ),
    "loop forever": (
        """let i = 0
loop:
    i += 1
    if i > 2:
        break
print(i)""",
        "3",
    ),
    "if elif": (
        """if n == 1:
    print('one')
else if n == 2:
    print('two')
else:
    print('many')""",
        "two",
    ),
    "if option": (
        """let o = maybe(s)
if o is string:
    print(o)""",
        "a!",
    ),
    "nested try match": (
        """try:
    let (a, _) = pair(s)
    print(a)
finally:
    let q = match pair(s):
        (a, _) => a
    print(q)""",
        "a!|a!",
    ),
    "nested try twice": (
        """try:
    try:
        print('a')
    finally:
        print('b')
finally:
    print('c')""",
        "a|b|c",
    ),
    "try catch finally": (
        """try:
    let v = try safe(1)
    print(v)
catch e:
    print(e)
finally:
    print('f')""",
        "1|f",
    ),
    "try catch match": (
        """try:
    let (a, b) = pair(s)
    let v = try safe(b)
    print(`{a}{v}`)
catch e:
    let q = match (e, 1):
        (a, _) => a
    print(q)""",
        "a!2",
    ),
    "try in loop": (
        """for i in 1..5:
    try:
        print(try safe(i))
    catch e:
        print(e)
        break""",
        "1|2|big 3",
    ),
    "try finally in loop": (
        """for i in 1..5:
    try:
        if i == 2:
            break
        print(i)
    finally:
        print('f')""",
        "1|f|f",
    ),
    "fn generic": (
        """fn same[T](k: T) -> T:
    return k
print(same(s))""",
        "a",
    ),
    "fn match": (
        """fn first(p: tuple[string, int32]) -> string:
    return match p:
        (a, _) => a
print(first(pair(s)))""",
        "a!",
    ),
    "lambda match": (
        """let f = lambda p: tuple[string, int32] -> string => match p:
    (a, _) => a
print(f(pair(s)))""",
        "a!",
    ),
    "junction": (
        """let a = any(1, 2)
print(a == 2)""",
        "any(false, true)",
    ),
    "cond junction": (
        """if n == any(1, 2):
    print('j')""",
        "j",
    ),
    "junction assert": ("assert n == any(2, 3)", ""),
    "loop junction": (
        """loop n == any(2, 3):
    n += 1
print(n)""",
        "4",
    ),
    "complex match": (
        """let c = match (2i, n):
    (z, _) => z
print(c)""",
        "0+2i",
    ),
    "module match": (
        """total := match pair(s):
    (_, k) => k
print(total)""",
        "2",
    ),
    "module destructuring": (
        """(total, _) := (4, 1)
print(total)""",
        "4",
    ),
    "module object": (
        """shared.text := s
shared.row := row(s)
print(shared.text)""",
        "a",
    ),
    "module match arm": (
        """match pair(s):
    (_, k) => total := k
print(total)""",
        "2",
    ),
    "method call match": (
        """print(Box('b').add(match pair(s):
    (_, k) => k
))""",
        "2",
    ),
    "field match": (
        """box.text := match pair(s):
    (a, _) => a
print(box.text)""",
        "a!",
    ),
    "record match": (
        """let r = Row { name: (match pair(s):
    (a, _) => a
), size: 1, tags: [] }
print(r.name)""",
        "a!",
    ),
    "coalesce match": (
        """print(maybe(s) ?? (match pair(s):
    (a, _) => a
))""",
        "a!",
    ),
    "safe match": (
        """let o = match pair(s):
    (a, k) if k > 5 => None
    (a, _) => maybe(a)
print(o ?? 'x')""",
        "a!!",
    ),
    "match in match": (
        """let q = match pair(s):
    (a, k) => (match k:
        2 => a
        _ => 'z'
    )
print(q)""",
        "a!",
    ),
    "match lambda arm": (
        """let f = match pair(s):
    (a, k) => (lambda x: int32 -> int32 => x + k)
print(f(1))""",
        "3",
    ),
    "for in match arms": (
        """for t in items:
    let q = match (t, n):
        ('a', _) => 'A'
        (o, k) => `{o}{k}`
    print(q)""",
        "A|b2|c2",
    ),
    "pattern hides a variable": (
        """let s2 = match (s, n):
    (s, n) => `{s}{n}`
print(s2)""",
        "a2",
    ),
    "ellipsis": ("...", ""),
}


def test_each_statement_form_runs_in_a_finally_block(tmp_path: Path) -> None:
    source, main, expected = DECLARATIONS, "fn main() -> None:\n", ""
    for index, (name, (statements, printed)) in enumerate(FORMS.items()):
        source += f"fn do{index}(s: string) -> Result[string, string] & {{G}}:\n{LOCALS}    try:\n"
        source += f"        return Ok(perform G.next(s))\n    finally:\n{indent(statements, ' ' * 8)}\n"
        lines = printed.split("|") if printed else []
        # A resume that is not the last step runs the block for its copy and for the original.
        for clause, runs in (("let r = resume 'end'\n            return r", 2), ("return abort Ok('end')", 1)):
            main += f"    print('{name}')\n    print(handle do{index}('a'):\n        effect G.next(t):\n            {clause}\n    )\n"
            expected += "".join(f"{line}\n" for line in [name, *lines * runs, "Ok(end)"])
    run_with_asan(tmp_path, source + main, expected)


def test_a_function_that_performs_changes_module_variables(tmp_path: Path) -> None:
    source = """class Box:
    pub text: string
    fn new(self, text: string) -> None:
        self.text = text
effect G:
    fn next(s: string) -> string:
        ...
let total = 0
let name = ''
let shared = Box('m')
fn box(s: string) -> Box:
    return shared
fn f(s: string) -> string & {G}:
    let a = perform G.next(s)
    (name, total) := (`{a}!`, 4)
    shared.text := name
    try:
        let q = perform G.next(s)
        (name, total) := (`{q}?`, 5)
    finally:
        (name, _) := (`{name}{s}`, 4)
        shared.text := `{name}.`
        box(s).text := `{shared.text}.`
        print(shared.text)
    ...
    return a
fn main() -> None:
    print(handle f('a'):
        effect G.next(s) => resume 'x'
    )
    print(total)
"""
    run_with_asan(tmp_path, source, "x?a..\nx\n5\n")
