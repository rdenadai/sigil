"""Native CPS calls through effectful class methods."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_imported_effectful_method_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: imported method calls propagate effects.
    (tmp_path / "lib.sl").write_text("""effect Choice:
    fn pick() -> int32:
        ...

export Choice
export class Box:
    pub fn read(self) -> int32 & {Choice}:
        return perform Choice.pick()
""")
    result = run_program(
        tmp_path,
        """from lib import Choice, Box

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle box.read():
        effect Choice.pick() => resume 7
    print(result)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_generic_effectful_method_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: specialized methods propagate effects.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    fn echo[T](self, value: T) -> T & {Choice}:
        perform Choice.pick()
        return value

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle box.echo[int32](7):
        effect Choice.pick() => resume 2
    print(result)
""",
        "7\n",
    )


def test_generic_method_bound_in_handler_clause(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: method type bounds remain visible in handler clauses.
    run_with_asan(
        tmp_path,
        """protocol Named:
    label: string

record Item:
    label: string

effect Start:
    fn go() -> int32:
        ...

effect Choice:
    fn read(value: Named) -> int32:
        ...

fn start() -> int32 & {Start}:
    return perform Start.go()

class Router:
    fn route[T: Named](self, value: T) -> int32 & {Choice}:
        return handle start():
            effect Start.go():
                print(value.label)
                return perform Choice.read(value)

fn main() -> None:
    let router: Router = Router()
    let item: Item = Item {label: 'name'}
    let result: int32 = handle router.route[Item](item):
        effect Choice.read(argument):
            print(argument.label)
            return resume 2
    print(result)
""",
        "name\nname\n2\n",
    )


def test_pure_override_of_specialized_effectful_base(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: specialized pure overrides preserve the effectful slot ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal() -> None:
        ...

class Base[T]:
    fn echo(self, value: T) -> T & {Choice}:
        perform Choice.signal()
        return value

class Child(Base[int32]):
    override fn echo(self, value: int32) -> int32:
        return value

fn main() -> None:
    let obj: Base[int32] = Child()
    let result: int32 = handle obj.echo(42):
        effect Choice.signal() => resume None
    print(result)
""",
        "42\n",
    )


def test_effectful_dispatch_through_abstract_base(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: abstract and concrete method slots share an ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

abstract class Base:
    fn read(self) -> int32 & {Choice}:
        pass

class Child(Base):
    override fn read(self) -> int32 & {Choice}:
        return perform Choice.pick()

fn main() -> None:
    let obj: Base = Child()
    let result: int32 = handle obj.read():
        effect Choice.pick() => resume 42
    print(result)
""",
        "42\n",
    )


@pytest.mark.parametrize("abstract", [False, True])
def test_generic_method_override_dispatches_through_base(tmp_path: Path, abstract: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: generic overrides preserve effectful dispatch.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

ABSTRACTclass Base:
    fn echo[T](self, value: T) -> T & {Choice}:
        BASE_BODY

class Child(Base):
    override fn echo[T](self, value: T) -> T:
        return value

fn main() -> None:
    let obj: Base = Child()
    let result: int32 = handle obj.echo[int32](42):
        effect Choice.pick() => resume 1
    print(result)
""".replace("ABSTRACT", "abstract " if abstract else "").replace("BASE_BODY", "pass" if abstract else "return value"),
        "42\n",
    )


def test_abstract_generic_effectful_override_dispatches(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: abstract generic slots dispatch effectful overrides.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

abstract class Base:
    fn echo[T](self, value: T) -> T & {Choice}:
        pass

class Child(Base):
    override fn echo[T](self, value: T) -> T & {Choice}:
        perform Choice.pick()
        return value

fn main() -> None:
    let obj: Base = Child()
    let result: int32 = handle obj.echo[int32](42):
        effect Choice.pick() => resume 1
    print(result)
""",
        "42\n",
    )


def test_inherited_generic_class_method_reads_self_after_resume(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: inherited entries use the concrete receiver layout.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base[T]:
    value: int32 = 42
    fn read(self) -> int32 & {Choice}:
        perform Choice.pick()
        return self.value

class Child(Base[int32]):
    extra: int32 = 1

fn main() -> None:
    let child: Child = Child()
    let result: int32 = handle child.read():
        effect Choice.pick() => resume 0
    print(result)
""",
        "42\n",
    )


def test_imported_pure_override_of_generic_effectful_method(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: consumer specializations reach provider vtables.
    (tmp_path / "lib.sl").write_text("""effect Choice:
    fn pick() -> int32:
        ...

export Choice
export class Base:
    pub fn echo[T](self, value: T) -> T & {Choice}:
        perform Choice.pick()
        return value

export class Child(Base):
    override pub fn echo[T](self, value: T) -> T:
        return value
""")
    result = run_program(
        tmp_path,
        """from lib import Choice, Base, Child

fn main() -> None:
    let obj: Base = Child()
    let result: int32 = handle obj.echo[int32](42):
        effect Choice.pick() => resume 1
    print(result)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


def test_imported_generic_class_effectful_method_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: imported generic layouts retain their CPS entry.
    (tmp_path / "lib.sl").write_text("""effect Choice:
    fn pick() -> int32:
        ...

export Choice
export class Box[T]:
    pub fn read(self) -> int32 & {Choice}:
        return perform Choice.pick()
""")
    result = run_program(
        tmp_path,
        """from lib import Choice, Box

fn main() -> None:
    let box: Box[int32] = Box[int32]()
    let result: int32 = handle box.read():
        effect Choice.pick() => resume 7
    print(result)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_imported_generic_effectful_method_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: imported specializations use CPS ABI.
    (tmp_path / "lib.sl").write_text("""effect Choice:
    fn pick() -> int32:
        ...

export Choice
export class Box:
    pub fn echo[T](self, value: T) -> T & {Choice}:
        perform Choice.pick()
        return value
""")
    result = run_program(
        tmp_path,
        """from lib import Choice, Box

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle box.echo[int32](7):
        effect Choice.pick() => resume 2
    print(result)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_effectful_c3_override_super_uses_lexical_owner(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: super follows the lexical owner's C3 tail.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn tick() -> int32:
        ...

class Left:
    fn run(self) -> int32 & {Choice}:
        return perform Choice.tick()

class Right:
    fn other(self) -> int32:
        return 8

class Child(Left, Right):
    override fn run(self) -> int32 & {Choice}:
        let value: int32 = super.run()
        return value + 1

fn main() -> None:
    let child: Child = Child()
    let result: int32 = handle child.run():
        effect Choice.tick() => resume 2
    print(result)
""",
        "3\n",
    )


def test_effectful_super_method_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: super calls propagate effects.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn tick() -> None:
        ...

class Base:
    fn notify(self) -> None & {Choice}:
        perform Choice.tick()
        print('base')

class Child(Base):
    fn run(self) -> None & {Choice}:
        super.notify()
        print('child')

fn main() -> None:
    let child: Child = Child()
    handle child.run():
        effect Choice.tick() => resume None
""",
        "base\nchild\n",
    )


def test_static_effectful_method_suspends_under_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Choices:
    static fn choose() -> int32 & {Choice}:
        return perform Choice.pick() + 10

fn main() -> None:
    let result: int32 = handle Choices.choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


def test_instance_effectful_method_suspends_under_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Choices:
    fn choose(self) -> int32 & {Choice}:
        return perform Choice.pick() + 10

fn main() -> None:
    let choices: Choices = Choices()
    let result: int32 = handle choices.choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


def test_base_typed_effectful_method_uses_overriding_vtable_target(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    fn choose() -> int32 & {Choice}:
        return perform Choice.pick() + 10

class Child(Base):
    override fn choose() -> int32 & {Choice}:
        return perform Choice.pick() + 20

fn main() -> None:
    let choice: Base = Child()
    let result: int32 = handle choice.choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "22\n",
    )


def test_pure_override_satisfies_effectful_base_method_abi(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    fn choose() -> int32 & {Choice}:
        return perform Choice.pick() + 10

class Child(Base):
    override fn choose() -> int32:
        return 42

fn main() -> None:
    let choice: Base = Child()
    let result: int32 = handle choice.choose():
        effect Choice.pick() => resume 2
    print(result)
    let direct: Child = Child()
    print(direct.choose())
""",
        "42\n42\n",
    )


def test_pure_none_override_satisfies_effectful_base_method_abi(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: pure overrides preserve dispatch ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn tick() -> None:
        ...

class Base:
    fn notify() -> None & {Choice}:
        perform Choice.tick()

class Child(Base):
    override fn notify() -> None:
        print('pure')

fn main() -> None:
    let choice: Base = Child()
    handle choice.notify():
        effect Choice.tick() => resume None
    let direct: Child = Child()
    direct.notify()
""",
        "pure\npure\n",
    )


def test_instance_method_captures_self_across_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Choices:
    value: int32 = 5

    fn choose(self) -> int32 & {Choice}:
        return perform Choice.pick() + self.value

fn main() -> None:
    let choices: Choices = Choices()
    let result: int32 = handle choices.choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(choices.value)
""",
        "13\n5\n",
    )


def test_instance_method_branches_on_resumed_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Choices:
    value: int32 = 5

    fn choose(self) -> int32 & {Choice}:
        let picked: int32 = perform Choice.pick()
        if picked > 0:
            return picked + self.value
        else:
            return self.value - picked

fn main() -> None:
    let choices: Choices = Choices()
    let result: int32 = handle choices.choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume -2
            return first + second
    print(result)
""",
        "13\n",
    )


def test_effectful_method_multishot_updates_shared_receiver(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Choices:
    value: int32 = 5

    fn choose(self) -> int32 & {Choice}:
        let picked: int32 = perform Choice.pick()
        self.value := self.value + picked
        return self.value

fn main() -> None:
    let choices: Choices = Choices()
    let result: int32 = handle choices.choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(choices.value)
""",
        "14\n8\n",
    )


def test_effectful_method_captures_self_across_multiple_performs(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Choices:
    value: int32 = 5

    fn choose(self) -> int32 & {Choice}:
        let first: int32 = perform Choice.first()
        let second: int32 = perform Choice.second()
        return first + second + self.value

fn main() -> None:
    let choices: Choices = Choices()
    let result: int32 = handle choices.choose():
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 3
    print(result)
    print(choices.value)
""",
        "19\n5\n",
    )


def test_effectful_protocol_method_suspends_through_witness(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Picker:
    fn choose(self) -> int32 & {Choice}:
        ...

class Choices:
    fn choose(self) -> int32 & {Choice}:
        return perform Choice.pick() + 10

fn main() -> None:
    let picker: Picker = Choices()
    let result: int32 = handle picker.choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


def test_pure_protocol_witness_satisfies_effectful_requirement(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Picker:
    fn choose(self) -> int32 & {Choice}:
        ...

class Choices:
    fn choose(self) -> int32:
        return 42

fn main() -> None:
    let picker: Picker = Choices()
    let result: int32 = handle picker.choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "42\n",
    )


@pytest.mark.parametrize(
    ("requirement", "implementation", "invocation", "expected"),
    [
        (
            "Self",
            "Box",
            "let copy: Cloneable = handle value.clone():\n        effect Choice.pick() => resume 1\n    print(copy.value)",
            "42\n",
        ),
        (
            "Option[Self]",
            "Option[Box]",
            "let copy: Option[Cloneable] = handle value.clone():\n        effect Choice.pick() => resume 1\n    print('ok')",
            "ok\n",
        ),
    ],
)
def test_pure_protocol_witness_adapts_effectful_self_result(
    tmp_path: Path, requirement: str, implementation: str, invocation: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Cloneable:
    value: int32
    fn clone(self) -> REQUIREMENT & {Choice}:
        ...

class Box:
    value: int32 = 42
    fn clone(self) -> IMPLEMENTATION:
        return self

fn main() -> None:
    let value: Cloneable = Box()
    INVOCATION
""".replace("REQUIREMENT", requirement)
        .replace("IMPLEMENTATION", implementation)
        .replace("INVOCATION", invocation),
        expected,
    )


@pytest.mark.parametrize(
    ("requirement", "implementation", "invocation", "expected"),
    [
        (
            "Self",
            "Box",
            "let copy: Cloneable = handle value.clone():\n        effect Choice.pick() => resume 1\n    print(copy.value)",
            "42\n",
        ),
        (
            "Option[Self]",
            "Option[Box]",
            "let copy: Option[Cloneable] = handle value.clone():\n        effect Choice.pick() => resume 1\n    print('ok')",
            "ok\n",
        ),
    ],
)
def test_effectful_protocol_witness_adapts_self_result(
    tmp_path: Path, requirement: str, implementation: str, invocation: str, expected: str
) -> None:
    invocation = invocation.replace(
        "effect Choice.pick() => resume 1",
        f"effect Choice.pick():\n            let first: {('Cloneable' if requirement == 'Self' else 'Option[Cloneable]')} = resume 1\n            let second: {('Cloneable' if requirement == 'Self' else 'Option[Cloneable]')} = resume 2\n            return first",
    )
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Cloneable:
    value: int32
    fn clone(self) -> REQUIREMENT & {Choice}:
        ...

class Box:
    value: int32 = 42
    fn clone(self) -> IMPLEMENTATION & {Choice}:
        perform Choice.pick()
        return self

fn main() -> None:
    let value: Cloneable = Box()
    INVOCATION
""".replace("REQUIREMENT", requirement)
        .replace("IMPLEMENTATION", implementation)
        .replace("INVOCATION", invocation),
        expected,
    )


@pytest.mark.parametrize(
    ("operation", "expected"), [("Choice.pick('owned')", "owned\n42\n"), ("Choice.other(21)", "42\n")]
)
def test_effectful_protocol_self_result_preserves_operation_arguments(
    tmp_path: Path, operation: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(label: string) -> int32:
        ...
    fn other(value: int32) -> int32:
        ...

protocol Cloneable:
    value: int32
    fn clone(self) -> Self & {Choice}:
        ...

class Box:
    value: int32 = 42
    fn clone(self) -> Box & {Choice}:
        let picked: int32 = perform OPERATION
        return self

fn main() -> None:
    let value: Cloneable = Box()
    let copy: Cloneable = handle value.clone():
        effect Choice.pick(label):
            print(label)
            let first: Cloneable = resume 1
            let second: Cloneable = resume 2
            return first
        effect Choice.other(number) => resume number
    print(copy.value)
""".replace("OPERATION", operation),
        expected,
    )


def test_effectful_protocol_operation_widens_signed_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int64) -> int32:
        ...

protocol Cloneable:
    value: int32
    fn clone(self) -> Self & {Choice}:
        ...

class Box:
    value: int32 = 42
    fn clone(self) -> Box & {Choice}:
        let number: int32 = -1
        let picked: int32 = perform Choice.pick(number)
        return self

fn main() -> None:
    let value: Cloneable = Box()
    let copy: Cloneable = handle value.clone():
        effect Choice.pick(number):
            print(number)
            return resume 1
    print(copy.value)
""",
        "-1\n42\n",
    )


def test_effectful_protocol_operation_wraps_optional_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: Option[string]) -> int32:
        ...

protocol Cloneable:
    value: int32
    fn clone(self) -> Self & {Choice}:
        ...

class Box:
    value: int32 = 42
    fn clone(self) -> Box & {Choice}:
        let picked: int32 = perform Choice.pick('owned')
        return self

fn check(argument: Option[string]) -> None:
    let expected: Option[string] = 'owned'
    print(argument == expected)
    return None

fn main() -> None:
    let value: Cloneable = Box()
    let copy: Cloneable = handle value.clone():
        effect Choice.pick(argument):
            check(argument)
            return resume 1
    print(copy.value)
""",
        "true\n42\n",
    )


def test_generic_class_protocol_self_result_survives_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Cloneable:
    value: int32
    fn clone(self) -> Self & {Choice}:
        ...

class Box[T]:
    value: int32 = 42
    fn clone(self) -> Box[T] & {Choice}:
        perform Choice.pick()
        return self

fn main() -> None:
    let value: Cloneable = Box[string]()
    let copy: Cloneable = handle value.clone():
        effect Choice.pick():
            let first: Cloneable = resume 1
            let second: Cloneable = resume 2
            return first
    print(copy.value)
""",
        "42\n",
    )


def test_effect_operation_boxes_borrowed_protocol_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Sized:
    value: int32

class Box:
    value: int32 = 42

effect Choice:
    fn pick(value: Sized) -> int32:
        ...

fn choose(value: Box) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick(value)
    return picked

fn main() -> None:
    let value: Box = Box()
    let result: int32 = handle choose(value):
        effect Choice.pick(argument):
            print(argument.value)
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(value.value)
    print(result)
""",
        "42\n42\n3\n",
    )


@pytest.mark.parametrize(("declaration", "construction"), [("class Box", "Box()"), ("record Box", "Box {}")])
def test_generic_effect_operation_boxes_bounded_protocol_argument(
    tmp_path: Path, declaration: str, construction: str
) -> None:
    run_with_asan(
        tmp_path,
        """protocol Sized:
    value: int32

DECLARATION:
    value: int32 = 42

effect Choice:
    fn pick(value: Sized) -> int32:
        ...

fn choose[T: Sized](value: T) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick(value)
    return picked

fn main() -> None:
    let value: Box = CONSTRUCTION
    let result: int32 = handle choose[Box](value):
        effect Choice.pick(argument):
            print(argument.value)
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(value.value)
    print(result)
""".replace("DECLARATION", declaration).replace("CONSTRUCTION", construction),
        "42\n42\n3\n",
    )


def test_generic_effect_operation_specializes_class_and_record_together(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: distinct specializations preserve operation arguments.
    run_with_asan(
        tmp_path,
        """protocol Sized:
    value: int32

class ClassBox:
    value: int32 = 42

record RecordBox:
    value: int32 = 7

effect Choice:
    fn pick(value: Sized) -> int32:
        ...

fn choose[T: Sized](value: T) -> int32 & {Choice}:
    return perform Choice.pick(value)

fn main() -> None:
    let first: int32 = handle choose[ClassBox](ClassBox()):
        effect Choice.pick(argument):
            print(argument.value)
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
    let second: int32 = handle choose[RecordBox](RecordBox {}):
        effect Choice.pick(argument):
            print(argument.value)
            let left: int32 = resume 3
            let right: int32 = resume 4
            return left + right
    print(first)
    print(second)
""",
        "42\n7\n3\n7\n",
    )


@pytest.mark.parametrize("replacement", ["Box()", "other"])
def test_protocol_result_handler_boxes_abort_value(tmp_path: Path, replacement: str) -> None:
    run_with_asan(
        tmp_path,
        """protocol Sized:
    value: int32

class Box:
    value: int32 = 42

effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Sized) -> Sized & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: Sized = Box()
    let other: Box = Box()
    let result: Sized = handle choose(value):
        effect Choice.pick() => abort REPLACEMENT
    print(result.value)
    print(other.value)
""".replace("REPLACEMENT", replacement),
        "42\n42\n",
    )


def test_protocol_result_handler_releases_boxed_record_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    name: string

record Item:
    name: string

effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Named) -> Named & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let label: string = input()
    let item: Item = Item { name: label }
    let initial: Named = item
    let result: Named = handle choose(initial):
        effect Choice.pick() => abort item
    print(result.name)
    print(label)
""",
        "owned\nowned\n",
        input_data="owned\n",
    )


def test_protocol_resume_releases_boxed_record_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    name: string

record Item:
    name: string

effect Choice:
    fn pick() -> Named:
        ...

fn choose() -> Named & {Choice}:
    return perform Choice.pick()

fn factory(callback: Callable[Named] & {Choice}) -> (Callable[Named] & {Choice}):
    let alias: Callable[Named] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let label: string = input()
    let item: Item = Item { name: label }
    let operation: Callable[Named] & {Choice} = factory(choose)
    let result: Named = handle operation():
        effect Choice.pick():
            let first: Named = resume item
            let second: Named = resume item
            return first
    print(result.name)
    print(label)
""",
        "owned\nowned\n",
        input_data="owned\n",
    )


def test_effect_operation_releases_record_boxed_as_protocol_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    name: string

record Item:
    name: string

effect Choice:
    fn pick(value: Named) -> int32:
        ...

fn choose(value: Item) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick(value)
    return picked

fn main() -> None:
    let name: string = input()
    let value: Item = Item { name: name }
    let result: int32 = handle choose(value):
        effect Choice.pick(argument):
            print(argument.name)
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "owned\n3\n",
        input_data="owned\n",
    )


def test_effect_operation_releases_owned_method_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: string) -> int32:
        ...

class Box:
    value: string
    fn new(value: string):
        self.value = value
    fn get(self) -> string:
        return self.value

fn choose(value: Box) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick(value.get())
    return picked

fn main() -> None:
    let label: string = input()
    let box: Box = Box(label)
    let result: int32 = handle choose(box):
        effect Choice.pick(argument):
            print(argument)
            return resume 1
    print(label)
    print(result)
""",
        "owned\nowned\n1\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("return_type", "body", "invocation", "expected"),
    [
        ("None", "print('called')", "handle provider.provide():\n        effect Choice.pick() => resume 1", "called\n"),
        (
            "Option[int32]",
            "return 42",
            "let value: Option[int32] = handle provider.provide():\n        effect Choice.pick() => resume 1\n    let expected: Option[int32] = 42\n    print(value == expected)",
            "true\n",
        ),
    ],
)
def test_pure_protocol_witness_adapts_effectful_return(
    tmp_path: Path, return_type: str, body: str, invocation: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Provider:
    fn provide(self) -> RETURN_TYPE & {Choice}:
        ...

class Concrete:
    fn provide(self) -> RETURN_TYPE:
        BODY

fn main() -> None:
    let provider: Provider = Concrete()
    INVOCATION
""".replace("RETURN_TYPE", return_type)
        .replace("BODY", body)
        .replace("INVOCATION", invocation),
        expected,
    )


def test_handler_returns_pure_instance_method_value_without_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Choices:
    fn ready(self) -> int32:
        return 42

fn main() -> None:
    let choices: Choices = Choices()
    let result: int32 = handle choices.ready():
        effect Choice.pick() => resume 2
    print(result)
""",
        "42\n",
    )


def test_protocol_effectful_and_pure_witnesses_return_owned_strings(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

protocol Reader:
    fn read(self) -> string & {Choice}:
        ...

class EffectReader:
    fn read(self) -> string & {Choice}:
        return perform Choice.read()

class ConstantReader:
    fn read(self) -> string:
        return 'owned'

fn main() -> None:
    let reader: Reader = EffectReader()
    let first: string = handle reader.read():
        effect Choice.read() => resume 'owned'
    let constant: Reader = ConstantReader()
    let second: string = handle constant.read():
        effect Choice.read() => resume 'unused'
    print(first)
    print(second)
""",
        "owned\nowned\n",
    )


def test_instance_method_retains_receiver_through_string_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Reader:
    label: string = 'owned'

    fn read(self) -> string & {Choice}:
        let picked: int32 = perform Choice.pick()
        return `{self.label}:{picked}`

fn main() -> None:
    let reader: Reader = Reader()
    let result: string = handle reader.read():
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(result)
    print(reader.label)
""",
        "owned:1\nowned:2\nowned:1\nowned\n",
    )


def test_instance_method_clones_share_receiver_heap_mutations(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Choices:
    value: int32 = 5

    fn choose(self) -> int32 & {Choice}:
        return perform Choice.pick() + self.value

fn main() -> None:
    let choices: Choices = Choices()
    let result: int32 = handle choices.choose():
        effect Choice.pick():
            let first: int32 = resume 1
            choices.value := 10
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
    print(choices.value)
""",
        "6\n12\n18\n10\n",
    )


def test_instance_method_finally_releases_captured_receiver_per_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Choices:
    value: int32 = 5

    fn choose(self) -> int32 & {Choice}:
        try:
            let picked: int32 = perform Choice.pick()
            return picked + self.value
        finally:
            print(1)

fn main() -> None:
    let choices: Choices = Choices()
    let result: int32 = handle choices.choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(choices.value)
""",
        "1\n1\n1\n13\n5\n",
    )


def test_effectful_instance_method_none_fallthrough_uses_tagged_abi(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn signal() -> None:
        ...

class Worker:
    fn run(self) -> None & {Choice}:
        print(1)

fn main() -> None:
    let worker: Worker = Worker()
    handle worker.run():
        effect Choice.signal() => resume None
    print(2)
""",
        "1\n2\n",
    )


def test_protocol_witness_retains_receiver_during_managed_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Reader:
    fn read(self) -> string & {Choice}:
        ...

class Box:
    label: string = 'owned'

    fn read(self) -> string & {Choice}:
        let picked: int32 = perform Choice.pick()
        return `{self.label}:{picked}`

fn main() -> None:
    let reader: Reader = Box()
    let result: string = handle reader.read():
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return first
    print(result)
""",
        "owned:1\n",
    )


def test_effectful_to_string_in_template_suspends_under_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect IO:
    fn read() -> string:
        ...

class Secret:
    fn to_string(self) -> string & {IO}:
        return perform IO.read()

fn main() -> None:
    let value: Secret = Secret()
    let text: string = handle `value {value}`:
        effect IO.read() => resume 'safe'
    print(text)
""",
        "value safe\n",
    )


def test_inherited_effectful_to_string_in_template_suspends_under_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect IO:
    fn read() -> string:
        ...

class Secret:
    fn to_string(self) -> string & {IO}:
        return perform IO.read()

class Hidden(Secret):
    fn new():
        return self

fn main() -> None:
    let value: Hidden = Hidden()
    let text: string = handle `value {value}`:
        effect IO.read() => resume 'safe'
    print(text)
""",
        "value safe\n",
    )


def test_effectful_to_string_template_propagates_through_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect IO:
    fn read() -> string:
        ...

class Secret:
    fn to_string(self) -> string & {IO}:
        return perform IO.read()

fn render(value: Secret) -> string & {IO}:
    return `value {value}`

fn main() -> None:
    let value: Secret = Secret()
    let text: string = handle render(value):
        effect IO.read() => resume 'safe'
    print(text)
""",
        "value safe\n",
    )


def test_template_resumes_multiple_effectful_class_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect IO:
    fn read() -> string:
        ...

class Secret:
    fn to_string(self) -> string & {IO}:
        return perform IO.read()

fn main() -> None:
    let left: Secret = Secret()
    let right: Secret = Secret()
    let text: string = handle `{left}:{right}`:
        effect IO.read() => resume 'safe'
    print(text)
""",
        "safe:safe\n",
    )


def test_template_pure_prefix_runs_before_effectful_to_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect IO:
    fn read() -> string:
        ...

class Secret:
    fn to_string(self) -> string & {IO}:
        return perform IO.read()

fn prefix() -> string:
    print('prefix')
    return 'left:'

fn main() -> None:
    let value: Secret = Secret()
    let text: string = handle `{prefix()}{value}`:
        effect IO.read():
            print('effect')
            return resume 'right'
    print(text)
""",
        "prefix\neffect\nleft:right\n",
    )


def test_template_suffix_runs_per_resume_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect IO:
    fn read() -> string:
        ...

class Secret:
    fn to_string(self) -> string & {IO}:
        return perform IO.read()

fn suffix() -> string:
    print('suffix')
    return '!'

fn main() -> None:
    let value: Secret = Secret()
    let text: string = handle `{value}{suffix()}`:
        effect IO.read():
            let first: string = resume 'a'
            let second: string = resume 'b'
            return first
    print(text)
""",
        "suffix\nsuffix\na!\n",
    )


def test_effectful_to_string_contract_can_return_without_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect IO:
    fn read() -> string:
        ...

class Secret:
    fn to_string(self) -> string & {IO}:
        return 'safe'

fn main() -> None:
    let value: Secret = Secret()
    let text: string = handle `{value}`:
        effect IO.read() => resume 'ignored'
    print(text)
""",
        "safe\n",
    )


def test_effectful_void_method_in_multishot_suffix_mutates_shared_instance(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Sink:
    value: int32 = 0

    fn append(self, amount: int32) -> None & {Choice}:
        self.value := self.value + amount

fn choose(sink: Sink) -> int32 & {Choice}:
    let chosen: int32 = perform Choice.pick()
    sink.append(chosen)
    return chosen

fn main() -> None:
    let sink: Sink = Sink()
    let result: int32 = handle choose(sink):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(sink.value)
""",
        "3\n3\n",
    )


def test_discarded_effectful_method_result_releases_owned_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> string:
        ...

class Reader:
    fn read(self) -> string & {Choice}:
        return perform Choice.read()

fn choose(reader: Reader) -> int32 & {Choice}:
    let selected: int32 = perform Choice.pick()
    reader.read()
    return selected

fn main() -> None:
    let reader: Reader = Reader()
    let result: int32 = handle choose(reader):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.read() => resume 'owned'
    print(result)
""",
        "3\n",
    )


def test_handle_pure_method_with_performed_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    fn add(self, value: int32) -> int32:
        return value + 10

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle box.add(perform Choice.pick()):
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


def test_handle_protocol_method_with_performed_argument(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: witness dispatch stages suspending arguments.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Adder:
    fn add(self, value: int32) -> int32:
        ...

class Box:
    fn add(self, value: int32) -> int32:
        return value + 10

fn main() -> None:
    let box: Adder = Box()
    let result: int32 = handle box.add(perform Choice.pick()):
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


def test_handle_effectful_method_with_performed_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn adjust(value: int32) -> int32:
        ...

class Box:
    fn add(self, value: int32) -> int32 & {Choice}:
        return perform Choice.adjust(value)

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle box.add(perform Choice.pick()):
        effect Choice.pick() => resume 2
        effect Choice.adjust(value) => resume value + 3
    print(result)
""",
        "5\n",
    )


def test_handle_method_named_arguments_preserve_source_order(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    fn add(self, left: int32, right: int32) -> int32:
        return left + right

fn prefix() -> int32:
    print('prefix')
    return 10

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle box.add(right=perform Choice.pick(), left=prefix()):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\nprefix\n23\n",
    )


def test_handle_method_nested_perform_argument_preserves_suffix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    fn add(self, value: int32) -> int32:
        return value + 10

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle box.add(perform Choice.pick() + 1):
        effect Choice.pick() => resume 2
    print(result)
""",
        "13\n",
    )


def test_resumed_branch_constructs_pure_derived_class(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 7

class Child(Base):
    label: string = 'owned'

fn choose() -> Child & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Child()

fn main() -> None:
    let result: Child = handle choose():
        effect Choice.pick() => resume 2
    print(result.value)
    print(result.label)
""",
        "7\nowned\n",
    )


@pytest.mark.parametrize(("parameters", "arguments"), [("", ""), ("value: T", "'owned'")])
def test_generic_effectful_constructor_resumes_specialized_instance(
    tmp_path: Path, parameters: str, arguments: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box[T]:
    value: int32 = 0

    fn new(PARAMETERS) & {Choice}:
        self.value := perform Choice.pick()

fn main() -> None:
    let box: Box[string] = handle Box[string](ARGUMENTS):
        effect Choice.pick() => resume 7
    print(box.value)
""".replace("PARAMETERS", parameters).replace("ARGUMENTS", arguments),
        "7\n",
    )


def test_effect_operation_can_return_protocol_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Sized:
    fn size(self) -> int32:
        ...

class Box:
    value: int32 = 42

    fn size(self) -> int32:
        return self.value

effect Choice:
    fn pick() -> Sized:
        ...

fn choose() -> Sized & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: Sized = handle choose():
        effect Choice.pick() => resume Box()
    print(value.size())
""",
        "42\n",
    )


def test_effect_operation_clones_protocol_witness_per_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Sized:
    fn size(self) -> int32:
        ...

class Box:
    value: int32 = 42

    fn size(self) -> int32:
        return self.value

effect Choice:
    fn pick() -> Sized:
        ...

fn choose() -> Sized & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: Sized = handle choose():
        effect Choice.pick():
            let first: Sized = resume Box()
            let second: Sized = resume Box()
            return first
    print(value.size())
""",
        "42\n",
    )
