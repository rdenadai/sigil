"""Verify diagnostics and static checks in the standalone analyzer."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check


@pytest.mark.parametrize(
    ("expression", "code", "message"),
    [
        ("tiny += (true ? 1 : 128)", "E0380", "Value 128 out of range for int8"),
        ("let value = tiny + match true:\n        _ => -129", "E0380", "Value -129 out of range for int8"),
        ("let value = wide + (true ? 1.0 : float32(2))", "E0300", "between float64 and float32"),
    ],
)
def test_numeric_choice_keeps_operand_range_and_explicit_cast(
    native_check_binary: Path, tmp_path: Path, expression: str, code: str, message: str
) -> None:
    (tmp_path / "main.sl").write_text(
        f"fn main() -> None:\n    let tiny: int8 = 7\n    let wide: float64 = 3.0\n    {expression}\n"
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert any(item["code"] == code and message in item["message"] for item in diagnostics), diagnostics


@pytest.mark.parametrize(
    ("clause", "call"),
    [
        ("0 < x <= limit", "bounded(6)"),
        ("x >= 1 and enabled", "bounded(enabled=false, x=2)"),
        ("not enabled or x % 2 == 0", "bounded(3)"),
        ("x > 0", "bounded(-1)"),
    ],
)
def test_static_preconditions_on_scalar_calls(
    native_check_binary: Path, tmp_path: Path, clause: str, call: str
) -> None:
    (tmp_path / "main.sl").write_text(
        "fn bounded(x: int32, limit: int32 = 5, enabled: bool = true) -> int32:\n"
        f"    requires {clause}\n"
        "    return x\n"
        f"let result = {call}\n"
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["line"], item["code"], item["message"]) for item in diagnostics] == [
        (4, "E0401", f"This call breaks the contract of 'bounded': requires {clause}")
    ]


def test_static_precondition_keeps_the_clause_message(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        r"""fn selected(value: int32) -> int32:
    requires value > 0, 'positive\nplease'
    return value
fn main():
    print(selected(-1))
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"], diagnostic["note"]) == (
        "E0401",
        "This call breaks the contract of 'selected': requires value > 0",
        r"positive\nplease",
    )


def test_static_precondition_preserves_short_circuit_calls(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn guarded(x: int32, enabled: bool) -> int32:
    requires not enabled or x > 0
    return x

fn use_unknown(enabled: bool):
    print(guarded(-1, enabled))

fn main():
    print(guarded(-1, false))
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_requires_checks_pure_reads_and_calls(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Account:
    amounts: list[int32]
    balance: int64

fn has_funds(account: Account, amount: int64) -> bool:
    return account.amounts.len() > 0 and amount <= account.balance

fn withdraw(account: Account, amount: int64) -> int64:
    requires has_funds(account, amount)
    return account.balance - amount

fn main():
    print(withdraw(Account { amounts: [1, 2], balance: 10 }, 4))
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_requires_reports_an_impure_call(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn logs() -> bool:
    print('work')
    return true
fn work():
    requires logs()
    return
fn main():
    work()
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"]) == ("E0390", 5, 14)
    assert diagnostic["message"] == "The `requires` clause of 'work' must be pure but calls 'logs', which prints"
    assert diagnostic["note"] == "'logs' prints at line 2"
    assert diagnostic["help"] == "A contract only reads values, so do this work outside of it"


def test_native_generic_record_invariant_rejects_an_impure_call(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn emits_output() -> bool:
    print('impure')
    return true

record Box[T]:
    items: list[T]
    invariant items.len() < 3 and emits_output()

fn main():
    let box = Box { items: [1] }
    print(box.items)
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"]) == ("E0390", 7, 35)
    assert (
        diagnostic["message"] == "The `invariant` clause of 'Box' must be pure but calls 'emits_output', which prints"
    )
    assert diagnostic["note"] == "'emits_output' prints at line 2"
    assert diagnostic["help"] == "A contract only reads values, so do this work outside of it"


@pytest.mark.parametrize("method", ["pop", "pop_first"])
def test_native_generic_record_invariant_rejects_mutating_a_field(
    native_check_binary: Path, tmp_path: Path, method: str
) -> None:
    (tmp_path / "main.sl").write_text(
        f"""record Box[T]:
    items: list[T]
    invariant items.{method}() is not None

fn main():
    let box = Box {{ items: [1] }}
    print(box.items)
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"], diagnostic["endColumn"]) == (
        "E0391",
        3,
        15,
        20,
    )
    assert diagnostic["message"] == (
        "The `invariant` clause of 'Box' must be pure but changes its parameter '.contract.record'"
    )
    assert diagnostic["note"] == f"The function calls '{method}' on it"
    assert diagnostic["help"] == "A contract only reads values, so do this work outside of it"


@pytest.mark.parametrize(("clause", "column"), [("requires", 14), ("ensures", 13)])
def test_native_function_contract_diagnoses_a_direct_parameter_mutation(
    native_check_binary: Path, tmp_path: Path, clause: str, column: int
) -> None:
    (tmp_path / "main.sl").write_text(
        f"""fn size(items: list[int32]) -> int64:
    {clause} items.pop() is not None
    return items.len()

fn main():
    print(size([1]))
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"], diagnostic["endColumn"]) == (
        "E0391",
        2,
        column,
        column + 5,
    )
    assert diagnostic["message"] == f"The `{clause}` clause of 'size' must be pure but changes its parameter 'items'"
    assert diagnostic["note"] == "The function calls 'pop' on it"


def test_static_precondition_uses_the_imported_contract_source(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "bounds.sl").write_text(
        """module bounds

export fn checked(x: int32) -> int32:
    requires x >= 0
    return x
"""
    )
    (tmp_path / "main.sl").write_text(
        """from bounds import checked
fn main():
    print(checked(-2))
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["file"], item["line"], item["code"], item["message"]) for item in diagnostics] == [
        ("main.sl", 3, "E0401", "This call breaks the contract of 'checked': requires x >= 0")
    ]


@pytest.mark.parametrize(
    ("statement", "kind", "value"),
    [
        ("let y = 1e300", "float32", "1e300"),
        ("let y: float32 = 3.4028236e38", "float32", "3.4028236e38"),
        ("let y: float64 = 1.7976931348623159e308", "float64", "1.7976931348623159e308"),
        ("print(x * 1e300)", "float32", "1e300"),
    ],
)
def test_final_float_literal_width_controls_range_error(
    native_check_binary: Path, tmp_path: Path, statement: str, kind: str, value: str
) -> None:
    (tmp_path / "main.sl").write_text(f"fn main():\n    let x: float32 = 1.0\n    {statement}\n")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["code"], item["message"]) for item in diagnostics] == [
        ("E0380", f"Value {value} out of range for {kind}")
    ]


def test_float_literals_use_their_context_before_range_validation(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let small: float32 = 3.4028235e38
    let wide: float64 = 1.7976931348623157e308
    let maybe: Option[float64] = 1e300
    let either: Union[float64, string] = 1e300
    print(wide * (true ? 1.0 : 1e80))
    print(1e300 * wide)
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_complex_literal_components_fit_float64(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text("fn main():\n    let finite = 1e300i\n    let infinite = 1e400i\n")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["line"], item["code"], item["message"]) for item in diagnostics] == [
        (3, "E0300", "Complex literal component is out of range for float64")
    ]


def test_pipeline_error_is_not_a_user_constructible_record(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text("fn main():\n    let error = PipelineError { code: 'io', message: 'missing' }\n")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"], diagnostic["help"]) == (
        "E0300",
        "A program cannot build a PipelineError",
        "Declare a record with a `message`, and return it as an Error",
    )


def test_map_iterators_expose_key_and_value_as_entry(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn get_key[K, V](entry: Entry[K, V]) -> K:
    return entry.key

fn values() -> Iterator[Entry[string, int64]]:
    yield from {'a': int64(42)}

fn main() -> Result[None, PipelineError]:
    let table: map[string, int64] = {'a': 42}
    for entry in iter(table):
        let (key, value) = entry
        let pair: tuple[string, int64] = entry
        let copied: Entry[string, int64] = pair
        let text: string = copied.key.upper()
        let number: int64 = copied.value
        print(get_key(entry))
    for entry in values():
        print(entry.value)
    return Ok(None)
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_entry_fields_are_read_only(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn inspect(entry: Entry[string, int32]):
    entry.key := 'other'
    print(entry.missing)
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["line"], item["code"], item["message"]) for item in diagnostics] == [
        (2, "E0365", "Invalid assignment target"),
        (3, "E0362", "Unknown Entry member 'missing'"),
    ]


def test_constructor_dispatch_does_not_expose_uninitialized_subclass_fields(
    native_check_binary: Path, tmp_path: Path
) -> None:
    (tmp_path / "bases.sl").write_text(
        """module bases
export class Base:
    fn new():
        let _ = self.read()
    pub fn read(self) -> int32:
        return 0
"""
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from bases import Base
class Child(Base):
    value: int32
    fn new(value: int32):
        super()
        self.value = value
    pub override fn read(self) -> int32:
        return self.value
fn main():
    let child = Child(42)
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["stage"], diagnostic["file"], diagnostic["line"]) == ("analyzer", "main.sl", 5)
    assert (diagnostic["code"], diagnostic["column"]) == ("E0367", 9)
    assert diagnostic["note"] == "The use of `self` is on line 8"


@pytest.mark.parametrize(
    ("condition", "column", "code", "message"),
    [
        ("0 < narrow < 128", 24, "E0380", "Value 128 out of range for int8"),
        ("narrow < 1 < wide", 22, "E0300", "Cannot compare int8 with int64"),
    ],
)
def test_numeric_chain_literals_keep_one_type(
    native_check_binary: Path, tmp_path: Path, condition: str, column: int, code: str, message: str
) -> None:
    (tmp_path / "main.sl").write_text(
        "fn main():\n    let narrow: int8 = 1\n    let wide: int64 = 3\n" + f"    print({condition})\n"
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["line"], diagnostic["column"], diagnostic["code"], diagnostic["message"]) == (
        4,
        column,
        code,
        message,
    )


def test_spreading_a_map_requires_explicit_entries_or_keys(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text("fn main():\n    let values = {'a': 1}\n    print([...values])\n")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"], diagnostic["help"]) == (
        "E0300",
        "List spread requires a list source",
        "Spread `iter(values)` for its entries, or `values.keys()`",
    )


def test_complex_constructor_contextualizes_components(native_check_binary: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn main():
    let real = complex(real=3)
    let imag = complex(imag=4)
    let positional = complex(3)
    let both = complex(imag=1e300 * 10.0, real=1e300)
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []

    source.write_text("fn main():\n    let invalid = complex(2i)\n")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"]) == ("E0300", "Cannot use complex as a complex component")


@pytest.mark.parametrize(
    ("declaration", "probe", "code"),
    [
        (
            "class Lookup:\n    pub fn contains(self, value: int32) -> bool:\n"
            "        let _ = input()\n        return false\n",
            "fn main():\n    print(1 in Lookup())\n",
            "E0300",
        ),
        (
            "let calls: int32 = 0\nclass Lookup[T]:\n    pub fn contains(self, value: T) -> bool:\n"
            "        calls += 1\n        return true\n",
            "pure fn probe() -> bool:\n    return 1 in Lookup[int32]()\n",
            "E0390",
        ),
    ],
)
def test_class_membership_checks_effects(
    native_check_binary: Path, tmp_path: Path, declaration: str, probe: str, code: str
) -> None:
    (tmp_path / "main.sl").write_text(declaration + probe)
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == code
    assert "contains" in (diagnostic["message"] + (diagnostic["note"] or ""))


def test_native_inherited_precondition_rejects_a_literal_call(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Wallet:
    pub fn debit(self, amount: int64) -> int64:
        requires 0 < amount, 'debit must be positive'
        return amount

class Pocket(Wallet):
    pub override fn debit(self, amount: int64) -> int64:
        return amount - 1

fn main():
    print(Pocket().debit(0))
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"], diagnostic["note"]) == (
        "E0401",
        "This call breaks the contract of 'debit': requires 0 < amount",
        "debit must be positive",
    )


def test_native_override_cannot_add_a_precondition(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Wallet:
    pub fn debit(self, amount: int64) -> int64:
        return amount

class Pocket(Wallet):
    pub override fn debit(self, amount: int64) -> int64:
        requires amount > 0
        return amount - 1
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["message"]) == (
        "E0400",
        7,
        "An override cannot add a `requires`: code that calls 'debit' through a base does not know it",
    )


def test_native_combining_bases_checks_precondition_compatibility(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class First:
    pub fn debit(self, amount: int64) -> int64:
        requires amount > 0
        return amount

class Second:
    pub fn debit(self, amount: int64) -> int64:
        return amount

class Both(First, Second):
    pub override fn debit(self, amount: int64) -> int64:
        return amount
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"]) == (
        "E0400",
        "The bases 'First' and 'Second' of 'Both' require different things for 'debit'",
    )


def test_native_pure_methods_can_read_borrowed_fields(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Shelf:
    items: list[string]

    fn new(items: list[string]):
        self.items = items

    pub pure fn first(self) -> string:
        return self.items.get(0)

    pub pure fn label(self) -> string:
        return `Book: {self.first()}`

fn main():
    print(Shelf(['Patterns']).label())
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_pure_methods_reject_changing_a_borrowed_receiver(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Counter:
    pub value: int32 = 0

    pub pure fn increase(self):
        self.value += 1

fn main():
    Counter().increase()
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (
        diagnostic["code"],
        diagnostic["line"],
        diagnostic["column"],
        diagnostic["message"],
        diagnostic["note"],
    ) == (
        "E0391",
        5,
        20,
        "'increase' is declared pure but changes `self`",
        "The function assigns the field 'value'",
    )


@pytest.mark.parametrize(
    ("import_line", "expression"),
    [
        ("import std.formats.regex as regex", "regex.compile(pattern=r'a(b')"),
        ("from std.formats.regex import compile as prepare", "prepare('a(b')"),
    ],
)
def test_native_reports_invalid_literal_regex_at_compile_time(
    native_check_binary: Path, tmp_path: Path, import_line: str, expression: str
) -> None:
    (tmp_path / "main.sl").write_text(f"{import_line}\nlet found = {expression}\n", encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["message"]) == (
        "E0399",
        2,
        "Wrong pattern at position 1: expected a ')' for this '('",
    )


def test_native_regex_still_checks_dynamic_patterns_when_called(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.formats.regex as regex
fn main():
    let dynamic = 'a(b'
    let first = regex.compile(dynamic)
    let second = regex.parse('a(b')
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_pure_functions_can_match_a_fieldless_enum(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Unit:
    Hour
    Minute
    Second

pure fn seconds(unit: Unit) -> int64:
    return match unit:
        Unit.Hour => 3600
        Unit.Minute => 60
        _ => 1
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_signed_integer_operands_use_the_type_of_the_left_literal(
    native_check_binary: Path, tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("const VALUE: int64 = -9223372036854775807 - 1\n", encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []

    source.write_text("const VALUE: int64 = 1 + -9223372036854775807\n", encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    errors = json.loads(checked.stdout)["diagnostics"]
    assert [(error["code"], error["message"]) for error in errors] == [
        ("E0380", "Value -9223372036854775807 out of range for int32")
    ]


@pytest.mark.parametrize(
    ("storage", "allowed"),
    [
        ("let values: list[int32] = []", True),
        ("let values = input", False),
    ],
)
def test_native_purity_tracks_fresh_lists_across_helper_calls(
    native_check_binary: Path, tmp_path: Path, storage: str, allowed: bool
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        "fn add_one(output: list[int32]):\n"
        "    output.append(1)\n"
        "pure fn tally(input: list[int32]) -> int64:\n"
        f"    {storage}\n"
        "    add_one(output=values)\n"
        "    return values.len() + input.len()\n",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert (not diagnostics) is allowed, diagnostics


@pytest.mark.parametrize(("result", "allowed"), [("[]", True), ("borrowed", False)])
def test_native_purity_checks_each_path_that_returns_a_list(
    native_check_binary: Path, tmp_path: Path, result: str, allowed: bool
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        "import std.formats.encoding as encoding\n"
        "pure fn decoded(text: string, borrowed: list[byte]) -> list[byte]:\n"
        "    return match encoding.from_hex(text):\n"
        "        Ok(data) => data\n"
        f"        Err(_) => {result}\n"
        "pure fn append_zero(text: string, borrowed: list[byte]) -> list[byte]:\n"
        "    let data = decoded(text, borrowed)\n"
        "    data.append(byte(0))\n"
        "    return data\n",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert (not diagnostics) is allowed, diagnostics


def test_native_rejects_an_impure_method_taken_from_another_base(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Loud:
    pub fn size(self) -> int32:
        print('called')
        return 2

class Quiet:
    pub pure fn size(self) -> int32:
        return 2

class Combined(Loud, Quiet):
    pub name: string = 'combined'

fn measure(value: Quiet) -> int32:
    ensures result == value.size()
    return 2

fn main() -> None:
    print(measure(Combined()))
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"]


def test_native_purity_handles_nominal_scalar_storage(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Word = string where value.len() != 0

pure fn count_a(word: Word) -> int64:
    let count: int64 = 0
    let text: string = word
    for letter in text:
        if letter == c'a':
            count += 1
    return count
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_purity_allows_copying_elements_with_list_spread(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """pure fn grow(input: list[int32]) -> int64:
    let items = [...input, 2]
    items.append(3)
    return items.len()
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_purity_can_check_a_variadic_tuple_refinement(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        "type Series = tuple[int32, ...] where 2 <= len(value) <= 3\n",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_rejects_the_text_of_a_call_that_returns_none(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn nothing() -> None:
    return

fn main():
    let g = lambda => nothing()
    let value = g()
    print(value)
    print(None)
    print(g())
    print(nothing())
    print(`{g()}`)
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert checked.returncode == 0, checked.stderr
    found = [(item["code"], item["line"], item["note"]) for item in json.loads(checked.stdout)["diagnostics"]]
    note = "A call that returns None gives no value"
    assert found == [("E0307", 9, note), ("E0307", 10, note), ("E0300", 11, note)]
