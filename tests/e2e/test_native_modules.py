from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT, compile_program, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_calls_function_from_local_module(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text(
        "module math\nexport fn double(value: int32) -> int32:\n    return value * 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import math\nfn main() -> None:\n    print(math.double(3))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "6\n"


def test_native_compiler_calls_from_import_alias(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text(
        "export fn double(value: int32) -> int32:\n    return value * 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from math import double as twice\nfn main() -> None:\n    print(twice(4))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "8\n"


def test_native_compiler_reexports_an_imported_name(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text(
        "export fn double(value: int32) -> int32:\n    return value * 2\n",
        encoding="utf-8",
    )
    (tmp_path / "facade.sl").write_text(
        "from math import double as twice\nexport twice\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from facade import twice\nfn main() -> None:\n    print(twice(5))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "10\n"


def test_native_compiler_uses_qualified_nested_module_paths(tmp_path: Path) -> None:
    package = tmp_path / "app"
    package.mkdir()
    (package / "math.sl").write_text(
        "module app.math\nexport fn double(value: int32) -> int32:\n    return value * 2\n",
        encoding="utf-8",
    )
    (package / "numbers.sl").write_text(
        "module app.numbers\nexport fn double(value: int32) -> int32:\n    return value + value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import app.math\nimport app.numbers\n"
        "fn main() -> None:\n    print(app.math.double(3))\n    print(app.numbers.double(4))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "6\n8\n"


def test_native_compiler_supports_module_aliases(tmp_path: Path) -> None:
    package = tmp_path / "app"
    package.mkdir()
    (package / "math.sl").write_text(
        "module app.math\nexport fn double(value: int32) -> int32:\n    return value * 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import app.math as math\nfn main() -> None:\n    print(math.double(4))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "8\n"


def test_entry_filename_does_not_collide_with_dotted_import_identity(tmp_path: Path) -> None:
    package = tmp_path / "app"
    package.mkdir()
    (package / "math.sl").write_text(
        "module app.math\nexport fn double(value: int32) -> int32:\n    return value * 2\n",
        encoding="utf-8",
    )
    entry = tmp_path / "app.math.sl"
    entry.write_text(
        "import app.math\nfn main() -> None:\n    print(app.math.double(5))\n",
        encoding="utf-8",
    )
    build_dir = tmp_path / "build"

    compile_result = compile_program(entry, build_dir)
    assert compile_result.returncode == 0, compile_result.stderr

    result = subprocess.run(
        [str(build_dir / entry.stem)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "10\n"


def test_native_compiler_reads_exported_module_constant(tmp_path: Path) -> None:
    (tmp_path / "constants.sl").write_text(
        "export const ANSWER: int32 = 40 + 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from constants import ANSWER\nfn main() -> None:\n    print(ANSWER)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_reads_name_list_exported_module_constant(tmp_path: Path) -> None:
    (tmp_path / "constants.sl").write_text("const ANSWER: int32 = 40 + 2\nexport ANSWER\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "from constants import ANSWER\nfn main() -> None:\n    print(ANSWER)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_initializes_module_values_in_dependency_order(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text("export const SEED: int32 = 40\n", encoding="utf-8")
    (tmp_path / "values.sl").write_text(
        "from base import SEED\nexport const ANSWER: int32 = SEED + 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from values import ANSWER\nfn main() -> None:\n    print(ANSWER)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_initializes_repeated_imports_once(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "fn initial_count() -> int32:\n    print('initialized')\n    return 1\n"
        "export let count: int32 = initial_count()\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import state\nfrom state import count as total\n"
        "fn main() -> None:\n    print('main')\n    print(state.count + total)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "initialized\nmain\n2\n"


def test_native_compiler_initializes_shared_dependency_once(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "fn initial_count() -> int32:\n    print('state initialized')\n    return 1\n"
        "export let count: int32 = initial_count()\n",
        encoding="utf-8",
    )
    (tmp_path / "left.sl").write_text(
        "from state import count\nexport const left: int32 = count\n",
        encoding="utf-8",
    )
    (tmp_path / "right.sl").write_text(
        "from state import count\nexport const right: int32 = count\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from left import left\nfrom right import right\nfn main() -> None:\n    print(left + right)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "state initialized\n2\n"


def test_native_compiler_mutates_exported_value_through_module_alias(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 0\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "import state\nfn main() -> None:\n    state.count := state.count + 1\n    print(state.count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_native_compiler_shares_mutable_exported_values(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 0\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "from state import count\n"
        "fn main() -> None:\n    count := count + 1\n    count := count + 1\n    print(count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_native_compiler_shares_mutable_export_across_import_forms(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 0\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "import state\nfrom state import count as imported_count\nfn main() -> None:\n"
        "    state.count := 7\n"
        "    print(imported_count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_native_compiler_constructs_and_calls_an_exported_class(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "export class Counter:\n"
        "    value: int32 = 0\n"
        "    fn new(value: int32) -> Counter:\n"
        "        self.value := value\n"
        "        return self\n"
        "    pub fn current() -> int32:\n"
        "        return self.value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from geometry import Counter\n"
        "fn main() -> None:\n    let counter: Counter = Counter(12)\n    print(counter.current())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "12\n"


def test_native_compiler_calls_static_methods_of_an_imported_generic_class(tmp_path: Path) -> None:
    # Nothing but the call names `Box[bool]`, so the providing module must still define it.
    (tmp_path / "boxes.sl").write_text(
        "module boxes\nexport class Item:\n    pub n: int32 = 7\n\n"
        "export class Box[T]:\n    pub value: T\n\n    fn new(value: T):\n        self.value = value\n\n"
        "    pub static fn make(value: T) -> Box[T]:\n        return Box[T](value)\n\n"
        "    pub static fn zero() -> int32:\n        return 4\n\n"
        "    pub static fn second[U](value: T, other: U) -> U:\n        return other\n\n"
        "export class Named[T](Box[T]):\n    fn new(value: T):\n        super(value)\n",
        encoding="utf-8",
    )
    calls = (
        "    print({m}Box[int32].make(3).value)\n    print({m}Box[bool].zero())\n    print({m}Named[string].zero())\n"
        "    print({m}Box[int64].second(1, 'u'))\n    print(near(1.5))\n"
    )
    near = "fn near[T](value: T) -> int32:\n    return {m}Box[T].zero()\n\nfn main() -> None:\n"

    for imports, prefix, extra in (
        ("import boxes\n\n", "boxes.", ""),
        ("from boxes import Box, Item, Named\n\n", "", "    print(Box[Item].make(Item()).value.n)\n"),
    ):
        source = imports + (near + calls).format(m=prefix) + extra
        result = run_program(tmp_path, source, capture_native_output=True)

        assert result.returncode == 0, result.stderr
        assert result.stdout == "3\n4\n4\nu\n4\n" + ("7\n" if extra else "")


def test_native_compiler_constructs_a_class_through_its_module(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "module geometry\nexport class Counter:\n"
        "    value: int32 = 0\n"
        "    fn new(value: int32) -> Counter:\n        self.value := value\n        return self\n"
        "    pub fn current() -> int32:\n        return self.value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import geometry\nfn main() -> None:\n    let counter = geometry.Counter(12)\n    print(counter.current())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "12\n"


def test_native_compiler_calls_generic_function_through_its_module(tmp_path: Path) -> None:
    (tmp_path / "functions.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import functions\nfn main() -> None:\n    print(functions.identity[int32](42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_constructs_generic_class_through_its_module(tmp_path: Path) -> None:
    (tmp_path / "boxes.sl").write_text(
        "export class Box[T]:\n"
        "    value: T\n"
        "    fn new(value: T) -> Box[T]:\n        self.value = value\n        return self\n"
        "    pub fn get() -> T:\n        return self.value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import boxes\nfn main() -> None:\n    let box = boxes.Box[int32](13)\n    print(box.get())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "13\n"


def test_native_compiler_constructs_module_class_without_explicit_constructor(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "export class Counter:\n    value: int32 = 42\n    pub fn current() -> int32:\n        return self.value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import geometry\nfn main() -> None:\n    let counter = geometry.Counter()\n    print(counter.current())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_calls_static_method_on_imported_class(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "export class Counter:\n    static pub fn answer() -> int32:\n        return 42\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from geometry import Counter\nfn main() -> None:\n    print(Counter.answer())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_calls_static_method_through_its_module(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "export class Counter:\n    static pub fn answer() -> int32:\n        return 42\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import geometry\nfn main() -> None:\n    print(geometry.Counter.answer())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_resolves_same_named_classes_by_module(tmp_path: Path) -> None:
    (tmp_path / "first.sl").write_text(
        "module first\nexport class Counter:\n    static pub fn answer() -> int32:\n        return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "second.sl").write_text(
        "module second\nexport class Counter:\n    static pub fn answer() -> int32:\n        return 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import first\nimport second\nfn main() -> None:\n"
        "    print(first.Counter.answer())\n"
        "    print(second.Counter.answer())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n"


def test_native_compiler_calls_static_method_on_aliased_imported_class(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "export class Counter:\n    static pub fn answer() -> int32:\n        return 42\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from geometry import Counter as C\nfn main() -> None:\n    print(C.answer())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_imports_class_with_unused_generic_method(tmp_path: Path) -> None:
    (tmp_path / "identity.sl").write_text(
        "export class Identity:\n    static pub fn identity[T](value: T) -> T:\n        return value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from identity import Identity\nfn main() -> None:\n    print(42)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_imports_uninstantiated_class_with_required_field(tmp_path: Path) -> None:
    (tmp_path / "required.sl").write_text(
        "export class Required:\n    value: int32\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from required import Required\nfn main() -> None:\n    print(42)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_calls_generic_static_method_on_imported_class(tmp_path: Path) -> None:
    (tmp_path / "identity.sl").write_text(
        "export class Identity:\n    static pub fn identity[T](value: T) -> T:\n        return value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from identity import Identity\nfn main() -> None:\n    print(Identity.identity[int32](42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_dispatches_imported_generic_override_through_base_type(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export abstract class Mapper[T]:\n    pub fn transform[U](self, value: U) -> int32:\n        pass\n",
        encoding="utf-8",
    )
    (tmp_path / "implementation.sl").write_text(
        "from base import Mapper\n"
        "export class IntMapper(Mapper[int32]):\n"
        "    override fn transform[U](self, value: U) -> int32:\n        return 41\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from base import Mapper\nfrom implementation import IntMapper\n"
        "fn transform(mapper: Mapper[int32]) -> int32:\n    return mapper.transform[int32](40)\n"
        "fn main() -> int32:\n    return transform(IntMapper()) + 1\n",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_inherits_imported_generic_method_without_override(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n    pub fn echo[T](self, value: T) -> T:\n        return value\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\nexport class Child(Base):\n    marker: int32 = 1\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from child import Child\nfn main() -> int32:\n    let child = Child()\n    return child.echo[int32](42)\n",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_inherits_from_imported_generic_base_specialization(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base[T]:\n    pub fn echo[U](self, value: U) -> U:\n        return value\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\nexport class Child[T](Base[T]):\n    marker: int32 = 1\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from child import Child\nfn main() -> None:\n"
        "    let child = Child[int32]()\n"
        "    print(child.echo[int32](42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_resolves_inherited_member_from_imported_child(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n    pub fn read() -> int32:\n        return 42\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\nexport class Child(Base):\n    value: int32 = 1\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from child import Child\nfn main() -> None:\n    let child = Child()\n    print(child.read())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_lowers_imported_class_default_call(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "export fn seed() -> int32:\n    return 42\n"
        "export class Counter:\n"
        "    value: int32 = seed()\n"
        "    pub fn current() -> int32:\n        return self.value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from geometry import Counter\nfn main() -> None:\n    let counter = Counter()\n    print(counter.current())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_reads_export_from_nested_module_path(tmp_path: Path) -> None:
    package = tmp_path / "app"
    package.mkdir()
    (package / "state.sl").write_text("module app.state\nexport const count: int32 = 42\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "import app.state\nfn main() -> None:\n    print(app.state.count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_inherits_from_an_exported_class(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n    pub value: int32 = 4\n    pub fn read() -> int32:\n        return self.value\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\n"
        "export class Child(Base):\n"
        "    override pub fn read() -> int32:\n"
        "        return self.value + 1\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from child import Child\nfn main() -> None:\n    let child: Child = Child()\n    print(child.read())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n"


def test_native_compiler_constructs_an_exported_record(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "export record Point:\n    x: int32\n    y: int32 = 4\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from geometry import Point\n"
        "fn main() -> None:\n    let point: Point = Point { x: 3 }\n    print(point.x + point.y)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_native_compiler_constructs_an_exported_generic_record(tmp_path: Path) -> None:
    (tmp_path / "records.sl").write_text(
        "export record Box[T]:\n    value: T\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from records import Box\n"
        "fn main() -> None:\n    let box: Box[int32] = Box { value: 13 }\n    print(box.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "13\n"


def test_native_compiler_constructs_an_exported_generic_class(tmp_path: Path) -> None:
    (tmp_path / "boxes.sl").write_text(
        "export class Box[T]:\n"
        "    value: T\n"
        "    fn new(value: T) -> Box[T]:\n"
        "        self.value = value\n"
        "        return self\n"
        "    pub fn get() -> T:\n"
        "        return self.value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from boxes import Box\nfn main() -> None:\n    let box: Box[int32] = Box[int32](13)\n    print(box.get())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "13\n"


def test_native_compiler_specializes_an_exported_generic_function(tmp_path: Path) -> None:
    (tmp_path / "functions.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from functions import identity\n"
        "fn main() -> None:\n    let value: int32 = identity[int32](42)\n    print(value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_uses_an_exported_protocol(tmp_path: Path) -> None:
    (tmp_path / "contracts.sl").write_text(
        "export protocol HasValue:\n    value: int32\n    fn get(self) -> int32:\n        ...\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from contracts import HasValue\n"
        "class Box:\n    value: int32 = 9\n    fn get(self) -> int32:\n        return self.value\n"
        "fn read(item: HasValue) -> int32:\n    return item.get()\n"
        "fn main() -> None:\n    let box: Box = Box()\n    print(read(box))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


# Coverage: docs/examples/03-advanced/16-protocols.sl
def test_native_compiler_imports_a_class_whose_fields_come_from_another_module(tmp_path: Path) -> None:
    """The program does not use the class, but makes its witness, which copies what the class holds."""
    (tmp_path / "parts.sl").write_text(
        "export class Inner:\n    x: int32 = 1\n"
        "export class Middle:\n    inner: Option[Inner]\n"
        "    pub fn new(inner: Option[Inner]):\n        self.inner = inner\n"
    )
    (tmp_path / "shapes.sl").write_text(
        "from parts import Middle\nexport protocol Named:\n    fn name(self) -> string:\n        ...\n"
        "export class Outer:\n    middle: Middle\n    pub fn new(middle: Middle):\n        self.middle = middle\n"
        "    pub fn name(self) -> string:\n        return 'outer'\n"
    )
    result = run_program(tmp_path, "import shapes\nfn main() -> None:\n    print('x')\n", capture_native_output=True)
    assert result.stdout == "x\n", result.stderr


# Coverage: docs/examples/03-advanced/16-protocols.sl
def test_native_compiler_boxes_one_record_for_protocols_in_two_modules(tmp_path: Path) -> None:
    (tmp_path / "people.sl").write_text(
        "export protocol Named:\n    name: string\n\n"
        "export record Person:\n    name: string\n    age: int32\n\n"
        "export fn make() -> Named:\n    return Person { name: 'Mo', age: 2 }\n\n"
        "export fn same(left: Named, right: Named) -> bool:\n    return left == right\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from people import Person, Named, make, same\n"
        "fn main() -> None:\n"
        "    let here: Named = Person { name: 'Mo', age: 2 }\n"
        "    print(make().name)\n"
        "    print(same(make(), here))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "Mo\ntrue\n"


def test_a_class_of_a_module_interpolates(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12-modules-and-imports.sl
    (tmp_path / "shapes.sl").write_text(
        """module shapes

export class Plain:
    pub fn show(self) -> string:
        return `<{self}>`

    pub fn to_string(self) -> string:
        return 'plain'

export class Box[T]:
    value: T

    pub fn new(value: T):
        self.value = value

    pub fn show(self) -> string:
        return `<{self}>`

    pub fn to_string(self) -> string:
        return 'box'
"""
    )
    result = run_program(
        tmp_path,
        """import shapes
from shapes import Box

fn main() -> None:
    let plain = shapes.Plain()
    print(`{plain} {plain.show()}`)
    let named = shapes.Box[int32](1)
    print(`{named} {named.show()}`)
    let box = Box[string]('a')
    print(`{box} {box.show()}`)
""",
    )

    assert result.stderr == ""
    assert result.stdout.splitlines() == ["plain <plain>", "box <box>", "box <box>"]


def test_an_imported_class_that_nothing_uses(tmp_path: Path) -> None:
    """Its protocol witnesses copy its objects, with the classes of their fields."""
    (tmp_path / "parts.sl").write_text(
        "class Rule:\n    pub hours: int32 = 1\n\n"
        "export class Zone:\n    pub rule: Option[Rule] = None\n    pub names: list[Rule] = []\n"
    )
    (tmp_path / "days.sl").write_text(
        "from parts import Zone\n\nexport class Day:\n    pub zone: Zone = Zone()\n"
        "    pub fn equals(self, other: Day) -> bool:\n        return true\n"
        "    pub fn hash(self) -> int64:\n        return 1\n"
        "    pub fn to_string(self) -> string:\n        return 'day'\n"
    )
    result = run_program(tmp_path, "import days\n\nfn main() -> None:\n    print(1)\n")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"
