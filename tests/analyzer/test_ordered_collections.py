"""Wrong uses of the mutable collections of `std.data.collections`, for docs/examples/02-intermediate/38-more-collections.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity import programs

HEADER = """import std.data.collections as collections
from std.data.collections import Deque, LruCache, PriorityQueue, SortedMap, SortedSet
from std.data.collections import PriorityQueue as Heap

type Name = string where value != ''

class Item:
    pub size: int32 = 0

"""


def errors(folder: Path, source: str) -> list[tuple[str | None, str]]:
    return [(code, message) for code, _, message in programs.errors(folder, HEADER + source)]


@pytest.mark.parametrize(
    ("statement", "code", "message"),
    [
        ("PriorityQueue[Item]()", "E0304", "Protocol 'Comparable' requires method 'compare'"),
        ("PriorityQueue[Item](by=lambda item => item)", "E0304", "Protocol 'Comparable' requires method 'compare'"),
        ("PriorityQueue[Item](by=lambda item => item.weight)", "E0362", "Unknown member 'weight' on 'Item'"),
        ("PriorityQueue([1, 2])", "E0372", "PriorityQueue expects 1 type argument, got 0"),
        ("PriorityQueue[int32](order=1)", "E0363", "Unknown argument 'order'"),
        ("PriorityQueue[int32].ranked([1], lambda item => item)", "E0368", "Cannot access private method 'ranked'"),
        ("SortedSet[Item]()", "E0304", "Protocol 'Comparable' requires method 'compare'"),
        ("SortedMap[Item, int32]()", "E0304", "Protocol 'Comparable' requires method 'compare'"),
        (
            "SortedMap[int32, int32]().starting_with(1)",
            "E0300",
            "'starting_with' needs keys that are a string, got int32",
        ),
        ("SortedSet[char]().starting_with(c'a')", "E0300", "'starting_with' needs keys that are a string, got char"),
        ("print({Deque[int32](): 1})", "E0305", "Map key type 'Deque[int32]' is not hashable"),
        ("Deque[Item]().clone()", "E0305", "'Deque[Item]' has no 'clone'"),
        ("PriorityQueue[int32]().clone()", "E0305", "Cannot clone a value of type PriorityQueue[int32]"),
    ],
)
def test_wrong_uses(tmp_path: Path, statement: str, code: str, message: str) -> None:
    assert errors(tmp_path, f"fn main() -> None:\n    {statement}\n") == [(code, message)]


def test_a_queue_is_made_through_every_name(tmp_path: Path) -> None:
    source = """fn size_of(item: Item) -> int32:
    return item.size

fn main() -> None:
    let by = size_of
    Heap[Item](by=size_of)
    Heap[Item]([], by)
    Heap[int32]([1], descending=true)
    collections.PriorityQueue[Item](by=by, descending=true)
    collections.PriorityQueue[string]()
    print(SortedSet[Name]({'a'}).starting_with('a'))
"""
    assert errors(tmp_path, source) == []


def test_a_class_of_the_program_keeps_its_own_starting_with(tmp_path: Path) -> None:
    source = """class SortedMap:
    pub fn starting_with(self, number: int32) -> int32:
        return number

fn main() -> None:
    print(SortedMap().starting_with(1))
"""
    assert programs.errors(tmp_path, source) == []
