"""A union in each place that takes a type to which all of its members convert.

Coverage program: docs/examples/03-advanced/15f-union-patterns.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DECLARATIONS = """protocol Named:
    fn name(self) -> string:
        ...
protocol Tagged:
    tag: string
protocol Boxed[T]:
    fn value(self) -> T:
        ...
class Base:
    pub tag: string
    fn new(self, tag: string) -> None:
        self.tag = tag
    fn name(self) -> string:
        return `n{self.tag}`
class A(Base):
    fn new(self, tag: string) -> None:
        super(tag)
    override fn name(self) -> string:
        return `a{self.tag}`
    fn value(self) -> int32:
        return 1
    fn to_string(self) -> string:
        return `A({self.tag})`
class B(Base):
    fn new(self, tag: string) -> None:
        super(tag)
    fn value(self) -> int32:
        return 2
    fn to_string(self) -> string:
        return `B({self.tag})`
record Row:
    tag: string
effect Step:
    fn next() -> None:
        ...
fn small(n: int32) -> int32:
    return n
fn half(n: int32) -> float32:
    return float32(n) / 2.0
fn row(s: string) -> Row:
    return Row { tag: `{s}!` }
fn same[T](v: T) -> T:
    return v
"""
# For each target: the value for the text `q`, the value for another text, their types, what shows a value of the
# target, and what it shows for each text.
TARGETS = {
    "Base": ("A(s)", "B(s)", "A, B", "v.name()", "aq", "nz"),
    "Named": ("A(s)", "B(s)", "A, B", "v.name()", "aq", "nz"),
    "Boxed[int32]": ("A(s)", "B(s)", "A, B", "`{v.value()}`", "1", "2"),
    "Stringable": ("A(s)", "B(s)", "A, B", "v.to_string()", "A(q)", "B(z)"),
    "Tagged": ("A(s)", "row(s)", "A, Row", "v.tag", "q", "z!"),
    "Option[Named]": ("A(s)", "B(s)", "A, B", "(v?.name() ?? 'no')", "aq", "nz"),
    "Union[Base, string]": ("A(s)", "B(s)", "A, B", "(v is Base ? v.name() : 'no')", "aq", "nz"),
    "Union[A, B, string]": ("A(s)", "B(s)", "A, B", "(v is A ? v.name() : v is B ? 'b' : 'no')", "aq", "b"),
    "float64": ("small(7)", "half(3)", "int32, float32", "`{v}`", "7", "1.5"),
    "complex": ("small(7)", "half(3)", "int32, float32", "`{v}`", "7+0i", "1.5+0i"),
    "Union[complex, string]": ("small(7)", "row(s).tag", "int32, string", "`{v}`", "7+0i", "z!"),
    "list[Named]": ("[A(s)]", "[B(s)]", "list[A], list[B]", "v.get(0).name()", "aq", "nz"),
}
# A stored union, a union from a call, and choices of values and of unions.
VALUES = (
    "u",
    "make{n}(s)",
    "(s == 'q' ? {0} : {1})",
    "(match s:\n            'q' => {0}\n            _ => {1}\n        )",
    "(s == 'q' ? u : make{n}(s))",
)
# The function that performs makes its value in each of these places, and its handler resumes two times.
PLACES = {
    "return": "return {e}",
    "let": "let k: {t} = {e}\n    return k",
    "assign": "let k: {t} = {e}\n    k := {e}\n    return k",
    "argument": "return same[{t}]({e})",
    "default": "return other{n}(s)",
    "field": "let host = Host{n}({e})\n    host.v := {e}\n    return host.v",
    "option": "let k: Option[{t}] = {e}\n    return k ?? {e}",
    "result": "let k: Result[{t}, string] = Ok({e})\n    return match k:\n        Ok(v) => v\n        _ => {e}",
    "tuple": "let k: tuple[{t}, int32] = ({e}, 1)\n    let (v, _) = k\n    return v",
    "list": "let k: list[{t}] = [{e}]\n    k.append({e})\n    return k.get(1)",
    "map": "let k: map[string, {t}] = {{'k': {e}}}\n    return k.get('k', {e})",
    "lambda": "let f = lambda x: string -> {t} => {e}\n    return f(s)",
    "finally": "let k: {t} = {e}\n    try:\n        let n = 1\n    finally:\n        k := {e}\n    return k",
}
EFFECTS = {
    "after perform": "perform Step.next()\n    return {e}",
    "captured": "let k: {t} = {e}\n    perform Step.next()\n    return k",
    "assigned": "let k: {t} = {e}\n    perform Step.next()\n    k := {e}\n    perform Step.next()\n    return k",
    "performed": "return perform Give{n}.give({e})",
    "effect finally": "let k: {t} = {e}\n    try:\n        perform Step.next()\n    finally:\n        k := {e}\n"
    "    return k",
}
CLAUSES = {
    "resume": "return resume {e}",
    "two resumes": "let first = resume {e}\n    return resume {e}",
    "abort": "abort {e}",
    "clause": "let k = resume v\n    return {e}",
}


@pytest.mark.parametrize("places", [PLACES, EFFECTS, CLAUSES], ids=["plain", "effects", "clauses"])
def test_a_union_converts_in_each_place(tmp_path: Path, places: dict[str, str]) -> None:
    source, main, expected = DECLARATIONS, "", ""
    number = 0
    for n, (kind, (first, other, members, shown, for_q, for_z)) in enumerate(TARGETS.items()):
        source += f"effect Give{n}:\n    fn give(v: {kind}) -> {kind}:\n        ...\n"
        source += f"fn make{n}(s: string) -> Union[{members}]:\n    return s == 'q' ? {first} : {other}\n"
        source += f"fn show{n}(v: {kind}) -> string:\n    return {shown}\n"
        source += f"fn other{n}(s: string, v: {kind} = make{n}('q')) -> {kind}:\n"
        source += f"    let w: {kind} = make{n}(s)\n    return s == 'q' ? v : w\n"
        source += f"fn work{n}(s: string) -> {kind} & {{Give{n}}}:\n    return perform Give{n}.give(make{n}(s))\n"
        source += f"class Host{n}:\n    pub v: {kind}\n    fn new(self, v: {kind}) -> None:\n        self.v = v\n"
        for index, (place, body) in enumerate({**PLACES, **EFFECTS, **CLAUSES}.items()):
            if place not in places or kind == "complex" and place in {"list", "map"}:
                continue  # A list or a map does not hold a complex value.
            if n > 1 and (n + index) % 2:
                continue  # Two targets meet each place, and the others share them.
            number += 1
            # Each place meets each form of the value.
            value = VALUES[(n + index) % len(VALUES)].replace("{n}", str(n)).replace("{0}", first).replace("{1}", other)
            body = body.replace("{n}", str(n)).format(e=value, t=kind)
            head = f"fn run{number}(s: string) -> {kind}:\n"
            if place in PLACES:
                source += f"{head}    let u = make{n}(s)\n    {body}\n"
            elif place in EFFECTS:
                source += (
                    f"fn do{number}(s: string) -> {kind} & {{Step, Give{n}}}:\n    let u = make{n}(s)\n    {body}\n"
                )
                source += f"{head}    return handle do{number}(s):\n        effect Step.next():\n"
                source += f"            let once = resume None\n            return resume None\n        effect Give{n}.give(v) => resume v\n"
            else:
                clause = f"let u = make{n}(s)\n    {body}".replace("\n", "\n        ")
                source += (
                    f"{head}    return handle work{n}(s):\n        effect Give{n}.give(v):\n            {clause}\n"
                )
            main += f"    print(`{kind} {place}: {{show{n}(run{number}('q'))}} {{show{n}(run{number}('z'))}}`)\n"
            expected += f"{kind} {place}: {for_q} {for_z}\n"
    run_with_asan(tmp_path, source + "fn main() -> None:\n" + main, expected)


# For each type: the value for the text `q` and the value for another text. Each value holds an object or a function
# inside a union, or beside a complex value.
HELD = {
    "Union[Option[A], B]": ("A(s)", "B(s)"),
    "Union[Option[Named], int32]": ("A(s)", "1"),
    "Option[Option[Named]]": ("A(s)", "None"),
    "Union[tuple[Named, A], int32]": ("(A(s), A(s))", "1"),
    "tuple[complex, A]": ("(2i, A(s))", "(1i, A(s))"),
    "tuple[complex, Option[Named]]": ("(2i, A(s))", "(1i, None)"),
    "Result[A, complex]": ("Ok(A(s))", "Err(2i)"),
    "Result[complex, Result[array[A, 1], complex]]": ("Ok(2i)", "Err(Ok(![A(s)]))"),
    "Union[Option[any[int32]], bool]": ("any(1, 2)", "true"),
    "Option[tuple[complex, Iterator[int32]]]": ("(2i, [1, 2].iter())", "None"),
    "tuple[complex, Callable[int32, int32]]": ("(2i, small)", "(1i, lambda n: int32 -> int32 => n + 1)"),
}


def test_a_value_that_holds_an_object_crosses_each_perform(tmp_path: Path) -> None:
    source, main = DECLARATIONS, ""
    for n, (kind, (first, other)) in enumerate(HELD.items()):
        source += f"""effect Give{n}:
    fn give(v: {kind}) -> {kind}:
        ...
fn make{n}(s: string) -> {kind}:
    if s == 'q':
        return {first}
    return {other}
fn work{n}(s: string) -> {kind} & {{Step, Give{n}}}:
    let u = make{n}(s)
    perform Step.next()
    let w = perform Give{n}.give(u)
    try:
        perform Step.next()
    finally:
        u := w
    return u
fn run{n}(s: string) -> None:
    let kept = handle work{n}(s):
        effect Step.next():
            let once = resume None
            return resume None
        effect Give{n}.give(v):
            let once = resume v
            return resume make{n}(s)
    let stopped = handle work{n}(s):
        effect Step.next() => resume None
        effect Give{n}.give(v):
            abort v
    print({n})
"""
        main += f"    run{n}('q')\n    run{n}('z')\n"
    run_with_asan(tmp_path, source + "fn main() -> None:\n" + main, "".join(f"{n}\n{n}\n" for n in range(len(HELD))))


def test_each_element_of_a_tuple_converts(tmp_path: Path) -> None:
    source = f"""{DECLARATIONS}
fn results(s: string) -> tuple[Result[A, complex], ...]:
    return (Err(2i), Ok(A(s)))
fn options() -> tuple[Option[float64], ...]:
    return (1.5, None)
fn numbers() -> tuple[Union[int32, float32], ...]:
    return (small(1), half(5))
fn maybe(s: string) -> Option[A]:
    return A(s)
fn main() -> None:
    let source = maybe('a')
    let nested: Option[Option[Union[A, Row]]] = source
    let named: tuple[Result[Named, complex], ...] = results('a')
    let absent: tuple[Option[complex], ...] = options()
    let wide: tuple[complex, ...] = numbers()
    print(len(named))
    print(absent)
    print(wide)
"""
    run_with_asan(tmp_path, source, "2\n(1.5+0i, None)\n(1+0i, 2.5+0i)\n")


def test_a_stored_value_converts_to_a_union_member_for_an_effect(tmp_path: Path) -> None:
    source = f"""{DECLARATIONS}
effect Send:
    fn send(v: Union[tuple[A, Named], bool]) -> None:
        ...
fn work(s: string) -> Union[tuple[A, Named], bool] & {{Send}}:
    let pair = (A(s), A(s))
    perform Send.send(pair)
    perform Send.send(pair)
    return pair
fn main() -> None:
    let kept = handle work('q'):
        effect Send.send(v):
            let once = resume None
            return resume None
    let stopped = handle work('q'):
        effect Send.send(v):
            let other = (A('w'), A('w'))
            abort other
    print(1)
"""
    run_with_asan(tmp_path, source, "1\n")


def test_a_generic_function_converts_a_stored_value_in_each_instance(tmp_path: Path) -> None:
    source = f"""{DECLARATIONS}
fn keep[T](s: string, t: T) -> T:
    let pair = (A(s), A(s))
    let one: Union[tuple[A, Named], bool] = pair
    let (left, _) = pair
    let items = [A(s)]
    let many: Union[list[Named], bool] = items
    print(`{{left.tag}} {{len(items)}} {{one is bool}} {{many is bool}}`)
    return t
fn main() -> None:
    print(keep('q', 1))
    print(keep('z', 'text'))
"""
    run_with_asan(tmp_path, source, "q 1 false false\n1\nz 1 false false\ntext\n")
