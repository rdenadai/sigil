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
