from pathlib import Path

from tests.e2e.native_harness import E2E_SKIP, run_program


@E2E_SKIP
def test_native_compiler_applies_identity_function_decorator(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
    return wrapped

@identity
fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    print(increment(41))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@E2E_SKIP
def test_native_compiler_specializes_generic_decorator_for_nongeneric_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity[T](wrapped: Callable[T, T]) -> Callable[T, T]:
    return wrapped

@identity
fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    print(increment(41))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@E2E_SKIP
def test_native_compiler_initializes_decorators_in_imported_modules(tmp_path: Path) -> None:
    (tmp_path / "decorators.sl").write_text(
        """fn identity(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
    print('applied')
    return wrapped

export identity
""",
        encoding="utf-8",
    )
    (tmp_path / "decorated.sl").write_text(
        """from decorators import identity

@identity
fn increment(value: int32) -> int32:
    return value + 1

export increment
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from decorated import increment\nfn main() -> None:\n    print(increment(41))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "applied\n42\n"


@E2E_SKIP
def test_native_compiler_decorates_imported_generic_function_specializations(tmp_path: Path) -> None:
    (tmp_path / "decorated.sl").write_text(
        """fn identity[T](wrapped: Callable[T, T]) -> Callable[T, T]:
    return wrapped

@identity
fn echo[U](value: U) -> U:
    return value

export echo
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from decorated import echo\n"
        "fn main() -> None:\n    print(echo[int32](42))\n    print(echo[string]('sigil'))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\nsigil\n"


@E2E_SKIP
def test_native_compiler_uses_imported_generic_function_as_decorator(tmp_path: Path) -> None:
    (tmp_path / "decorators.sl").write_text(
        """export fn identity[T](wrapped: Callable[T, T]) -> Callable[T, T]:
    return wrapped
""",
        encoding="utf-8",
    )
    (tmp_path / "decorated.sl").write_text(
        """from decorators import identity

@identity
fn echo[U](value: U) -> U:
    return value

export echo
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from decorated import echo\n"
        "fn main() -> None:\n    print(echo[int32](42))\n    print(echo[string]('sigil'))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\nsigil\n"


@E2E_SKIP
def test_native_compiler_specializes_imported_generic_decorator_for_nongeneric_function(tmp_path: Path) -> None:
    (tmp_path / "decorators.sl").write_text(
        """export fn identity[T](wrapped: Callable[T, T]) -> Callable[T, T]:
    return wrapped
""",
        encoding="utf-8",
    )
    (tmp_path / "decorated.sl").write_text(
        """from decorators import identity

@identity
fn increment(value: int32) -> int32:
    return value + 1

export increment
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from decorated import increment\nfn main() -> None:\n    print(increment(41))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@E2E_SKIP
def test_native_compiler_uses_imported_generic_decorator_for_generic_class(tmp_path: Path) -> None:
    (tmp_path / "decorators.sl").write_text(
        """export fn register[T](value: ClassValue[T]) -> ClassValue[T]:
    print('registered')
    return value
""",
        encoding="utf-8",
    )
    (tmp_path / "models.sl").write_text(
        """from decorators import register

@register
class Box[U]:
    pub value: U

    fn new(value: U):
        self.value = value

export Box
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from models import Box\n"
        "fn main() -> None:\n"
        "    let first: Box[int32] = Box(42)\n"
        "    let second: Box[string] = Box('sigil')\n"
        "    print(first.value)\n"
        "    print(second.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "registered\nregistered\n42\nsigil\n"


@E2E_SKIP
def test_native_compiler_decorates_imported_generic_class_specializations(tmp_path: Path) -> None:
    (tmp_path / "decorated.sl").write_text(
        """fn register[T](value: ClassValue[Box[T]]) -> ClassValue[Box[T]]:
    print('registered')
    return value

@register
class Box[U]:
    pub value: U

    fn new(value: U):
        self.value = value

export Box
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from decorated import Box\n"
        "fn main() -> None:\n"
        "    let first: Box[int32] = Box(42)\n"
        "    let second: Box[string] = Box('sigil')\n"
        "    print(first.value)\n"
        "    print(second.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "registered\nregistered\n42\nsigil\n"


@E2E_SKIP
def test_native_compiler_decorates_imported_class(tmp_path: Path) -> None:
    (tmp_path / "decorated.sl").write_text(
        """fn identity(value: ClassValue[Widget]) -> ClassValue[Widget]:
    return value

@identity
class Widget:
    pub value: int32 = 42

export Widget
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "from decorated import Widget\n"
        "fn main() -> None:\n    let widget = Widget()\n    print(widget.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@E2E_SKIP
def test_native_compiler_applies_imported_decorator_before_module_expressions(tmp_path: Path) -> None:
    (tmp_path / "decorated.sl").write_text(
        """fn identity(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
    print('applied')
    return wrapped

@identity
fn increment(value: int32) -> int32:
    return value + 1

print(increment(41))
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        "import decorated\nfn main() -> None:\n    print(0)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "applied\n42\n0\n"


@E2E_SKIP
def test_native_compiler_passes_decorated_function_as_callable(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
    return wrapped

@identity
fn increment(value: int32) -> int32:
    return value + 1

fn apply(operation: Callable[int32, int32]) -> int32:
    return operation(41)

fn main() -> None:
    print(apply(increment))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@E2E_SKIP
def test_native_compiler_preserves_decorated_function_names_and_defaults(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity(wrapped: Callable[int32, int32, int32]) -> Callable[int32, int32, int32]:
    return wrapped

@identity
fn add(value: int32, amount: int32 = 1) -> int32:
    return value + amount

fn main() -> None:
    print(add(value=41))
    print(add(amount=2, value=40))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n42\n"


@E2E_SKIP
def test_native_compiler_applies_generic_function_decorator_per_specialization(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity[T](wrapped: Callable[T, T]) -> Callable[T, T]:
    return wrapped

@identity
fn echo[U](value: U) -> U:
    return value

fn main() -> None:
    print(echo[int32](42))
    print(echo[string]('sigil'))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\nsigil\n"


@E2E_SKIP
def test_native_compiler_evaluates_generic_decorator_factory_per_specialization(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity[T](wrapped: Callable[T, T]) -> Callable[T, T]:
    return wrapped

fn factory[T](label: string) -> Callable[Callable[T, T], Callable[T, T]]:
    print(label)
    return identity[T]

@factory('specialized')
fn echo[U](value: U) -> U:
    return value

fn main() -> None:
    print(echo[int32](42))
    print(echo[string]('sigil'))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "specialized\nspecialized\n42\nsigil\n"


@E2E_SKIP
def test_native_compiler_evaluates_stacked_decorators_top_down_and_applies_bottom_up(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn inner(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
    print('apply inner')
    return wrapped

fn outer(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
    print('apply outer')
    return wrapped

fn inner_factory(label: string) -> Callable[Callable[int32, int32], Callable[int32, int32]]:
    print(label)
    return inner

fn outer_factory(label: string) -> Callable[Callable[int32, int32], Callable[int32, int32]]:
    print(label)
    return outer

@outer_factory('evaluate outer')
@inner_factory('evaluate inner')
fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    print(increment(41))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "evaluate outer\nevaluate inner\napply inner\napply outer\n42\n"


@E2E_SKIP
def test_native_compiler_applies_class_decorator_without_replacing_identity(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn register(value: ClassValue[Widget]) -> ClassValue[Widget]:
    print('registered')
    return value

@register
class Widget:
    value: int32 = 7

fn main() -> None:
    let widget: Widget = Widget()
    print(widget.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "registered\n7\n"


@E2E_SKIP
def test_native_compiler_applies_generic_class_decorator_per_specialization(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn register[T](value: ClassValue[Box[T]]) -> ClassValue[Box[T]]:
    print('registered')
    return value

@register
class Box[U]:
    value: U

    fn new(value: U):
        self.value = value

fn main() -> None:
    let first: Box[int32] = Box(42)
    let second: Box[string] = Box('sigil')
    print(first.value)
    print(second.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "registered\nregistered\n42\nsigil\n"


@E2E_SKIP
def test_native_compiler_defers_nested_class_decorator_specializations(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn register[T](value: ClassValue[T]) -> ClassValue[T]:
    print('registered')
    return value

@register
class Box[U]:
    pub value: U

    fn new(value: U):
        self.value = value

fn main() -> None:
    let first: Box[int32] = Box(42)
    let second: Box[string] = Box('sigil')
    print(first.value)
    print(second.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "registered\nregistered\n42\nsigil\n"


@E2E_SKIP
def test_native_compiler_applies_decorator_to_local_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
    return wrapped

fn main() -> None:
    let offset: int32 = 10
    @identity
    fn increment(value: int32) -> int32:
        return value + offset
    print(increment(32))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@E2E_SKIP
def test_native_compiler_applies_generic_decorator_to_local_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity[T](wrapped: Callable[T, T]) -> Callable[T, T]:
    return wrapped

fn main() -> None:
    @identity
    fn echo[U](value: U) -> U:
        return value
    print(echo[int32](42))
    print(echo[string]('local'))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\nlocal\n"


@E2E_SKIP
def test_native_compiler_reports_decorated_function_used_before_initialization(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
    return wrapped

fn factory() -> Callable[Callable[int32, int32], Callable[int32, int32]]:
    let value: int32 = later(1)
    return identity

@factory()
fn early(value: int32) -> int32:
    return value

@identity
fn later(value: int32) -> int32:
    return value

fn main() -> None:
    print(early(1))
""",
    )

    assert result.returncode != 0
    assert "decorated function 'later' called before initialization" in result.stderr


@E2E_SKIP
def test_native_compiler_checks_the_returned_decorator_promise(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn log(f: Callable[int32, int32]) -> Callable[int32, int32]:
    return f

@log
pure fn hidden(x: int32) -> int32:
    return x

fn main() -> None:
    print(hidden(1))
""",
        capture_native_output=True,
    )
    assert result.returncode != 0
    assert "E0393" in result.stderr
    assert "'hidden' is declared pure but its decorator can return a function that is not" in result.stderr


@E2E_SKIP
def test_decorated_function_without_explicit_return_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn identity(wrapped: Callable[None]) -> Callable[None]:
    return wrapped

@identity
fn greet():
    print(42)

fn main():
    greet()
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"
