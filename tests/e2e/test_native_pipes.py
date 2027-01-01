from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


# Coverage program: docs/examples/02-intermediate/10-pipe-operator.sl
@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("4 |> apply(lambda v: int32 -> bool => v + 1 == 5) |> show", "true\n"),
        ("4 |> apply(lambda v: int32 -> bool => apply(v, lambda w: int32 -> bool => w * 2 == 9)) |> show", "false\n"),
        (
            "4 |> twice(lambda v: int32 -> int32 => v + 1) |> twice(lambda v: int32 -> int32 => v * 2 - 1) |> apply("
            "lambda v: int32 -> bool => v % 3 == 0 and v - 1 > 2) |> show",
            "true\n",
        ),
    ],
)
def test_lambda_stage_with_arithmetic_comparison_before_another_stage(tmp_path: Path, body: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""fn apply(x: int32, f: Callable[int32, bool]) -> bool:
    return f(x)

fn twice(x: int32, f: Callable[int32, int32]) -> int32:
    return f(f(x))

fn show(b: bool) -> string:
    return string(b)

fn main() -> None:
    print({body})
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == expected


# Coverage program: docs/examples/04-expert/27-lazy-pipeline.sl
def test_iterator_chain_with_arithmetic_lambda_filter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let evens = try (range(0, 10) |> filter(lambda v: int32 -> bool => v % 2 == 0) |> to_list())
    let scaled = range(0, 10) |> filter(lambda v: int32 -> bool => v + 1 > 3) |> transform(lambda v: int32 -> int32 => v * 10)
    let picked = try scaled |> filter(lambda v: int32 -> bool => v - 40 != 0) |> take(2) |> to_list()
    print(evens)
    print(picked)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "[0, 2, 4, 6, 8]\n[30, 50]\n"


# Coverage program: docs/examples/02-intermediate/12b-standard-math.sl
def test_qualified_stage_calls_module_function(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "nums.sl").write_text(
        "module app.nums\nexport fn double(value: int32) -> int32:\n    return value * 2\n"
        "export fn add(value: int32, extra: int32) -> int32:\n    return value + extra\n",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """import std.numbers.math as math
import app.nums
import app.nums as m

fn main() -> None:
    let root: float64 = 9 |> math.sqrt
    let floor: float64 = 2.7 |> math.floor()
    let hyp: float64 = 3.0 |> math.hypot(4.0) |> math.sqrt
    print(root)
    print(floor)
    print(hyp)
    print(4 |> m.double |> m.add(1) |> app.nums.double)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n2\n2.23606797749979\n18\n"


@pytest.mark.parametrize(
    ("imports", "expression"),
    [
        ("import helper as h", "42 |> h.identity |> h.identity()"),
        ("from helper import identity", "42 |> identity |> identity()"),
    ],
    ids=["qualified", "unqualified"],
)
def test_pipe_requests_imported_generic_specializations(tmp_path: Path, imports: str, expression: str) -> None:
    (tmp_path / "helper.sl").write_text("export fn identity[T](value: T) -> T:\n    return value\n", encoding="utf-8")
    result = run_program(
        tmp_path,
        f"{imports}\n\nfn main():\n    print({expression})\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


# Coverage program: docs/examples/02-intermediate/11-classes.sl
def test_qualified_stage_calls_method_on_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Scale:
    factor: int32

    fn new(factor: int32) -> Scale:
        self.factor = factor
        return self

    fn apply(self, value: int32) -> int32:
        return value * self.factor

    fn twice(self, value: int32) -> int32:
        return value |> self.apply |> self.apply

class Offset(Scale):
    fn new() -> Offset:
        super(1)
        return self

    override fn apply(self, value: int32) -> int32:
        return value + 1 |> super.apply() |> super.apply

fn main() -> None:
    let scale = Scale(3)
    print(2 |> scale.apply |> scale.twice)
    let offset = Offset()
    print(4 |> offset.twice)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "54\n6\n"


# Coverage program: docs/examples/04-expert/20-effects.sl
def test_qualified_stage_after_perform_in_effectful_function(tmp_path: Path) -> None:
    (tmp_path / "nums.sl").write_text(
        "export fn double(value: int32) -> int32:\n    return value * 2\n"
        "export fn add(value: int32, extra: int32) -> int32:\n    return value + extra\n",
        encoding="utf-8",
    )
    run_with_asan(
        tmp_path,
        """import nums as m

effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() |> m.add(10) |> m.double

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 3
    print(result)
""",
        "26\n",
    )
