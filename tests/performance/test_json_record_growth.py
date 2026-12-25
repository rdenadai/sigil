"""Work of the compiler for records that derive the protocols of std.formats.json.

Coverage program: docs/examples/02-intermediate/28c-json-records.sl.
"""

from __future__ import annotations

import cProfile
from collections.abc import Callable
from pathlib import Path

import pytest

from src.module_compiler import compile_module_graph
from tests.cli.std_modules import analyze


def _wide(fields: int) -> str:
    lines = "".join(f"    f{index}: list[Option[int32]] = []\n" for index in range(fields))
    return f"@derive(FromJson, ToJson)\nrecord Last:\n{lines}"


def _deep(levels: int) -> str:
    source = "@derive(FromJson, ToJson)\nrecord A0:\n    n: int32\n\n"
    for level in range(1, levels + 1):
        name = "Last" if level == levels else f"A{level}"
        source += f"@derive(FromJson, ToJson)\nrecord {name}:\n    a: A{level - 1}\n    b: list[A{level - 1}]\n\n"
    return source


@pytest.mark.performance
@pytest.mark.parametrize("records", [_wide, _deep])
def test_the_work_grows_with_the_fields_and_the_depth(tmp_path: Path, records: Callable[[int], str]) -> None:
    def calls(size: int) -> int:
        folder = tmp_path / str(size)
        folder.mkdir(exist_ok=True)
        source = f"""import std.formats.json as json
from std.formats.json import FromJson, ToJson

{records(size)}
fn main() -> Result[None, Error]:
    print(try json.dump(try json.parse_as[Last]('')))
    return Ok(None)
"""
        with cProfile.Profile() as profile:
            compile_module_graph(*analyze(folder, source))
        return sum(entry.callcount for entry in profile.getstats())

    calls(4)  # Fills the caches that every program shares.
    counts = [calls(size) for size in (4, 8, 12)]
    small, large = counts[1] - counts[0], counts[2] - counts[1]
    # A check that walks into each nested record again would double the work at every level.
    assert large < 1.5 * small, counts
