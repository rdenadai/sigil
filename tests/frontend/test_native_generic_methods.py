"""Check specialization of virtual and static generic methods."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_specializes_virtual_generic_methods_and_super(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """abstract class Mapper[T]:
    fn transform[U](self, value: U) -> U:
        pass

class Plain(Mapper[int32]):
    override fn transform[U](self, value: U) -> U:
        print('plain')
        return value

class Marked(Plain):
    override fn transform[Item](self, value: Item) -> Item:
        print('marked')
        let _ = super.transform([value])
        return super.transform(value)

    fn apply[Item](self, value: Item, change: Callable[Item, Item]) -> Item:
        return change(self.transform(value))

    static fn identity[Item](value: Item) -> Item:
        return value

fn held(mapper: Mapper[int32]) -> string:
    return mapper.transform[string]('word')

fn main():
    print(held(Plain()))
    print(held(Marked()))
    print(Marked().apply(40, lambda value => value + 2))
    print(Marked.identity[int32](9))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "plain\nword\nmarked\nplain\nplain\nword\nmarked\nplain\nplain\n42\n9\n",
        "",
    )
