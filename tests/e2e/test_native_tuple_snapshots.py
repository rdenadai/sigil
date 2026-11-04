from pathlib import Path

from tests.e2e.native_harness import E2E_SKIP, run_program


@E2E_SKIP
def test_variadic_tuple_snapshots_nested_list(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let source: list[int32] = [1]
    let values: tuple[list[int32], ...] = (source,)
    source.append(2)
    for value in iter(values):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "[1]\n"


@E2E_SKIP
def test_fixed_tuple_snapshots_class_element(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Person:
    name: string

    fn new(name: string):
        self.name = name

fn main() -> Result[None, PipelineError]:
    let person: Person = Person('Alice')
    let people: tuple[Person] = (person,)
    person.name := 'Bob'
    match people:
        (snapshot,) if true => print(snapshot.name)
        _ => print('missing')
    print(person.name)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "Alice\nBob\n"


@E2E_SKIP
def test_variadic_tuple_snapshot_preserves_derived_class_dispatch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    fn value() -> int32:
        return 1

class Child(Base):
    extra: int32

    fn new(extra: int32):
        self.extra = extra

    override fn value() -> int32:
        return self.extra

fn main() -> Result[None, PipelineError]:
    let child: Base = Child(42)
    let values: tuple[Base, ...] = (child,)
    for item in iter(values):
        print(item.value())
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@E2E_SKIP
def test_snapshot_callback_in_base_method_sees_later_subclass(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    fn value() -> int32:
        return 1

    fn print_values() -> Result[None, PipelineError]:
        let values: tuple[Base, ...] = (self,)
        for item in iter(values):
            print(item.value())
        return Ok(None)

class Child(Base):
    override fn value() -> int32:
        return 42

fn main() -> Result[None, PipelineError]:
    let child: Base = Child()
    return child.print_values()
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@E2E_SKIP
def test_snapshot_dispatch_includes_generic_subclass_specialization(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    stored: T

    fn new(stored: T):
        self.stored = stored

    fn value() -> int32:
        return 1

class Child[U](Base[U]):
    fn new(stored: U):
        super(stored)

    override fn value() -> int32:
        return 42

fn main() -> Result[None, PipelineError]:
    let child: Base[int32] = Child[int32](7)
    let values: tuple[Base[int32], ...] = (child,)
    for item in iter(values):
        print(item.value())
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@E2E_SKIP
def test_tuple_snapshot_copies_class_keys_inside_collections(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Key:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> Result[None, PipelineError]:
    let key: Key = Key(7)
    let mapping: map[Key, int32] = {key: 42}
    let mappings: tuple[map[Key, int32], ...] = (mapping,)
    key.value := 9
    for saved in iter(mappings):
        for entry in iter(saved):
            let saved_key: Key = entry.key
            print(saved_key.value)
        print(saved.get(key, 0))
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n42\n"


@E2E_SKIP
def test_frozen_class_snapshot_rejects_protocol_field_write(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol MutableValue:
    value: int32

class Box:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> Result[None, PipelineError]:
    let box: Box = Box(1)
    let snapshots: tuple[Box, ...] = (box,)
    for frozen in iter(snapshots):
        let view: MutableValue = frozen
        view.value := 2
    return Ok(None)
""",
    )

    assert result.returncode != 0


@E2E_SKIP
def test_fixed_tuple_snapshots_nested_class_collection(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Basket:
    items: list[int32]

    fn new(items: list[int32]):
        self.items = items

fn main() -> Result[None, PipelineError]:
    let source: list[int32] = [1]
    let baskets: tuple[Basket, ...] = (Basket(source),)
    source.append(2)
    for basket in iter(baskets):
        print(basket.items)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "[1]\n"
