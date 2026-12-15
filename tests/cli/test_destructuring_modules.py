"""Module visibility for docs/examples/02-intermediate/18-destructuring.sl."""

import json
import sys

import pytest

import src.main as main_module


def assert_array_argument_diagnostics(diagnostics, actual, expected):
    if actual == expected:
        assert diagnostics == []
    else:
        assert len(diagnostics) == 1
        assert diagnostics[0]["code"] == "E0307"
        assert f"expects array[int32, {expected}], got array[int32, {actual}]" in diagnostics[0]["message"]


@pytest.mark.parametrize("import_line", ["from state import private", "import state"])
def test_private_destructured_binding_is_not_importable(tmp_path, monkeypatch, capsys, import_line):
    (tmp_path / "state.sl").write_text("let (private, public) = (1, 2)\nexport public\n")
    source = tmp_path / "main.sl"
    use = "print(state.private)" if import_line == "import state" else "return None"
    source.write_text(f"{import_line}\nfn main() -> None:\n    {use}\n")
    build = tmp_path / "build"
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json", "--build-dir", str(build)])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["diagnostics"]
    expected = (
        "Unknown member 'private' on module 'state'"
        if import_line == "import state"
        else "Unknown symbol 'private' in module 'state'"
    )
    assert any(expected in item["message"] for item in payload["diagnostics"])
    assert not build.exists()


def test_none_call_binding_reports_json_diagnostic_without_build(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("fn nothing() -> None:\n    return None\nfn main() -> None:\n    let (value) = nothing()\n")
    build = tmp_path / "build"
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json", "--build-dir", str(build)])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert any("Destructuring None" in item["message"] for item in payload["diagnostics"])
    assert not build.exists()


@pytest.mark.parametrize("alias", ["Box", "Crate"])
def test_imported_class_tuple_rest_match(tmp_path, monkeypatch, capsys, alias):
    (tmp_path / "state.sl").write_text("export class Box:\n    pub value: int32 = 4\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""from state import Box as {alias}
fn main() -> int32:
    return match ({alias}(), 1):
        ({alias} {{ value }}, ...rest) => value
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_imported_class_match_rejects_private_field(tmp_path, monkeypatch, capsys):
    (tmp_path / "state.sl").write_text("export class Account:\n    balance: int32 = 4\n")
    source = tmp_path / "main.sl"
    source.write_text("""from state import Account
fn main() -> int32:
    return match (Account(), 0):
        (Account { balance }, ..._) => balance
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert any("private attribute" in item["message"] for item in json.loads(capsys.readouterr().out)["diagnostics"])


@pytest.mark.parametrize("expression", ["counter?.bump()", "value ?? 42"])
def test_module_optional_expression_is_supported(tmp_path, monkeypatch, capsys, expression):
    source = tmp_path / "main.sl"
    source.write_text(f"""class Counter:
    pub fn bump(self) -> None:
        return None
let counter: Option[Counter] = None
let value: Option[int32] = None
{expression}
fn main() -> None:
    return None
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_exported_tuple_constant_is_usable_in_imported_signature(tmp_path, monkeypatch, capsys):
    (tmp_path / "state.sl").write_text("export let (size,) = (3,)\n")
    source = tmp_path / "main.sl"
    source.write_text("from state import size\nfn length(values: array[int32, size]) -> int32:\n    return 3\n")
    build = tmp_path / "build"
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json", "--build-dir", str(build)])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["diagnostics"] == []
    assert not build.exists()


@pytest.mark.parametrize("import_line,target", [("from state import first", "first"), ("import state", "state.first")])
def test_imported_destructured_const_cannot_be_reassigned(tmp_path, monkeypatch, capsys, import_line, target):
    (tmp_path / "state.sl").write_text("export const (first, second) = (1, 2)\n")
    source = tmp_path / "main.sl"
    source.write_text(f"{import_line}\nfn main() -> None:\n    {target} := 3\n")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert any(
        "constant" in item["message"].lower() or "immutable" in item["message"].lower()
        for item in payload["diagnostics"]
    )


def test_reexported_destructured_const_cannot_be_reassigned(tmp_path, monkeypatch, capsys):
    (tmp_path / "state.sl").write_text("export const (first, _) = (1, 2)\n")
    (tmp_path / "facade.sl").write_text("from state import first\nexport first\n")
    source = tmp_path / "main.sl"
    source.write_text("from facade import first\nfn main() -> None:\n    first := 3\n")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert any(
        "constant" in item["message"].lower() or "immutable" in item["message"].lower()
        for item in payload["diagnostics"]
    )


def test_destructuring_assignment_rejects_aliases_of_same_binding(tmp_path, monkeypatch, capsys):
    (tmp_path / "state.sl").write_text("export let value = 1\n")
    source = tmp_path / "main.sl"
    source.write_text("from state import value as a, value as b\nfn main() -> None:\n    (a, b) := (2, 3)\n")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert any("same binding twice" in item["message"] for item in payload["diagnostics"])


@pytest.mark.parametrize(
    "import_line,target", [("from state import Tail", "Tail"), ("from state import Tail as Rest", "Rest")]
)
def test_record_rest_accepts_imported_destination_type(tmp_path, monkeypatch, capsys, import_line, target):
    (tmp_path / "state.sl").write_text("export record Tail:\n    count: int32\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""{import_line}
record Source:
    label: string
    count: int32
fn main() -> None:
    let Source {{ label, ...rest: {target} }} = Source {{ label: 'hi', count: 42 }}
    print(rest.count)
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert json.loads(capsys.readouterr().out)["diagnostics"] == []


def test_record_spread_rejects_unrelated_same_named_imports(tmp_path, monkeypatch, capsys):
    for name in ("first", "second"):
        (tmp_path / f"{name}.sl").write_text("export record Box:\n    value: int32\n")
    source = tmp_path / "main.sl"
    source.write_text("""from first import Box as First
from second import Box as Second
fn main() -> None:
    let value = Second { value: 1 }
    let result = First { ...value }
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert any("same nominal record type" in item["message"] for item in payload["diagnostics"])


def test_class_pattern_respects_imported_field_visibility(tmp_path, monkeypatch, capsys):
    (tmp_path / "state.sl").write_text("export class Account:\n    balance: int32 = 7\n")
    source = tmp_path / "main.sl"
    source.write_text("from state import Account\nfn main() -> None:\n    let Account { balance } = Account()\n")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert any("private attribute 'balance'" in item["message"] for item in payload["diagnostics"])


def test_safe_access_respects_imported_field_visibility(tmp_path, monkeypatch, capsys):
    (tmp_path / "state.sl").write_text("export class Account:\n    balance: int32 = 7\n")
    source = tmp_path / "main.sl"
    source.write_text("""from state import Account
fn main() -> None:
    let account: Option[Account] = Account()
    let result = account?.balance
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert any("private attribute 'balance'" in item["message"] for item in payload["diagnostics"])


def test_safe_access_respects_imported_method_visibility(tmp_path, monkeypatch, capsys):
    (tmp_path / "state.sl").write_text("""export class Account:
    fn secret(self) -> int32:
        return 7
""")
    source = tmp_path / "main.sl"
    source.write_text("""from state import Account
fn main() -> None:
    let account: Option[Account] = Account()
    let result = account?.secret()
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert any("private method 'secret'" in item["message"] for item in payload["diagnostics"])


def test_class_pattern_rejects_unrelated_same_named_import(tmp_path, monkeypatch, capsys):
    for name in ("first", "second"):
        (tmp_path / f"{name}.sl").write_text("export class Box:\n    pub value: int32 = 7\n")
    source = tmp_path / "main.sl"
    source.write_text("""from first import Box as First
from second import Box as Second
fn main() -> None:
    let First { value } = Second()
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert any("Class pattern does not match subject" in item["message"] for item in payload["diagnostics"])


@pytest.mark.parametrize("length", [3, 4])
def test_assigned_imported_constant_updates_destructured_signature(tmp_path, monkeypatch, capsys, length):
    (tmp_path / "state.sl").write_text("export let (size,) = (3,)\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""from state import size
let (_, n) = (size := 4, size)
fn check(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return check(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert_array_argument_diagnostics(payload["diagnostics"], length, 4)


@pytest.mark.parametrize("length", [3, 4])
def test_destructured_import_aliases_share_signature_value(tmp_path, monkeypatch, capsys, length):
    (tmp_path / "state.sl").write_text("export let value = 3\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""from state import value as a, value as b
(a,) := (4,)
let (n,) = (b,)
fn check(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return check(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert_array_argument_diagnostics(json.loads(capsys.readouterr().out)["diagnostics"], length, 4)


@pytest.mark.parametrize("length", [3, 4])
def test_scalar_import_alias_write_updates_destructured_signature(tmp_path, monkeypatch, capsys, length):
    (tmp_path / "state.sl").write_text("export let value = 3\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""from state import value as a, value as b
let (_, n) = (a := 4, b)
fn check(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return check(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert_array_argument_diagnostics(json.loads(capsys.readouterr().out)["diagnostics"], length, 4)


@pytest.mark.parametrize("length", [3, 4])
def test_direct_import_alias_signature_uses_snapshot(tmp_path, monkeypatch, capsys, length):
    (tmp_path / "state.sl").write_text("export let value = 3\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""from state import value as a, value as b
(a,) := (4,)
fn check(values: array[int32, b]) -> int32:
    return 0
fn main() -> int32:
    return check(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert_array_argument_diagnostics(json.loads(capsys.readouterr().out)["diagnostics"], length, 4)


@pytest.mark.parametrize("length", [3, 4])
def test_module_optional_postfix_updates_signature(tmp_path, monkeypatch, capsys, length):
    source = tmp_path / "main.sl"
    source.write_text(f"""let size = 3
let opt: Option[int32] = None
(opt := size++) ?? 0
let (n,) = (size,)
fn check(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return check(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert_array_argument_diagnostics(json.loads(capsys.readouterr().out)["diagnostics"], length, 4)


@pytest.mark.parametrize("statement", ["print(size++)", "true ? size++ : 0"])
@pytest.mark.parametrize("length", [3, 4])
def test_module_expression_updates_destructured_signature(tmp_path, monkeypatch, capsys, statement, length):
    source = tmp_path / "main.sl"
    source.write_text(f"""let size = 3
{statement}
let (n,) = (size,)
fn check(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return check(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert_array_argument_diagnostics(json.loads(capsys.readouterr().out)["diagnostics"], length, 4)


def test_optional_fallback_preserving_imported_constant(tmp_path, monkeypatch, capsys):
    (tmp_path / "state.sl").write_text("export let value = 3\n")
    source = tmp_path / "main.sl"
    source.write_text("""from state import value as a, value as b
let opt: Option[int32] = None
opt ?? (a := 3)
let (n,) = (b,)
fn check(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return check(![1, 1, 1])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


@pytest.mark.parametrize("length", [3, 4])
def test_uncalled_postfix_function_does_not_change_export(tmp_path, monkeypatch, capsys, length):
    (tmp_path / "state.sl").write_text("export let (size,) = (3,)\nfn bump() -> int32:\n    return size++\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""from state import size
fn check(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return check(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert_array_argument_diagnostics(json.loads(capsys.readouterr().out)["diagnostics"], length, 3)


@pytest.mark.parametrize("length", [3, 4])
def test_module_postfix_updates_import_alias_signature(tmp_path, monkeypatch, capsys, length):
    (tmp_path / "state.sl").write_text("export let value = 3\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""from state import value as a, value as b
a++
fn check(values: array[int32, b]) -> int32:
    return 0
fn main() -> int32:
    return check(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert_array_argument_diagnostics(json.loads(capsys.readouterr().out)["diagnostics"], length, 4)


@pytest.mark.parametrize("length", [3, 4])
def test_standalone_assignment_postfix_updates_signature(tmp_path, monkeypatch, capsys, length):
    source = tmp_path / "main.sl"
    source.write_text(f"""let size = 3
let sink = 0
sink := size++
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert_array_argument_diagnostics(json.loads(capsys.readouterr().out)["diagnostics"], length, 4)


def test_destructured_postfix_result_retains_previous_value(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let size = 3
let (old,) = (size++,)
fn read(values: array[int32, old]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_assignment_postfix_result_is_known_in_signature(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let size = 3
let sink = 0
sink := size++
fn read(values: array[int32, sink]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_short_circuit_postfix_preserves_module_signature(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let size = 3
let unused = false and size++ == 3
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_module_expression_short_circuit_updates_signature(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let size = 3
true and size++ == 3
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3, 4])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [item["message"] for item in diagnostics] == [
        "Top-level LogicalExpression is not supported during module initialization"
    ]


def test_junction_call_rhs_updates_module_signature(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""fn choose(value: int32) -> any[bool, bool]:
    return any(true, false)
let size = 3
let unused = false and choose(size++)
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3, 4])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_junction_ternary_rhs_updates_destructured_signature(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let size = 3
let unused = false and (size++ == 3 ? any(true, false) : any(false, true))
let (n,) = (size,)
fn read(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3, 4])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_match_guard_constant_updates_destructured_signature(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let size: int32 = 0
let result = match (1, 2):
    (head, ...tail) if (size := 1) == 0 => 0
    _ => 0
let (n,) = (size,)
fn read(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return read(![42])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_scalar_call_with_junction_argument_short_circuits_module_signature(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""fn scalar(value: any[bool, bool], n: int32) -> bool:
    return true
let size = 3
let unused = false and scalar(any(true, false), size++)
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_junction_binding_rhs_updates_module_signature(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let choices = any(true, false)
let size = 3
let unused = false and (choices and size++ == 3)
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3, 4])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


@pytest.mark.parametrize(
    "setup",
    [
        """fn scalar(n: int32) -> bool:
    return n == 3
let size = 3
let unused = false and scalar(any(size++, 0))
""",
        """fn scalar(n: int32) -> bool:
    return n == 3
let size = 3
let unused = false and scalar(n=any(size++, 0))
""",
        """fn scalar(n: int32) -> bool:
    return n == 3
let size = 3
let unused = false and scalar(...(any(size++, 0),))
""",
        """fn scalar(n: int32, m: int32) -> bool:
    return n == m
let size = 3
let args = (any(1, 0),)
let unused = false and scalar(...args, size++)
""",
        """fn args() -> tuple[any[int32, int32]]:
    return (any(1, 0),)
fn scalar(n: int32, m: int32) -> bool:
    return n == m
let size = 3
let unused = false and scalar(...args(), size++)
""",
        """let choices = any(true, false)
let alias = choices
let size = 3
let unused = false and (alias and size++ == 3)
""",
    ],
)
def test_junction_result_updates_module_signature(tmp_path, monkeypatch, capsys, setup):
    source = tmp_path / "main.sl"
    source.write_text(
        setup
        + """fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3, 4])
"""
    )
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_unknown_call_result_does_not_publish_short_circuit_facts(tmp_path, monkeypatch, capsys):
    (tmp_path / "helpers.sl").write_text("""fn choose(n: int32) -> any[bool, bool]:
    return any(true, false)
export choose
""")
    source = tmp_path / "main.sl"
    source.write_text("""from helpers import choose
let size = 3
let unused = false and choose(size++)
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3, 4])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    assert not diagnostics


def test_imported_scalar_call_preserves_short_circuit_fact(tmp_path, monkeypatch, capsys):
    (tmp_path / "helpers.sl").write_text("""fn choose(n: int32) -> bool:
    return true
export choose
""")
    source = tmp_path / "main.sl"
    source.write_text("""from helpers import choose
let size = 3
let unused = false and choose(size++)
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    diagnostics = json.loads(capsys.readouterr().out)["diagnostics"]
    assert not diagnostics


def test_imported_scalar_call_distributes_junction_before_short_circuit(tmp_path, monkeypatch, capsys):
    (tmp_path / "helpers.sl").write_text("""fn choose(n: int32) -> bool:
    return true
export choose
""")
    source = tmp_path / "main.sl"
    source.write_text("""from helpers import choose
let size = 3
let unused = false and choose(any(size++, 0))
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3, 4])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_method_junction_result_updates_short_circuit_fact(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""class Box:
    pub fn choose(self, value: int32) -> any[bool, bool]:
        return any(true, false)
let box = Box()
let size = 3
let unused = false and box.choose(size++)
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3, 4])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


@pytest.mark.parametrize(
    ("return_type", "return_value", "elements"),
    [("any[bool, bool]", "any(true, false)", "1, 2, 3, 4"), ("bool", "true", "1, 2, 3")],
)
def test_aliased_method_result_updates_short_circuit_fact(
    tmp_path, monkeypatch, capsys, return_type, return_value, elements
):
    source = tmp_path / "main.sl"
    source.write_text(f"""class Box:
    pub fn choose(self, value: int32) -> {return_type}:
        return {return_value}
let box = Box()
let first = box
let alias = first
let size = 3
let unused = false and alias.choose(size++)
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![{elements}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_method_scalar_result_preserves_short_circuit_fact(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""class Box:
    pub fn choose(self, value: int32) -> bool:
        return true
let box = Box()
let size = 3
let unused = false and box.choose(size++)
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_method_scalar_result_distributes_junction_before_short_circuit(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""class Box:
    pub fn choose(self, value: int32) -> bool:
        return true
let box = Box()
let size = 3
let unused = false and box.choose(any(size++, 0))
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2, 3, 4])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_signature_uses_arithmetic_operands_before_mutation(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let source = 1
const (size,) = (source + source++,)
fn read(values: array[int32, size]) -> int32:
    return 0
fn main() -> int32:
    return read(![1, 2])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert not json.loads(capsys.readouterr().out)["diagnostics"]


def test_later_write_does_not_resolve_earlier_unknown_signature(tmp_path, monkeypatch, capsys):
    source = tmp_path / "main.sl"
    source.write_text("""let size = 3
fn get_flag() -> bool:
    return true
let flag = get_flag()
let ignored = flag ? size++ : 0
fn accept(values: array[int32, size]) -> int32:
    return 0
(size,) := (5,)
fn main() -> int32:
    return accept(![1, 1, 1, 1, 1])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert any(
        "Array length must be a non-negative compile-time integer" in item["message"]
        for item in json.loads(capsys.readouterr().out)["diagnostics"]
    )


@pytest.mark.parametrize("length", [3, 4])
def test_module_coalesce_effect_updates_destructured_signature(tmp_path, monkeypatch, capsys, length):
    source = tmp_path / "main.sl"
    source.write_text(f"""let size = 3
let opt: Option[int32] = None
(opt := (size := 4)) ?? 0
let (n,) = (size,)
fn check(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return check(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    assert_array_argument_diagnostics(json.loads(capsys.readouterr().out)["diagnostics"], length, 4)


@pytest.mark.parametrize("length", [4, 5])
def test_imported_constant_arithmetic_uses_assignment_snapshot(tmp_path, monkeypatch, capsys, length):
    (tmp_path / "state.sl").write_text("export let size = 3\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""from state import size
let (_, n) = (size := 4, size + 1)
fn f(a: array[int32, n]) -> int32:
    return int32(a.len())
fn main() -> int32:
    return f(![{", ".join("1" for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert_array_argument_diagnostics(payload["diagnostics"], length, 5)


def test_unknown_ternary_assignment_invalidates_imported_constant(tmp_path, monkeypatch, capsys):
    (tmp_path / "state.sl").write_text("export let size = 3\nexport let condition = true\n")
    source = tmp_path / "main.sl"
    source.write_text("""from state import size, condition
let (_, n) = (condition ? (size := 4) : (size := 5), size)
fn f(a: array[int32, n]) -> int32:
    return int32(a.len())
fn main() -> int32:
    return f(![1, 2, 3])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert any(
        "Array length must be a non-negative compile-time integer" in d["message"] for d in payload["diagnostics"]
    )


@pytest.mark.parametrize(("digits", "valid"), [("0" * 4400 + "1", True), ("9" * 4401, False)])
def test_large_tuple_integer_has_json_diagnostics(tmp_path, monkeypatch, capsys, digits, valid):
    source = tmp_path / "main.sl"
    source.write_text(f"fn values() -> tuple[int32, int32]:\n    return ({digits}, 0)\n")
    build = tmp_path / "build"
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json", "--build-dir", str(build)])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == "sigilc.diagnostics/1"
    assert bool(payload["diagnostics"]) is not valid
    if not valid:
        assert any("Integer literal is out of range" in item["message"] for item in payload["diagnostics"])
    assert not build.exists()
