from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn double(value: int32) -> int32:
    return value * 2

fn main() -> None:
    let actions: any[Callable[int32, int32]] = any(increment, double)
    print(actions[0](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
@pytest.mark.parametrize("index", ["i", "choose(0, 1)"])
def test_native_compiler_calls_indexed_callable_junction_with_expression(tmp_path: Path, index: str) -> None:
    result = run_program(
        tmp_path,
        f"""fn choose(first: int32, second: int32) -> int32:
    return first

fn increment(value: int32) -> int32:
    return value + 1

fn double(value: int32) -> int32:
    return value * 2

fn main() -> None:
    let i: int32 = 0
    let actions: any[Callable[int32, int32]] = any(increment, double)
    print(actions[{index}](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction_with_cast_index(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let actions: any[Callable[int32, int32]] = any(increment)
    print(actions[int32(0)](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
@pytest.mark.parametrize("receiver,index", [("box", "i"), ("box", "int32(0)"), ("Box()", "int32(0)")])
def test_native_compiler_calls_indexed_callable_junction_field(tmp_path: Path, receiver: str, index: str) -> None:
    result = run_program(
        tmp_path,
        f"""fn increment(value: int32) -> int32:
    return value + 1

class Box:
    pub actions: any[Callable[int32, int32]] = any(increment)

fn main() -> None:
    let box = Box()
    let i: int32 = 0
    print({receiver}.actions[{index}](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction_protocol_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

protocol HasActions:
    actions: any[Callable[int32, int32]]

class Box:
    pub actions: any[Callable[int32, int32]] = any(increment)

fn main() -> None:
    let box: HasActions = Box()
    let i: int32 = 0
    print(box.actions[i](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction_generic_protocol_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

protocol HasActions[T]:
    actions: T

class Box:
    pub actions: any[Callable[int32, int32]] = any(increment)

fn main() -> None:
    let box: HasActions[any[Callable[int32, int32]]] = Box()
    let i: int32 = 0
    print(box.actions[i](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction_record_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

record Box:
    actions: any[Callable[int32, int32]]

fn main() -> None:
    let box = Box { actions: any(increment) }
    let i: int32 = 0
    print(box.actions[i](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_calls_indexed_callable_junction_in_generic_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

class Box[T]:
    pub actions: T

    fn new(actions: T) -> Box[T]:
        self.actions = actions
        return self

fn main() -> None:
    let box = Box[any[Callable[int32, int32]]](any(increment))
    let i: int32 = 0
    print(box.actions[i](5))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_preserves_user_binding_named_like_indexed_callable_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let __junction_index_call: int32 = 7
    let actions: any[Callable[int32, int32]] = any(increment)
    print(actions[0](__junction_index_call))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(8)\n"
