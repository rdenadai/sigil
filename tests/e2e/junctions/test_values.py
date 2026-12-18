from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_accepts_none_as_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(any(None))
    let optional: any[Option[int32]] = any(None)
    print(optional == optional)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(none)\nany(true)\n"


@E2E_SKIP
def test_native_compiler_snapshots_junction_members_before_later_reassignment(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let source: string = `old`
    let values: any[string] = any(source, (source := `new`))
    print(values)
    print(source)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('old', 'new')\nnew\n"


@E2E_SKIP
def test_native_compiler_prints_heterogeneous_and_nested_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let mixed: any[int32, string] = any(1, 'x')
    let nested: any[all[int32], int32] = any(all(1, 2), 3)
    let empty: any[int32] = any()
    print(mixed)
    print(nested)
    print(empty)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 'x')\nany(all(1, 2), 3)\nany()\n"


@E2E_SKIP
def test_native_compiler_uses_unique_nested_type_for_empty_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let nested: any[all[int32], int32] = any(all(), 1)
    print(nested)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(), 1)\n"


@E2E_SKIP
def test_native_compiler_prints_scalar_result_from_junction_call(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn pair(values: any[int32]) -> tuple[int32, int32]:
    return (1, 2)

fn main() -> None:
    let values: any[int32] = any(7)
    print(pair(values))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "(1, 2)\n"


@E2E_SKIP
def test_native_compiler_prints_and_distributes_complex_junction_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: any[complex] = any(complex(1.0, 0.0), complex(2.0, 0.0), complex(3.0, -4.0))
    print(values)
    print(-values)
    print(values + any(complex(10.0, 0.0), complex(20.0, 0.0)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "any(1+0i, 2+0i, 3-4i)\nany(-1+0i, -2+0i, -3+4i)\nany(11+0i, 21+0i, 12+0i, 22+0i, 13-4i, 23-4i)\n"
    )


@E2E_SKIP
def test_native_compiler_returns_junction_values_from_annotated_functions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn values() -> any[int32]:
    return any(1, 2)

fn empty() -> any[int32]:
    return any()

fn main() -> None:
    print(values())
    print(empty())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany()\n"


@pytest.mark.parametrize(("flag", "expected"), (("true", "true"), ("false", "false")))
@E2E_SKIP
def test_native_compiler_cleans_only_selected_complex_ternary_value(tmp_path: Path, flag: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""class Box:
    value: complex = complex(0.0, 0.0)

fn main() -> None:
    let first: Box = Box()
    let second: Box = Box()
    first.value := complex(5.0, 0.0)
    second.value := complex(9.0, 0.0)
    let selected: complex = {flag} ? first.value : second.value
    print(selected == complex(5.0, 0.0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{expected}\n"
