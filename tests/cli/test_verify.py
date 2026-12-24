"""`--verify` on the command line, with a solver that the test writes.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.cli.command import main as sigil
from src.main import main
from src.verification import solver as solver_module

ROOT = Path(__file__).parents[2]
SOURCE = """pure fn next(x: int32) -> int32:
    return x + 1
"""


@pytest.fixture
def program(tmp_path: Path) -> Path:
    path = tmp_path / "program.sl"
    path.write_text(SOURCE)
    return path


def _use_solver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str) -> Path:
    """Put a `z3` on PATH that keeps its input and then runs a shell script."""
    folder = tmp_path / "bin"
    folder.mkdir()
    solver = folder / "z3"
    solver.write_text(f'#!/bin/sh\n/bin/cat > "{folder}/input.smt2"\n{script}\n')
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
    assert text.startswith("(set-option :produce-models true)\n(set-option :rlimit 3000000)\n(set-logic QF_BV)\n")
    assert text.endswith(
        "(assert (not (= ((_ sign_extend 1) t2) (bvadd ((_ sign_extend 1) v1) "
        "((_ sign_extend 1) (_ bv1 32))))))\n(check-sat)\n(get-value (v1))\n"
    )
    assert not (program.parent / "build").exists()


def test_a_refuted_check_is_a_warning_with_a_counterexample(tmp_path, program, monkeypatch, capsys) -> None:
    _use_solver(tmp_path, monkeypatch, "echo sat\necho '((v1 #x7fffffff))'")
    assert main([str(program), "--check", "--verify"]) == 0
    assert capsys.readouterr().err == (
        "verified 0 function(s), 1 not proven, 0 not verified\n"
        "warning[E0425]: cannot prove that this sum fits int32\n"
        "  --> program.sl:2:14\n"
        "   |\n"
        " 2 |     return x + 1\n"
        "   |              ^\n"
        "   = note: counterexample: x = 2147483647\n"
    )


def test_json_has_the_verify_stage(tmp_path, program, monkeypatch, capsys) -> None:
    _use_solver(tmp_path, monkeypatch, "echo sat\necho '((v1 #xffffffff))'")
    assert main([str(program), "--check", "--verify", "--format=json"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    (found,) = json.loads(captured.out)["diagnostics"]
    assert (found["stage"], found["severity"], found["code"], found["line"]) == ("verify", "warning", "E0425", 2)
    assert found["note"] == "counterexample: x = -1"


def test_an_undecided_check_names_the_limit(tmp_path, program, monkeypatch, capsys) -> None:
    _use_solver(tmp_path, monkeypatch, "echo unknown\necho '(error \"model is not available\")'")
    assert main([str(program), "--check", "--verify", "--format=json"]) == 0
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
    assert main([str(program), "--check", "--verify"]) == 1
    error = capsys.readouterr().err
    assert error.startswith("error[E0429]: the solver '")
    assert message in error


def test_a_missing_solver_is_named(tmp_path, program, monkeypatch, capsys) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    assert main([str(program), "--check", "--verify"]) == 1
    assert capsys.readouterr().err == (
        "error[E0429]: verification needs the solver `z3`, which is not on PATH\n"
        "   = help: Install z3, or leave out `--verify`\n"
    )
    assert main([str(program), "--check", "--verify", "--format=json"]) == 0
    (found,) = _diagnostics(capsys)
    assert (found["code"], found["severity"], found["line"]) == ("E0429", "error", None)
    # A build stops too: it was asked for a proof that it cannot try.
    assert main([str(program), "--verify"]) == 1


def test_an_error_of_the_program_comes_before_any_proof(tmp_path, program, monkeypatch, capsys) -> None:
    asked = _use_solver(tmp_path, monkeypatch, "echo unsat")
    program.write_text(SOURCE + "let broken: int32 = 'text'\n")
    assert main([str(program), "--check", "--verify"]) == 1
    assert "E0300" in capsys.readouterr().err
    assert not asked.exists()


def test_the_check_command_verifies(tmp_path, program, monkeypatch, capsys) -> None:
    _use_solver(tmp_path, monkeypatch, "echo unsat")
    assert sigil(["check", "--verify", str(program)]) == 0
    assert capsys.readouterr().err == "verified 1 function(s), 0 not proven, 0 not verified\n"


def test_tests_are_not_verified(program, capsys) -> None:
    assert main([str(program), "--test", "--verify"]) == 1
    assert "--test cannot be combined with" in capsys.readouterr().err


def test_a_check_without_verify_does_not_load_the_verifier(program) -> None:
    code = (
        "import sys; from src.main import main; main(sys.argv[1:]);"
        "print([name for name in sys.modules if name.startswith('src.verification')])"
    )
    command = [sys.executable, "-c", code, str(program), "--check"]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True)
    assert (done.stdout, done.stderr) == ("[]\n", "")
