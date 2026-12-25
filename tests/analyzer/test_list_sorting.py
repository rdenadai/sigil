"""What `list.sort`, `search` and `pop_first` accept, for docs/examples/02-intermediate/08e-list-methods.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity import programs

ITEM = """class Item:
    pub size: int32 = 0
    pub fn change(self) -> int32:
        self.size := self.size + 1
        return self.size

"""


def errors(folder: Path, source: str) -> list[tuple[str | None, str]]:
    return [(code, message) for code, _, message in programs.errors(folder, ITEM + source)]


@pytest.mark.parametrize(
    ("statement", "code", "message"),
    [
        ("items.sort(by=lambda item => item)", "E0300", "list.sort cannot order by type Item"),
        ("items.sort(lambda item => print('a'))", "E0300", "list.sort cannot order by type none"),
        ("items.sort(by=lambda item => item.weight)", "E0362", "Unknown member 'weight' on 'Item'"),
        ("items.sort(by=3)", "E0307", "list.sort expects a function with one parameter as 'by'"),
        ("items.sort(true)", "E0307", "list.sort expects a function with one parameter as 'by'"),
        ("items.sort(by=lambda a, b => 1)", "E0307", "list.sort expects a function with one parameter as 'by'"),
        ("items.sort()", "E0300", "list.sort does not support element type Item"),
        ("items.sort(descending=true)", "E0300", "list.sort does not support element type Item"),
        ("items.search(Item())", "E0300", "list.search does not support element type Item"),
        ("fixed.sort(by=lambda item => item)", "E0366", "Cannot mutate constant list 'fixed'"),
        ("fixed.pop_first()", "E0366", "Cannot mutate constant list 'fixed'"),
    ],
)
def test_wrong_uses(tmp_path: Path, statement: str, code: str, message: str) -> None:
    source = f"const fixed = [1]\nfn main() -> None:\n    let items = [Item()]\n    {statement}\n"
    assert errors(tmp_path, source) == [(code, message)]


def test_the_key_performs_no_effect(tmp_path: Path) -> None:
    source = """effect Ask:
    fn ask() -> int32:
        ...

fn key(item: int32) -> int32 & {Ask}:
    return perform Ask.ask()

fn main() -> None:
    [1].sort(by=key)
"""
    assert ("E0375", "list.sort needs a 'by' without effects") in errors(tmp_path, source)


def test_a_type_parameter_gets_its_order_from_the_call(tmp_path: Path) -> None:
    source = """fn sort_by[T, K](items: list[T], by: Callable[T, K]) -> None:
    items.sort(by=by)

fn main() -> None:
    sort_by([Item()], lambda item => item.size)
    sort_by([Item()], lambda item => item)
"""
    assert errors(tmp_path, source) == [("E0300", "list.sort cannot order by type Item")]


@pytest.mark.parametrize(
    ("body", "accepted"),
    [
        ("let copy = [...items]\n    copy.sort(by=lambda item => item.size)\n    return copy.len()", True),
        ("return [1, 2].search(2) ?? 0", True),
        ("items.sort(by=lambda item => item.size)\n    return 0", False),
        ("items.pop_first()\n    return 0", False),
        ("let copy = [...items]\n    copy.sort(by=lambda item => item.change())\n    return copy.len()", False),
    ],
)
def test_a_pure_function_follows_the_key(tmp_path: Path, body: str, accepted: bool) -> None:
    found = programs.errors(tmp_path, f"{ITEM}pure fn work(items: list[Item]) -> int64:\n    {body}\n")
    assert (found == []) is accepted, found
