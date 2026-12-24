"""`Error` and `Closeable`: errors of several types in one place, and the test that finds each type again."""

from pathlib import Path

import pytest

from tests.e2e import error_protocol_programs as programs
from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

# Coverage: docs/examples/03-advanced/16l-errors-of-several-types.sl
pytestmark = E2E_SKIP


@pytest.mark.parametrize("name", ["MIXED", "CATCH", "GENERIC", "BIG", "NARROW", "EFFECTS", "BASES", "WORKER"])
def test_errors_of_several_types(tmp_path: Path, name: str) -> None:
    run_with_asan(tmp_path, getattr(programs, name), getattr(programs, f"{name}_OUTPUT"))


def test_type_tests_with_optimization(tmp_path: Path) -> None:
    run_with_asan(tmp_path, programs.GENERIC, programs.GENERIC_OUTPUT, optimize=True)


@pytest.mark.parametrize(
    ("name", "report"),
    [
        ("STD", "error: matrix.from_nested: the row at [1] has length 1, but the first row has length 2\n"),
        ("ASYNC", "error: a1\n"),
    ],
)
def test_main_reports_the_message(tmp_path: Path, name: str, report: str) -> None:
    source = getattr(programs, name)
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stderr) == (1, report)
    run_with_asan(tmp_path, source, getattr(programs, f"{name}_OUTPUT"), exit_code=1)


def test_types_of_another_module(tmp_path: Path) -> None:
    (tmp_path / "errs.sl").write_text(programs.ERRORS_MODULE)
    run_with_asan(tmp_path, programs.MODULE_USER, programs.MODULE_USER_OUTPUT)


def test_conversions_in_a_generic_function_of_another_module(tmp_path: Path) -> None:
    (tmp_path / "mm.sl").write_text(programs.WIDEN_MODULE)
    run_with_asan(tmp_path, programs.GENERIC_MODULE_USER, programs.GENERIC_MODULE_USER_OUTPUT)


def test_function_in_a_field_of_a_protocol(tmp_path: Path) -> None:
    source = """
    protocol Handler:
        run: Callable[int32, int32]
    class Shift:
        pub run: Callable[int32, int32]
        pub fn new(run: Callable[int32, int32]):
            self.run = run
    fn call(handler: Handler) -> int32:
        let run = handler.run
        return run(2)
    fn general[T: Handler](handler: T) -> int32:
        let run = handler.run
        return run(3)
    fn replace(handler: Handler, by: int32) -> None:
        handler.run := lambda x: int32 => x * by
    fn main() -> None:
        let k = 10
        let shift = Shift(lambda x: int32 => x + k)
        print(call(shift))
        print(general(shift))
        replace(shift, 100)
        print(call(shift))
    """
    run_with_asan(tmp_path, source, "12\n13\n200\n")
