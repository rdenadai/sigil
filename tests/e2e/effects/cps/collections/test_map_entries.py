"""Effectful loops over map entries release each entry they bind.

Coverage program: docs/examples/04-expert/20-effects.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

RESUME = "return resume true"
ABORT = "return Ok(-1)"


@pytest.mark.parametrize(
    ("map_type", "literal", "header", "note", "clause", "extra", "expected"),
    [
        ("map[string, int32]", "{'a': 1, 'b': 2}", "entry in iter(xs)", "entry.key", RESUME, "", "a\nb\n2\n"),
        ("map[int32, string]", "{1: 'a', 2: 'b'}", "entry in iter(xs)", "entry.value", RESUME, "", "a\nb\n2\n"),
        (
            "map[string, string]",
            "{'a': 'p', 'b': 'q'}",
            "entry in iter(xs)",
            "`{entry.key}{entry.value}`",
            RESUME,
            "",
            "ap\nbq\n2\n",
        ),
        ("map[string, list[string]]", "{'a': ['x']}", "entry in iter(xs)", "entry.key", RESUME, "", "a\n1\n"),
        ("map[string, int32]", "{'a': 1, 'b': 2}", "i, entry in iter(xs)", "entry.key", RESUME, "", "a\nb\n2\n"),
        ("map[string, int32]", "{'a': 1, 'b': 2}", "entry in iter(xs)", "entry.key", RESUME, "break", "a\n1\n"),
        ("map[string, int32]", "{'a': 1, 'b': 2}", "entry in iter(xs)", "entry.key", ABORT, "", "a\n-1\n"),
        ("map[string, int32]", "{'a': 1, 'b': 2}", "i, entry in iter(xs)", "entry.key", ABORT, "", "a\n-1\n"),
    ],
)
def test_effectful_map_entry_loop_releases_entries(
    tmp_path: Path, map_type: str, literal: str, header: str, note: str, clause: str, extra: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Log:
    fn note(value: string) -> bool:
        ...

fn walk(xs: {map_type}) -> Result[int32, PipelineError] & {{Log}}:
    let count: int32 = 0
    for {header}:
        let keep: bool = perform Log.note({note})
        count := count + 1
        {extra}
    return Ok(count)

fn main() -> Result[None, PipelineError]:
    let xs: {map_type} = {literal}
    let result: Result[int32, PipelineError] = handle walk(xs):
        effect Log.note(value):
            print(value)
            {clause}
    match result:
        Ok(count) => print(count)
        _ => print('error')
    return Ok(None)
""",
        expected,
    )


def test_multishot_resume_over_map_entries_with_continue(tmp_path: Path) -> None:
    # Each operation resumes twice and the clones share one cursor, so the second resume of 'a' finds it spent.
    run_with_asan(
        tmp_path,
        """effect Pick:
    fn choose(key: string) -> int32:
        ...

fn walk(groups: map[string, list[string]]) -> Result[int32, PipelineError] & {Pick}:
    let total: int32 = 0
    for entry in iter(groups):
        let v: int32 = perform Pick.choose(entry.key)
        if v == 0:
            continue
        print(`{entry.key} taken`)
        total += int32(len(entry.value))
    return Ok(total)

fn main() -> Result[None, PipelineError]:
    let groups: map[string, list[string]] = {'a': ['x'], 'b': ['y', 'z']}
    let result: Result[int32, PipelineError] = handle walk(groups):
        effect Pick.choose(key):
            let skipped: Result[int32, PipelineError] = resume 0
            let taken: Result[int32, PipelineError] = resume 1
            return taken
    match result:
        Ok(total) => print(total)
        _ => print('error')
    print(groups)
    return Ok(None)
""",
        "b taken\na taken\n1\n{a: [x], b: [y, z]}\n",
    )


def test_effectful_iterator_loop_releases_record_elements(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Item:
    name: string
    tags: list[string]

effect Log:
    fn note(value: string) -> bool:
        ...

fn walk(items: list[Item]) -> Result[int32, PipelineError] & {Log}:
    let count: int32 = 0
    for item in iter(items):
        let keep: bool = perform Log.note(item.name)
        if not keep:
            break
        count += int32(len(item.tags))
    return Ok(count)

fn main() -> Result[None, PipelineError]:
    let items: list[Item] = [Item { name: 'a', tags: ['x'] }, Item { name: 'b', tags: ['y', 'z'] }, Item { name: 'c', tags: [] }]
    let result: Result[int32, PipelineError] = handle walk(items):
        effect Log.note(value):
            print(value)
            return resume value != 'c'
    match result:
        Ok(count) => print(count)
        _ => print('error')
    return Ok(None)
""",
        "a\nb\nc\n3\n",
    )
