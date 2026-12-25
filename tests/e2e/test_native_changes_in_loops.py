"""The body of a loop changes the collection that the loop reads: no element is used after it is freed.

docs/examples/02-intermediate/08b-collection-iteration-and-control-flow.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("optimize", [False, True])
def test_a_loop_whose_body_empties_and_fills_its_collection(tmp_path: Path, optimize: bool) -> None:
    source = """fn main():
    let texts = [`a{1}`, `b{2}`, `c{3}`]
    let turns = 0
    for text in texts:
        texts.clear()
        turns += 1
        if turns < 40:
            for _ in 0..turns + 1:
                texts.append(`{text}{turns}`)
        assert text.len() >= 2
    print(turns)
    let names = {`a{1}`: `x{1}`, `b{2}`: `y{2}`}
    for name, value in names:
        names.clear()
        for number in 0..50:
            names.set(`{value}{number}`, `{name}{number}`)
        assert name.len() == 2 and value.len() == 2
        break
    print(names.len())
    let kept = {`a{1}`, `b{2}`, `c{3}`}
    for name in kept:
        kept.clear()
        for number in 0..50:
            kept.add(`{name}{number}`)
        assert name.len() == 2
        break
    print(kept.len())
"""
    run_with_asan(tmp_path, source, "40\n50\n50\n", optimize=optimize)
