"""Exercise the native CLI's solver protocol without installing a test solver."""

import json
import os
from pathlib import Path
import subprocess

import pytest


@pytest.mark.parametrize("legacy", [False, True])
def test_native_verification_reports_counterexample(native_check_binary: Path, tmp_path: Path, legacy: bool) -> None:
    source = tmp_path / "limits.sl"
    source.write_text("pure fn increment(value: int32) -> int32:\n    return value + 1\n", encoding="utf-8")
    solver = tmp_path / "z3"
    solver.write_text(
        """#!/bin/sh
if [ "$1" = '--version' ]; then
    printf 'Z3 version 4.13.3\n'
else
    [ "$1" = '-in' ] || exit 2
    /bin/cat > query.smt2
    printf 'sat\n((v1 2147483647))\n'
fi
""",
        encoding="utf-8",
    )
    solver.chmod(0o755)
    entry = ["legacy", "--check"] if legacy else ["check"]
    result = subprocess.run(
        [native_check_binary, *entry, "--verify", "--format=json", source.name],
        cwd=tmp_path,
        env=os.environ | {"PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert (result.returncode, result.stderr) == (0, "")
    (diagnostic,) = json.loads(result.stdout)["diagnostics"]
    assert (diagnostic["stage"], diagnostic["code"], diagnostic["line"], diagnostic["column"]) == (
        "verify",
        "E0425",
        2,
        18,
    )
    assert diagnostic["note"] == "counterexample: value = 2147483647"
    query = (tmp_path / "query.smt2").read_text(encoding="utf-8")
    assert "(set-option :rlimit 1000000)" in query
    assert "(get-value (v1))" in query


def test_native_verification_keeps_branch_conditions_in_obligations(native_check_binary: Path, tmp_path: Path) -> None:
    source = tmp_path / "guard.sl"
    source.write_text(
        """@verify(strict)
pure fn guarded(value: int32) -> int32:
    if value == 2147483647:
        return value
    return value + 1
""",
        encoding="utf-8",
    )
    solver = tmp_path / "z3"
    solver.write_text(
        """#!/bin/sh
if [ "$1" = '--version' ]; then
    printf 'Z3 version 4.13.3\n'
else
    /bin/cat > query.smt2
    printf 'unsat\n'
fi
""",
        encoding="utf-8",
    )
    solver.chmod(0o755)
    checked = subprocess.run(
        [native_check_binary, "check", "--verify", "--format=json", source.name],
        cwd=tmp_path,
        env=os.environ | {"PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []
    query = (tmp_path / "query.smt2").read_text(encoding="utf-8")
    # The overflow is asked about on the way past the guard only.
    assert "(define-fun t2 () Bool (= v1 (_ bv2147483647 32)))" in query
    assert "(define-fun t3 () Bool (not t2))" in query
    assert "(assert t3)" in query


@pytest.mark.e2e
def test_native_removal_keeps_an_unproven_overflow_guard(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "checks.sl"
    source.write_text(
        """pure fn bounded(value: int32) -> int32:
    if value < 2147483647:
        return value + 1
    return value

pure fn unbounded(value: int32) -> int32:
    return value + 1

fn main() -> None:
    print(bounded(2147483647))
    print(bounded(-5))
    print(unbounded(9))
""",
        encoding="utf-8",
    )
    compiler, environment = standalone_linker
    solver = Path(environment["PATH"]) / "z3"
    solver.write_text(
        """#!/bin/sh
if [ "$1" = '--version' ]; then
    printf 'Z3 version 4.13.3\n'
elif /bin/grep -Fq '(bvslt v1 (_ bv2147483647 32))'; then
    printf 'unsat\n'
else
    printf 'sat\n((v1 2147483647))\n'
fi
""",
        encoding="utf-8",
    )
    solver.chmod(0o755)
    builds = []
    for mode in ("normal", "verified"):
        directory = tmp_path / mode
        flags = ["--verify=remove"] if mode == "verified" else []
        built = subprocess.run(
            [compiler, "build", "--keep-intermediates", f"--build-dir={directory}", *flags, source.name],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert built.returncode == 0, built.stderr
        builds.append((directory / "checks.ll").read_text(encoding="utf-8"))
        program = subprocess.run([directory / "checks"], capture_output=True, text=True, timeout=10, check=False)
        assert (program.returncode, program.stdout, program.stderr) == (0, "2147483647\n-4\n10\n", "")
    guard = "call { i32, i1 } @llvm.sadd.with.overflow.i32"
    assert builds[0].count(guard) == 2
    assert builds[1].count(guard) == 1


def test_native_verify_chains_guard_later_operands_and_keep_unproven_negation(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    from shutil import which

    solver = which("z3")
    if solver is None:
        pytest.skip("requires z3")
    compiler, environment = standalone_linker
    (Path(environment["PATH"]) / "z3").symlink_to(solver)
    source = tmp_path / "checked.sl"
    source.write_text(
        """pure fn bounded(n: int8) -> int8:
    requires 0 <= n < 9
    return -n + (n + n)

pure fn unbounded(n: int8) -> int8:
    return -n

pure fn safe(n: int8) -> bool:
    return 0 < n < 100 // n

fn main() -> None:
    print(bounded(4))
    print(safe(0))
    print(unbounded(-128))
""",
        encoding="utf-8",
    )
    built = subprocess.run(
        [compiler, "build", "--verify=remove", f"--build-dir={tmp_path}", source.name],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    assert "verified 2 function(s), 2 not proven, 0 not verified; removed 6 check(s)" in built.stdout + built.stderr
    done = subprocess.run([tmp_path / "checked"], capture_output=True, text=True, timeout=15, check=False)
    assert done.returncode < 0
    assert done.stdout == "4\nfalse\n"
    assert "integer overflow" in done.stderr


def test_native_string_match_preserves_guard_order_and_identity(native_check_binary: Path, tmp_path: Path) -> None:
    import shutil

    if not shutil.which("z3"):
        pytest.skip("requires z3")
    source = tmp_path / "strings.sl"
    source.write_text(
        """pure fn classify(text: string, active: bool) -> int32:
    ensures (result == 1) == (active and (text == 'a' or text == 'b'))
    ensures (result == 2) == (not active and text == 'a')
    ensures result != 3 or text.len() == 0
    return match text:
        'a' or 'b' if active => 1
        'a' => 2
        '' => 3
        _ => 0

pure fn empty(text: string) -> bool:
    ensures result == (text == '')
    return text.len() == 0

pure fn same_size(text: string) -> bool:
    ensures result == (text == 'a')
    return text.len() == 1
""",
        encoding="utf-8",
    )
    result = subprocess.run(
        [native_check_binary, "check", "--verify", "--format=json", source.name],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert (result.returncode, result.stderr) == (0, "")
    (diagnostic,) = json.loads(result.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"]) == ("E0425", 16)
    assert diagnostic["note"] == "counterexample: text = '...' with 1 character"


def test_native_verified_list_reads_keep_unproven_bounds(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    from shutil import which

    solver = which("z3")
    if solver is None:
        pytest.skip("requires z3")
    compiler, environment = standalone_linker
    (Path(environment["PATH"]) / "z3").symlink_to(solver)
    source = tmp_path / "reads.sl"
    source.write_text(
        """pure fn safe(xs: list[int32], i: int64) -> int32:
    if 0 <= i < xs.len():
        return xs.get(i)
    return 0

pure fn pair(n: int32) -> int32:
    ensures result == n
    let xs = [n, 1]
    let alias = xs
    return alias.get(0)

fn immediate(xs: list[int32]) -> int32:
    if xs.len() > 1:
        return xs.get(1)
    return 0

fn after_write(xs: list[int32]) -> int32:
    if xs.len() > 1:
        xs.clear()
        return xs.get(1)
    return 0

pure fn unsafe_read(xs: list[int32], i: int64) -> int32:
    return xs.get(i)

fn main() -> None:
    print(safe([5, 8], 1))
    print(safe([], 0))
    print(safe([9], -1))
    print(pair(42))
    print(immediate([3, 5]))
    print(after_write([]))
    print(unsafe_read([9], 1))
""",
        encoding="utf-8",
    )
    modules = []
    for mode in ("normal", "verified"):
        directory = tmp_path / mode
        flags = ["--verify=remove"] if mode == "verified" else []
        build = subprocess.run(
            [compiler, "build", "--keep-intermediates", f"--build-dir={directory}", *flags, source.name],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert build.returncode == 0, build.stdout + build.stderr
        modules.append((directory / "reads.ll").read_text(encoding="utf-8"))
        run = subprocess.run([directory / "reads"], capture_output=True, text=True, timeout=10, check=False)
        assert run.returncode != 0
        assert run.stdout == "8\n0\n0\n42\n5\n0\n"
        assert "list.get" in run.stderr
    access = "call i8 @.sigil.list.get.i32("
    # Only verified functions lose a check, as in the reference.
    assert [module.count(access) for module in modules] == [5, 3]


@pytest.mark.parametrize("caller_first", [True, False])
@pytest.mark.parametrize("valid", [True, False])
def test_only_proved_lemmas_supply_facts_in_either_declaration_order(
    native_check_binary: Path, tmp_path: Path, caller_first: bool, valid: bool
) -> None:
    import shutil

    if shutil.which("z3") is None:
        pytest.skip("requires z3")
    caller = """lemma fn user(n: int32) -> None:
    requires n > 0
    ensures n > 0
    positive(n)
    return
"""
    lemma = """lemma fn positive(x: int32) -> None:
    requires x > 0
    ensures x > 0
    return
"""
    if not valid:
        lemma = lemma.replace("ensures x > 0", "ensures x > 1")
    source = tmp_path / "main.sl"
    source.write_text("\n".join([caller, lemma] if caller_first else [lemma, caller]))
    checked = subprocess.run(
        [native_check_binary, "check", "--verify", "--format=json", source],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    issues = json.loads(checked.stdout)["diagnostics"]
    if valid:
        assert issues == []
    else:
        assert {issue["code"] for issue in issues} == {"E0425"}
        assert any("give no fact" in issue["message"] for issue in issues)


@pytest.mark.e2e
def test_implicit_strict_build_checks_proofs_without_a_summary(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    from shutil import which

    from tests.frontend.native_linker import invoke

    solver = which("z3")
    if solver is None:
        pytest.skip("requires z3")
    _, environment = standalone_linker
    (Path(environment["PATH"]) / "z3").symlink_to(solver)
    source = tmp_path / "strict.sl"
    source.write_text(
        """@verify(strict)
pure fn safe(value: int32) -> int32:
    return value + 0

fn main():
    print(safe(42))
""",
        encoding="utf-8",
    )
    implicit = invoke(standalone_linker, source, "build", str(source))
    assert (implicit.returncode, implicit.stdout, implicit.stderr) == (0, "", "")
    explicit = invoke(standalone_linker, source, "build", "--verify", str(source))
    assert explicit.returncode == 0
    assert explicit.stderr == "verified 1 function(s), 0 not proven, 0 not verified\n"
    source.write_text(source.read_text().replace("value + 0", "value + 1"), encoding="utf-8")
    failed = invoke(standalone_linker, source, "build", str(source))
    assert failed.returncode == 1
    assert "error[E0425]" in failed.stderr
    assert "function(s)" not in failed.stderr
