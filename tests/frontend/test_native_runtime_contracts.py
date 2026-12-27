"""Exercise native contract checks on actual return values and record literals."""

from pathlib import Path

import pytest

from tests.frontend.native_linker import invoke


@pytest.mark.e2e
def test_native_ensures_keeps_the_original_argument_values(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """pure fn increment(value: int32) -> int32:
    ensures result == value + 1
    value += 1
    return value

fn main() -> None:
    print(increment(4))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "5\n", "")


@pytest.mark.e2e
def test_native_ensures_runs_after_finally_when_returning_early(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn invalid(value: int32) -> int32:
    ensures result == value, 'the same value'
    try:
        return value + 1
    finally:
        print('cleaned up')

fn main() -> None:
    print(invalid(4))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert result.returncode != 0
    assert result.stdout == "cleaned up\n"
    assert "contract violated: ensures result == value: the same value" in result.stderr
    assert "blame: function" in result.stderr


@pytest.mark.e2e
def test_native_checks_an_imported_record_invariant_after_a_spread(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "limits.sl").write_text(
        """export record Quantity:
    units: int32 = 1
    invariant units > 0, 'the count is positive'
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from limits import Quantity

fn main() -> None:
    let current = Quantity {}
    print(current.units)
    let rejected = Quantity { ...current, units: -2 }
    print(rejected.units)
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert result.returncode != 0
    assert result.stdout == "1\n"
    assert "contract violated: invariant units > 0: the count is positive" in result.stderr
    assert "limits.sl:3:5" in result.stderr
    assert "main.sl:6:20" in result.stderr


@pytest.mark.e2e
def test_native_range_checks_invariants_before_the_last_loop_test(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn main() -> None:
    for i in 1..3:
        invariant i < 3
        print(i)
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert result.returncode != 0
    assert result.stdout == "1\n2\n"
    assert "contract violated: invariant i < 3" in result.stderr
    assert "blame: loop" in result.stderr


@pytest.mark.parametrize(
    ("measure", "stdout", "reason"),
    [("4", "0\n", "the value did not get smaller"), ("-1", "", "the value is negative")],
)
@pytest.mark.e2e
def test_native_checks_each_loop_measure(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, measure: str, stdout: str, reason: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        f"""fn main() -> None:
    let i = 0
    loop i < 2:
        decreases {measure}
        print(i)
        i += 1
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert result.returncode != 0
    assert result.stdout == stdout
    assert f"decreases {measure}: {reason}" in result.stderr


@pytest.mark.e2e
def test_native_recursive_contract_compares_measures_across_mutual_calls(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """pure fn even(number: int32) -> bool:
    requires number >= 0
    ensures result == (number % 2 == 0)
    decreases number
    return number == 0 or odd(number - 1)

pure fn odd(number: int32) -> bool:
    requires number >= 0
    decreases number
    return number > 0 and even(number - 1)

fn main() -> None:
    print(even(10))
    print(odd(11))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\ntrue\n", "")


@pytest.mark.e2e
def test_native_recursive_contract_rejects_a_non_decreasing_call(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn stalled(number: int32) -> int32:
    decreases number
    return number == 0 ? 0 : stalled(number)

fn main() -> None:
    print(stalled(1))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert result.returncode != 0
    assert "contract violated: decreases number: the value did not get smaller" in result.stderr
    assert "caller: " in result.stderr
