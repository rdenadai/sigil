"""`continue` and `break` after a suspension in a `for` or `loop` body.

Coverage program: docs/examples/04-expert/20-effects.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

KEYS = "['a', '', 'bb', '', '123456789', 'c']"


@pytest.mark.parametrize(
    ("source_type", "literal", "header", "key"),
    [
        ("list[string]", KEYS, "x in xs", "x"),
        ("list[string]", KEYS, "x in iter(xs)", "x"),
        ("list[string]", KEYS, "i, x in xs", "x"),
        ("set[string]", "{'a', '', 'bb', '123456789', 'c'}", "x in xs", "x"),
        (
            "map[string, int32]",
            "{'a': 1, '': 2, 'bb': 3, '123456789': 4, 'c': 5}",
            "entry in iter(xs)",
            "entry.key",
        ),
        ("int32", "6", "i in 0..xs", f"{KEYS}.get(i)"),
    ],
)
def test_for_loop_continue_and_break_after_perform(
    tmp_path: Path, source_type: str, literal: str, header: str, key: str
) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Ask:
    fn get(key: string) -> int32:
        ...

fn work(xs: {source_type}) -> Result[int32, PipelineError] & {{Ask}}:
    let total: int32 = 0
    for {header}:
        let v: int32 = perform Ask.get({key})
        if v == 0:
            continue
        if v == 9:
            break
        total += 100
    return Ok(total)

fn main() -> Result[None, PipelineError]:
    let xs: {source_type} = {literal}
    let result: Result[int32, PipelineError] = handle work(xs):
        effect Ask.get(key) => resume int32(len(key))
    match result:
        Ok(total) => print(total)
        _ => print('error')
    return Ok(None)
""",
        "200\n",
    )


def test_list_loop_continue_after_perform_in_plain_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn get(key: string) -> int32:
        ...

fn work(names: list[string]) -> int32 & {Ask}:
    let total: int32 = 0
    for name in names:
        let v: int32 = perform Ask.get(name)
        if v == 0:
            continue
        total += 100
    return total

fn main() -> None:
    let first: int32 = handle work(['a', 'b', 'ccc', '']):
        effect Ask.get(key) => resume int32(len(key))
    print(first)
    let second: int32 = handle work(['', 'a']):
        effect Ask.get(key) => resume int32(len(key))
    print(second)
""",
        "300\n100\n",
    )


def test_nested_loops_continue_after_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn get(key: string) -> int32:
        ...

fn work(rows: list[list[string]]) -> Result[int32, PipelineError] & {Ask}:
    let total: int32 = 0
    for row in rows:
        for x in row:
            let v: int32 = perform Ask.get(x)
            if v == 0:
                continue
            if v == 9:
                break
            total += 1
        let w: int32 = perform Ask.get('zz')
        if int32(len(row)) == 1:
            continue
        total += 100
    return Ok(total)

fn main() -> Result[None, PipelineError]:
    let rows: list[list[string]] = [['a', '', 'b', '123456789', 'c'], ['q'], ['', 'r']]
    let result: Result[int32, PipelineError] = handle work(rows):
        effect Ask.get(key) => resume int32(len(key))
    match result:
        Ok(total) => print(total)
        _ => print('error')
    return Ok(None)
""",
        "204\n",
    )


def test_condition_loop_continue_and_break_after_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn get(key: int32) -> int32:
        ...

fn work() -> int32 & {Ask}:
    let total: int32 = 0
    let i: int32 = 0
    loop i < 6:
        i += 1
        let v: int32 = perform Ask.get(i)
        if v == 0:
            continue
        if v == 9:
            break
        total += 100
    return total

fn answer(key: int32) -> int32:
    if key == 2 or key == 4:
        return 0
    if key == 5:
        return 9
    return 1

fn main() -> None:
    let total: int32 = handle work():
        effect Ask.get(key) => resume answer(key)
    print(total)
""",
        "200\n",
    )


@pytest.mark.parametrize(
    ("source_type", "literal", "header", "key"),
    [
        ("int32", "5", "i in 0..xs", "['a', '', 'bb', 'c', 'dd'].get(i)"),
        ("set[string]", "{'a', '', 'bb', 'c', 'dd'}", "x in xs", "x"),
        ("list[string]", "['a', '', 'bb', 'c', 'dd']", "x in iter(xs)", "x"),
    ],
)
def test_continue_in_nested_branches_after_perform(
    tmp_path: Path, source_type: str, literal: str, header: str, key: str
) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Ask:
    fn get(key: string) -> int32:
        ...

fn work(xs: {source_type}) -> Result[int32, PipelineError] & {{Ask}}:
    let total: int32 = 0
    for {header}:
        let v: int32 = perform Ask.get({key})
        if v > 0:
            if v == 2:
                continue
            else:
                total += 1
        else:
            continue
        total += 100
    return Ok(total)

fn main() -> Result[None, PipelineError]:
    let xs: {source_type} = {literal}
    let result: Result[int32, PipelineError] = handle work(xs):
        effect Ask.get(key) => resume int32(len(key))
    match result:
        Ok(total) => print(total)
        _ => print('error')
    return Ok(None)
""",
        "202\n",
    )
