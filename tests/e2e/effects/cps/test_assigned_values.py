"""An assignment whose value performs also works as a value: `return self.total := perform Ask.next()`.

Coverage program: docs/examples/04-expert/20f-effect-places.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEAD = """effect Ask:
    fn ask() -> int32:
        ...

class Leaf:
    pub b: int32 = 0

class Counter:
    pub n: int32 = 0
    pub m: int32 = 0
    pub leaf: Leaf = Leaf()
    pub text: string = ''

    pub fn run(self) -> int32 & {Ask}:
"""
RESUME = "        effect Ask.ask() => resume 4\n"
ABORT = "        effect Ask.ask() => abort 7\n"
TWICE = """        effect Ask.ask():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first * 100 + second
"""


@pytest.mark.parametrize(
    ("body", "resumed", "twice"),
    [
        ("return self.n := perform Ask.ask()", "4: 4 0 0 ''", "102: 2 0 0 ''"),
        ("return self.leaf.b := self.m := self.n := perform Ask.ask()", "4: 4 4 4 ''", "102: 2 2 2 ''"),
        ("self.n += self.m := perform Ask.ask()\nreturn self.n", "4: 4 4 0 ''", "102: 2 2 0 ''"),
        ("return (self.n += perform Ask.ask()) + (self.n += perform Ask.ask())", "12: 8 0 0 ''", "30906: 4 0 0 ''"),
        ("let text = self.text := `<{perform Ask.ask()}>`\nreturn text.len()", "3: 0 0 0 '<4>'", "303: 0 0 0 '<2>'"),
        ("if (self.n := perform Ask.ask()) > 1:\n    self.m := 1\nreturn self.n", "4: 4 1 0 ''", "102: 2 1 0 ''"),
        ("return max(self.n := perform Ask.ask(), self.m := 3)", "4: 4 3 0 ''", "303: 2 3 0 ''"),
        ("return (self.leaf := Leaf()).b := perform Ask.ask()", "4: 0 0 4 ''", "102: 0 0 2 ''"),
        ("return self.m == 0 ? (self.n := perform Ask.ask()) : 3", "4: 4 0 0 ''", "102: 2 0 0 ''"),
        ("return match self.m:\n    0 => self.n := perform Ask.ask()\n    _ => 1", "4: 4 0 0 ''", "102: 2 0 0 ''"),
        (
            "let (a, b) = (self.n := perform Ask.ask(), self.m := 5)\nreturn a + b",
            "9: 4 5 0 ''",
            "607: 2 5 0 ''",
        ),
        ("let k = 0\nlet j = k := perform Ask.ask()\nreturn k + j", "8: 0 0 0 ''", "204: 0 0 0 ''"),
    ],
)
def test_a_method_uses_the_value_of_an_assignment_that_performs(
    tmp_path: Path, body: str, resumed: str, twice: str
) -> None:
    method = "".join(f"        {line}\n" for line in body.replace("text.len()", "int32(text.len())").splitlines())
    runs = "".join(
        f"""    let {name} = Counter()
    let {name}_result: int32 = handle {name}.run():
{clause}    print(`{{{name}_result}}: {{{name}.n}} {{{name}.m}} {{{name}.leaf.b}} '{{{name}.text}}'`)
"""
        for name, clause in (("resumed", RESUME), ("stopped", ABORT), ("twice", TWICE))
    )
    run_with_asan(tmp_path, f"{HEAD}{method}\nfn main() -> None:\n{runs}", f"{resumed}\n7: 0 0 0 ''\n{twice}\n")


def test_other_places_use_the_value_of_an_assignment_that_performs(tmp_path: Path) -> None:
    source = """effect Ask:
    fn ask() -> int32:
        ...

effect Log:
    fn log(value: int32) -> int32:
        ...

let shared = 0

class Counter:
    pub n: int32 = 0
    pub m: int32 = 0

    fn new() -> Self & {Ask}:
        self.n := self.m := perform Ask.ask()
        return self

    pub fn closure(self) -> int32 & {Ask}:
        fn write() -> int32 & {Ask}:
            return self.n := self.n + perform Ask.ask()
        return write() + write()

    pub fn clause(self) -> int32 & {Log}:
        return handle perform Ask.ask():
            effect Ask.ask():
                let seen = self.m := perform Log.log(5)
                return resume (seen + self.m)

    pub fn inline(self) -> int32:
        return handle (self.n := perform Ask.ask()) + self.n:
            effect Ask.ask() => resume 3

fn write_shared() -> int32 & {Ask}:
    return shared := perform Ask.ask()

fn main() -> None:
    let c = handle Counter():
        effect Ask.ask() => resume 4
    print(`{c.n} {c.m}`)
    let closure: int32 = handle c.closure():
        effect Ask.ask() => resume 1
    print(`{closure} {c.n}`)
    let clause: int32 = handle c.clause():
        effect Log.log(value) => resume value * 2
    print(`{clause} {c.m}`)
    print(`{c.inline()} {c.n}`)
    let written: int32 = handle write_shared():
        effect Ask.ask() => resume 8
    print(`{written} {shared}`)
"""
    run_with_asan(tmp_path, source, "4 4\n11 6\n20 10\n6 3\n8 8\n")
