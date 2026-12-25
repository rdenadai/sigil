"""Handled qualified calls whose arguments perform an operation.

Coverage programs: docs/examples/04-expert/20-effects.sl and docs/examples/03-advanced/12-modules-and-imports.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

MODULE = """module text
export fn wrap(value: string, side: string) -> string:
    return `{side}{value}{side}`

export fn add(a: int32, b: int32) -> int32:
    return a + b

export class Tag:
    pub label: string = 't'

    pub fn show(self, value: string) -> string:
        return `{self.label}{value}`
"""

EFFECTS = """effect Name:
    fn get() -> string:
        ...

effect Num:
    fn get() -> int32:
        ...
"""


@pytest.mark.parametrize(
    ("computation", "effect", "resumed", "expected"),
    [
        ("text.add(perform Num.get(), 10)", "Num", "5", "15"),
        ("t.add(perform Num.get(), 10)", "Num", "5", "15"),
        ("(perform Num.get() |> text.add(10))", "Num", "5", "15"),
        ("(perform Num.get() |> t.add(1) |> text.add(2))", "Num", "4", "7"),
        ("(perform Num.get() |> t.add(1) |> text.add(2) |> t.add(3))", "Num", "4", "10"),
        ("(perform Num.get() |> _ + 1 |> _ + 2 |> t.add(1))", "Num", "4", "8"),
        ("text.wrap(perform Name.get(), '*')", "Name", "'x'", "*x*"),
        ("(perform Name.get() |> t.wrap('-'))", "Name", "'y'", "-y-"),
        ("tag.show(perform Name.get())", "Name", "'w'", "tw"),
        ("(perform Name.get() |> tag.show())", "Name", "'v'", "tv"),
        ("badge.show(perform Name.get())", "Name", "'u'", "lu"),
        ("(perform Name.get() |> badge.show())", "Name", "'s'", "ls"),
    ],
)
def test_handle_runs_qualified_call_with_performed_argument(
    tmp_path: Path, computation: str, effect: str, resumed: str, expected: str
) -> None:
    (tmp_path / "text.sl").write_text(MODULE, encoding="utf-8")
    result_type = "int32" if effect == "Num" else "string"
    run_with_asan(
        tmp_path,
        f"""import text
import text as t

{EFFECTS}
class Badge:
    pub label: string = 'l'

    pub fn show(self, value: string) -> string:
        return `{{self.label}}{{value}}`

fn main() -> None:
    let tag = text.Tag()
    let badge = Badge()
    let value: {result_type} = handle {computation}:
        effect {effect}.get() => resume {resumed}
    print(value)
""",
        f"{expected}\n",
    )


INNER = """effect Ask:
    fn ask(n: int32) -> int32:
        ...

export Ask

export fn add(a: int32, b: int32 = 10) -> int32:
    return a * 100 + b

export class Box[T]:
    pub item: T

    fn new(item: T):
        self.item = item

    pub static fn make(item: T, flag: bool = false) -> Box[T]:
        return Box[T](item)

    pub static fn total(a: int32, b: int32 = 5) -> int32:
        return a * 100 + b

    pub static fn asked(a: int32 = perform Ask.ask(1)) -> int32 & {Ask}:
        return a + perform Ask.ask(2)

    pub fn plus(self, by: int32) -> string:
        return `{self.item}+{by}`
"""
# Each line prints what it asked for, so the order of the arguments shows too.
ALIAS_CALLS = """from outer import Ask
import outer
import inner

fn generic[T](item: T) -> T & {Ask}:
    return inner.Box[T].make(item, flag=perform Ask.ask(1) > 1).item

fn default(a: int32 = inner.Box[int32].total(perform Ask.ask(3))) -> int32:
    return a

fn calls() -> None & {Ask}:
    let first = inner.Box[int32].total(perform Ask.ask(1), perform Ask.ask(2))
    print(first)
    print(inner.Box[int32].total(b=perform Ask.ask(1), a=4))
    print(inner.Box[int32].total(...(perform Ask.ask(1), 4)))
    print(inner.Box[string].make(`x{perform Ask.ask(1)}`).plus(perform Ask.ask(2)))
    print(outer.inner.add(perform Ask.ask(1)) + outer.inner.Box[int32].make(perform Ask.ask(2)).item)
    print(outer.inner.Box[int32].asked() + inner.Box[int32].asked(perform Ask.ask(5)))
    print(`{generic('s')} {default()}`)
    if inner.Box[int32].total(perform Ask.ask(1)) > inner.Box[int32].total(perform Ask.ask(0)):
        inner.Box[int32].total(perform Ask.ask(9))

fn main() -> None:
    handle calls():
        effect Ask.ask(n):
            print(`ask {n}`)
            return resume n
"""


def test_an_argument_performs_in_a_call_through_a_module(tmp_path: Path) -> None:
    (tmp_path / "inner.sl").write_text(INNER)
    (tmp_path / "outer.sl").write_text("import inner\nfrom inner import Ask\n\nexport inner\nexport Ask\n")
    asked = [[1, 2], [1], [1], [1, 2], [1, 2], [1, 2, 5, 2], [1, 3], [1, 0, 9]]
    shown = ["102", "401", "104", "x1+2", "112", "10", "s 305", ""]
    expected = "".join(
        "".join(f"ask {n}\n" for n in ns) + (f"{text}\n" if text else "") for ns, text in zip(asked, shown)
    )
    run_with_asan(tmp_path, ALIAS_CALLS, expected)
