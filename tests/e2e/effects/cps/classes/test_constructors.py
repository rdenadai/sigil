"""CPS construction under an effect handler."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(("arguments", "expected"), [("", "default\n8\n"), ("5", "5\n")])
def test_single_base_pure_constructor_has_suspending_default(tmp_path: Path, arguments: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: defaults suspend independently of constructor bodies.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32 = perform Choice.pick() + 1):
        self.value := value

class Child(Base):
    fn new() & {Choice}:
        super(ARGUMENTS)

fn main() -> None:
    let result: Child = handle Child():
        effect Choice.pick():
            print('default')
            return resume 7
    print(result.value)
""".replace("ARGUMENTS", arguments),
        expected,
    )


@pytest.mark.parametrize(("arguments", "expected"), [("", "first\nsecond\n9\n"), ("first=5", "second\n12\n")])
def test_single_base_suspending_default_uses_prior_parameter(tmp_path: Path, arguments: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: defaults preserve earlier arguments and order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn first_default() -> int32:
    print('first')
    return 2

class Base:
    value: int32 = 0

    fn new(first: int32 = first_default(), value: int32 = first + perform Choice.pick()):
        self.value := value

class Child(Base):
    fn new() & {Choice}:
        super(ARGUMENTS)

fn main() -> None:
    let result: Child = handle Child():
        effect Choice.pick():
            print('second')
            return resume 7
    print(result.value)
""".replace("ARGUMENTS", arguments),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (
            "let first: Child = resume 7\n            let second: Child = resume 8\n"
            "            print(first.label)\n            return second",
            "hello\nhello\n13\n",
        ),
        ("let first: Child = resume 7\n            abort first", "hello\n12\n"),
    ],
)
@pytest.mark.parametrize("super_call", ["super(input())", "let unused: int32 = 0"])
def test_single_base_suspending_default_retains_managed_prior_parameter(
    tmp_path: Path, handler: str, expected: str, super_call: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: staged managed arguments survive suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    label: string = ''
    value: int32 = 0

    fn new(first: string = input(), value: int32 = int32(len(first)) + perform Choice.pick()):
        self.label := first
        self.value := value

class Child(Base):
    fn new() & {Choice}:
        SUPER_CALL

fn main() -> None:
    let result: Child = handle Child():
        effect Choice.pick():
            HANDLER
    print(result.label)
    print(result.value)
""".replace("HANDLER", handler).replace("SUPER_CALL", super_call),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize("super_call", ["super()", "let unused: int32 = 0"])
def test_effectful_parent_default_uses_prior_parameter(tmp_path: Path, super_call: str) -> None:
    # docs/examples/04-expert/20-effects.sl: parent bodies and dependent defaults can both suspend.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn extra() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(first: int32 = 2, last: int32 = first + perform Choice.pick()) & {Choice}:
        self.value := last + perform Choice.extra()

class Child(Base):
    fn new() & {Choice}:
        SUPER_CALL

fn main() -> None:
    let result: Child = handle Child():
        effect Choice.pick() => resume 7
        effect Choice.extra() => resume 1
    print(result.value)
""".replace("SUPER_CALL", super_call),
        "10\n",
    )


def test_effectful_parent_named_arguments_evaluate_in_source_order(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: effectful parent arguments keep source order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn extra() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(first: int32, second: int32) & {Choice}:
        self.value := first * 10 + second + perform Choice.extra()

class Child(Base):
    fn new() & {Choice}:
        super(second=perform Choice.second(), first=perform Choice.first())

fn main() -> None:
    let result: Child = handle Child():
        effect Choice.first():
            print('first')
            return resume 4
        effect Choice.second():
            print('second')
            return resume 5
        effect Choice.extra():
            print('extra')
            return resume 1
    print(result.value)
""",
        "second\nfirst\nextra\n46\n",
    )


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ("second=perform Choice.second(), first=perform Choice.first()", "second\nfirst\n45\n"),
        ("second=perform Choice.second()", "second\ndefault\n15\n"),
    ],
)
def test_single_base_super_named_arguments_preserve_source_order(tmp_path: Path, arguments: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: explicit arguments precede defaults in source order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn first_default() -> int32:
    print('default')
    return 1

class Base:
    value: int32 = 0

    fn new(first: int32 = first_default(), second: int32 = 2):
        self.value := first * 10 + second

class Child(Base):
    fn new() & {Choice}:
        super(ARGUMENTS)

fn main() -> None:
    let result: Child = handle Child():
        effect Choice.first():
            print('first')
            return resume 4
        effect Choice.second():
            print('second')
            return resume 5
    print(result.value)
""".replace("ARGUMENTS", arguments),
        expected,
    )


def test_forward_effectful_constructor_with_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn make() -> Box & {Choice}:
    return Box(5)

class Box:
    value: int32 = 0

    fn new(value: int32) & {Choice}:
        self.value := value + perform Choice.pick()

fn main() -> None:
    let result: Box = handle make():
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "7\n",
    )


def test_effectful_constructor_suspends_until_handler_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 0

    fn new() & {Choice}:
        self.value := perform Choice.pick()

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 7
    print(result.value)
""",
        "7\n",
    )


def test_effectful_constructor_retains_arguments_across_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 0

    fn new(value: int32) & {Choice}:
        let bonus: int32 = perform Choice.pick()
        self.value := value + bonus

fn main() -> None:
    let result: Box = handle Box(5):
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "7\n",
    )


def test_effectful_constructor_multishot_shares_allocated_instance(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 0

    fn new() & {Choice}:
        self.value := perform Choice.pick()

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick():
            let first: Box = resume 1
            let second: Box = resume 2
            print(first.value)
            print(second.value)
            return second
    print(result.value)
""",
        "2\n2\n2\n",
    )


def test_effectful_constructor_abort_releases_original_managed_fields(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 0
    label: string = 'owned'

    fn new() & {Choice}:
        self.value := perform Choice.pick()

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick():
            let first: Box = resume 1
            abort first
    print(result.value)
    print(result.label)
""",
        "1\nowned\n",
    )


def test_effectful_class_field_default_suspends_before_new_body(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = perform Choice.pick()

    fn new():
        self.value := self.value + 1

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "3\n",
    )


def test_effectful_managed_field_default_survives_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

class Box:
    label: string = perform Choice.pick()

    fn new():
        print(self.label)

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick():
            let first: Box = resume 'first'
            let second: Box = resume 'second'
            print(first.label)
            return second
    print(result.label)
""",
        "first\nsecond\nsecond\nsecond\n",
    )


def test_effectful_default_and_new_body_resume_in_order(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = perform Choice.pick()

    fn new() & {Choice}:
        let bonus: int32 = perform Choice.pick()
        self.value := self.value + bonus

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "4\n",
    )


def test_effectful_constructor_field_expression_preserves_prefix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 0

    fn new(value: int32) & {Choice}:
        self.value := value + perform Choice.pick()

fn main() -> None:
    let result: Box = handle Box(5):
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "7\n",
    )


def test_effectful_class_field_default_preserves_prefix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 3 + perform Choice.pick()

    fn new():
        print(self.value)

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "5\n5\n",
    )


def test_implicit_constructor_suspends_for_effectful_field_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = perform Choice.pick()

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 7
    print(result.value)
""",
        "7\n",
    )


def test_implicit_effectful_constructor_propagates_through_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = perform Choice.pick()

fn make() -> Box & {Choice}:
    let result: Box = Box()
    return result

fn main() -> None:
    let result: Box = handle make():
        effect Choice.pick() => resume 7
    print(result.value)
""",
        "7\n",
    )


def test_implicit_effectful_constructor_returns_from_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = perform Choice.pick()

fn make() -> Box & {Choice}:
    return Box()

fn main() -> None:
    let result: Box = handle make():
        effect Choice.pick() => resume 7
    print(result.value)
""",
        "7\n",
    )


def test_implicit_derived_constructor_runs_inherited_effectful_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = perform Choice.pick()

class Box(Base):
    label: string = 'ready'

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 7
    print(result.value)
    print(result.label)
""",
        "7\nready\n",
    )


def test_explicit_derived_constructor_suspends_after_inherited_defaults(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 1

class Box(Base):
    fn new() & {Choice}:
        self.value := self.value + perform Choice.pick()

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 6
    print(result.value)
""",
        "7\n",
    )


def test_declared_effectful_constructor_can_finish_without_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 1

    fn new() & {Choice}:
        self.value := 2

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 7
    print(result.value)
""",
        "2\n",
    )


def test_derived_effectful_constructor_runs_pure_parent_new(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 1

    fn new():
        self.value := 5

class Box(Base):
    fn new() & {Choice}:
        self.value := self.value + perform Choice.pick()

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "7\n",
    )


def test_derived_effectful_constructor_runs_explicit_super(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 1

    fn new():
        self.value := 5

class Box(Base):
    fn new() & {Choice}:
        super()
        self.value := self.value + perform Choice.pick()

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "7\n",
    )


def test_effectful_constructor_stages_pure_super_arguments(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: super arguments use the child scope.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0
    fn new(first: int32, second: int32):
        self.value := second

class Box(Base):
    fn new(first: int32) & {Choice}:
        super(4, first)
        self.value := self.value + perform Choice.pick()

fn main() -> None:
    let result: Box = handle Box(9):
        effect Choice.pick() => resume 0
    print(result.value)
""",
        "9\n",
    )


def test_derived_effectful_constructor_forwards_explicit_super_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

class Box(Base):
    fn new(value: int32) & {Choice}:
        super(value)
        self.value := self.value + perform Choice.pick()

fn main() -> None:
    let result: Box = handle Box(5):
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "7\n",
    )


def test_imported_implicit_effectful_constructor_resumes(tmp_path: Path) -> None:
    (tmp_path / "boxes.sl").write_text("""effect Choice:
    fn pick() -> int32:
        ...

export Choice

export class Box:
    pub value: int32 = perform Choice.pick()
""")
    result = run_program(
        tmp_path,
        """from boxes import Choice, Box

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 7
    print(result.value)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_module_qualified_effectful_constructor_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: imported effectful constructors.
    (tmp_path / "boxes.sl").write_text("""effect Choice:
    fn pick() -> int32:
        ...

export Choice
export class Box:
    pub value: int32 = perform Choice.pick()
""")
    result = run_program(
        tmp_path,
        """import boxes
from boxes import Choice, Box

fn main() -> None:
    let result: Box = handle boxes.Box():
        effect Choice.pick() => resume 7
    print(result.value)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_effectful_class_initializer_wraps_performed_value_in_option(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: resumed values follow field conversions.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: Option[int32] = perform Choice.pick()

fn main() -> None:
    let box: Box = handle Box():
        effect Choice.pick() => resume 7
    let expected: Option[int32] = 7
    print(box.value == expected)
""",
        "true\n",
    )


def test_derived_constructor_suspends_for_omitted_super_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32 = perform Choice.pick()):
        self.value := value

class Box(Base):
    fn new() & {Choice}:
        super()
        self.value := self.value + 1

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 6
    print(result.value)
""",
        "7\n",
    )


def test_derived_constructor_suspends_for_implicit_super_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32 = perform Choice.pick()):
        self.value := value

class Box(Base):
    fn new() & {Choice}:
        self.value := self.value + 1

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 6
    print(result.value)
""",
        "7\n",
    )


@pytest.mark.parametrize(
    ("child_body", "expected"),
    [
        ("fn new() & {Choice}:\n        self.value := self.value + 1", "first\nsecond\n10\n"),
        ("label: string = 'ready'", "first\nsecond\n9\n"),
    ],
)
def test_implicit_super_suspending_default_uses_prior_default(tmp_path: Path, child_body: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: implicit super preserves earlier defaults.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn first_default() -> int32:
    print('first')
    return 2

class Base:
    value: int32 = 0

    fn new(first: int32 = first_default(), value: int32 = first + perform Choice.pick()):
        self.value := value

class Box(Base):
    CHILD_BODY

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick():
            print('second')
            return resume 7
    print(result.value)
""".replace("CHILD_BODY", child_body),
        expected,
    )


def test_implicit_constructor_inherits_effectful_required_field(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: inherited constructors initialize required fields.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32

    fn new(value: int32 = 0) & {Choice}:
        self.value = value + perform Choice.pick()

class Child(Base):
    other: int32 = 0

fn main() -> None:
    let result: Child = handle Child():
        effect Choice.pick() => resume 42
    print(result.value)
""",
        "42\n",
    )


def test_implicit_super_defaults_across_three_levels(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: inherited defaults preserve bindings across constructors.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn first_default() -> int32:
    print('first')
    return 2

class Base:
    value: int32 = 0

    fn new(first: int32 = first_default(), value: int32 = first + perform Choice.pick()):
        self.value := value

class Middle(Base):
    label: string = 'ready'

class Box(Middle):
    fn new() & {Choice}:
        self.value := self.value + 1

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick():
            print('second')
            return resume 7
    print(result.value)
""",
        "first\nsecond\n10\n",
    )


def test_imported_explicit_effectful_constructor_with_aliases(tmp_path: Path) -> None:
    (tmp_path / "boxes.sl").write_text("""effect Choice:
    fn pick() -> int32:
        ...

export Choice

export class Box:
    pub value: int32 = 0

    pub fn new(value: int32) & {Choice}:
        self.value := value + perform Choice.pick()
""")
    result = run_program(
        tmp_path,
        """from boxes import Choice as Selection, Box as Crate

fn main() -> None:
    let result: Crate = handle Crate(5):
        effect Selection.pick() => resume 2
    print(result.value)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_implicit_derived_constructor_suspends_for_parent_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32 = perform Choice.pick()):
        self.value := value

class Box(Base):
    label: string = 'ready'

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 6
    print(result.value)
    print(result.label)
""",
        "6\nready\n",
    )


def test_derived_constructor_resumes_effectful_parent_new(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new() & {Choice}:
        self.value := perform Choice.pick()

class Box(Base):
    fn new() & {Choice}:
        super()
        self.value := self.value + 1

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 6
    print(result.value)
""",
        "7\n",
    )


def test_implicit_derived_constructor_resumes_effectful_parent_new(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new() & {Choice}:
        self.value := perform Choice.pick()

class Box(Base):
    label: string = 'ready'

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 6
    print(result.value)
    print(result.label)
""",
        "6\nready\n",
    )


def test_effectful_c3_parent_resumes_after_pure_grandparent(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Root:
    value: int32 = 1

    fn new():
        self.value := 5
        print('root')

class Base(Root):
    fn new() & {Choice}:
        super()
        self.value := perform Choice.pick()
        print('base')

class Box(Base):
    fn new() & {Choice}:
        super()
        print('box')

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "root\nbase\nbox\n2\n",
    )


def test_derived_constructor_reads_grandparent_field_after_effectful_super(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Root:
    value: int32 = 0

    fn new():
        self.value := 5

class Base(Root):
    fn new() & {Choice}:
        super()
        self.value := perform Choice.pick()

class Box(Base):
    fn new() & {Choice}:
        super()
        self.value := self.value + 1

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "3\n",
    )


def test_derived_constructor_forwards_argument_to_effectful_parent(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32) & {Choice}:
        self.value := value + perform Choice.pick()

class Box(Base):
    fn new(start: int32) & {Choice}:
        super(start)

fn main() -> None:
    let result: Box = handle Box(5):
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "7\n",
    )


def test_derived_constructor_preserves_shadowed_argument_after_effectful_super(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32) & {Choice}:
        self.value := value + perform Choice.pick()

class Box(Base):
    fn new(value: int32) & {Choice}:
        super(value)
        self.value := self.value + value

fn main() -> None:
    let result: Box = handle Box(5):
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "12\n",
    )


def test_effectful_parent_retains_managed_argument_across_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    label: string = ''
    value: int32 = 0

    fn new(label: string) & {Choice}:
        self.label := label
        self.value := perform Choice.pick()

class Box(Base):
    fn new(label: string) & {Choice}:
        super(label)

fn main() -> None:
    let result: Box = handle Box('hello'):
        effect Choice.pick() => resume 2
    print(result.label)
    print(result.value)
""",
        "hello\n2\n",
    )


def test_effectful_parent_default_and_body_suspend_in_order(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new(value: int32 = perform Choice.pick()) & {Choice}:
        self.value := value + perform Choice.pick()

class Box(Base):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "4\n",
    )


def test_effectful_parent_multishot_shares_derived_instance(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Base:
    value: int32 = 0

    fn new() & {Choice}:
        self.value := perform Choice.pick()

class Box(Base):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let result: Box = handle Box():
        effect Choice.pick():
            let first: Box = resume 1
            let second: Box = resume 2
            print(first.value)
            return second
    print(result.value)
""",
        "2\n2\n",
    )
