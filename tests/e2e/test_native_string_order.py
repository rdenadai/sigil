"""Order of strings and characters: docs/examples/01-basics/05c-string-order.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_strings_order_by_scalar_values(tmp_path: Path) -> None:
    # In UTF-16, U+1F600 would come before U+FF5E.
    run_with_asan(
        tmp_path,
        """fn same(value: string) -> string:
    return value
fn main() -> None:
    let words = ['b', '', 'ab', 'a', 'Z', 'é', '\\u{1F600}', '\\u{FF5E}', 'a\\0', 'ab']
    words.sort()
    let sorted = true
    for index, word in words:
        if index > 0:
            sorted := sorted and words.get(index - 1) <= word and not (word < words.get(index - 1))
    print(sorted)
    let left = `x{1}`
    let right = `x{2}`
    print(left < right)
    print(left > right)
    print(left <= left)
    print(left >= right)
    print(same(`a{1}`) < same(`a{1}b`))
    print('' < 'a')
    print('a\\0' > 'a')
    print('\\u{1F600}' > '\\u{FF5E}')
    assert left < right
""",
        "true\ntrue\nfalse\ntrue\nfalse\ntrue\ntrue\ntrue\ntrue\n",
    )


def test_characters_order_by_scalar_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn is_digit(letter: char) -> bool:
    return c'0' <= letter <= c'9'
fn main() -> None:
    for letter in '7aé':
        print(is_digit(letter))
    print(c'a' < c'\\u{1F600}')
    print(min(c'b', c'a'))
    print(max(c'b', c'a'))
""",
        "true\nfalse\nfalse\ntrue\na\nb\n",
    )


def test_a_chain_evaluates_each_string_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn show(value: string) -> string:
    print(value)
    return `{value}`
fn between(low: string, value: string, high: string) -> bool:
    return low <= value < high
fn main() -> None:
    print(show('a') < show('b') < show('c'))
    print(show('b') < show('a') < show('c'))
    print(show('a') < show('c') <= show('b') < show('d'))
    let name = `m{1}`
    print('a' <= name < 'n')
    print(name <= name <= name)
    print(between('a', name, `m{1}`))
    let index = 0
    loop index < 3 and `k{index}` < `k{index}x` < 'l':
        index := index + 1
    print(index)
""",
        "a\nb\nc\ntrue\nb\na\nfalse\na\nc\nb\nfalse\ntrue\ntrue\nfalse\n3\n",
    )


def test_min_and_max_of_strings_own_their_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn first(words: list[string]) -> string:
    let found = words.get(0)
    for word in words:
        found := min(found, word)
    return found
fn main() -> None:
    let left = `b{1}`
    let right = `a{1}`
    let low = min(left, right)
    left := 'gone'
    right := 'gone'
    print(low)
    print(max(`c{1}`, `c{2}`))
    print(min('x', 'x'))
    print(first([`z{1}`, `y{2}`, `y{1}`]))
    print(max(...(`p{1}`, `p{0}`)))
    print(min(min(`3{1}`, `2{1}`), `1{1}`).len())
    min(`3{1}`, `2{1}`)
""",
        "a1\nc2\nx\ny1\np1\n2\n",
    )


def test_order_in_junctions_effects_and_early_exits(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn name() -> string:
        ...
fn read(ok: bool) -> Result[string, string]:
    if ok:
        return Ok(`n{1}`)
    return Err(`no{1}`)
fn early(ok: bool) -> Result[bool, string]:
    return Ok(`a{1}` < try read(ok))
fn smaller(ok: bool) -> Result[string, string]:
    return Ok(min(`z{1}`, try read(ok)))
fn known() -> bool & {Ask}:
    return `m{1}` < perform Ask.name()
fn chained() -> bool & {Ask}:
    return `a{1}` < perform Ask.name() < `z{1}`
fn main() -> None:
    let names = any(`b{1}`, `d{1}`)
    if names < 'c':
        print('one is before c')
    for ok in [true, false]:
        match early(ok):
            Ok(value) => print(value)
            Err(error) => print(error)
        match smaller(ok):
            Ok(value) => print(value)
            Err(error) => print(error)
    let answer: bool = handle known():
        effect Ask.name() => resume `n{1}`
    print(answer)
    let inside: bool = handle chained():
        effect Ask.name() => resume `n{1}`
    print(inside)
""",
        "one is before c\ntrue\nn1\nno1\nno1\ntrue\ntrue\n",
    )
