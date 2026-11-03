from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import src.main as main_module


def check_program(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], source: Path, build_dir: Path
) -> dict[str, object]:
    monkeypatch.setattr(
        sys,
        "argv",
        ["sigilc", str(source), "--check", "--format=json", "--build-dir", str(build_dir)],
    )
    assert main_module.main() == 0
    return json.loads(capsys.readouterr().out)


def test_check_resolves_local_exported_function(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_text(
        "module math\nexport fn double(value: int32) -> int32:\n    return value * 2\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "import math\nfn main() -> None:\n    print(math.double(3))\n",
        encoding="utf-8",
    )
    build_dir = tmp_path / "build"

    payload = check_program(monkeypatch, capsys, source, build_dir)

    assert payload["diagnostics"] == []
    assert not build_dir.exists()


def test_check_locates_recursive_method_specialization_in_imported_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "box.sl").write_text(
        "export class Box:\n"
        "    pub fn grow[T](self, value: T) -> int32:\n"
        "        return self.grow[list[T]]([value])\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text("from box import Box\nfn main() -> None:\n    print(Box().grow[int32](1))\n", encoding="utf-8")
    build_dir = tmp_path / "build"

    payload = check_program(monkeypatch, capsys, source, build_dir)

    diagnostic = next(item for item in payload["diagnostics"] if "recursively expands" in item["message"])
    assert (diagnostic["file"], diagnostic["line"], diagnostic["column"]) == ("box.sl", 3, 20)
    assert not build_dir.exists()


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("state.VALUE := 7", "Cannot assign to constant module member 'VALUE'"),
        ("state.VALUE++", "Postfix increment requires mutable target"),
    ],
)
def test_check_rejects_mutating_imported_constant(
    statement: str,
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "state.sl").write_text("export const VALUE: int32 = 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text(f"import state\nfn main() -> None:\n    {statement}\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(message in item["message"] for item in payload["diagnostics"]), payload


def test_check_rejects_unsupported_top_level_control_flow_in_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "state.sl").write_text("let value: int32 = 0\nif true:\n    value := 7\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("import state\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(
        "Top-level ConditionalStatement is not supported during module initialization" in item["message"]
        for item in payload["diagnostics"]
    )


def test_check_reports_missing_module_at_import_site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("import missing\nfn main() -> None:\n    pass\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    diagnostic = payload["diagnostics"][0]
    assert diagnostic["file"] == "main.sl"
    assert diagnostic["line"] == 1
    assert "module 'missing' not found" in diagnostic["message"]


def test_check_rejects_importing_private_module_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_text("fn hidden() -> int32:\n    return 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("from math import hidden\nfn main() -> None:\n    pass\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("Unknown symbol 'hidden'" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_calling_private_method_on_imported_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "library.sl").write_text(
        "export class Box:\n    fn secret() -> int32:\n        return 42\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "from library import Box\nfn main() -> None:\n    let box = Box()\n    print(box.secret())\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("private method 'secret'" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_super_call_to_imported_private_method(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "base.sl").write_text(
        "export class Base:\n    fn secret() -> int32:\n        return 42\n",
        encoding="utf-8",
    )
    (tmp_path / "child.sl").write_text(
        "from base import Base\n"
        "export class Child(Base):\n"
        "    pub fn reveal() -> int32:\n        return super.secret()\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text("from child import Child\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("private method 'secret'" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_concrete_class_missing_transitive_imported_abstract_method(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "base.sl").write_text(
        "export abstract class Base:\n    pub fn run() -> int32:\n        pass\n",
        encoding="utf-8",
    )
    (tmp_path / "middle.sl").write_text(
        "from base import Base\nexport abstract class Middle(Base):\n    marker: int32 = 0\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "from middle import Middle\nclass Leaf(Middle):\n    value: int32 = 1\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(
        "does not implement abstract method 'run'" in diagnostic["message"] for diagnostic in payload["diagnostics"]
    )


def test_check_rejects_reading_private_attribute_on_imported_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "library.sl").write_text(
        "export class Box:\n    value: int32 = 42\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "from library import Box\nfn main() -> None:\n    let box = Box()\n    print(box.value)\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("private attribute 'value'" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_conflicting_import_aliases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "first.sl").write_text("export const value: int32 = 1\n", encoding="utf-8")
    (tmp_path / "second.sl").write_text("export const value: int32 = 2\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text(
        "from first import value as shared\nfrom second import value as shared\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("conflicts with an existing name" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_repeating_the_same_import_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "values.sl").write_text("export const value: int32 = 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text(
        "from values import value as shared\nfrom values import value as shared\n"
        "fn main() -> None:\n    print(shared)\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("conflicts with an existing name" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_rejects_dotted_import_root_colliding_with_from_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    package = tmp_path / "app"
    package.mkdir()
    (package / "math.sl").write_text("export const value: int32 = 42\n", encoding="utf-8")
    (tmp_path / "other.sl").write_text("export fn run() -> int32:\n    return 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text(
        "from other import run as app\nimport app.math\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(
        "Import 'app' conflicts with an existing name" in diagnostic["message"] for diagnostic in payload["diagnostics"]
    )


def test_check_rejects_repeating_module_alias(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    (tmp_path / "math.sl").write_text("export const value: int32 = 42\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("import math as m\nimport math as m\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any(
        "Import 'm' conflicts with an existing name" in diagnostic["message"] for diagnostic in payload["diagnostics"]
    )


def test_check_rejects_imported_record_with_unhashable_map_key_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "records.sl").write_text(
        "export record Key:\n    values: list[int32] = []\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text(
        "from records import Key\nlet values: map[Key, int32] = {}\n",
        encoding="utf-8",
    )

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert any("not hashable" in diagnostic["message"] for diagnostic in payload["diagnostics"])


def test_check_attributes_imported_syntax_errors_to_the_module_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_text("export fn broken( -> int32:\n    return 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("import math\nfn main() -> None:\n    pass\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert payload["diagnostics"]
    assert payload["diagnostics"][0]["file"] == "math.sl"
    assert payload["diagnostics"][0]["stage"] == "parser"


def test_compile_reports_imported_syntax_errors_without_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_text("export fn broken( -> int32:\n    return 1\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("import math\nfn main() -> None:\n    return None\n", encoding="utf-8")
    build_dir = tmp_path / "build"
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--build-dir", str(build_dir)])

    assert main_module.main() == 1

    captured = capsys.readouterr()
    assert "ParserError" in captured.err
    assert "Traceback" not in captured.err


def test_check_reports_imported_file_encoding_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_bytes(b"\xff\xfe")
    source = tmp_path / "main.sl"
    source.write_text("import math\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    assert payload["diagnostics"][0]["file"] == "math.sl"
    assert "cannot read module" in payload["diagnostics"][0]["message"]


def test_check_attributes_imported_semantic_errors_to_the_module_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "math.sl").write_text(
        "export fn broken() -> int32:\n    return 'not an integer'\n",
        encoding="utf-8",
    )
    source = tmp_path / "main.sl"
    source.write_text("import math\nfn main() -> None:\n    pass\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    diagnostic = payload["diagnostics"][0]
    assert diagnostic["file"] == "math.sl"
    assert diagnostic["line"] == 2


def test_check_reports_transitive_missing_modules_at_dependency_import_sites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    package = tmp_path / "app"
    package.mkdir()
    (package / "math.sl").write_text("import absent\n", encoding="utf-8")
    source = tmp_path / "main.sl"
    source.write_text("import app.math\n", encoding="utf-8")

    payload = check_program(monkeypatch, capsys, source, tmp_path / "build")

    diagnostic = payload["diagnostics"][0]
    assert diagnostic["file"] == "app/math.sl"
    assert diagnostic["line"] == 1


def test_module_link_error_is_reported_without_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("fn main() -> None:\n    return None\n", encoding="utf-8")

    def fail_linking(*_: object) -> str:
        raise RuntimeError("invalid linked module")

    monkeypatch.setattr(main_module, "compile_module_graph", fail_linking)
    monkeypatch.setattr(sys, "argv", ["sigilc", str(source), "--build-dir", str(tmp_path / "build")])

    assert main_module.main() == 1

    captured = capsys.readouterr()
    assert "LLVM code generation failed" in captured.err
    assert "invalid linked module" in captured.err
    assert "Traceback" not in captured.err
