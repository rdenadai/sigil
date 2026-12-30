"""`--verify` on the command line, with a solver that the test writes.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import src.main as main_module
from src import verification
from src.main import main
from src.verification import solver as solver_module
from tests.cli.legacy_checks import legacy_command, public_command

ROOT = Path(__file__).parents[2]
SOURCE = """pure fn next(x: int32) -> int32:
    return x + 1
"""
PROGRAM_END = "\nfn main() -> None:\n    print(next(1))\n"


@pytest.fixture
def program(tmp_path: Path) -> Path:
    path = tmp_path / "program.sl"
    path.write_text(SOURCE)
    return path


def _use_solver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str, version: str = "4.13.0", name: str = "z3"
) -> Path:
    """Put a solver on PATH that keeps its options and its input, and then runs a shell script."""
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    solver = folder / name
    said = f"Z3 version {version} - 64 bit" if name == "z3" else f"This is cvc5 version {version} [git tag {version}]"
    solver.write_text(
        f"""#!/bin/sh
if [ "$1" = --version ]; then echo '{said}'; exit; fi
echo "$@" > "{folder}/options"
echo asked >> "{folder}/count"
/bin/cat > "{folder}/input.smt2"
{script}
"""
    )
    solver.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    return folder / "input.smt2"


def _diagnostics(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    return json.loads(capsys.readouterr().out)["diagnostics"]


def test_a_proven_function_has_no_diagnostic(tmp_path, program, monkeypatch, capsys) -> None:
    asked = _use_solver(tmp_path, monkeypatch, "echo unsat")
    assert main([str(program), "--check", "--verify"]) == 0
    assert capsys.readouterr().err == "verified 1 function(s), 0 not proven, 0 not verified\n"
    text = asked.read_text()
    assert text.startswith("(set-option :produce-models true)\n(set-option :rlimit 1000000)\n(set-logic QF_BV)\n")
    assert text.endswith(
        "(define-fun t3 () Bool (= ((_ sign_extend 1) t2) (bvadd ((_ sign_extend 1) v1) "
        "((_ sign_extend 1) (_ bv1 32)))))\n(assert (not t3))\n(check-sat)\n(get-value (v1))\n"
    )
    assert not (program.parent / "build").exists()


def test_a_refuted_check_is_a_warning_with_a_counterexample(tmp_path, program, monkeypatch, capsys) -> None:
    _use_solver(tmp_path, monkeypatch, "echo sat\necho '((v1 #x7fffffff))'")
    assert legacy_command([str(program), "--check", "--verify"]) == 0
    assert capsys.readouterr().err == (
        "verified 0 function(s), 1 not proven, 0 not verified\n"
        "warning[E0425]: cannot prove that this sum fits int32\n"
        "  --> program.sl:2:14\n"
        "   |\n"
        " 2 |     return x + 1\n"
        "   |              ^\n"
        "   = note: counterexample: x = 2147483647\n"
    )


@pytest.mark.parametrize(
    "kind,bits,expected",
    [
        ("int8", "#xff", -1),
        ("byte", "#xff", 255),
        ("int32", "#xffffffff", -1),
        ("int32", "#x80000000", -2147483648),
        ("int64", "#xffffffffffffffff", -1),
        ("int64", "#x8000000000000000", -9223372036854775808),
    ],
)
def test_json_has_the_verify_stage(tmp_path, program, monkeypatch, capsys, kind, bits, expected) -> None:
    source = SOURCE.replace("int32", kind)
    if kind == "byte":
        source = source.replace("return x + 1", "assert x != x\n    return x")
    program.write_text(source)
    _use_solver(tmp_path, monkeypatch, f"echo sat\necho '((v1 {bits}))'")
    assert legacy_command([str(program), "--check", "--verify", "--format=json"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    (found,) = json.loads(captured.out)["diagnostics"]
    assert (found["stage"], found["severity"], found["code"], found["line"]) == ("verify", "warning", "E0425", 2)
    assert found["note"] == f"counterexample: x = {expected}"


def test_an_undecided_check_names_the_limit(tmp_path, program, monkeypatch, capsys) -> None:
    _use_solver(tmp_path, monkeypatch, "echo unknown\necho '(error \"model is not available\")'")
    assert legacy_command([str(program), "--check", "--verify", "--format=json"]) == 0
    (found,) = _diagnostics(capsys)
    assert (found["code"], found["note"]) == ("E0426", "it reached its resource limit")


def test_the_clock_is_a_safety_net(tmp_path, program, monkeypatch, capsys) -> None:
    _use_solver(tmp_path, monkeypatch, "exec /bin/sleep 30")
    monkeypatch.setattr(solver_module, "SECONDS", 0.2)
    assert main([str(program), "--check", "--verify", "--format=json"]) == 0
    (found,) = _diagnostics(capsys)
    assert (found["code"], found["note"]) == ("E0426", "it reached its time limit")


@pytest.mark.parametrize(
    ("script", "message"),
    [
        (
            "echo '(error \"line 4: unknown constant\")'\necho unsat",
            'did not answer: (error "line 4: unknown constant")',
        ),
        ("exit 3", "did not answer: no output"),
    ],
)
def test_a_solver_that_breaks_proves_nothing(tmp_path, program, monkeypatch, capsys, script, message) -> None:
    _use_solver(tmp_path, monkeypatch, script)
    assert legacy_command([str(program), "--check", "--verify"]) == 1
    error = capsys.readouterr().err
    assert error.startswith("error[E0429]: the solver '")
    assert message in error


def test_a_missing_solver_is_named(tmp_path, program, monkeypatch, capsys) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    assert legacy_command([str(program), "--check", "--verify"]) == 1
    assert capsys.readouterr().err == (
        "error[E0429]: verification needs the solver `z3`, which is not on PATH\n"
        "   = help: Install z3; without `--verify` and strict code, Sigil does not need it\n"
    )
    assert legacy_command([str(program), "--check", "--verify", "--format=json"]) == 0
    (found,) = _diagnostics(capsys)
    assert (found["code"], found["severity"], found["line"]) == ("E0429", "error", None)
    # A build stops too: it was asked for a proof that it cannot try.
    assert legacy_command([str(program), "--verify"]) == 1


def test_an_error_of_the_program_comes_before_any_proof(tmp_path, program, monkeypatch, capsys) -> None:
    asked = _use_solver(tmp_path, monkeypatch, "echo unsat")
    program.write_text(SOURCE + "let broken: int32 = 'text'\n")
    assert legacy_command([str(program), "--check", "--verify"]) == 1
    assert "E0300" in capsys.readouterr().err
    assert not asked.exists()


def test_the_check_command_verifies(tmp_path, program, monkeypatch, capsys) -> None:
    _use_solver(tmp_path, monkeypatch, "echo unsat")
    assert public_command(["check", "--verify", str(program)]) == 0
    assert capsys.readouterr().err == "verified 1 function(s), 0 not proven, 0 not verified\n"


def test_a_check_leaves_tests_out(program, monkeypatch, capsys, tmp_path) -> None:
    _use_solver(tmp_path, monkeypatch, "echo unsat")
    program.write_text(SOURCE + "\ntest 'more'(x: int32):\n    assert next(x) > x\n")
    assert legacy_command([str(program), "--check", "--verify"]) == 0
    assert capsys.readouterr().err == "verified 1 function(s), 0 not proven, 0 not verified\n"


@pytest.mark.parametrize("options", [[], ["--format=json"]])
def test_testing_with_verify_needs_a_solver(program, monkeypatch, capsys, tmp_path, options) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    program.write_text("test 'more'(x: int32):\n    assert x + 1 > x\n")
    assert legacy_command([str(program), "--test", "--verify", *options]) == 1
    captured = capsys.readouterr()
    assert "verification needs the solver `z3`" in (captured.out if options else captured.err)
    assert "E0429" in (captured.out if options else captured.err)


def test_a_check_without_verify_does_not_load_the_verifier(program) -> None:
    code = (
        "import sys; from src.main import main; main(sys.argv[1:]);"
        "print([name for name in sys.modules if name.startswith('src.verification')])"
    )
    command = [sys.executable, "-c", code, str(program), "--check"]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True)
    assert (done.stdout, done.stderr) == ("[]\n", "")


def test_a_solver_without_a_version_is_refused(tmp_path, program, monkeypatch, capsys) -> None:
    _use_solver(tmp_path, monkeypatch, "echo unsat", version="unknown")
    assert legacy_command([str(program), "--check", "--verify"]) == 1
    assert "does not say its version" in capsys.readouterr().err


# Saved answers


@pytest.fixture
def toolchain(monkeypatch: pytest.MonkeyPatch) -> None:
    """Build without LLVM and a C compiler: only the answers matter here."""
    monkeypatch.setattr(main_module, "run_command", lambda *_, **__: None)
    monkeypatch.setattr(main_module, "link_program", lambda *_, **__: True)


def _count(tmp_path: Path) -> int:
    count = tmp_path / "bin/count"
    return len(count.read_text().splitlines()) if count.exists() else 0


def test_a_build_saves_the_answers_and_a_check_only_reads_them(
    tmp_path, program, monkeypatch, capsys, toolchain
) -> None:
    _use_solver(tmp_path, monkeypatch, "echo sat\necho '((v1 #x7fffffff))'")
    program.write_text(SOURCE + PROGRAM_END)
    assert main([str(program), "--check", "--verify"]) == 0
    assert _count(tmp_path) == 1
    assert not (tmp_path / "build").exists()
    assert main([str(program), "--verify"]) == 0
    assert _count(tmp_path) == 2
    saved = tmp_path / "build/.program.proofs.json"
    before = saved.read_bytes(), saved.stat().st_mtime_ns
    capsys.readouterr()
    # The same question: from the file, with the same counterexample.
    assert main([str(program), "--check", "--verify", "--format=json"]) == 0
    assert _diagnostics(capsys)[0]["note"] == "counterexample: x = 2147483647"
    assert main([str(program), "--verify"]) == 0
    assert _count(tmp_path) == 2
    # Another question is asked, and the check does not save its answer.
    program.write_text(SOURCE.replace("+ 1", "+ 2") + PROGRAM_END)
    assert main([str(program), "--check", "--verify"]) == 0
    assert _count(tmp_path) == 3
    assert (saved.read_bytes(), saved.stat().st_mtime_ns) == before


def test_a_build_removes_checks_only_with_a_new_proof(tmp_path, program, monkeypatch, capsys, toolchain) -> None:
    program.write_text(SOURCE + PROGRAM_END)
    _use_solver(tmp_path, monkeypatch, "echo unsat")
    assert main([str(program), "--verify"]) == 0
    module = tmp_path / "build/program.ll"
    assert "trap_integer_overflow" in module.read_text()
    saved = tmp_path / "build/.program.proofs.json"
    before = saved.read_bytes()
    capsys.readouterr()
    # The file says that the check holds, but only the solver can take it out.
    assert main([str(program), "--verify=remove"]) == 0
    assert _count(tmp_path) == 2
    assert saved.read_bytes() == before
    assert capsys.readouterr().err == "verified 1 function(s), 0 not proven, 0 not verified; removed 1 check(s)\n"
    assert "trap_integer_overflow" not in module.read_text()
    # The next build does not reuse that program.
    assert main([str(program)]) == 0
    assert "trap_integer_overflow" in module.read_text()
    _use_solver(tmp_path, monkeypatch, "echo unknown")
    assert main([str(program), "--verify=remove"]) == 0
    assert "trap_integer_overflow" in module.read_text()


@pytest.mark.parametrize("option", ["--verify", "--verify=remove"])
def test_a_run_asks_each_question_once(tmp_path, program, monkeypatch, capsys, toolchain, option) -> None:
    program.write_text(SOURCE + SOURCE.replace("next", "after") + PROGRAM_END)
    _use_solver(tmp_path, monkeypatch, "echo unsat")
    assert main([str(program), option]) == 0
    assert capsys.readouterr().err.startswith("verified 2 function(s), 0 not proven, 0 not verified")
    assert _count(tmp_path) == 1


@pytest.mark.parametrize("other", ["--check", "--test"])
def test_only_a_build_can_remove_checks(program, capsys, other) -> None:
    assert legacy_command([str(program), "--verify=remove", other]) == 1
    assert "--verify=remove changes a build" in capsys.readouterr().err


def test_another_solver_version_asks_again(tmp_path, program, monkeypatch, capsys, toolchain) -> None:
    program.write_text(SOURCE + PROGRAM_END)
    _use_solver(tmp_path, monkeypatch, "echo unsat")
    assert main([str(program), "--verify"]) == 0
    _use_solver(tmp_path, monkeypatch, "echo unsat", version="4.14.0")
    assert main([str(program), "--verify"]) == 0
    assert _count(tmp_path) == 2


def test_an_answer_without_enough_resources_is_asked_again_with_more(
    tmp_path, program, monkeypatch, capsys, toolchain
) -> None:
    program.write_text(SOURCE + PROGRAM_END)
    _use_solver(tmp_path, monkeypatch, "echo unknown")
    assert main([str(program), "--verify"]) == 0
    assert main([str(program), "--check", "--verify"]) == 0
    assert _count(tmp_path) == 1  # The build had more resources than a check.
    monkeypatch.setattr(verification, "BUILD_RESOURCES", verification.BUILD_RESOURCES + 1)
    assert main([str(program), "--verify"]) == 0
    assert _count(tmp_path) == 2


@pytest.mark.parametrize("damage", ["", "[]", "cut", "changed", "folder"])
def test_a_damaged_file_is_not_an_answer(tmp_path, program, monkeypatch, capsys, toolchain, damage) -> None:
    program.write_text(SOURCE + PROGRAM_END)
    _use_solver(tmp_path, monkeypatch, "echo sat\necho '((v1 #x7fffffff))'")
    assert main([str(program), "--verify"]) == 0
    saved = tmp_path / "build/.program.proofs.json"
    text = saved.read_text()
    if damage == "folder":
        saved.unlink()
        saved.mkdir()
    else:
        saved.write_text({"cut": text[:-9], "changed": text.replace('"sat"', '"unsat"')}.get(damage, damage))
    capsys.readouterr()
    assert main([str(program), "--verify"]) == 0
    assert "E0425" in capsys.readouterr().err
    assert _count(tmp_path) == 2


def test_an_answer_that_hit_the_clock_is_not_saved(tmp_path, program, monkeypatch, capsys, toolchain) -> None:
    program.write_text(SOURCE + PROGRAM_END)
    _use_solver(tmp_path, monkeypatch, "exec /bin/sleep 30")
    monkeypatch.setattr(solver_module, "SECONDS", 0.2)
    assert main([str(program), "--verify"]) == 0
    assert main([str(program), "--verify"]) == 0
    assert _count(tmp_path) == 2


# Strict code

STRICT = """@verify(strict)
pure fn next(x: int32) -> int32:
    return x + 1

pure fn double(x: int32) -> int32:
    return x * 2

fn main() -> None:
    print(next(1))
"""


def test_a_strict_function_needs_a_proof_in_a_build(tmp_path, program, monkeypatch, capsys, toolchain) -> None:
    _use_solver(tmp_path, monkeypatch, "echo sat\necho '((v1 #x7fffffff))'")
    program.write_text(STRICT)
    assert main([str(program)]) == 1
    error = capsys.readouterr().err
    # Only the strict function is verified, and there is no summary of a verification that nobody asked for.
    assert error.startswith("error[E0425]: cannot prove that this sum fits int32\n  --> program.sl:3:14\n")
    assert error.endswith("   = help: The code is strict, so it needs a proof of each check\n")
    assert _count(tmp_path) == 1
    assert main([str(program), "--check", "--verify"]) == 1
    error = capsys.readouterr().err
    assert (error.count("error[E0425]"), error.count("warning[E0425]")) == (1, 1)


def test_an_editor_check_does_not_verify_strict_code(program, monkeypatch, capsys, tmp_path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    program.write_text(STRICT)
    assert legacy_command([str(program), "--check"]) == 0
    assert capsys.readouterr().err == ""
    assert legacy_command([str(program)]) == 1
    assert "error[E0429]: verification needs the solver `z3`" in capsys.readouterr().err


def _project(tmp_path: Path, table: str) -> None:
    (tmp_path / "sigil.toml").write_text(f'[package]\nname = "app"\n\n[verify]\n{table}\n')


@pytest.mark.parametrize(("pinned", "status"), [("cvc5", 0), ("cvc5 1.2", 0), ("cvc5 1.3", 1)])
def test_a_project_chooses_the_solver(tmp_path, program, monkeypatch, capsys, toolchain, pinned, status) -> None:
    script = "echo unsat"
    z3_input = _use_solver(tmp_path, monkeypatch, script)
    program.write_text(STRICT)
    assert main([str(program)]) == 0
    text, asked = z3_input.read_text(), _count(tmp_path)
    # Another solver of the same version does not use the answers of the first one, and gets the same text.
    _use_solver(tmp_path, monkeypatch, script, version="1.2.0", name="cvc5")
    z3_input.unlink()
    _project(tmp_path, f'solver = "{pinned}"')
    assert main([str(program)]) == status
    if status:
        message = "error[E0429]: sigil.toml asks for the solver cvc5 1.3, and this is cvc5 1.2.0\n"
        assert capsys.readouterr().err.startswith(message)
        return
    assert (z3_input.read_text(), _count(tmp_path)) == (text, 2 * asked)
    assert (tmp_path / "bin" / "options").read_text() == "--lang=smt2 -\n"
    (tmp_path / "bin" / "cvc5").unlink()
    assert main([str(program)]) == 1
    assert capsys.readouterr().err.endswith(
        "error[E0429]: verification needs the solver `cvc5`, which is not on PATH\n"
        "   = help: Install cvc5; without `--verify` and strict code, Sigil does not need it\n"
    )


def test_cvc5_writes_bits_in_a_counterexample(tmp_path, program, monkeypatch, capsys) -> None:
    _use_solver(tmp_path, monkeypatch, f"echo sat\necho '((v1 #b0{'1' * 31}))'", name="cvc5")
    _project(tmp_path, 'solver = "cvc5"')
    assert legacy_command([str(program), "--check", "--verify"]) == 0
    assert "counterexample: x = 2147483647" in capsys.readouterr().err


def test_a_strict_project_needs_every_proof(tmp_path, program, monkeypatch, capsys, toolchain) -> None:
    _use_solver(tmp_path, monkeypatch, "echo sat\necho '((v1 #x7fffffff))'")
    program.write_text(STRICT)
    _project(tmp_path, 'mode = "strict"')
    assert main([str(program)]) == 1
    assert capsys.readouterr().err.count("error[E0425]") == 2
    assert main([str(program), "--check"]) == 0


@pytest.mark.parametrize(
    ("pinned", "status"), [("z3", 0), ("z3 4.13", 0), ("z3 4.13.0", 0), ("z3 4.1", 1), ("z3 5", 1)]
)
def test_strict_code_accepts_only_the_pinned_solver(
    tmp_path, program, monkeypatch, capsys, toolchain, pinned, status
) -> None:
    _use_solver(tmp_path, monkeypatch, "echo unsat")
    program.write_text(STRICT)
    _project(tmp_path, f'solver = "{pinned}"')
    assert main([str(program)]) == status
    message = f"error[E0429]: sigil.toml asks for the solver {pinned}, and this is z3 4.13.0\n"
    assert capsys.readouterr().err.startswith(message if status else "")
    program.write_text(SOURCE + PROGRAM_END)
    assert main([str(program), "--verify"]) == 0  # Not strict, so any version can prove it.


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ('mode = "lax"', '[verify] mode can only be "strict"'),
        ("solver = 4", '[verify] solver must be "z3" or "cvc5", with a version if you like, as in "z3 4.13"'),
        ('solver = "cvc4"', '[verify] solver must be "z3" or "cvc5", with a version if you like, as in "z3 4.13"'),
        ("level = 1", "unknown [verify] key 'level'; use mode or solver"),
    ],
)
def test_a_wrong_setting_is_an_error(tmp_path, program, capsys, table, message) -> None:
    _project(tmp_path, table)
    assert legacy_command([str(program), "--check"]) == 1
    error = capsys.readouterr().err
    assert message in error
    assert "sigil.toml:5" in error


def test_a_dependency_is_not_verified(tmp_path, program, monkeypatch, capsys, toolchain) -> None:
    asked = _use_solver(tmp_path, monkeypatch, "echo unsat")
    library = tmp_path / "library"
    library.mkdir()
    (library / "sigil.toml").write_text('[package]\nname = "library"\n')
    (library / "tools.sl").write_text(STRICT.partition("\nfn main")[0].replace("pure", "export pure"))
    (tmp_path / "sigil.toml").write_text('[package]\nname = "app"\n\n[dependencies]\nlibrary = { path = "library" }\n')
    program.write_text("import library.tools\n\nfn main() -> None:\n    print(1)\n")
    assert main([str(program), "--verify"]) == 0, capsys.readouterr().err
    assert not asked.exists()


@pytest.mark.parametrize(
    ("body", "answer", "code", "message"),
    [
        ("assert x != x", "sat", "E0425", "cannot prove that `assert x != x` holds"),
        ("ensures result != x", "sat", "E0425", "cannot prove that `ensures result != x` holds"),
        ("assert x != x", "unknown", "E0426", "the solver could not prove or refute that `assert x != x` holds"),
        (
            "requires x < 1\n    requires x > 1",
            "unsat",
            "E0428",
            "the assumptions of 'checkme' can never hold together, so everything would follow from them",
        ),
        (
            "requires x < 1",
            "unknown",
            "E0426",
            "the solver could not decide whether the assumptions of 'checkme' can hold",
        ),
    ],
)
def test_solver_diagnostic_identifies_the_source_obligation(
    tmp_path, program, monkeypatch, capsys, body, answer, code, message
) -> None:
    program.write_text(f"pure fn checkme(x: int32) -> int32:\n    {body}\n    return x\n")
    _use_solver(tmp_path, monkeypatch, f"echo {answer}")
    assert public_command(["check", "--verify", "--format=json", str(program)]) == 0
    (found,) = _diagnostics(capsys)
    assert (found["code"], found["message"]) == (code, message)
    assert (found["line"], found["column"], found["endLine"], found["endColumn"]) == (2, 5, None, None)


@pytest.mark.parametrize("message", ["must change", r"must\nchange", ""])
def test_refuted_ensures_keeps_the_optional_message(tmp_path, program, monkeypatch, capsys, message) -> None:
    program.write_text(f"pure fn f(x: int32) -> int32:\n    ensures result != x, '{message}'\n    return x\n")
    _use_solver(tmp_path, monkeypatch, "echo sat\necho '((v1 0))'")
    assert public_command(["check", "--verify", "--format=json", str(program)]) == 0
    (found,) = _diagnostics(capsys)
    assert found["message"] == "cannot prove that `ensures result != x` holds"
    suffix = f"; the message of the clause is {message!r}" if message else ""
    assert found["note"] == f"counterexample: x = 0{suffix}"
