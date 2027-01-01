"""An operand that leaves its expression with `try` or an abort releases each value that came before it.

The programs combine docs/examples/03-advanced/17-result-and-try.sl with the calls, literals and junctions of
the other examples. AddressSanitizer reports a value that nothing releases, or that something releases twice.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DECLARATIONS = """class Item:
    pub s: string
    fn new(s: string):
        self.s = s
    pub fn say(self, t: string) -> string:
        return `{self.s}{t}`
    pub fn both(self, a: Item, t: string) -> Item:
        return Item(`{self.s}{a.s}{t}`)
    pub fn pair(self, a: string, b: string = 'd') -> string:
        return `{a}{b}`
    pub fn pick[T](self, t: T) -> T:
        return t
protocol Say:
    fn say(self, t: string) -> string:
        ...
record Row:
    k: string
    l: list[string]
fn item(s: string) -> Item:
    return Item(s)
fn sayer(s: string) -> Say:
    return Item(s)
fn maybe(s: string) -> Option[Item]:
    return Item(s)
fn text(s: string) -> string:
    return `{s},{s}`
fn texts(s: string) -> list[string]:
    return [`{s}{s}`]
fn table(s: string) -> map[string, string]:
    return {`{s}k`: `{s}v`}
fn names(s: string) -> set[string]:
    return {`{s}k`}
fn row(s: string) -> Row:
    return Row { k: `{s}{s}`, l: [`{s}`] }
fn keyed(s: string) -> map[tuple[string, int32], string]:
    return {(`{s}`, 1): `{s}v`}
fn join(a: string, b: string) -> string:
    return `{a}{b}`
"""

RECEIVERS = {
    "item(`a{1}`).say(X)": "a1x1",
    "Item(`a{1}`).say(X)": "a1x1",
    "item(`a{1}`).both(item(`b{1}`), X).s": "a1b1x1",
    "item(`a{1}`).both(item(`b{1}`), 'c').say(X)": "a1b1cx1",
    "item(`a{1}`).say(item(`b{1}`).say(X))": "a1b1x1",
    "item(`a{1}`).pick(X)": "x1",
    "item(`a{1}`).pair(b=X, a=text(`b{1}`))": "b1,b1x1",
    "item(`a{1}`).pair(...(text(`b{1}`), X))": "b1,b1x1",
    "sayer(`a{1}`).say(X)": "a1x1",
    "maybe(`a{1}`)?.say(X) ?? 'none'": "a1x1",
    "(maybe(`a{1}`) ?? item('b')).say(X)": "a1x1",
    "item(`a{1}`) |> speak(X)": "a1x1",
    "string(texts(`a{1}`).contains(X))": "false",
    "string(names(`a{1}`).contains(X))": "false",
    "table(`a{1}`).get(X, 'none')": "none",
    "text(`a{1}`).split(X).get(0)": "a1,a1",
    "row(`a{1}`).k.replace('a', X)": "x11x11",
}
OPERANDS = {
    "table(`a{1}`).get(`b{1}`, X)": "x1",
    "keyed(`a{1}`).get((`b{1}`, 1), X)": "x1",
    "text(`a{1}`).replace(`a{1}`, X)": "x1,x1",
    "string(text(`a{1}`) == X)": "false",
    "string([text(`a{1}`), X].len())": "2",
    "string({(text(`a{1}`), 1): 'b', (X, 2): 'c'}.len())": "2",
    "Row { k: text(`a{1}`), l: [X] }.k": "a1,a1",
    "join(text(`a{1}`), X)": "a1,a1x1",
}
JUNCTIONS = {
    "string(any(item(`a{1}`), item(`b{1}`)).say(X) == 'b1x1')": "any(false, true)",
    "string(any(item(`a{1}`), item(`b{1}`)).say(any('c', X)) == 'b1x1')": "any(false, false, false, true)",
    "string(all(sayer(`a{1}`), sayer(`b{1}`)).say(X) == 'a1x1')": "all(true, false)",
    "string(all(sayer(`a{1}`), sayer(`b{1}`)).say(any('c', X)) == 'a1x1')": "all(any(false, true), any(false, false))",
    "string(any(text(`a{1}`), X) == 'x1')": "any(false, true)",
    "string(any((text(`a{1}`), 1), (X, 2)) == ('x1', 2))": "any(false, true)",
    "string(any(any(text(`a{1}`), 'b'), any('c', X)) == 'x1')": "any(any(false, false), any(false, true))",
    "string(any(text(`a{1}`), 'b')[int64((X).len()) - 1] == 'b')": "any(true)",
}
SPEAK = "fn speak(k: Item, t: string) -> string:\n    return k.say(t)\n"


@pytest.mark.parametrize("cases", [RECEIVERS, OPERANDS, JUNCTIONS], ids=["receivers", "operands", "junctions"])
def test_try_in_a_later_operand(tmp_path: Path, cases: dict[str, str]) -> None:
    source = DECLARATIONS + SPEAK
    source += "fn read(ok: bool, s: string) -> Result[string, string]:\n    return ok ? Ok(s) : Err(s)\n"
    calls = ""
    for index, expression in enumerate(cases):
        expression = expression.replace("X", "try read(ok, `x{1}`)")
        source += f"fn case{index}(ok: bool) -> Result[string, string]:\n    return Ok({expression})\n"
        calls += f"    print(case{index}(true))\n    print(case{index}(false))\n"
    expected = "".join(f"Ok({value})\nErr(x1)\n" for value in cases.values())
    run_with_asan(tmp_path, f"{source}fn main() -> None:\n{calls}", expected)


def test_abort_in_a_later_operand(tmp_path: Path) -> None:
    cases = list(RECEIVERS)[:9]
    source = DECLARATIONS + SPEAK + "effect Ask:\n    fn ask(s: string) -> string:\n        ...\n"
    calls = ""
    for index, expression in enumerate(cases):
        expression = expression.replace("X", "perform Ask.ask(`x{1}`)")
        source += f"fn case{index}() -> string & {{Ask}}:\n    return {expression}\n"
        for name, clause in (("done", "resume s"), ("left", "abort `left{1}`")):
            calls += f"    let {name}{index} = handle case{index}():\n        effect Ask.ask(s) => {clause}\n"
            calls += f"    print({name}{index})\n"
    expected = "".join(f"{RECEIVERS[case]}\nleft1\n" for case in cases)
    run_with_asan(tmp_path, f"{source}fn main() -> None:\n{calls}", expected)
