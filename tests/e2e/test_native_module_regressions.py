from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compiler_command, ROOT, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_specializes_imported_generic_in_indexed_callable_receiver(tmp_path: Path) -> None:
    (tmp_path / "selectors.sl").write_text(
        "export fn select_index[T](value: T) -> int32:\n    return 0\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from selectors import select_index

fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let actions: any[Callable[int32, int32]] = any(increment)
    print(actions[select_index[int32](0)](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


def test_analyzer_rejects_imported_generic_collection_specialized_to_complex(tmp_path: Path) -> None:
    (tmp_path / "collections.sl").write_text(
        "export fn collect[T](value: T) -> int64:\n    let values: list[T] = [value]\n    return len(values)\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from collections import collect\nfn main() -> None:\n    print(collect(complex(1.0, 2.0)))\n",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Complex values are not supported as collection elements" in result.stderr
    assert "TypeOps does not support" not in result.stderr


def test_analyzer_keeps_generic_validation_metadata_through_reexport(tmp_path: Path) -> None:
    (tmp_path / "collections.sl").write_text(
        "export fn collect[T](value: T) -> int64:\n    let values: list[T] = [value]\n    return len(values)\n",
        encoding="utf-8",
    )
    (tmp_path / "facade.sl").write_text("from collections import collect\nexport collect\n", encoding="utf-8")
    result = run_program(
        tmp_path,
        "from facade import collect\nfn main() -> None:\n    print(collect(complex(1.0, 2.0)))\n",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Complex values are not supported as collection elements" in result.stderr
    assert "TypeOps does not support" not in result.stderr


def test_analyzer_validates_nested_generic_collection_in_imported_function(tmp_path: Path) -> None:
    (tmp_path / "functions.sl").write_text(
        "export fn outer[T](value: T) -> int32:\n"
        "    fn inner[U](item: U) -> int32:\n"
        "        let values: list[U] = [item]\n"
        "        return int32(len(values))\n"
        "    return inner[T](value)\n",
        encoding="utf-8",
    )
    (tmp_path / "facade.sl").write_text("from functions import outer\nexport outer\n", encoding="utf-8")
    result = run_program(
        tmp_path,
        "from facade import outer\nfn main() -> None:\n    print(outer(complex(1.0, 2.0)))\n",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Complex values are not supported as collection elements" in result.stderr
    assert "TypeOps does not support" not in result.stderr


def test_analyzer_rejects_imported_generic_class_collection_specialized_to_complex(tmp_path: Path) -> None:
    (tmp_path / "collections.sl").write_text(
        "export class Box[T]:\n"
        "    pub fn count(self, value: T) -> int32:\n"
        "        let values: list[T] = [value]\n"
        "        return int32(len(values))\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from collections import Box\n"
        "fn main() -> None:\n"
        "    let box: Box[complex] = Box[complex]()\n"
        "    print(box.count(complex(1.0, 2.0)))\n",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Complex values are not supported as collection elements" in result.stderr
    assert "TypeOps does not support" not in result.stderr


def test_reexported_effectful_generic_keeps_specializations(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: reexports retain generic effect identity.
    (tmp_path / "provider.sl").write_text(
        """effect Choice:
    fn tick() -> int32:
        ...

export Choice

export fn choose[T](value: T) -> T & {Choice}:
    perform Choice.tick()
    return value
""",
        encoding="utf-8",
    )
    (tmp_path / "facade.sl").write_text(
        "from provider import Choice, choose\nexport Choice\nexport choose\n", encoding="utf-8"
    )
    run_with_asan(
        tmp_path,
        """from facade import Choice, choose

fn main() -> None:
    let number: int32 = handle choose[int32](42):
        effect Choice.tick() => resume 0
    let text: string = handle choose[string]('owned'):
        effect Choice.tick():
            let first: string = resume 1
            let second: string = resume 2
            return first
    print(number)
    print(text)
""",
        "42\nowned\n",
    )


def test_local_generic_class_specializes_imported_protocol_default(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: local class specializations propagate provider defaults.
    (tmp_path / "lib.sl").write_text("""fn pick[T](value: T) -> T:
    return value

export protocol Merge[T]:
    fn merge(self, first: T, second: T = pick[T](first)) -> T:
        ...
""")
    run_with_asan(
        tmp_path,
        """from lib import Merge

class Runner[V]:
    fn choose(self, value: Merge[V], first: V) -> V:
        return value.merge(first)

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    let obj: Runner[int32] = Runner[int32]()
    print(obj.choose(Adder(), 42))
""",
        "84\n",
    )


def test_local_nested_protocol_defaults_specialize_provider(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested local defaults register generic callees.
    run_with_asan(
        tmp_path,
        """fn pick[T](value: T) -> T:
    return value

protocol Inner[U]:
    fn choose(self, first: U, second: U = pick[U](first)) -> U:
        ...

protocol Outer[T]:
    fn merge(self, helper: Inner[T], first: T, second: T = helper.choose(first)) -> T:
        ...

class Helper:
    fn choose(self, first: int32, second: int32) -> int32:
        return first + second

class Worker:
    fn merge(self, helper: Inner[int32], first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    let worker: Outer[int32] = Worker()
    print(worker.merge(Helper(), 7))
""",
        "21\n",
    )


def test_qualified_generic_call_ignores_local_name_collision(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: qualified generic calls keep provider identity.
    (tmp_path / "lib.sl").write_text("export fn pick[T](value: T) -> T:\n    return value\n")
    run_with_asan(
        tmp_path,
        """import lib

fn pick[A, B](first: A, second: B) -> A:
    return first

fn main() -> None:
    print(lib.pick[int32](42))
""",
        "42\n",
    )


def test_generic_class_method_specializes_imported_default(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: class type arguments specialize defaults.
    (tmp_path / "lib.sl").write_text("""fn pick[T](value: T) -> T:
    return value

export protocol Merge[T]:
    fn merge(self, first: T, second: T = pick[T](first)) -> T:
        ...
""")
    (tmp_path / "mid.sl").write_text("""from lib import Merge

export class Runner[V]:
    pub fn choose(self, value: Merge[V], first: V) -> V:
        return value.merge(first)
""")
    run_with_asan(
        tmp_path,
        """from lib import Merge
from mid import Runner

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    let obj: Runner[int32] = Runner[int32]()
    print(obj.choose(Adder(), 42))
""",
        "84\n",
    )


def test_generic_callable_in_protocol_default_is_defined(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: generic function values need definitions.
    run_with_asan(
        tmp_path,
        """fn pick[T](value: T) -> T:
    return value

protocol Apply[T]:
    fn apply(self, value: T, op: Callable[T, T] = pick[T]) -> T:
        ...

class Worker:
    fn apply(self, value: int32, op: Callable[int32, int32]) -> int32:
        return op(value)

fn main() -> None:
    let worker: Apply[int32] = Worker()
    print(worker.apply(42))
""",
        "42\n",
    )


def test_imported_default_specializes_nested_protocol_default(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested protocol bindings compose.
    (tmp_path / "lib.sl").write_text("""fn pick[T](value: T) -> T:
    return value

export protocol Inner[U]:
    fn choose(self, first: U, second: U = pick[U](first)) -> U:
        ...

export protocol Outer[T]:
    fn merge(self, helper: Inner[T], first: T, second: T = helper.choose(first)) -> T:
        ...
""")
    run_with_asan(
        tmp_path,
        """from lib import Inner, Outer

class Helper:
    fn choose(self, first: int32, second: int32) -> int32:
        return first + second

class Worker:
    fn merge(self, helper: Inner[int32], first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    let worker: Outer[int32] = Worker()
    print(worker.merge(Helper(), 7))
""",
        "21\n",
    )


def test_imported_default_specializes_numeric_literal_helper(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: expanded literals retain provider types.
    (tmp_path / "lib.sl").write_text("""fn pick[T](value: T) -> T:
    return value

literal m: int32 = pick[int32]($value)

export protocol Merge:
    fn merge(self, first: int32, second: int32 = 42m) -> int32:
        ...
""")
    run_with_asan(
        tmp_path,
        """from lib import Merge

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    let a: Merge = Adder()
    print(a.merge(42))
""",
        "84\n",
    )


def test_imported_default_ignores_colliding_local_generic(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: provider defaults retain their symbols.
    (tmp_path / "lib.sl").write_text("""fn pick[T](first: T) -> T:
    return first

export protocol Merge[T]:
    fn merge(self, first: T, second: T = pick[T](first)) -> T:
        ...
""")
    run_with_asan(
        tmp_path,
        """from lib import Merge

fn pick[A, B](first: A, second: B) -> A:
    return first

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    let value: Merge[int32] = Adder()
    print(value.merge(42))
""",
        "84\n",
    )


def test_imported_generic_method_specializes_protocol_default(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: specialized methods register default callees.
    (tmp_path / "lib.sl").write_text("""fn pick[T](first: T) -> T:
    return first

export protocol Merge[T]:
    fn merge(self, first: T, second: T = pick[T](first)) -> T:
        ...
""")
    (tmp_path / "mid.sl").write_text("""from lib import Merge

export class Runner:
    pub fn choose[V](self, value: Merge[V], first: V) -> V:
        return value.merge(first)
""")
    run_with_asan(
        tmp_path,
        """from lib import Merge
from mid import Runner

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    let obj: Runner = Runner()
    print(obj.choose[int32](Adder(), 42))
""",
        "84\n",
    )


def test_late_local_default_helper_specializes_imported_callee(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: late defaults propagate through local helpers.
    (tmp_path / "lib.sl").write_text("""export fn leaf[T](first: T) -> T:
    return first
""")
    (tmp_path / "mid.sl").write_text("""from lib import leaf

fn local_pick[T](first: T) -> T:
    return leaf[T](first)

export protocol Merge[T]:
    fn merge(self, first: T, second: T = local_pick[T](first)) -> T:
        ...

export fn choose[V](value: Merge[V], first: V) -> V:
    return value.merge(first)
""")
    (tmp_path / "runner.sl").write_text("""from mid import Merge, choose

export fn run[V](value: Merge[V], first: V) -> V:
    return choose[V](value, first)
""")
    run_with_asan(
        tmp_path,
        """from mid import Merge
from runner import run

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    print(run[int32](Adder(), 42))
""",
        "84\n",
    )


def test_imported_nested_omitted_defaults_register_types_and_generics(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested omitted defaults keep provider metadata.
    (tmp_path / "lib.sl").write_text("""fn pick[T](first: T) -> T:
    return first

fn helper(first: int32 = pick[int32](42)) -> int32:
    return first

export protocol Merge:
    fn merge(self, first: int32, second: int32 = helper()) -> int32:
        ...
""")
    run_with_asan(
        tmp_path,
        """from lib import Merge

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    let value: Merge = Adder()
    print(value.merge(42))
""",
        "84\n",
    )


@pytest.mark.parametrize("generic", [False, True])
def test_imported_protocol_suspending_generic_default(tmp_path: Path, generic: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: imported protocol defaults specialize provider functions.
    (tmp_path / "lib.sl").write_text("""effect Choice:
    fn tick() -> int32:
        ...

export Choice

fn pick[T](first: T) -> T & {Choice}:
    perform Choice.tick()
    return first

export protocol Merge[T]:
    fn merge(self, first: T, second: T = pick[T](first)) -> T:
        ...
""")
    run_with_asan(
        tmp_path,
        """from lib import Choice, Merge

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn CHOOSE:
    return value.merge(FIRST)

fn main() -> None:
    let result: int32 = handle CALL:
        effect Choice.tick() => resume 42
    print(result)
""".replace(
            "CHOOSE",
            "choose[V](value: Merge[V], first: V) -> V & {Choice}"
            if generic
            else "choose(value: Merge[int32]) -> int32 & {Choice}",
        )
        .replace("FIRST", "first" if generic else "42")
        .replace("CALL", "choose[int32](Adder(), 42)" if generic else "choose(Adder())"),
        "84\n",
    )


def test_imported_default_through_local_generic_helper(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: transitive local helpers specialize imported defaults.
    (tmp_path / "lib.sl").write_text("""fn pick[T](first: T) -> T:
    return first

export protocol Merge[T]:
    fn merge(self, first: T, second: T = pick[T](first)) -> T:
        ...
""")
    (tmp_path / "mid.sl").write_text("""from lib import Merge

fn bridge[V](value: Merge[V], first: V) -> V:
    return value.merge(first)

export fn choose[V](value: Merge[V], first: V) -> V:
    return bridge[V](value, first)
""")
    (tmp_path / "runner.sl").write_text("""from lib import Merge
from mid import choose

export fn run[V](value: Merge[V], first: V) -> V:
    return choose[V](value, first)
""")
    run_with_asan(
        tmp_path,
        """from lib import Merge
from runner import run

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    print(run[int32](Adder(), 42))
""",
        "84\n",
    )


def test_native_compiler_inherits_generic_method_through_aliased_base(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base[T]:\n    pub fn echo(self, value: T) -> T:\n        return value\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base as Parent\nexport class Child(Parent[int32]):\n    marker: int32 = 1\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from child import Child\nfn main() -> None:\n    let child = Child()\n    print(child.echo(42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_calls_super_in_module_constructor(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n"
        "    pub value: int32 = 0\n"
        "    fn new() -> Base:\n        self.value := 41\n        return self\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\n"
        "export class Child(Base):\n"
        "    fn new() -> Child:\n        super()\n        return self\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from child import Child\nfn main() -> None:\n    let child = Child()\n    print(child.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "41\n"


def test_an_inherited_constructor_calls_the_static_methods_of_its_own_module(tmp_path: Path) -> None:
    # The constructor also runs in the module of the subclass, where `Base` is another class or no class at all.
    # Coverage program: docs/examples/04-expert/30-contracts.sl.
    (tmp_path / "shapes.sl").write_text(
        """export class Base:
    static const LIMIT: int64 = 50
    pub size: int64
    fn new(size: int64):
        requires size <= Base.LIMIT
        requires Base.fits(size)
        self.size = Base.larger(size)
    static fn fits(size: int64) -> bool:
        return size > 0
    static fn larger(size: int64) -> int64:
        return size + 1

export class Many[T]:
    pub items: list[T] = []
    fn new(item: T):
        requires Many[T].fits(item)
        self.items := Many[T].twice(item)
    static fn fits(item: T) -> bool:
        return true
    static fn twice(item: T) -> list[T]:
        return [item, item]
""",
        encoding="utf-8",
    )
    source = """import shapes

effect Ask:
    fn ask() -> int64:
        ...

{others}
class Box(shapes.Base):
    fn new(size: int64):
        super(size)

class Small(Box):
    fn new():
        super(1)

class Texts(shapes.Many[string]):
    fn new(item: string):
        super(item)

class Answer(shapes.Base):
    fn new(size: int64) -> None & {{Ask}}:
        super(size)
        self.size := self.size + perform Ask.ask()

fn answer() -> int64 & {{Ask}}:
    return Answer(3).size

fn main() -> None:
    print(Box(3).size)
    print(Small().size)
    print(Texts('a').items)
    let size: int64 = handle answer():
        effect Ask.ask() => resume 5
    print(size)
    print(Box(size - 9).size)
"""
    others = "".join(
        f"class {name}:\n    static fn fits(size: int64) -> bool:\n        return false\n"
        "    static fn larger(size: int64) -> int64:\n        return 100\n\n"
        for name in ("Base", "Many")
    )
    for classes in ("", others):
        result = run_program(tmp_path, source.format(others=classes), capture_native_output=True)
        assert result.stdout == "4\n2\n[a, a]\n9\n", result.stderr
        assert "contract violated: requires Base.fits(size)\n  --> shapes.sl:6:9\n" in result.stderr


def test_native_compiler_resolves_super_through_aliased_imported_base(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n    pub fn value() -> int32:\n        return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base as Parent\n"
        "export class Child(Parent):\n"
        "    override pub fn value() -> int32:\n        return super.value() + 1\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from child import Child\nfn main() -> None:\n    let child = Child()\n    print(child.value())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_native_compiler_initializes_imported_record_default_in_owner_context(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "const BASE: int32 = 40\nexport record Point:\n    x: int32\n    y: int32 = BASE + 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from geometry import Point\nfn main() -> None:\n"
        "    let point = Point { x: 1 }\n"
        "    print(point.x + point.y)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "43\n"


def test_native_compiler_links_mutable_private_global_used_by_imported_record_default(tmp_path: Path) -> None:
    (tmp_path / "geometry.sl").write_text(
        "let BASE: int32 = 40\nexport record Point:\n    x: int32\n    y: int32 = BASE + 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from geometry import Point\nfn main() -> None:\n"
        "    let point = Point { x: 1 }\n"
        "    print(point.x + point.y)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "43\n"


def test_native_compiler_lays_out_public_record_with_private_record_field_type(tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text(
        "record Inner:\n    value: int32 = 42\nexport record Outer:\n    inner: Inner = Inner { value: 42 }\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from model import Outer\nfn main() -> None:\n    let outer = Outer {}\n    print(outer.inner.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_propagates_generic_callee_through_generic_wrapper(tmp_path: Path) -> None:
    (tmp_path / "identity.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n",
        encoding="utf-8",
    )
    (tmp_path / "wrapper.sl").write_text(
        "from identity import identity\nexport fn wrap[T](value: T) -> T:\n    return identity[T](value)\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from wrapper import wrap\nfn main() -> None:\n    print(wrap[int32](42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_propagates_generic_function_value_reference(tmp_path: Path) -> None:
    (tmp_path / "identity.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from identity import identity\nfn main() -> None:\n"
        "    let callback: Callable[int32, int32] = identity[int32]\n"
        "    print(callback(42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_converts_imported_class_to_local_protocol(tmp_path: Path) -> None:
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    value: int32 = 9\n    pub fn get() -> int32:\n        return self.value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from box import Box\n"
        "protocol HasValue:\n    value: int32\n"
        "fn read(item: HasValue) -> int32:\n    return item.value\n"
        "fn main() -> None:\n    let box: Box = Box()\n    print(read(box))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


def test_native_compiler_specializes_imported_generic_class_methods_per_receiver_type(tmp_path: Path) -> None:
    (tmp_path / "boxes.sl").write_text(
        "export class Box[T]:\n"
        "    value: T\n"
        "    fn new(value: T) -> Box[T]:\n        self.value = value\n        return self\n"
        "    pub fn get_as[U](self, unused: U) -> T:\n        return self.value\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from boxes import Box\nfn main() -> None:\n"
        "    let integer_box: Box[int32] = Box[int32](42)\n"
        "    let string_box: Box[string] = Box[string]('ok')\n"
        "    let integer_value: int32 = integer_box.get_as[bool](true)\n"
        "    let string_value: string = string_box.get_as[bool](false)\n"
        "    print(integer_value)\n    print(string_value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\nok\n"


def test_native_compiler_keeps_same_named_module_method_specializations_separate(tmp_path: Path) -> None:
    for module, result_value in (("left", 1), ("right", 2)):
        (tmp_path / f"{module}.sl").write_text(
            f"export class Box:\n    pub fn echo[T](self, value: T) -> int32:\n        return {result_value}\n",
            encoding="utf-8",
        )
    result = run_program(
        tmp_path,
        """from left import Box as First
from right import Box as Second

fn main() -> None:
    let first: any[First] = any(First())
    let second: any[Second] = any(Second())
    print(first.echo[int32](7))
    print(second.echo[int32](7))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\nany(2)\n"


def test_native_compiler_does_not_specialize_local_same_named_method_from_import(tmp_path: Path) -> None:
    (tmp_path / "remote.sl").write_text(
        "export class Box:\n    pub fn echo[T](self, value: T) -> int32:\n        return 7\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from remote import Box as Remote

class Box:
    pub fn echo[T](self, value: T) -> int32:
        let items: list[T] = [value]
        return int32(len(items))

fn main() -> None:
    let boxes: any[Remote] = any(Remote())
    print(boxes.echo[complex](complex(1.0, 2.0)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7)\n"


def test_native_compiler_shares_generic_vtable_slots_across_consumers(tmp_path: Path) -> None:
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    pub fn echo[T](self, value: T) -> T:\n        return value\n",
        encoding="utf-8",
    )
    (tmp_path / "number.sl").write_text(
        "from box import Box\nexport fn get() -> int32:\n    let box = Box()\n    return box.echo[int32](42)\n",
        encoding="utf-8",
    )
    (tmp_path / "text.sl").write_text(
        "from box import Box\nexport fn get() -> string:\n    let box = Box()\n    return box.echo[string]('ok')\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from number import get as get_number\nfrom text import get as get_text\n"
        "fn main() -> None:\n    print(get_number())\n    print(get_text())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\nok\n"


def test_native_compiler_chains_access_through_exported_module_value(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "export let values: list[int32] = [42]\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import state\nfn main() -> None:\n    print(state.values.get(0))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_uses_module_function_as_callable_value(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text(
        "export fn double(value: int32) -> int32:\n    return value * 2\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import math\nfn main() -> None:\n"
        "    let callback: Callable[int32, int32] = math.double\n"
        "    print(callback(21))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_calls_exported_callable_variable_through_module(tmp_path: Path) -> None:
    (tmp_path / "math.sl").write_text(
        "fn double(value: int32) -> int32:\n    return value * 2\n"
        "export let callback: Callable[int32, int32] = double\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import math\nfn main() -> None:\n    print(math.callback(21))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_calls_indexed_callable_junction_from_module(tmp_path: Path) -> None:
    (tmp_path / "actions.sl").write_text(
        "fn increment(value: int32) -> int32:\n    return value + 1\n"
        "fn double(value: int32) -> int32:\n    return value * 2\n"
        "export let choices: any[Callable[int32, int32]] = any(increment, double)\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "import actions\nfn main() -> None:\n    let i: int32 = 1\n    print(actions.choices[i](5))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(10)\n"


def test_native_compiler_keeps_borrowed_module_field_after_discarded_read(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "export let values: any[int32] = any(7)\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "import state\nstate.values\nfn main() -> None:\n    print(state.values)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7)\n"


def test_native_compiler_propagates_record_layout_from_generic_return(tmp_path: Path) -> None:
    (tmp_path / "boxes.sl").write_text(
        "export record Box[T]:\n    value: T\n"
        "export fn wrap[T](value: T) -> Box[T]:\n"
        "    let box: Box[T] = Box { value: value }\n"
        "    return box\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from boxes import Box, wrap\nfn main() -> None:\n"
        "    let box: Box[int32] = wrap[int32](42)\n"
        "    print(box.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_links_protocol_adapters_from_multiple_consumers(tmp_path: Path) -> None:
    (tmp_path / "contracts.sl").write_text(
        "export protocol HasValue:\n    value: int32\n",
        encoding="utf-8",
    )
    (tmp_path / "box.sl").write_text("export class Box:\n    pub value: int32 = 9\n", encoding="utf-8")
    consumer_source = (
        "from contracts import HasValue\nfrom box import Box\n"
        "export fn read() -> int32:\n    let value: HasValue = Box()\n    return value.value\n"
    )
    (tmp_path / "left.sl").write_text(consumer_source, encoding="utf-8")
    (tmp_path / "right.sl").write_text(consumer_source, encoding="utf-8")

    result = run_program(
        tmp_path,
        "from left import read as read_left\nfrom right import read as read_right\n"
        "fn main() -> None:\n    print(read_left())\n    print(read_right())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n9\n"


def test_native_compiler_runs_top_level_module_calls_in_order(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        "export let count: int32 = 0\n"
        "fn initialize() -> None:\n    count := 42\n    print('initialized')\n"
        "    return None\n"
        "initialize()\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from state import count\nfn main() -> None:\n    print('main')\n    print(count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "initialized\nmain\n42\n"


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


def test_native_compiler_increments_imported_mutable_global(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 0\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "from state import count\nfn main() -> None:\n    count++\n    print(count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_native_compiler_overrides_method_from_transitive_imported_base(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n    pub fn run() -> int32:\n        return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "middle.sl").write_text(
        "from base import Base\nexport class Middle(Base):\n    marker: int32 = 0\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from middle import Middle\n"
        "class Leaf(Middle):\n    override pub fn run() -> int32:\n        return 2\n"
        "fn main() -> None:\n    let leaf = Leaf()\n    print(leaf.run())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_native_compiler_resolves_transitive_base_with_same_named_class(tmp_path: Path) -> None:
    (tmp_path / "first.sl").write_text("export class Base:\n    marker: int32 = 0\n", encoding="utf-8")
    (tmp_path / "second.sl").write_text(
        "export class Base:\n    pub fn value() -> int32:\n        return 42\n",
        encoding="utf-8",
    )
    (tmp_path / "middle.sl").write_text(
        "from second import Base\nexport class Middle(Base):\n    marker: int32 = 1\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from first import Base\nfrom middle import Middle\n"
        "class Leaf(Middle):\n    marker: int32 = 2\n"
        "fn main() -> None:\n    let leaf = Leaf()\n    print(leaf.value())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_lowers_nested_private_record_layouts(tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text(
        "record Leaf:\n    value: int32 = 42\n"
        "record Inner:\n    leaf: Leaf = Leaf {}\n"
        "export record Outer:\n    inner: Inner = Inner {}\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from model import Outer\nfn main() -> None:\n    let outer = Outer {}\n    print(outer.inner.leaf.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_keeps_private_record_layout_when_local_name_collides(tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text(
        "record Inner:\n    value: int32 = 42\nexport record Outer:\n    inner: Inner = Inner { value: 42 }\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from model import Outer\n"
        "record Inner:\n    other: int32 = 7\n"
        "fn main() -> None:\n    let outer = Outer {}\n    print(outer.inner.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_does_not_emit_open_generic_record_layouts(tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text(
        "record Inner[T]:\n    value: T\nexport record Outer[T]:\n    inner: Inner[T]\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from model import Outer\nfn main() -> None:\n    print(42)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_updates_imported_mutable_global_with_postfix_increment(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 0\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "from state import count\nfn main() -> None:\n    count++\n    print(count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


def test_qualified_callable_alias_uses_reassigned_target_with_explicit_argument(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: qualified aliases preserve explicit calls.
    (tmp_path / "state.sl").write_text(
        """export fn left(value: int32 = 1) -> int32:
    return value + 10
export fn right(value: int32 = 2) -> int32:
    return value + 20
export let f: Callable[int32, int32] = left
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """import state
fn main() -> None:
    state.f := state.right
    const snapshot = state.f
    print(snapshot(3))
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "23\n"


def test_native_compiler_runs_module_level_global_assignment(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text("export let count: int32 = 0\ncount := 42\n", encoding="utf-8")

    result = run_program(
        tmp_path,
        "from state import count\nfn main() -> None:\n    print(count)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_emits_generic_callee_used_by_generic_class_method(tmp_path: Path) -> None:
    (tmp_path / "identity.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n",
        encoding="utf-8",
    )
    (tmp_path / "wrapper.sl").write_text(
        "from identity import identity\n"
        "export class Wrapper:\n"
        "    pub fn echo[T](self, value: T) -> T:\n        return identity[T](value)\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from wrapper import Wrapper\nfn main() -> None:\n"
        "    let wrapper = Wrapper()\n"
        "    print(wrapper.echo[int32](42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_native_compiler_conforms_imported_class_to_aliased_protocol(tmp_path: Path) -> None:
    (tmp_path / "contracts.sl").write_text(
        "export protocol HasValue:\n    value: int32\n",
        encoding="utf-8",
    )
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    pub value: int32 = 9\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from contracts import HasValue as H\nfrom box import Box\n"
        "fn read(item: H) -> int32:\n    return item.value\n"
        "fn main() -> None:\n    let box = Box()\n    print(read(box))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


def test_native_compiler_projects_imported_protocol_junction_field(tmp_path: Path) -> None:
    (tmp_path / "contracts.sl").write_text(
        "export class Leaf:\n    pub value: int32 = 7\nexport protocol HasItems:\n    items: any[Leaf]\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        """from contracts import HasItems, Leaf

class Box:
    pub items: any[Leaf] = any(Leaf(), Leaf())

fn main() -> None:
    let boxes: any[HasItems] = any(Box())
    print(boxes.items.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(any(7, 7))\n"


def test_native_compiler_snapshots_protocol_value_returned_from_imported_module(tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text(
        "export protocol Sized:\n    length: int32\n"
        "class Inner:\n    pub length: int32 = 9\n"
        "export fn make() -> Sized:\n    return Inner()\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from model import Sized, make

class Holder:
    pub item: Sized

    fn new(item: Sized) -> Holder:
        self.item = item
        return self

fn main() -> None:
    let source: Sized = make()
    let values: any[Holder] = any(Holder(source))
    source.length = 10
    print(values.item.length)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(9)\n"


@pytest.mark.parametrize(("abstract", "body"), [("", "return 1"), ("abstract ", "pass")])
def test_native_compiler_dispatches_imported_generic_override_through_junction_base(
    tmp_path: Path, abstract: str, body: str
) -> None:
    (tmp_path / "base.sl").write_text(
        f"export {abstract}class Mapper[T]:\n    pub fn echo[U](self, value: U) -> int32:\n        {body}\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Mapper\n"
        "export class Child(Mapper[int32]):\n"
        "    override fn echo[U](self, value: U) -> int32:\n        return 2\n"
        "export fn make() -> Child:\n    return Child()\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from base import Mapper\nfrom child import make\n"
        "fn main() -> None:\n"
        "    let values: any[Mapper[int32]] = wrap(make())\n"
        "    print(values.echo[int32](7))\n"
        "fn wrap(source: Mapper[int32]) -> any[Mapper[int32]]:\n"
        "    return any(source)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\n"


def test_native_compiler_snapshots_imported_subclass_hidden_by_base_return_type(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text("export class Base[T]:\n    pub value: int32 = 1\n", encoding="utf-8")
    (tmp_path / "child.sl").write_text(
        "from base import Base\n"
        "class Child(Base[int32]):\n    pub marker: int32 = 2\n"
        "export fn make() -> Base[int32]:\n"
        "    let value: Base[int32] = Child()\n"
        "    return value\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from base import Base\nfrom child import make\n"
        "fn main() -> None:\n"
        "    let values: any[Base[int32]] = any(make())\n"
        "    print(values.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n"


def test_native_compiler_snapshots_imported_generic_subclass_hidden_by_base_return_type(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text("export class Base[T]:\n    pub value: int32 = 1\n", encoding="utf-8")
    (tmp_path / "child.sl").write_text(
        "from base import Base\n"
        "class Child[T](Base[T]):\n    pub marker: int32 = 2\n"
        "export fn make() -> Base[int32]:\n"
        "    let value: Base[int32] = Child[int32]()\n"
        "    return value\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from base import Base\nfrom child import make\n"
        "fn main() -> None:\n"
        "    let values: any[Base[int32]] = any(make())\n"
        "    print(values.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n"


def test_native_compiler_avoids_specializing_same_named_imported_descendant(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text("export class Base[T]:\n    pub value: int32 = 1\n", encoding="utf-8")
    (tmp_path / "remote.sl").write_text(
        "from base import Base\n"
        "class Child[T](Base[T]):\n    pub marker: int32 = 9\n"
        "export fn ping() -> int32:\n    return 1\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from base import Base\nimport remote\n"
        "class Child[T]:\n    pub value: int32 = 3\n"
        "fn main() -> None:\n"
        "    let own: Child[int32] = Child[int32]()\n"
        "    let base: Base[int32] = Base[int32]()\n"
        "    let values: any[Base[int32]] = any(base)\n"
        "    print(values.value)\n"
        "    print(own.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n3\n"


def test_native_compiler_avoids_specializing_exported_class_with_local_name(tmp_path: Path) -> None:
    (tmp_path / "remote.sl").write_text("export class Child[T, U]:\n    pub value: int32 = 9\n", encoding="utf-8")
    result = run_program(
        tmp_path,
        "import remote\n"
        "class Child[T]:\n    pub value: int32 = 3\n"
        "fn main() -> None:\n"
        "    let own: Child[int32] = Child[int32]()\n"
        "    print(own.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"


def test_native_compiler_avoids_specializing_local_override_from_imported_descendant(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base[T]:\n    pub fn echo[U](self, value: U) -> int32:\n        return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "remote.sl").write_text(
        "from base import Base\n"
        "class Child(Base[int32]):\n"
        "    override fn echo[U](self, value: U) -> int32:\n        return 2\n"
        "export fn make() -> Base[int32]:\n"
        "    let value: Base[int32] = Child()\n"
        "    return value\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from base import Base\nfrom remote import make\n"
        "class Child:\n"
        "    pub fn echo[U, V](self, left: U, right: V) -> int32:\n        return 3\n"
        "fn main() -> None:\n"
        "    let values: any[Base[int32]] = any(make())\n"
        "    print(values.echo[int32](7))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\n"


def test_native_compiler_uses_imported_mro_with_local_same_named_class(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base[T]:\n    pub value: T\n    fn new(value: T):\n        self.value = value\n",
        encoding="utf-8",
    )
    (tmp_path / "remote.sl").write_text(
        "from base import Base\n"
        "class Child(Base[int32]):\n"
        "    pub marker: int32 = 2\n"
        "    fn new(value: int32):\n        super(value)\n"
        "export fn make() -> Base[int32]:\n"
        "    let value: Base[int32] = Child(7)\n"
        "    return value\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from base import Base\nfrom remote import make\n"
        "class Child:\n    pub marker: int32 = 3\n"
        "fn main() -> None:\n"
        "    let values: any[Base[int32]] = any(make())\n"
        "    print(true)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_compiler_specializes_imported_override_for_later_junction_member(tmp_path: Path) -> None:
    (tmp_path / "first.sl").write_text(
        "export class First:\n    pub fn echo[U](self, value: U) -> int32:\n        return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "base.sl").write_text(
        "export class Base[T]:\n    pub fn echo[U](self, value: U) -> int32:\n        return 2\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\n"
        "class Child(Base[int32]):\n"
        "    override fn echo[U](self, value: U) -> int32:\n        return 3\n"
        "export fn make() -> Base[int32]:\n"
        "    let value: Base[int32] = Child()\n"
        "    return value\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from first import First\nfrom base import Base\nfrom child import make\n"
        "fn main() -> None:\n"
        "    let values: any[First, Base[int32]] = any(First(), make())\n"
        "    print(values.echo[int32](7))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 3)\n"


def test_native_compiler_specializes_junction_method_inside_generic_function(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base[T]:\n    pub fn echo[U](self, value: U) -> int32:\n        return 1\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\n"
        "export class Child(Base[int32]):\n"
        "    override fn echo[U](self, value: U) -> int32:\n        return 2\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from base import Base\nfrom child import Child\n"
        "fn invoke[T](values: any[Base[int32]], value: T) -> any[int32]:\n"
        "    return values.echo[T](value)\n"
        "fn main() -> None:\n"
        "    let base: Base[int32] = Child()\n"
        "    let values: any[Base[int32]] = any(base)\n"
        "    print(invoke[int32](values, 7))\n"
        "    print(invoke[string](values, 'x'))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\nany(2)\n"


def test_native_compiler_specializes_ordinary_method_inside_generic_function(tmp_path: Path) -> None:
    (tmp_path / "api.sl").write_text(
        "export class Box:\n    pub fn echo[U](self, value: U) -> U:\n        return value\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from api import Box\n"
        "fn wrap[T](box: Box, value: T) -> T:\n"
        "    return box.echo[T](value)\n"
        "fn main() -> None:\n"
        "    print(wrap[int32](Box(), 7))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_native_compiler_specializes_junction_method_inside_generic_method(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n    pub fn echo[U](self, value: U) -> int32:\n        return 1\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from base import Base\n"
        "class Wrapper:\n"
        "    pub fn invoke[T](self, values: any[Base], value: T) -> any[int32]:\n"
        "        return values.echo[T](value)\n"
        "fn main() -> None:\n"
        "    let wrapper: Wrapper = Wrapper()\n"
        "    let values: any[Base] = any(Base())\n"
        "    print(wrapper.invoke[int32](values, 7))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n"


def test_native_compiler_takes_qualified_generic_function_as_value(tmp_path: Path) -> None:
    (tmp_path / "functions.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n", encoding="utf-8"
    )
    result = run_program(
        tmp_path,
        "import functions\nfn main() -> None:\n    let callback = functions.identity[int32]\n    print(callback(7))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_native_compiler_takes_qualified_generic_function_with_named_type_as_value(tmp_path: Path) -> None:
    (tmp_path / "functions.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n", encoding="utf-8"
    )
    result = run_program(
        tmp_path,
        "import functions\n"
        "class widget:\n    pub value: int32 = 7\n"
        "fn main() -> None:\n"
        "    let callback = functions.identity[widget]\n"
        "    let result: widget = callback(widget())\n"
        "    print(result.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_native_compiler_specializes_qualified_function_value_in_generic_wrapper(tmp_path: Path) -> None:
    (tmp_path / "functions.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n", encoding="utf-8"
    )
    result = run_program(
        tmp_path,
        "import functions\n"
        "fn wrap[T](value: T) -> T:\n"
        "    let callback = functions.identity[T]\n"
        "    return callback(value)\n"
        "fn main() -> None:\n"
        "    print(wrap[int32](7))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_native_compiler_specializes_qualified_callback_in_generic_method(tmp_path: Path) -> None:
    (tmp_path / "functions.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n", encoding="utf-8"
    )
    (tmp_path / "wrapper.sl").write_text(
        "import functions\n"
        "export class Wrapper:\n"
        "    pub fn echo[T](self, value: T) -> T:\n"
        "        let callback = functions.identity[T]\n"
        "        return callback(value)\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from wrapper import Wrapper\n"
        "fn main() -> None:\n"
        "    let wrapper: Wrapper = Wrapper()\n"
        "    print(wrapper.echo[int32](42))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_analyzer_rejects_recursive_growth_of_generic_method_type_arguments(tmp_path: Path) -> None:
    source = tmp_path / "recursive.sl"
    source.write_text(
        "class Box:\n"
        "    pub fn grow[T](self, value: T) -> int32:\n"
        "        return self.grow[list[T]]([value])\n"
        "fn main() -> None:\n"
        "    print(Box().grow[int32](1))\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [*compiler_command(legacy=True), str(source)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert result.returncode != 0
    assert "recursively expands type arguments" in result.stderr


def test_native_compiler_resolves_qualified_generic_bound_from_owner_module(tmp_path: Path) -> None:
    (tmp_path / "functions.sl").write_text(
        "export protocol HasValue:\n    value: int32\n"
        "export fn identity[T: HasValue](value: T) -> T:\n    return value\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "import functions\n"
        "class Item:\n    pub value: int32 = 7\n"
        "fn main() -> None:\n"
        "    let callback = functions.identity[Item]\n"
        "    let result: Item = callback(Item())\n"
        "    print(result.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_analyzer_rejects_undeclared_qualified_function_type_argument(tmp_path: Path) -> None:
    (tmp_path / "functions.sl").write_text(
        "export fn identity[T](value: T) -> T:\n    return value\n", encoding="utf-8"
    )
    result = run_program(
        tmp_path,
        "import functions\nfn main() -> None:\n    let callback = functions.identity[T]\n",
    )

    assert result.returncode != 0
    assert "Unknown type" in result.stderr
    assert "LLVM code generation failed" not in result.stderr


@pytest.mark.parametrize(
    "body",
    [
        "    let callback = functions.collect[complex]\n    print(callback(complex(1.0, 2.0)))\n",
        "    print(wrap[complex](complex(1.0, 2.0)))\n",
    ],
)
def test_analyzer_rejects_complex_collection_in_qualified_generic_value(tmp_path: Path, body: str) -> None:
    (tmp_path / "functions.sl").write_text(
        "export fn collect[T](value: T) -> int64:\n    let values: list[T] = [value]\n    return len(values)\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "import functions\n"
        "fn wrap[T](value: T) -> int32:\n"
        "    let callback = functions.collect[T]\n"
        "    return callback(value)\n"
        "fn main() -> None:\n" + body,
    )

    assert result.returncode != 0
    assert "Complex values are not supported as collection elements" in result.stderr
    assert "LLVM code generation failed" not in result.stderr


def test_native_compiler_snapshots_generic_base_protocol_with_child_instance(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export protocol HasValue:\n    value: int32\nexport class Base[T]:\n    pub value: int32 = 1\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\nexport class Child(Base[int32]):\n    pub marker: int32 = 2\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from base import Base, HasValue\nfrom child import Child\n"
        "fn main() -> None:\n"
        "    let base: Base[int32] = Child()\n"
        "    let view: HasValue = base\n"
        "    let values: any[HasValue] = any(view)\n"
        "    print(values.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1)\n"


def test_native_compiler_keeps_map_iterator_when_imported_subclass_value_is_unchanged(tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base[T]:\n    pub value: int32 = 1\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\nexport class Child(Base[int32]):\n    pub marker: int32 = 2\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from base import Base\nfrom child import Child\n"
        "fn main() -> None:\n"
        "    let item: Base[int32] = Child()\n"
        "    let values: map[int32, Base[int32]] = {1: item}\n"
        "    let cursor: Iterator[Entry[int32, Base[int32]]] = iter(values)\n"
        "    let first: Result[Option[Entry[int32, Base[int32]]], PipelineError] = next(cursor)\n"
        "    values.set(1, item)\n"
        "    let second: Result[Option[Entry[int32, Base[int32]]], PipelineError] = next(cursor)\n"
        "    print(second == Ok(None))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_compiler_keeps_map_iterator_when_a_union_gets_the_same_list(tmp_path: Path) -> None:
    """The list is the same, though `==` says no because of NaN: docs/examples/02-intermediate/28-json-values.sl."""
    result = run_program(
        tmp_path,
        "fn main() -> None:\n"
        "    let zero = 0.0\n"
        "    let items: list[float64] = [zero / zero]\n"
        "    let values: map[int32, Union[int32, list[float64]]] = {1: items}\n"
        "    let cursor = iter(values)\n"
        "    let first = next(cursor)\n"
        "    values.set(1, items)\n"
        "    print(next(cursor) == Ok(None))\n"
        "    let again = iter(values)\n"
        "    values.set(1, 2)\n"
        "    print(next(again) == Ok(None))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


def test_native_compiler_distributes_shared_imported_method_default(tmp_path: Path) -> None:
    (tmp_path / "shared.sl").write_text("export fn default_value() -> int32:\n    return 1\n", encoding="utf-8")
    for name, type_name in (("left", "First"), ("right", "Second")):
        (tmp_path / f"{name}.sl").write_text(
            f"from shared import default_value\n"
            f"export class {type_name}:\n"
            "    pub fn value(self, amount: int32 = default_value()) -> int32:\n"
            "        return amount\n",
            encoding="utf-8",
        )
    result = run_program(
        tmp_path,
        "from left import First\nfrom right import Second\n"
        "fn main() -> None:\n"
        "    let values: any[all[First, Second]] = any(all(First(), Second()))\n"
        "    print(values.value())\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1, 1))\n"


def test_native_compiler_conforms_imported_record_to_aliased_protocol(tmp_path: Path) -> None:
    (tmp_path / "contracts.sl").write_text(
        "export protocol HasValue:\n    value: int32\n",
        encoding="utf-8",
    )
    (tmp_path / "model.sl").write_text(
        "export record Box:\n    value: int32\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from contracts import HasValue as H\nfrom model import Box\n"
        "fn read(item: H) -> int32:\n    return item.value\n"
        "fn main() -> None:\n    let box: Box = Box { value: 9 }\n    print(read(box))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


def test_native_compiler_conforms_module_qualified_class_to_protocol_method(tmp_path: Path) -> None:
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    pub fn get(self) -> int32:\n        return 9\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "import box\n"
        "protocol HasValue:\n    fn get(self) -> int32:\n        ...\n"
        "fn read(item: HasValue) -> int32:\n    return item.get()\n"
        "fn main() -> None:\n    let value: HasValue = box.Box()\n    print(read(value))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


def test_native_compiler_links_generated_helpers_of_two_modules(tmp_path: Path) -> None:
    # Lambdas, local functions and junction callbacks get one name per module.
    body = (
        "    let offset: int32 = seed\n"
        "    let captured: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset\n"
        "    let plain: Callable[int32, int32] = lambda value: int32 -> int32 => value + 1\n"
        "    fn shifted(value: int32) -> int32:\n        return value + offset\n"
        "    let sums: any[int32] = any(1, 2) + any(10, 20)\n"
        "    print(sums)\n"
        "    return captured(1) + plain(1) + shifted(1)\n"
    )
    (tmp_path / "helpers.sl").write_text(f"export fn compute(seed: int32) -> int32:\n{body}", encoding="utf-8")

    result = run_program(
        tmp_path,
        "from helpers import compute\n"
        f"fn local_compute(seed: int32) -> int32:\n{body}"
        "fn main() -> None:\n    print(compute(1) + local_compute(2))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 21, 12, 22)\nany(11, 21, 12, 22)\n14\n"


def test_native_compiler_uses_the_types_of_a_module_by_qualified_name(tmp_path: Path) -> None:
    (tmp_path / "boxes.sl").write_text(
        "module boxes\nexport class Item:\n    pub n: int32 = 7\n\n"
        "export class Box[T]:\n    pub value: T\n\n    fn new(value: T):\n        self.value = value\n\n"
        "    pub static fn of(value: T) -> Box[T]:\n        return Box[T](value)\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        """import boxes

class Keep:
    pub items: list[boxes.Item]

    fn new(items: list[boxes.Item]):
        self.items = items

fn show(item: boxes.Item, box: boxes.Box[string]) -> boxes.Item:
    print(box.value)
    return item

fn main() -> None:
    let item: boxes.Item = boxes.Item()
    let box: boxes.Box[int64] = boxes.Box(4)
    print(show(item, boxes.Box('q')).n)
    print(box.value)
    print(Keep([item]).items.len())
    print(boxes.Box[boxes.Item].of(item).value.n)
    let either: Union[boxes.Item, boxes.Box[int32], int32] = item
    print(either is boxes.Item)
    print(either is boxes.Box[int32])
    print(match either:
        x: boxes.Item => x.n
        _ => 0
    )
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "q\n7\n4\n1\n7\ntrue\nfalse\n7\n"


def test_protocols_of_a_module_imported_whole_reach_codegen(tmp_path: Path) -> None:
    # docs/examples/03-advanced/16-protocols.sl: a value may have a protocol type its module never imports by name.
    (tmp_path / "base.sl").write_text(
        "module base\nexport protocol Shown:\n    name: string\n\n    fn show(self) -> string:\n        ...\n\n"
        "export class Deep:\n    pub name: string = 'deep'\n\n"
        "    pub fn show(self) -> string:\n        return 'deep!'\n",
        encoding="utf-8",
    )
    (tmp_path / "pr.sl").write_text(
        "module pr\nimport base\n\nexport protocol Shown:\n    fn show(self) -> string:\n        ...\n\n"
        "export protocol Producer[T]:\n    fn get(self) -> T:\n        ...\n\n"
        "class D:\n    pub fn show(self) -> string:\n        return 'd'\n\n"
        "export fn show_it(x: Shown) -> string:\n    return x.show()\n\n"
        "export fn make() -> Shown:\n    return D()\n\nexport fn deep() -> base.Shown:\n    return base.Deep()\n",
        encoding="utf-8",
    )

    run_with_asan(
        tmp_path,
        """import base
import pr

class S:
    pub name: string = 'both'

    pub fn show(self) -> string:
        return 's'

    pub fn get(self) -> int32:
        return 5

class Keep:
    pub item: pr.Shown

    fn new(item: pr.Shown):
        self.item = item

fn short(x: pr.Shown) -> string:
    return x.show()

fn named(x: base.Shown) -> string:
    return x.name

fn produce(x: pr.Producer[int32]) -> int32:
    return x.get()

fn bound[T: pr.Shown](x: T) -> string:
    return x.show()

fn main() -> None:
    let s = S()
    print(pr.show_it(s))
    print(short(s))
    print(named(s))
    print(produce(s))
    print(bound(s))
    print(Keep(s).item.show())
    let made = pr.make()
    print(made.show())
    let deep = pr.deep()
    print(deep.name)
    let both: list[pr.Shown] = [s, made]
    for item in both:
        print(item.show())
""",
        "s\ns\nboth\n5\ns\ns\nd\ndeep\ns\nd\n",
    )


def test_qualified_class_applications_are_types_in_every_position(tmp_path: Path) -> None:
    # docs/examples/03-advanced/20-generics.sl: `boxes.Box[boxes.Item]` parses as an index of a module member.
    (tmp_path / "boxes.sl").write_text(
        "module boxes\nexport class Item:\n    pub n: int32 = 7\n\n"
        "export class Box[T]:\n    pub value: T\n\n    fn new(value: T):\n        self.value = value\n\n"
        "    pub static fn make(value: T) -> Box[T]:\n        return Box[T](value)\n\n"
        "export fn unwrap[T](box: Box[T]) -> T:\n    return box.value\n",
        encoding="utf-8",
    )

    run_with_asan(
        tmp_path,
        """import boxes

class Pr[A]:
    pub static fn id(a: A) -> A:
        return a

fn id[T](x: T) -> T:
    return x

fn pair[T, U](x: T, y: U) -> tuple[T, U]:
    return (x, y)

fn main() -> None:
    let item = boxes.Item()
    print(Pr[boxes.Box[boxes.Item]].id(boxes.Box(item)).value.n)
    print(boxes.Box[boxes.Box[boxes.Item]].make(boxes.Box(item)).value.value.n)
    let either: Union[boxes.Box[boxes.Item], int32] = boxes.Box(item)
    print(either is boxes.Box[boxes.Item])
    print(either is not boxes.Box[boxes.Item])
    let made = item |> boxes.Box[boxes.Item].make
    print(made.value.n)
    3 |> id[int32]() |> print
    3 |> pair[int32, string]('a') |> print
    let same = item |> id[boxes.Item]()
    print(same.n)
    let inner = made |> boxes.unwrap[boxes.Item]()
    print(inner.n)
""",
        "7\n7\ntrue\nfalse\n7\n3\n(3, a)\n7\n7\n",
    )


def test_list_holds_an_object_whose_field_class_is_private_to_its_module(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12-modules-and-imports.sl
    (tmp_path / "shapes.sl").write_text("""class Node[T]:
    pub value: T

    fn new(value: T):
        self.value = value

export class Box[T]:
    node: Node[T]

    fn new(node: Node[T]):
        self.node = node

    pub fn value(self) -> T:
        return self.node.value

export fn box[T](value: T) -> Box[T]:
    return Box[T](Node[T](value))
""")
    result = run_program(
        tmp_path,
        """
        from shapes import Box, box

        fn main() -> None:
            let boxes: list[Box[string]] = [box('a')]
            boxes.append(box('b'))
            print(boxes.get(1).value())
        """,
        capture_native_output=True,
    )

    assert (result.returncode, result.stdout) == (0, "b\n"), result.stderr


def test_a_bound_of_an_imported_method_needs_no_import(tmp_path: Path) -> None:
    """The protocol is that of the module of the class, also when the program has its own one of that name."""
    (tmp_path / "base.sl").write_text(
        "export protocol Named:\n    fn name(self) -> string:\n        ...\n", encoding="utf-8"
    )
    (tmp_path / "lib.sl").write_text(
        """from base import Named

export class Box:
    pub fn call[T: Named](self, value: T) -> string:
        return value.name()

    pub static fn of[T: Named](value: T) -> string:
        return value.name()
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from lib import Box

protocol Named:
    fn size(self) -> int32:
        ...

class Crate(Box):
    pub fn two(self) -> int32:
        return 2

class Cat:
    pub fn name(self) -> string:
        return 'cat'

fn main() -> None:
    print(Box().call(Cat()))
    print(Box().call[Cat](Cat()))
    print(Box.of(Cat()))
    print(Crate().call(Cat()))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "cat\n" * 4
