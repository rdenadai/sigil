from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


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
