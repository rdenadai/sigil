"""A short list is made as one block with its first elements; it behaves as a list with storage of its own.

Coverage program: docs/examples/02-intermediate/08e-list-methods.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

SOURCE = """\
fn main() -> None:
    let small = [3, 1, 2]
    small.sort()
    print(small)
    small.sort(by=lambda value => -value)
    print(small)
    small.sort(descending=true)
    for i in range(20):
        small.append(i)
    print(small)
    let words = ['pear', 'fig', 'plum']
    words.sort()
    print(' '.join(words))
    words.sort(by=lambda word => (len(word), word))
    words.append(`kiwi{len(words)}`)
    print(' '.join(words))
    let keyed = ['ccc', 'a', 'bb']
    keyed.sort(by=lambda word => len(word))
    keyed.append('dddd')
    keyed.sort(descending=true)
    print(' '.join(keyed))
    let other = words
    other.append('last')
    print(len(words))
    let large = [20, 19, 18, 17, 16, 15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
    large.sort()
    large.append(0)
    large.sort()
    print(large)
    let nested = [[2, 1], [4, 3]]
    nested.get(0).sort()
    nested.get(1).append(5)
    print(nested)
    let joined = [0, ...small, 9]
    print(len(joined))
    let filled = [1, 2]
    filled.insert(0, 0)
    let _ = filled.pop()
    filled.clear()
    filled.append(7)
    print(filled)
"""

EXPECTED = """\
[1, 2, 3]
[3, 2, 1]
[3, 2, 1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19]
fig pear plum
fig pear plum kiwi3
dddd ccc bb a
5
[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]
[[1, 2], [4, 3, 5]]
25
[7]
"""


@pytest.mark.parametrize("optimize", [False, True])
def test_a_short_list_sorts_and_grows_out_of_its_block(tmp_path: Path, optimize: bool) -> None:
    run_with_asan(tmp_path, SOURCE, EXPECTED, optimize=optimize)
