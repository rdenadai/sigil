"""Module visibility for docs/examples/02-intermediate/18-destructuring.sl."""

import json
import sys

import pytest

import src.main as main_module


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


@pytest.mark.parametrize("length", [3, 4])
def test_assigned_imported_constant_updates_destructured_signature(tmp_path, monkeypatch, capsys, length):
    (tmp_path / "state.sl").write_text("export let (size,) = (3,)\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""from state import size
let (_, n) = (size := 4, size)
fn check(values: array[int32, n]) -> int32:
    return 0
fn main() -> int32:
    return check(![{', '.join('1' for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert bool(payload["diagnostics"]) == (length == 3)


@pytest.mark.parametrize("length", [4, 5])
def test_imported_constant_arithmetic_uses_assignment_snapshot(tmp_path, monkeypatch, capsys, length):
    (tmp_path / "state.sl").write_text("export let size = 3\n")
    source = tmp_path / "main.sl"
    source.write_text(f"""from state import size
let (_, n) = (size := 4, size + 1)
fn f(a: array[int32, n]) -> int32:
    return int32(a.len())
fn main() -> int32:
    return f(![{', '.join('1' for _ in range(length))}])
""")
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--check", "--format=json"])
    main_module.main()
    payload = json.loads(capsys.readouterr().out)
    assert bool(payload["diagnostics"]) == (length == 4)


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
    assert any("Array length must be a non-negative compile-time integer" in d["message"] for d in payload["diagnostics"])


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
