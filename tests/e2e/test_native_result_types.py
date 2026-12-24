"""Ownership of `Result` values that are defaults, operands of `==`, and errors widened by `try`."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_result_constructors_own_their_payload_in_defaults_and_aborts(tmp_path: Path) -> None:
    # docs/examples/04-expert/20b-effects-result-catch.sl: a function with effects that returns a Result.
    run_with_asan(
        tmp_path,
        """record Bad:
    code: string

class Box:
    held: Result[list[string], string] = Ok(['z'])

effect Ask:
    fn next(held: Result[int32, Bad]) -> int32:
        ...

fn work(code: string) -> Result[int32, Bad] & {Ask}:
    let first: int32 = perform Ask.next(Err(Bad { code: code }))
    return Ok(first)

fn main() -> None:
    let code: string = input()
    let box: Box = Box()
    print(box.held == Ok(['z']))
    let results: list[Result[int32, Bad]] = [Ok(1), Err(Bad { code: code })]
    print(results.len())
    let aborted = handle work(code):
        effect Ask.next(held):
            match held:
                Ok(value) => print(value)
                Err(error) => print(error.code)
            return abort Err(Bad { code: `{code}!` })
    match aborted:
        Ok(value) => print(value)
        Err(error) => print(error.code)
""",
        "true\n2\na\na!\n",
        input_data="a\n",
    )


def test_equality_releases_both_temporary_results(tmp_path: Path) -> None:
    # docs/examples/03-advanced/15-records.sl: values compare by content.
    run_with_asan(
        tmp_path,
        """record Item:
    name: string

fn find(name: string) -> Result[Item, list[string]]:
    return name == 'z' ? Err([name]) : Ok(Item { name: `{name}!` })

fn wave(real: float64) -> Result[complex, string]:
    return real > 1.0 ? Ok(complex(real, 1.0)) : Err(`{real}`)

fn main() -> None:
    let name: string = input()
    let kept: Result[Item, list[string]] = find(name)
    print(find(name) == find(name))
    print(find(name) != find('z'))
    print(find('z') == Err(['z']))
    print(kept == find(name))
    print(find(name) == kept)
    print(wave(2.0) == wave(2.0))
    print(wave(0.5) == wave(2.0))
    if find(name) == find('z') or find('z') != find('z'):
        print('never')
""",
        "true\n" * 6 + "false\n",
        input_data="a\n",
    )


@pytest.mark.parametrize("effects", [False, True])
def test_try_widens_an_error_into_a_union(tmp_path: Path, effects: bool) -> None:
    # docs/examples/03-advanced/15e-union-members.sl: a union holds one of its members.
    source = """record Missing:
    name: string

record Late:
    days: list[int32]

effect Ask:
    fn next(name: string) -> string:
        ...

fn find(name: string) -> Result[string, Missing]:
    return name == 'z' ? Err(Missing { name: `{name}?` }) : Ok(`{name}!`)

fn wait(name: string) -> Result[string, Late]:
    return name == 'b' ? Err(Late { days: [1, 2] }) : Ok(name)

fn load(name: string) -> Result[string, Union[Missing, Late]] & {Ask}:
    let found: string = try find(perform Ask.next(name))
    return Ok(`{found}{try wait(name)}`)

fn recover(name: string) -> Result[string, Union[Missing, Late]] & {Ask}:
    try:
        return Ok(try load(name))
    catch (error: Missing):
        return Ok(`caught {error.name}`)

fn show(result: Result[string, Union[Missing, Late]]) -> None:
    match result:
        Ok(text) => print(text)
        Err(error: Missing) => print(`missing {error.name}`)
        Err(error: Late) => print(`late {error.days.len()}`)
        _ => print('never')

fn main() -> None:
    let name: string = input()
    for item in [name, 'b', 'z']:
        let loaded: Result[string, Union[Missing, Late]] = handle load(item):
            effect Ask.next(key) => resume key
        show(loaded)
        let recovered: Result[string, Union[Missing, Late]] = handle recover(item):
            effect Ask.next(key) => resume key
        show(recovered)
"""
    if not effects:
        source = source.replace("perform Ask.next(name)", "name").replace(" & {Ask}", "")
        for call in ("load", "recover"):
            source = source.replace(
                f"handle {call}(item):\n            effect Ask.next(key) => resume key", f"{call}(item)"
            )
    run_with_asan(tmp_path, source, "a!a\na!a\nlate 2\nlate 2\nmissing z?\ncaught z?\n", input_data="a\n")


def test_each_arm_takes_the_result_type_of_its_place(tmp_path: Path) -> None:
    # docs/examples/03-advanced/17-result-and-try.sl, and 15h-gadts.sl
    run_with_asan(
        tmp_path,
        """enum E:
    A { v: int32 }
    B

enum G[T]:
    N { v: int64 } -> G[int64]
    B

class Base:
    pub name: string = 'base'

class Derived(Base):
    pub more: list[int32] = [1]

fn rr[T](x: T) -> Result[T, string]:
    return Ok(x)

fn failed(n: int32) -> Result[string, int32]:
    return Err(n)

fn either(c: bool) -> Result[int64, string]:
    return c ? Ok(5) : rr(2)

fn nested(c: bool, d: bool) -> Result[int64, string]:
    return c ? Ok(5) : d ? rr(2) : rr(int64(3))

fn deep(c: bool) -> Result[Result[Option[int64], string], string]:
    return c ? Ok(Ok(5)) : rr(rr(2))

fn tried(c: bool) -> Result[int64, string]:
    let wide: int64 = try (c ? Ok(5) : rr(2))
    let maybe: Option[int32] = try (c ? Ok(6) : rr(3))
    print(maybe)
    return Ok(wide)

fn matched(e: E) -> Result[int64, string]:
    let wide: int64 = try (match e:
        A { v } => Ok(v)
        B => rr(2)
    )
    let small: Option[int32] = try (match e:
        A { v } => Ok(v)
        B => rr(2)
    )
    let large: Option[int64] = try (match e:
        A { v } => rr(v)
        B => Err('none')
    )
    print(small)
    print(large)
    return Ok(wide)

fn known[T](e: G[T], x: T) -> Result[T, string]:
    let first: T = try (match e:
        N { v } => v > 3 ? Ok(v) : rr(2)
        B => Ok(x)
    )
    print(first)
    return match e:
        N { v } => v > 3 ? rr(2) : Ok(v)
        B => Ok(first)

fn held(c: bool) -> Result[Base, string]:
    let own: Result[Derived, string] = Ok(Derived())
    let r: Result[Base, string] = c ? own : Ok(Base())
    print('held')
    return c ? r : own

fn kept(c: bool) -> Result[int64, string]:
    let failure: Result[int32, string] = Err(`{c} went wrong`)
    let r: Result[int64, string] = c ? Ok(5) : failure
    print(failure)
    print(r)
    return c ? failure : r

fn show(r: Result[int64, string]) -> None:
    print(r)

fn main() -> None:
    for c in [true, false]:
        print(either(c))
        print(nested(c, true))
        print(nested(c, false))
        print(deep(c))
        print(tried(c))
        print(kept(c))
        show(c ? Ok(5) : rr(2))
        let items: list[Result[int64, string]] = [c ? Ok(5) : rr(2), rr(7)]
        print(items)
        let inferred = c ? rr(2) : rr(1.5)
        print(inferred)
        let error: Result[string, int64] = c ? Err(5) : failed(2)
        print(error)
        match held(c):
            Ok(b) => print(b.name)
            Err(e) => print(e)
    print(matched(E.A { v: 5 }))
    print(matched(E.B))
    print(known(G.N { v: 5 }, int64(1)))
    print(known(G.N { v: 1 }, int64(1)))
    print(known(G[string].B, 'x'))
""",
        "\n".join(
            [
                "Ok(5)",
                "Ok(5)",
                "Ok(5)",
                "Ok(Ok(5))",
                "6",
                "Ok(5)",
                "Err(true went wrong)",
                "Ok(5)",
                "Err(true went wrong)",
                "Ok(5)",
                "[Ok(5), Ok(7)]",
                "Ok(2)",
                "Err(5)",
                "held",
                "base",
                "Ok(2)",
                "Ok(2)",
                "Ok(3)",
                "Ok(Ok(2))",
                "3",
                "Ok(2)",
                "Err(false went wrong)",
                "Err(false went wrong)",
                "Err(false went wrong)",
                "Ok(2)",
                "[Ok(2), Ok(7)]",
                "Ok(1.5)",
                "Err(2)",
                "held",
                "base",
                "5",
                "5",
                "Ok(5)",
                "Err(none)",
                "5",
                "Ok(2)",
                "2",
                "Ok(1)",
                "x",
                "Ok(x)",
                "",
            ]
        ),
    )
