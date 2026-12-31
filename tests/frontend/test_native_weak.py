"""Check ARC and generic specialization with the native Weak implementation."""

import os
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_weak_releases_the_target_and_retains_the_value_from_get(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.language.weak import Weak

class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

fn watch[T](box: Box[T]) -> Weak[Box[T]]:
    return Weak(box)

fn main():
    let target: Option[Box[int32]] = Box(42)
    let weak = Weak[Box[int32]]()
    if target is Box[int32]:
        weak := watch(target)
        print(weak == Weak(target))
    let shared = clone(weak)
    let frozen = (shared, 1)
    let (copy, _) = frozen
    print(copy is weak)
    let held = weak.get()
    target := None
    let observed = shared.get()
    if observed is Box[int32]:
        print(observed.value)
    observed := None
    print(held is None)
    held := None
    print(weak.get() is None)
    print(Weak(Box(7)).get() is None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\ntrue\n42\nfalse\ntrue\ntrue\n", "")


@pytest.mark.parametrize(
    ("body", "wrong_type"),
    [
        ("fn bad(ref: Weak[int32]):\n    print(1)\n", "int32"),
        ("fn bad():\n    let weak = Weak([1])\n", "list[int32]"),
        ("fn bad[T](value: T) -> Weak[T]:\n    return Weak(value)\n", "T"),
    ],
)
def test_native_weak_rejects_non_class_targets(
    native_codegen: Path, tmp_path: Path, body: str, wrong_type: str
) -> None:
    entry = tmp_path / "main.sl"
    entry.write_text("from std.language.weak import Weak\n\n" + body)
    output = tmp_path / "program.o"
    result = subprocess.run(
        [native_codegen, "compile-object", entry, output],
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "PATH": ""},
    )
    assert result.returncode == 2, result.stderr
    assert f"E0372: A Weak refers to an object of a class, not to {wrong_type}" in result.stdout
    assert not output.exists()


@pytest.mark.e2e
def test_native_constructor_callback_can_capture_weak_self(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.language.weak import Weak

class Button:
    pub name: string = 'ready'
    pub press: Callable[None] = lambda => print('default')

    fn new():
        let observer = Weak(self)
        self.press := lambda => show(observer)

fn show(observer: Weak[Button]) -> None:
    let button = observer.get()
    print(button?.name ?? 'gone')

fn build_callback() -> Callable[None]:
    let button = Button()
    let press = button.press
    press()
    return press

fn main():
    let press = build_callback()
    press()
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "ready\ngone\n", "")
