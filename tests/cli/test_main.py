from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.main as main_module
from src import runtime_sources


def run_main(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["sigilc", *args])
    return main_module.main()


def write_program(path: Path) -> Path:
    path.write_text("fn main() -> None:\n    let x: int32 = 1\n")
    return path


def patch_toolchain(monkeypatch: pytest.MonkeyPatch, calls: list[list[str]] | None = None) -> None:
    def fake_run_command(command: list[str], **_: object) -> SimpleNamespace:
        if calls is not None:
            # Each build works in a private folder, whose name is random.
            calls.append([re.sub(r"/\.build-[^/]+", "", part) for part in command])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(main_module, "run_command", fake_run_command)
    monkeypatch.setattr(runtime_sources, "runtime_inputs", lambda: ["prebuilt.o"])


def test_missing_file_returns_error_on_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_main(monkeypatch, "missing.sl") == 1
    captured = capsys.readouterr()
    assert "not found" in captured.err.lower()
    assert captured.out == ""


def test_uppercase_sl_suffix_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "HELLO.SL")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build")) == 0
    captured = capsys.readouterr()
    assert "Input file must have a .sl extension" not in captured.out + captured.err


def test_symlink_input_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    target = write_program(tmp_path / "real.sl")
    link = tmp_path / "linked.sl"
    link.symlink_to(target)

    assert run_main(monkeypatch, str(link)) == 1
    captured = capsys.readouterr()
    assert "symlink" in captured.err.lower()


def test_symlink_build_dir_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write_program(tmp_path / "main.sl")
    target = tmp_path / "actual-build"
    target.mkdir()
    link = tmp_path / "build-link"
    link.symlink_to(target, target_is_directory=True)

    assert run_main(monkeypatch, str(source), "--build-dir", str(link)) == 1
    captured = capsys.readouterr()
    assert "symlink" in captured.err.lower()


def test_cleanup_is_scoped_to_current_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    unrelated = build_dir / "other.ll"
    unrelated.write_text("keep")

    assert run_main(monkeypatch, str(source), "--build-dir", str(build_dir)) == 0

    assert unrelated.read_text() == "keep"
    assert (build_dir / "main.ll").exists()


def test_default_success_output_is_quiet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build")) == 0
    captured = capsys.readouterr()
    assert "Tokens:" not in captured.out
    assert "AST:" not in captured.out
    assert "LLVM IR:" not in captured.out


def test_verbose_prints_stage_dumps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--verbose") == 0
    captured = capsys.readouterr()
    assert "Tokens:" in captured.out
    assert "AST:" in captured.out
    assert "LLVM IR:" in captured.out
    lexer = main_module.Lexer(filename=source.name, lines=source.read_text().splitlines())
    parser = main_module.Parser(lexer.tokenize())
    parser.parse()
    assert (tmp_path / "build/main_ast.txt").read_text() == repr(parser.ast)


def test_optimize_flag_runs_opt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    patch_toolchain(monkeypatch, calls)
    source = write_program(tmp_path / "main.sl")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--optimize") == 0

    assert calls[0][0] == "opt"


@pytest.mark.parametrize("optimize", [False, True])
def test_optimize_flag_optimizes_the_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, optimize: bool) -> None:
    calls: list[list[str]] = []
    patch_toolchain(monkeypatch, calls)
    collected: list[list[str]] = []
    monkeypatch.setattr(
        "src.runtime_build.cached_runtime_inputs",
        lambda inputs, *_, cflags: collected.append(cflags) or inputs,
    )
    source = write_program(tmp_path / "main.sl")
    options = ["--optimize"] if optimize else []

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), *options) == 0

    assert collected == [list(runtime_sources.OPTIMIZED_RUNTIME) if optimize else []]


def test_run_flag_executes_binary_with_plain_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    patch_toolchain(monkeypatch, calls)
    source = write_program(tmp_path / "main.sl")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--run") == 0

    assert calls[-1] == [str(tmp_path / "build" / "main")]


def test_run_passes_the_arguments_after_the_separator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Coverage program: docs/examples/02-intermediate/22d-program-arguments.sl.
    calls: list[list[str]] = []
    patch_toolchain(monkeypatch, calls)
    source = write_program(tmp_path / "main.sl")

    build = str(tmp_path / "build")
    assert run_main(monkeypatch, str(source), "--build-dir", build, "--run", "--", "a b", "", "--run", "--") == 0

    assert calls[-1] == [str(tmp_path / "build" / "main"), "a b", "", "--run", "--"]


def test_arguments_after_the_separator_need_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")

    assert run_main(monkeypatch, str(source), "--check", "--", "a") == 1
    assert "arguments after -- require --run" in capsys.readouterr().err


def test_run_command_uses_safe_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_run(command: list[str], **kwargs: object) -> SimpleNamespace:
        captured["command"] = command
        captured.update(kwargs)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(main_module.subprocess, "run", fake_run)

    result = main_module.run_command(["tool", "arg"])

    assert result.returncode == 0
    assert captured["command"] == ["tool", "arg"]
    assert captured["capture_output"] is True
    assert captured["timeout"] == main_module.BUILD_TIMEOUT
    assert captured["check"] is True


def test_check_does_not_invoke_toolchain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    patch_toolchain(monkeypatch, calls)
    source = write_program(tmp_path / "main.sl")

    rc = run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--check")

    assert rc == 0
    assert calls == []
    assert not (tmp_path / "build" / "main.ll").exists()


def test_check_rejects_unprintable_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "unprintable.sl"
    source.write_text("fn main() -> None:\n    let value = iter([5])\n    print(...(value,))\n")
    build_dir = tmp_path / "build"

    run_main(monkeypatch, str(source), "--build-dir", str(build_dir), "--check", "--format=json")
    payload = json.loads(capsys.readouterr().out)
    assert any(
        item["stage"] == "analyzer" and "print does not support argument type 'Iterator[int32]'" in item["message"]
        for item in payload["diagnostics"]
    )
    assert not build_dir.exists()


def test_check_rejects_unprintable_generic_specialization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "specialized.sl"
    source.write_text("""fn show[T](value: T) -> None:
    print(value)
fn main() -> None:
    let value = iter([5])
    show[Iterator[int32]](value)
""")
    build_dir = tmp_path / "build"

    run_main(monkeypatch, str(source), "--build-dir", str(build_dir), "--check", "--format=json")
    [diagnostic] = json.loads(capsys.readouterr().out)["diagnostics"]
    assert diagnostic["stage"] == "analyzer"
    assert diagnostic["message"] == "print does not support argument type 'Iterator[int32]'"
    assert (diagnostic["file"], diagnostic["line"]) == ("specialized.sl", 5)
    assert not build_dir.exists()


def test_check_json_returns_envelope_for_clean_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")

    rc = run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--check", "--format=json")

    assert rc == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["schema"] == "sigilc.diagnostics/1"
    assert payload["file"] == "main.sl"
    assert payload["diagnostics"] == []


def test_check_json_includes_parser_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = tmp_path / "bad.sl"
    source.write_text("fn main() -> None:\n    let = 5\n")

    rc = run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--check", "--format=json")

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["diagnostics"]
    assert any(d["stage"] == "parser" and d["line"] is not None for d in payload["diagnostics"])


@pytest.mark.parametrize("suffix", ["", "        print('wrong indentation')\n"])
def test_check_json_reports_incomplete_handler_clause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], suffix: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: incomplete clauses produce diagnostics.
    patch_toolchain(monkeypatch)
    source = tmp_path / "bad.sl"
    source.write_text("fn main() -> None:\n    handle choose():\n        effect Choice.pick():\n" + suffix)
    rc = run_main(monkeypatch, str(source), "--check", "--format=json")
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert any(diagnostic["stage"] == "parser" for diagnostic in payload["diagnostics"])


def test_check_json_includes_lexer_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    patch_toolchain(monkeypatch)
    source = tmp_path / "bad.sl"
    # ` is invalid in lexer (backtick outside string/interpolation context is OK
    # but a control char like \x01 forces the "Unknown character" path).
    source.write_text("fn main() -> None:\n\x01bad\n")

    rc = run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--check", "--format=json")

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert any(d["stage"] == "lexer" for d in payload["diagnostics"])


@pytest.mark.parametrize(
    ("line", "marker", "message"),
    [
        ("\tprint(1)", "\t", "Tabs are not allowed"),
        ("  print(1)", "print", "Unindent does not match"),
        ("    let bad = 0b3", "0b3", "Invalid numeric literal"),
        ("    let bad = `value { 0b3 }`", "0b3", "Invalid numeric literal"),
        ("    let bad = `value { {1} }`", "{1", "Nested braces in interpolation"),
        ("    let bad = 'text", "'text", "Unterminated string literal"),
        ("    let bad = `value { 1 }", "`", "Unterminated string interpolation"),
        ("    let bad = value.", ".", "Expected member name"),
    ],
)
def test_check_json_reports_absolute_lexer_locations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    line: str,
    marker: str,
    message: str,
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text(f"fn main() -> None:\n    print(1)\n{line}\n")

    assert run_main(monkeypatch, str(source), "--check", "--format=json") == 0

    payload = json.loads(capsys.readouterr().out)
    diagnostic = next(item for item in payload["diagnostics"] if message in item["message"])
    assert (diagnostic["stage"], diagnostic["file"], diagnostic["line"], diagnostic["column"]) == (
        "lexer",
        "bad.sl",
        3,
        line.index(marker) + 1,
    )


def test_check_text_names_imported_file_for_uncoded_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "library").mkdir()
    (tmp_path / "library" / "bad.sl").write_text("let value = undefined_name\n")
    source = tmp_path / "main.sl"
    source.write_text("import library.bad\n")

    assert run_main(monkeypatch, str(source), "--check") == 1

    text = capsys.readouterr().err
    assert "Undefined variable 'undefined_name'" in text
    assert "library/bad.sl:1:13" in text


def test_check_text_renders_stable_type_error_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text("fn main() -> None:\n    let value: int32 = 'bad'\n")

    rc = run_main(monkeypatch, str(source), "--check")

    assert rc == 1
    captured = capsys.readouterr()
    assert "error[E0300]: Cannot assign string to int32" in captured.err
    assert "--> bad.sl:2:" in captured.err
    assert "let value: int32 = 'bad'" in captured.err


def test_check_json_reports_prefixed_complex_overflow_before_codegen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    huge_hex = "0x" + "f" * 300 + "i"
    source = tmp_path / "bad-complex.sl"
    source.write_text(f"fn main() -> None:\n    let value = {huge_hex}\n")
    build_dir = tmp_path / "build"

    rc = run_main(
        monkeypatch,
        str(source),
        "--build-dir",
        str(build_dir),
        "--check",
        "--format=json",
    )

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert any(
        item["stage"] == "analyzer" and "Complex literal component is out of range for float64" in item["message"]
        for item in payload["diagnostics"]
    )
    assert not build_dir.exists()


@pytest.mark.parametrize(
    ("indent", "literal"),
    [("", "9" * 4401), ("    ", "-" + "9" * 4401), ("    ", "0x" + "f" * 4000)],
    ids=["top-level-decimal", "signed-decimal", "prefixed"],
)
def test_check_json_reports_unrepresentable_integer_literals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], indent: str, literal: str
) -> None:
    source = tmp_path / "bad-integer.sl"
    header = "fn main() -> None:\n" if indent else ""
    source.write_text(f"{header}{indent}let number = {literal}\n")

    assert run_main(monkeypatch, str(source), "--check", "--format=json") == 0

    payload = json.loads(capsys.readouterr().out)
    assert any(
        item["stage"] == "analyzer" and item["line"] == (2 if indent else 1) and "out of range" in item["message"]
        for item in payload["diagnostics"]
    )


def test_check_json_rejects_unlowerable_junction_retype_without_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "junction.sl"
    source.write_text(
        "fn main() -> None:\n"
        "    let source: range[int32] = 1..=2\n"
        "    let inner: all[range[int32]] = all(source)\n"
        "    let wider: any[all[range[int64]]] = any(inner)\n"
    )
    build_dir = tmp_path / "build"

    assert run_main(monkeypatch, str(source), "--build-dir", str(build_dir), "--check", "--format=json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert any(item["stage"] == "analyzer" and "not allowed by" in item["message"] for item in payload["diagnostics"])
    assert not build_dir.exists()


@pytest.mark.parametrize(
    ("declarations", "expected"),
    [
        (
            "    let value: Union[int32, int64] = 42\n    let values: any[Union[int32, int64]] = any(value)\n",
            "not supported as a junction member",
        ),
        (
            "    let source: Iterator[int32] = iter([1])\n"
            "    let values: any[Iterator[int32]] = any(source)\n"
            "    let widened: any[Iterator[complex]] = values\n",
            "Cannot assign",
        ),
    ],
)
def test_check_json_rejects_members_without_type_ops(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    declarations: str,
    expected: str,
) -> None:
    source = tmp_path / "junction.sl"
    source.write_text("fn main() -> None:\n" + declarations)
    build_dir = tmp_path / "build"

    assert run_main(monkeypatch, str(source), "--build-dir", str(build_dir), "--check", "--format=json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert any(item["stage"] == "analyzer" and expected in item["message"] for item in payload["diagnostics"])
    assert not build_dir.exists()


_SUPER_CALL = (
    "class Left:\n    left: int32\n    fn new(left: int32):\n        self.left = left\n"
    "class Right:\n    right: int32\n    fn new(right: int32):\n        self.right = right\n"
    "class Both(Left, Right):\n    fn new(left: int32, right: int32):\n        super({})\n"
)


@pytest.mark.parametrize(
    ("source_text", "expected_code"),
    [
        ("fn main() -> None:\n    let value: int32 = 'bad'\n", "E0300"),
        (
            "record Point:\n    x: int32\nfn main() -> None:\n    let point = Point {}\n",
            "E0302",
        ),
        ("let point = Point {}\nrecord Point:\n    x: int32\n", "E0302"),
        ("record Outer:\n    inner: Inner = Inner {}\nrecord Inner:\n    x: int32\n", "E0302"),
        (
            "record Point:\n    x: int32\nfn main() -> None:\n    let point = Point { x: 'bad' }\n",
            "E0303",
        ),
        (
            "protocol Sized:\n    length: int32\n"
            "record Box[T: Sized]:\n    value: T\n"
            "fn main() -> None:\n    let box: Box[int32] = Box[int32] { value: 1 }\n",
            "E0304",
        ),
        (
            "protocol Sized:\n    length: int32\n"
            "class Wrong:\n    value: int32 = 0\n"
            "fn use(value: Sized) -> None:\n    return\n"
            "fn main() -> None:\n    use(Wrong())\n",
            "E0305",
        ),
        (
            "protocol Producer:\n    type Item\n"
            "    fn first(self) -> Item:\n        ...\n    fn second(self) -> Item:\n        ...\n"
            "class Wrong:\n"
            "    fn first(self) -> int32:\n        return 1\n"
            "    fn second(self) -> string:\n        return ''\n"
            "fn use(value: Producer) -> None:\n    return\n"
            "fn main() -> None:\n    use(Wrong())\n",
            "E0305",
        ),
        (
            "protocol Producer:\n    type Item\n"
            "    fn first(self) -> Item:\n        ...\n    fn second(self) -> Item:\n        ...\n"
            "class Wrong:\n"
            "    fn first(self) -> int32:\n        return 1\n"
            "    fn second(self) -> string:\n        return ''\n"
            "fn use[T: Producer](value: T) -> None:\n    return\n"
            "fn main() -> None:\n    use(Wrong())\n",
            "E0304",
        ),
        (
            "protocol Producer:\n    type Item\n"
            "record Wrong:\n    first: int32\n    second: string\n"
            "fn use(value: Producer) -> None:\n    return\n"
            "fn main() -> None:\n    let wrong = Wrong { first: 1, second: '' }\n    use(wrong)\n",
            "E0305",
        ),
        (
            "protocol Producer:\n    type Item\n"
            "record Wrong:\n    first: int32\n    second: string\n"
            "fn use[T: Producer](value: T) -> None:\n    return\n"
            "fn main() -> None:\n    let wrong = Wrong { first: 1, second: '' }\n    use(wrong)\n",
            "E0304",
        ),
        ("fn main() -> None:\n    print()\n", "E0306"),
        ("fn main() -> None:\n    range(1, 2, 3, 4)\n", "E0306"),
        (
            "fn add(left: int32, right: int32) -> int32:\n    return left + right\n"
            "fn main() -> None:\n    let result = add(1)\n",
            "E0306",
        ),
        (
            "fn add(left: int32) -> int32:\n    return left\nfn main() -> None:\n    let result = add(1, 2)\n",
            "E0306",
        ),
        (
            "fn add(left: int32) -> int32:\n    return left\nfn main() -> None:\n    let result = add('bad')\n",
            "E0307",
        ),
        (
            "record Point:\n    x: int32\nfn main() -> None:\n    let point = Point { z: 1 }\n",
            "E0308",
        ),
        (
            "record Point:\n    x: int32\nfn main() -> None:\n    let point = Point { x: 1 }\n    print(point.z)\n",
            "E0308",
        ),
        ("fn f() -> Result[int32, string]:\n    return Ok(1, 2)\n", "E0306"),
        ("fn main() -> None:\n    let values = [1]\n    print(values.len(1))\n", "E0306"),
        (_SUPER_CALL.format("left=left"), "E0306"),
        (_SUPER_CALL.format("left=left, right='bad'"), "E0307"),
        ("fn main() -> None:\n    print(len(5))\n", "E0307"),
        ("fn main() -> None:\n    let values = range('a')\n", "E0307"),
        ("fn main() -> None:\n    print(abs('bad'))\n", "E0307"),
        ("fn main() -> None:\n    print(min(true, false))\n", "E0307"),
        ("fn main() -> None:\n    let wide: int64 = 1\n    let small: int32 = 1\n    print(max(small, wide))\n", "E0307"),
        ("record Point:\n    x: int32\nfn main() -> None:\n    let Point { z } = Point { x: 1 }\n", "E0308"),
        (
            "record Point:\n    x: int32\nfn main() -> None:\n    let point = Point { x: 1 }\n"
            "    let out = match point:\n        Point { z } => 1\n        _ => 2\n",
            "E0308",
        ),
        ("fn main() -> None:\n    let value: Option[int32] = None\n    let out = value ?? 'bad'\n", "E0300"),
        ("fn main() -> None:\n    let value: int32 = 1\n    let out = value ?? 2\n", "E0300"),
        ("record P:\n    x: int32\nfn main() -> None:\n    let p = P { x: 1 }\n    let out = p?.x\n", "E0300"),
        ("fn main() -> None:\n    let value = 1\n    let out: list[int32] = [...value]\n", "E0300"),
        ("fn main() -> None:\n    for item in 5:\n        print(item)\n", "E0300"),
        ("fn main() -> None:\n    let words = ['a']\n    let out: list[int32] = [1, ...words]\n", "E0300"),
        (
            "fn f(v: Union[int32, string]) -> int32:\n    return match v:\n        n: int32 => n\n",
            "E0320",
        ),
        (
            "fn f(v: Union[int32, string]) -> int32:\n    return match v:\n"
            "        n: int32 => n\n        _: string => 0\n        _ => 1\n",
            "E0321",
        ),
        ("fn f(v: Union[int32, string]) -> bool:\n    return v is int64\n", "E0322"),
        ("fn f(v: Union[Option[int32], string]) -> bool:\n    return v is None\n", "E0322"),
        ("fn f(v: int32) -> bool:\n    return v is int32\n", "E0323"),
        (
            "fn f(v: Union[tuple[int32], tuple[string]]) -> int32:\n    return match v:\n"
            "        (n,) => 1\n        _ => 2\n",
            "E0324",
        ),
        (
            "class Base:\n    x: int32 = 0\nclass Derived(Base):\n    y: int32 = 0\n"
            "fn f(v: Union[Base, Derived]) -> None:\n    return\n",
            "E0325",
        ),
    ],
)
def test_check_json_uses_stable_type_diagnostic_codes(
    source_text: str,
    expected_code: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text(source_text)

    rc = run_main(monkeypatch, str(source), "--check", "--format=json")

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert [diagnostic["code"] for diagnostic in payload["diagnostics"]] == [expected_code]


def test_check_json_adds_record_field_note_and_help(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text("record Point:\n    x: int32\nfn main() -> None:\n    let point = Point { x: 'bad' }\n")

    assert run_main(monkeypatch, str(source), "--check", "--format=json") == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == "sigilc.diagnostics/1"
    [diagnostic] = payload["diagnostics"]
    assert diagnostic["note"] == "Record field 'x' is declared as int32"
    assert diagnostic["help"] == "Pass a value of type int32"


@pytest.mark.parametrize(
    ("source_text", "span"),
    [
        ("fn main() -> None:\n    let value: int32 = 'bad'\n", (2, 9, 2, 14)),
        ("fn main() -> None:\n    let = 5\n", (2, 9, 2, 10)),
    ],
    ids=["analyzer", "parser"],
)
def test_check_json_reports_token_end_span(
    source_text: str,
    span: tuple[int, int, int, int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text(source_text)

    assert run_main(monkeypatch, str(source), "--check", "--format=json") == 0

    [diagnostic] = json.loads(capsys.readouterr().out)["diagnostics"]
    assert (diagnostic["line"], diagnostic["column"], diagnostic["endLine"], diagnostic["endColumn"]) == span


def test_check_text_adds_record_field_note_and_help(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text("record Point:\n    x: int32\nfn main() -> None:\n    let point = Point { x: 'bad' }\n")

    rc = run_main(monkeypatch, str(source), "--check")

    assert rc == 1
    rendered = capsys.readouterr().err
    assert "error[E0303]: Cannot assign string to int32" in rendered
    assert "= note: Record field 'x' is declared as int32" in rendered
    assert "= help: Pass a value of type int32" in rendered


def test_check_json_reports_unknown_record_field_assignment_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text(
        "record Point:\n    x: int32\nfn main() -> None:\n    let point = Point { x: 1 }\n    point.z = 2\n"
    )

    assert run_main(monkeypatch, str(source), "--check", "--format=json") == 0

    payload = json.loads(capsys.readouterr().out)
    assert [(item["code"], item["message"]) for item in payload["diagnostics"]] == [
        ("E0308", "Unknown member 'z' on 'Point'")
    ]


def test_check_text_adds_super_argument_help(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text(_SUPER_CALL.format("left=left"))

    rc = run_main(monkeypatch, str(source), "--check")

    assert rc == 1
    rendered = capsys.readouterr().err
    assert "error[E0306]: Missing required super argument 'right'" in rendered
    assert "--> bad.sl:11:" in rendered
    assert "= help: Provide argument 'right'" in rendered


def test_ternary_value_constraint_reports_its_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text("fn main() -> None:\n    let value = true ? None : None\n")

    rc = run_main(monkeypatch, str(source), "--check", "--format=json")

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["diagnostics"][0]["code"] == "E0373"


def test_check_renders_every_analyzer_error_with_its_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text("fn main() -> int32:\n    return missing\n")

    rc = run_main(monkeypatch, str(source), "--check")

    assert rc == 1
    assert capsys.readouterr().err == (
        "error[E0361]: Undefined variable 'missing'\n"
        "  --> bad.sl:2:12\n"
        "   |\n"
        " 2 |     return missing\n"
        "   |            ^^^^^^^\n"
    )


def test_map_set_without_value_names_the_method_and_the_missing_argument(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "bad.sl"
    source.write_text("fn main() -> int32:\n    let m = {'a': 1}\n    m.set('a')\n    return 0\n")

    rc = run_main(monkeypatch, str(source), "--check")

    assert rc == 1
    rendered = capsys.readouterr().err
    assert "error[E0306]: 'set' expects 2 arguments, got 1: missing 'value'" in rendered
    assert "= help: Provide 'value'" in rendered


def test_format_json_without_check_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write_program(tmp_path / "main.sl")

    rc = run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--format=json")

    assert rc == 1
    assert "--check" in capsys.readouterr().err


def test_check_does_not_write_build_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")
    build_dir = tmp_path / "build"
    build_dir.mkdir()
    foreign = build_dir / "keep.me"
    foreign.write_text("untouched")

    rc = run_main(monkeypatch, str(source), "--build-dir", str(build_dir), "--check")

    assert rc == 0
    assert foreign.read_text() == "untouched"
    assert not (build_dir / "main.ll").exists()
    assert not (build_dir / "main_ast.txt").exists()
    assert not (build_dir / "main_tokens.txt").exists()


def test_check_does_not_create_build_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """--check must not create the build directory on the user's filesystem."""
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")
    build_dir = tmp_path / "fresh-build"

    rc = run_main(monkeypatch, str(source), "--build-dir", str(build_dir), "--check")

    assert rc == 0
    assert not build_dir.exists()


def test_check_text_format_prints_errors_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """--check with default --format=text prints human-readable errors to stderr."""
    patch_toolchain(monkeypatch)
    source = tmp_path / "bad.sl"
    source.write_text("fn main() -> None:\n    let = 5\n")

    rc = run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--check")

    assert rc == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Error: " in captured.err


def test_internal_codegen_error_is_reported_without_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def crash(*_: object, **__: object) -> str:
        raise AssertionError("void element")

    monkeypatch.setattr(main_module, "compile_module_graph", crash)
    source = write_program(tmp_path / "main.sl")

    assert run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build")) == 1
    err = capsys.readouterr().err
    assert "internal compiler error in code generation: AssertionError('void element')" in err
    assert "Traceback" not in err


def test_check_text_format_clean_program_is_quiet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """--check with default text format and a clean program emits nothing."""
    patch_toolchain(monkeypatch)
    source = write_program(tmp_path / "main.sl")

    rc = run_main(monkeypatch, str(source), "--build-dir", str(tmp_path / "build"), "--check")

    assert rc == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_runtime_sources_list_every_runtime_file() -> None:
    files = {path.name for path in (Path(main_module.__file__).parent / "runtime").glob("*.c")}

    assert set(runtime_sources.RUNTIME_SOURCES) == files


@pytest.mark.parametrize(
    ("body", "linked"),
    [
        ("fn main() -> None:\n    print(1)\n", False),
        (
            "fn one() -> Iterator[int32]:\n    yield 1\n\n"
            "fn main() -> Result[None, PipelineError]:\n    for value in one():\n        print(value)\n"
            "    return Ok(None)\n",
            True,
        ),
    ],
)
def test_generator_runtime_links_only_into_programs_with_generators(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body: str, linked: bool
) -> None:
    # Programs from docs/examples/04-expert/21b-generators.sl need the fiber runtime.
    calls: list[list[str]] = []
    patch_toolchain(monkeypatch, calls)
    monkeypatch.setattr(runtime_sources, "generator_runtime_inputs", lambda: ["generator.o"])
    program = tmp_path / "program.sl"
    program.write_text(body)

    assert run_main(monkeypatch, str(program), "--build-dir", str(tmp_path / "build")) == 0
    assert ("generator.o" in calls[-1]) is linked


def test_an_error_in_an_imported_module_shows_its_source_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Coverage program: docs/examples/02-intermediate/12-modules-and-imports.sl
    source, elsewhere = tmp_path / "source", tmp_path / "elsewhere"
    (source / "parts").mkdir(parents=True)
    # The working directory has another file of that name, which the error must not show.
    (elsewhere / "parts").mkdir(parents=True)
    (elsewhere / "parts/wrong.sl").write_text("# one\n# two\n")
    (source / "parts/wrong.sl").write_text("fn f() -> int32:\n    return missing\n")
    (source / "parts/loader.sl").write_text("import nowhere\n")
    (source / "main.sl").write_text("import parts.wrong as wrong\n\nfn main() -> None:\n    print(wrong.f())\n")
    (source / "broken.sl").write_text("import parts.loader as loader\n\nfn main() -> None:\n    pass\n")
    (source / "main_test.sl").write_text("import parts.wrong as wrong\n\ntest 'x':\n    assert wrong.f() == 1\n")
    monkeypatch.chdir(elsewhere)

    assert run_main(monkeypatch, str(source / "main.sl"), "--check") == 1
    expected = " 2 |     return missing\n   |            ^^^^^^^\n"
    assert "--> parts/wrong.sl:2:12\n" in (shown := capsys.readouterr().err) and expected in shown

    assert run_main(monkeypatch, str(source / "broken.sl"), "--check") == 1
    assert "--> parts/loader.sl:1:1\n   |\n 1 | import nowhere\n" in capsys.readouterr().err

    assert run_main(monkeypatch, str(source / "main_test.sl"), "--test") == 1
    assert expected in capsys.readouterr().err
