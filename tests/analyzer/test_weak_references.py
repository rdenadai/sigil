"""What `Weak[T]` of std.language.weak accepts: docs/examples/02-intermediate/11e-weak-references.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

import src.main as main_module

HEADER = """from std.language.weak import Weak
import std.concurrent.worker as worker

record Point:
    x: int32

protocol Named:
    fn name(self) -> string

class Item:
    pub n: int32 = 1

class Box[T]:
    pub value: Option[T] = None

fn use(weak: Weak[Item]) -> int32:
    return 1

"""


def check(tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str) -> str:
    program = tmp_path / "program.sl"
    program.write_text(HEADER + source + "\nfn main() -> None:\n    print(1)\n")
    main_module.main([str(program), "--check"])
    return capsys.readouterr().err


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ("fn f(weak: Weak[int32]) -> None:\n    print(1)\n", "int32"),
        ("fn f(weak: Weak[Named]) -> None:\n    print(1)\n", "Named"),
        ("fn f() -> None:\n    let weak = Weak(Point { x: 1 })\n", "Point"),
        ("fn f() -> None:\n    let weak = Weak([1])\n", "list[int32]"),
        ("fn f() -> None:\n    let weak = Weak[Option[Item]]()\n", "Option[Item]"),
        ("class Holder[T]:\n    pub weak: Weak[T] = Weak[T]()\n", "T"),
        ("fn f[T](value: T) -> Weak[T]:\n    return Weak(value)\n", "T"),
    ],
)
def test_only_objects_of_classes(tmp_path: Path, capsys, source: str, kind: str) -> None:
    assert f"error[E0372]: A Weak refers to an object of a class, not to {kind}\n" in check(tmp_path, capsys, source)


def test_the_type_comes_from_the_object_or_the_place(tmp_path: Path, capsys) -> None:
    source = """record Kept:
    item: Weak[Item]

class Tree[T]:
    pub value: T
    pub parent: Weak[Tree[T]] = Weak()

    fn new(value: T):
        self.value = value

fn f() -> None:
    let kept = Kept { item: Weak(Item()) }
    let given: list[Weak[Item]] = [kept.item, Weak()]
    let box: Weak[Box[int32]] = Weak(Box[int32]())
    print(use(Weak(Item())))
    print(len(given))
"""
    assert check(tmp_path, capsys, source) == ""


def test_a_weak_stays_in_its_worker(tmp_path: Path, capsys) -> None:
    source = "fn f() -> None:\n    let started = worker.spawn(use, Weak(Item()))\n"
    assert "error[E0329]: Type 'Weak[Item]' is not sendable between workers" in check(tmp_path, capsys, source)


def test_a_lambda_captures_a_weak_and_not_self(tmp_path: Path, capsys) -> None:
    source = """class Button:
    pub parent: Weak[Button] = Weak()
    pub on_press: Callable[int32, int32] = lambda n => n

    pub fn listen(self) -> None:
        let me = Weak(self)
        let up = self.parent
        self.on_press := lambda n => count(me) + count(up) + n

fn count(button: Weak[Button]) -> int32:
    return button.get() is Button ? 1 : 0
"""
    assert check(tmp_path, capsys, source) == ""
    error = check(tmp_path, capsys, source.replace("count(me)", "count(Weak(self))"))
    assert "error[E0381]: Lambdas cannot capture self" in error
    assert "help: Capture `Weak(self)` of std.language.weak" in error


def test_a_field_gives_the_type_of_a_generic_record(tmp_path: Path, capsys) -> None:
    source = """record Link[T]:
    to: Weak[Box[T]]

record Pair[A, B]:
    link: Link[A]
    other: B

enum Ref[T]:
    To { weak: Weak[Box[T]] }
    Nothing { value: T }

fn made[T](box: Box[T]) -> Link[T]:
    return Link { to: Weak(box) }

fn f() -> None:
    let box = Box[int32]()
    let link: Link[int32] = Link { to: Weak(box) }
    let pair: Pair[int32, string] = Pair { link: Link { to: Weak(box) }, other: 'a' }
    let ref: Ref[int32] = Ref.To { weak: Weak(box) }
"""
    assert check(tmp_path, capsys, source) == ""
    source = source.replace("let link: Link[int32]", "let link: Link[string]")
    assert "Argument 1 expects Option[Box[string]], got Box[int32]" in check(tmp_path, capsys, source)
