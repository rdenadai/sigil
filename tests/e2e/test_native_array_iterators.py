from pathlib import Path

from tests.e2e.native_harness import E2E_SKIP, run_program


@E2E_SKIP
def test_native_compiler_iterates_array_iterator(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: array[int32, 3] = ![1, 2, 3]
    for value in iter(values):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n3\n"


@E2E_SKIP
def test_native_compiler_iterates_boolean_array(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let values: array[bool, 2] = ![true, false]
    for value in values:
        print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


@E2E_SKIP
def test_native_compiler_invalidates_array_iterator_after_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: array[int32, 2] = ![1, 2]
    let cursor: Iterator[int32] = iter(values)
    let first: Result[Option[int32], PipelineError] = next(cursor)
    values.set(0, 9)
    let second: Option[int32] = try next(cursor)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert (tmp_path / "build/program").is_file(), result.stderr
    assert result.returncode == 1, result.stderr
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


@E2E_SKIP
def test_native_compiler_invalidates_array_iterator_after_class_value_change(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> Result[None, PipelineError]:
    let box: Box = Box(1)
    let values: array[Box, 1] = ![box]
    let cursor: Iterator[Box] = iter(values)
    let first: Result[Option[Box], PipelineError] = next(cursor)
    box.value := 2
    values.set(0, box)
    let second: Option[Box] = try next(cursor)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert (tmp_path / "build/program").is_file(), result.stderr
    assert result.returncode == 1, result.stderr
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


@E2E_SKIP
def test_native_compiler_applies_pipeline_to_array(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: array[int32, 3] = ![1, 2, 3]
    for value in take(values, 2):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n"
