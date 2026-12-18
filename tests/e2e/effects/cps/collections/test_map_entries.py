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
