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
