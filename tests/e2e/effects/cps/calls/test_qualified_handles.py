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
