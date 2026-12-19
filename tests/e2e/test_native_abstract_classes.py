from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_dispatches_concrete_override_through_abstract_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """abstract class Shape:
    fn area(self) -> int32:
        pass

class Circle(Shape):
    radius: int32 = 40

    override fn area(self) -> int32:
        return self.radius + 2

fn area_of(shape: Shape) -> int32:
    return shape.area()

fn main() -> int32:
    return area_of(Circle())
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_dispatches_generic_override_through_abstract_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """abstract class Mapper[T]:
    fn transform[U](self, value: U) -> U:
        pass

class IntMapper(Mapper[int32]):
    override fn transform[U](self, value: U) -> U:
        return value

fn use(mapper: Mapper[int32]) -> int32:
    return mapper.transform[int32](40)

fn main() -> int32:
    return use(IntMapper()) + 2
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_inherits_concrete_method_from_abstract_base(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """abstract class Shape:
    fn area(self) -> int32:
        pass

    fn describe(self) -> int32:
        return 40

class Circle(Shape):
    override fn area(self) -> int32:
        return self.describe() + 2

fn main() -> int32:
    let circle = Circle()
    return circle.area()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_runs_inherited_abstract_base_constructor(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """abstract class Shape:
    value: int32

    fn new(value: int32) -> Shape:
        self.value = value
        return self

    fn area(self) -> int32:
        pass

class Circle(Shape):
    fn new(value: int32):
        super(value)

    override fn area(self) -> int32:
        return self.value + 2

fn main() -> int32:
    let circle = Circle(40)
    return circle.area()
""",
    )

    assert result.returncode == 42, result.stderr


@pytest.mark.parametrize(("modifier", "body"), [("abstract ", "pass"), ("", "return 1")])
def test_native_protocol_value_of_base_type_runs_the_override(tmp_path: Path, modifier: str, body: str) -> None:
    """Coverage program: docs/examples/02-intermediate/11b-abstract-classes.sl."""
    result = run_program(
        tmp_path,
        f"""protocol Source:
    fn fetch(self) -> int32:
        ...

{modifier}class Base:
    fn fetch(self) -> int32:
        {body}

class Concrete(Base):
    override fn fetch(self) -> int32:
        return 7

fn use(s: Source) -> int32:
    return s.fetch()

fn main() -> None:
    let b: Base = Concrete()
    print(use(b))
    print(use(Concrete()))
""",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n7\n"
