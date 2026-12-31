"""Exercise native function, record and loop contracts."""

import json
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
@pytest.mark.parametrize("body, valid", [("value + 1", True), ("value", False)])
def test_native_override_keeps_base_postcondition_on_original_arguments(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, body: str, valid: bool
) -> None:
    (tmp_path / "base.sl").write_text(
        """export abstract class Base:
    pub pure fn offset(self) -> int32:
        return 2

    pub fn adjust(self, value: int32) -> int32:
        ensures result == value + self.offset(), 'base offset'
        pass
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        f"""from base import Base

class Child(Base):
    pub override fn adjust(self, value: int32) -> int32:
        ensures result > value
        value += 1
        return {body}

fn main() -> None:
    let child: Base = Child()
    print(child.adjust(4))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", "--optimize", str(source))
    if valid:
        assert (result.returncode, result.stdout, result.stderr) == (0, "6\n", "")
    else:
        assert result.returncode != 0
        assert "contract violated: ensures result == value + self.offset(): base offset" in result.stderr
        assert "base.sl:6:9" in result.stderr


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
@pytest.mark.parametrize("optimize", [False, True])
def test_native_specializes_generic_record_invariants(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, optimize: bool
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """record Box[T]:
    items: list[T]
    invariant items.len() < 3

fn main() -> None:
    let integers = Box { items: [1, 2] }
    let strings = Box { items: ['ok'] }
    print(integers.items)
    print(strings.items)
    let rejected = Box { items: [1, 2, 3] }
    print(rejected.items)
""",
        encoding="utf-8",
    )
    flags = ["--optimize"] if optimize else []
    result = invoke(standalone_linker, source, "run", *flags, str(source))
    assert result.returncode != 0
    assert result.stdout == "[1, 2]\n[ok]\n"
    assert "contract violated: invariant items.len() < 3" in result.stderr
    assert "main.sl:3:5" in result.stderr
    assert "main.sl:10:20" in result.stderr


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


@pytest.mark.e2e
def test_native_precondition_reports_the_caller(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    (tmp_path / "limits.sl").write_text(
        """module limits

export pure fn scale(value: int32, factor: int32 = 2) -> int32:
    requires value >= 0, 'value must be nonnegative'
    requires factor > 0
    requires value + 1 > 0
    return value * factor
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from limits import scale
import std.system.env as env

fn main() -> None:
    for argument in env.args():
        print(scale(int32(argument)))
""",
        encoding="utf-8",
    )
    accepted = invoke(standalone_linker, source, "run", "--optimize", str(source), "--", "21")
    assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, "42\n", "")

    rejected = invoke(standalone_linker, source, "run", "--optimize", str(source), "--", "-1")
    assert (rejected.returncode, rejected.stdout) == (134, "")
    assert rejected.stderr == (
        "contract violated: requires value >= 0: value must be nonnegative\n"
        "  --> limits.sl:4:5\n"
        "  caller: main.sl:6:15\n"
        "  blame: caller\n"
    )

    overflow = invoke(standalone_linker, source, "run", "--optimize", str(source), "--", "2147483647")
    assert overflow.returncode != 0
    assert "integer overflow" in overflow.stderr
    assert "inside contract: requires value + 1 > 0\n  --> limits.sl:6:5" in overflow.stderr


@pytest.mark.e2e
def test_native_precondition_calls_a_pure_predicate(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """import std.system.env as env

record Balance:
    amount: int64

fn has_funds(initial: Balance, amount: int64) -> bool:
    return initial.amount >= amount

fn withdraw(initial: Balance, amount: int64) -> int64:
    requires has_funds(initial, amount), 'balance too low'
    return initial.amount - amount

fn main():
    for argument in env.args():
        print(withdraw(Balance { amount: 10 }, int64(argument)))
"""
    )
    accepted = invoke(standalone_linker, source, "run", str(source), "--", "4")
    assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, "6\n", "")

    rejected = invoke(standalone_linker, source, "run", str(source), "--", "11")
    assert (rejected.returncode, rejected.stdout) == (134, "")
    assert rejected.stderr == (
        "contract violated: requires has_funds(initial, amount): balance too low\n"
        "  --> main.sl:10:5\n"
        "  caller: main.sl:15:15\n"
        "  blame: caller\n"
    )


@pytest.mark.e2e
def test_native_constructor_precondition_keeps_the_call_site(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "limits.sl").write_text(
        """module limits

fn default_value(value: int32) -> int32:
    requires value >= 0
    return value

export class Scale[T]:
    pub saved: T
    initial: int32 = default_value(1)
    fn new(saved: T, factor: int32 = 2):
        requires factor > 0, 'factor must be positive'
        self.saved = saved
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from limits import Scale
import std.system.env as env

fn main() -> None:
    for argument in env.args():
        let value = Scale(42, int32(argument))
        print(value.saved)
""",
        encoding="utf-8",
    )
    accepted = invoke(standalone_linker, source, "run", str(source), "--", "2")
    assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, "42\n", "")

    rejected = invoke(standalone_linker, source, "run", str(source), "--", "-1")
    assert (rejected.returncode, rejected.stdout) == (134, "")
    assert rejected.stderr == (
        "contract violated: requires factor > 0: factor must be positive\n"
        "  --> limits.sl:11:9\n"
        "  caller: main.sl:6:21\n"
        "  blame: caller\n"
    )


@pytest.mark.e2e
def test_native_constructor_precondition_runs_before_explicit_super(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """import std.system.env as env

class Base:
    fn new(value: int32):
        requires value != 0
        let _ = value

class Child(Base):
    fn new(value: int32):
        requires value > 0
        super(value)

fn main() -> None:
    for argument in env.args():
        let thing = Child(int32(argument))
        print('constructed')
""",
        encoding="utf-8",
    )
    accepted = invoke(standalone_linker, source, "run", str(source), "--", "2")
    assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, "constructed\n", "")

    rejected = invoke(standalone_linker, source, "run", str(source), "--", "0")
    assert (rejected.returncode, rejected.stdout) == (134, "")
    assert "requires value > 0" in rejected.stderr


def test_native_constructor_precondition_rejects_known_default(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "limits.sl").write_text(
        """module limits
export class Bounded[T]:
    pub value: T
    fn new(value: T, limit: int32 = 0):
        requires 0 < limit <= 10
        self.value = value
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from limits import Bounded
fn main() -> None:
    let value = Bounded(42)
""",
        encoding="utf-8",
    )
    checked = invoke(standalone_linker, source, "check", "--format=json", str(source))
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["line"], diagnostic["code"], diagnostic["message"]) == (
        3,
        "E0401",
        "This call breaks the contract of 'new': requires 0 < limit <= 10",
    )


@pytest.mark.e2e
def test_native_override_runs_the_precondition_from_its_generic_abstract_base(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "base.sl").write_text(
        """module base

export abstract class Wallet[T]:
    pub credits: int64 = 10

    pub fn debit(self, amount: int64) -> int64:
        requires 0 < amount, 'debit must be positive'
        requires amount <= self.credits, 'not enough credit'
        pass
"""
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from base import Wallet
import std.system.env as env

class Pocket(Wallet[string]):
    pub override fn debit(self, amount: int64) -> int64:
        self.credits -= amount
        return self.credits

fn debit(wallet: Wallet[string], amount: int64) -> int64:
    return wallet.debit(amount)

fn main():
    let wallet = Pocket()
    for argument in env.args():
        print(debit(wallet, int64(argument)))
"""
    )
    accepted = invoke(standalone_linker, source, "run", "--optimize", str(source), "--", "3")
    assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, "7\n", "")
    rejected = invoke(standalone_linker, source, "run", "--optimize", str(source), "--", "11")
    assert (rejected.returncode, rejected.stdout, rejected.stderr) == (
        134,
        "",
        "contract violated: requires amount <= self.credits: not enough credit\n"
        "  --> base.sl:8:9\n"
        "  caller: main.sl:10:19\n"
        "  blame: caller\n",
    )


@pytest.mark.e2e
def test_native_precondition_specializes_an_abstract_generic_method(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """import std.system.env as env

abstract class Selection:
    pub fn choose[T](self, items: list[T], index: int64) -> T:
        requires 0 <= index < items.len()
        pass

class Picker(Selection):
    pub override fn choose[U](self, items: list[U], index: int64) -> U:
        return items.get(index)

fn invoke_picker(picker: Selection, index: int64):
    print(picker.choose(['first'.upper(), 'second'.upper()], index))
    print(picker.choose([10, 20], index))

fn main():
    let picker = Picker()
    for argument in env.args():
        invoke_picker(picker, int64(argument))
"""
    )
    accepted = invoke(standalone_linker, source, "run", str(source), "--", "1")
    assert (accepted.returncode, accepted.stdout, accepted.stderr) == (0, "SECOND\n20\n", "")
    rejected = invoke(standalone_linker, source, "run", str(source), "--", "2")
    assert (rejected.returncode, rejected.stdout, rejected.stderr) == (
        134,
        "",
        "contract violated: requires 0 <= index < items.len()\n"
        "  --> main.sl:5:9\n"
        "  caller: main.sl:13:18\n"
        "  blame: caller\n",
    )


@pytest.mark.e2e
def test_native_collection_invariant_runs_before_the_last_test(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn main() -> None:
    let count = 0
    for item in [7, 8]:
        invariant count < 2
        print(item)
        count += 1
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert result.returncode != 0
    assert result.stdout == "7\n8\n"
    assert "contract violated: invariant count < 2" in result.stderr
    assert "blame: loop" in result.stderr


@pytest.mark.e2e
def test_native_leaves_lemma_bodies_and_arguments_out_of_executables(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    (tmp_path / "proofs.sl").write_text(
        """export lemma fn identity(value: int32) -> None:
    ensures value == value
    return
""",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from proofs import identity
import proofs

pure fn divide(number: int32) -> int32:
    return 12 // number

fn main() -> None:
    let zero = 0
    identity(divide(zero))
    proofs.identity(divide(zero))
    print(7)
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (0, "7\n", "")


@pytest.mark.e2e
def test_native_junction_field_write_uses_one_rhs_for_all_members(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Counter:
    pub count: int32 = 1

class Box:
    pub inner: Counter = Counter()

fn increment() -> int32:
    print('increment')
    return 2

fn main() -> None:
    let boxes: any[all[Box], Box] = any(all(Box(), Box()), Box())
    print((boxes.inner.count += increment()))
    boxes.inner.count := 9
    print(boxes.inner.count)
    let values: any[all[int32], int32] = any(all(1, 2), 3)
    print(values++)
    print(values)
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", "--optimize", str(source))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "increment\nany(all(3, 3), 3)\nany(all(9, 9), 9)\nany(all(1, 2), 3)\nany(all(2, 3), 4)\n",
        "",
    )


@pytest.mark.e2e
def test_native_junction_snapshot_freezes_only_the_copy(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Counter:
    pub n: int32 = 1

fn main() -> None:
    let active: any[Counter] = any(Counter())
    let saved = (active,)
    active.n := 7
    let (frozen,) = saved
    print(active.n)
    print(frozen.n)
    frozen.n := 9
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert (result.returncode, result.stdout) == (1, "any(7)\nany(1)\n")
    assert "cannot change a frozen object" in result.stderr
