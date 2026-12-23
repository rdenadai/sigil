"""Loops with a `perform` in the body over elements of every managed type."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20-effects.sl: each clone of the loop owns the element it was suspended with.
SOURCE = """effect Ask:
    fn next(key: string) -> string:
        ...
    fn shown() -> Shown:
        ...

protocol Shown:
    fn show(self) -> string:
        ...

class Item:
    name: string
    fn new(name: string) -> Item:
        self.name = name
        return self
    fn show(self) -> string:
        return self.name

fn text(value: int32) -> string:
    return `{value}`

fn work(tag: string) -> string & {Ask}:
    let items: LIST
    let out: string = ''
    for item in items:
        out := `{out}{perform Ask.next(tag)}`
        print(USE)
    return out

fn choose(shown: Option[Shown]) -> string & {Ask}:
    let found: Shown = shown ?? perform Ask.shown()
    return found.show()

fn main() -> None:
    let tag: string = input()
    let resumed: string = handle work(tag):
        effect Ask.next(key) => resume `{key}1`
        effect Ask.shown() => resume Item('never')
    print(resumed)
    let aborted: string = handle work(tag):
        effect Ask.next(key) => abort `{key}2`
        effect Ask.shown() => resume Item('never')
    print(aborted)
    let twice: string = handle work(tag):
        effect Ask.next(key):
            resume '3'
            return resume '4'
        effect Ask.shown() => resume Item('never')
    print(twice)
"""


@pytest.mark.parametrize(
    ("items", "use", "first", "second"),
    [
        ("list[Item] = [Item(tag), Item('b')]", "item.show()", "a", "b"),
        ("list[Shown] = [Item(tag), Item('b')]", "item.show()", "a", "b"),
        ("list[Option[string]] = [tag, None]", "item ?? 'none'", "a", "none"),
        ("list[map[string, string]] = [{tag: tag}, {}]", "item.len()", "1", "0"),
        ("list[set[string]] = [{tag}, {tag, 'b'}]", "item.len()", "1", "2"),
        ("list[Callable[int32, string]] = [text, lambda v: int32 -> string => tag]", "item(5)", "5", "a"),
    ],
)
def test_loop_with_a_perform_owns_its_elements(tmp_path: Path, items: str, use: str, first: str, second: str) -> None:
    lines = [first, second, "a1a1", "a2", first, second, second, first, second, second, "44"]
    run_with_asan(
        tmp_path,
        SOURCE.replace("LIST", items).replace("USE", use),
        "\n".join(lines) + "\n",
        input_data="a\n",
    )


def test_default_of_a_protocol_option_performs(tmp_path: Path) -> None:
    source = SOURCE.replace("LIST", "list[string] = [tag]").replace("USE", "item")
    main = """fn main() -> None:
    let tag: string = input()
    for held in [true, false]:
        let shown: Option[Shown] = None
        if held:
            shown := Item(tag)
        let found: string = handle choose(shown):
            effect Ask.next(key) => resume key
            effect Ask.shown():
                resume Item('dropped')
                return resume Item(`{tag}!`)
        print(found)
"""
    run_with_asan(tmp_path, source[: source.index("fn main")] + main, "a\na!\n", input_data="a\n")
