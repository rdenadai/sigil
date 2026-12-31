"""Purity of local defaults and shorthand pattern bindings."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("arguments", ["1", "1, 2"])
def test_local_default_runs_only_for_an_omitted_argument(tmp_path: Path, arguments: str) -> None:
    source = f"""let seen: list[int32] = []
fn noisy(x: int32) -> int32:
    seen.append(x)
    return x
pure fn run() -> int32:
    fn combine(x: int32, y: int32 = noisy(1)) -> int32:
        return x + y
    return combine({arguments})
fn main() -> None:
    print(run())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if arguments == "1":
        assert result.returncode != 0
        assert "E0390" in result.stderr
        assert "changes the module variable 'seen'" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "3\n"


@pytest.mark.parametrize(
    ("declaration", "binding"),
    [
        ("record Box:\n    values: list[int32]", "let Box { values } = item\n    values.append(1)"),
        ("enum Box:\n    Bag { values: list[int32] }", "match item:\n        Bag { values } => values.append(1)"),
    ],
)
def test_shorthand_patterns_keep_the_parameter_alias(tmp_path: Path, declaration: str, binding: str) -> None:
    source = f"""{declaration}
pure fn mutate(item: Box) -> None:
    {binding}
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr
    assert "changes its parameter 'item'" in result.stderr
