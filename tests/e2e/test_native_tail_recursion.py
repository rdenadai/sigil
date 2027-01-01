"""Deep steps and ordinary recursion for docs/examples/04-expert/30d-tail-recursion.sl."""

import os
import select
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("optimize", [False, True])
def test_scalar_tail_paths(tmp_path: Path, optimize: bool) -> None:
    result = run_program(
        tmp_path,
        """fn total(n: int64, acc: int64 = 0) -> int64:
    requires n >= 0
    decreases n
    let next = n - 1
    return n == 0 ? acc : total(next, acc + n)

fn swap(n: int32, a: int32, b: int32, pair: int32 = 10 * a + b) -> None:
    if n == 0:
        print(pair)
        return
    swap(n - 1, b=a, a=b)

fn mixed(n: int32) -> int32:
    if n == 0:
        return 0
    if n == 1:
        return 1 + mixed(0)
    return mixed(n - 1)

fn mark(value: int32) -> int32:
    print(value)
    return value

fn step(n: int32, a: int32, b: int32, extra: int32 = 10 * a + b) -> int32:
    if n == 0:
        return extra
    return step(n - 1, b=mark(a), a=mark(b))

fn main() -> None:
    print(step(1, 3, 8, 100))
    print(total(10000000))
    swap(1000001, 3, 8)
    print(mixed(1000000))
""",
        capture_native_output=True,
        optimize=optimize,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["3", "8", "83", "50000005000000", "83", "1"]


@pytest.mark.parametrize("failed", ["f(n)", "1 + f(n)"])
def test_measure_survives_transfer_and_ordinary_call(tmp_path: Path, failed: str) -> None:
    source = f"""fn f(n: int32) -> int32:
    requires n > 0
    decreases n
    if n == 1:
        return {failed}
    return f(n - 1)

fn main() -> None:
    print(f(500000))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == -6
    assert result.stderr.splitlines() == [
        "contract violated: decreases n: the value did not get smaller",
        "  --> program.sl:3:5",
        f"  caller: program.sl:5:{source.splitlines()[4].index('f(') + 1}",
        "  blame: function",
    ]


def test_verified_edge_does_not_suppress_its_sibling(tmp_path: Path) -> None:
    if not shutil.which("z3"):
        pytest.skip("needs z3")
    source = tmp_path / "proof.sl"
    source.write_text("""pure fn walk(n: int32, by: int32) -> int32:
    requires n >= 0
    decreases n
    if n == 0:
        return 0
    if n == 1:
        return walk(n - by, by)
    return walk(n - 1, by)

fn main() -> None:
    print(walk(1000000, 1))
    print(walk(10, 0))
""")
    built = compile_program(source, tmp_path, "--verify=remove")
    assert built.returncode == 0, built.stderr
    ir = (tmp_path / "proof.ll").read_text()
    if os.environ.get("SIGIL_STANDALONE_E2E"):
        # The native emitter shares the entry block. Both transfers must
        # save the new measure, but only the proven site can skip checks.
        # As the reference: the proven edge, the two calls of `main`, an overflow and the sign of the measure.
        assert "removed 5 check(s)" in built.stderr
        assert ir.count("call { i32, i1 } @llvm.ssub.with.overflow.i32") == 1  # `n - by`; `n - 1` is proven
        assert ir.count("store i1 true, ptr %tail.proved") == 1
        assert ir.count("store i1 false, ptr %tail.proved") == 2  # initial entry and unproved edge
        assert ir.count("br label %tail.entry") == 3
        assert "label %tail.kept, label %tail.again" in ir
        assert "tail.again:" in ir
        assert "tail.kept:" in ir
    else:
        assert ir.count('call void @"sigil__walk$contract$again$tail"') == 1
        assert ir.count('call i64 @"sigil__walk$contract$kept$tail"') == 2
    result = subprocess.run([tmp_path / "proof"], capture_output=True, text=True, timeout=15)
    assert result.returncode == -6
    assert result.stdout == "0\n"
    assert "caller: proof.sl:7:16" in result.stderr


def test_repeated_scopes_under_asan(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn walk(n: int32) -> int32:
    if n == 0:
        return 0
    if n == 1:
        let items: list[int32] = [n]
        print(items.len())
    return walk(n - 1)

fn main() -> None:
    print(walk(250000))
""",
        "1\n0\n",
    )


@pytest.mark.parametrize("optimize", [False, True])
@pytest.mark.parametrize("emit", [True, False], ids=["printing", "silent"])
def test_zero_argument_recursion_stays_live(tmp_path: Path, optimize: bool, emit: bool) -> None:
    source = tmp_path / "tick.sl"
    effect = "    print('tick')\n" if emit else ""
    source.write_text(f"""fn tick() -> None:
{effect}    tick()

fn main() -> None:
    tick()
""")
    flags = ["--optimize"] if optimize else []
    built = compile_program(source, tmp_path, *flags)
    assert built.returncode == 0, built.stderr
    with subprocess.Popen([tmp_path / "tick"], stdout=subprocess.PIPE) as child:
        try:
            if emit:
                # Drain only a bounded prefix. A stalled or silent loop must fail.
                assert child.stdout is not None
                expected = b"tick\n" * 16384
                deadline = time.monotonic() + 15
                received = 0
                while received < len(expected):
                    remaining = deadline - time.monotonic()
                    assert remaining > 0 and select.select([child.stdout], [], [], remaining)[0]
                    chunk = os.read(child.stdout.fileno(), min(8192, len(expected) - received))
                    assert chunk and chunk == expected[received : received + len(chunk)]
                    received += len(chunk)
                assert child.poll() is None
            else:
                with pytest.raises(subprocess.TimeoutExpired):
                    child.wait(timeout=0.5)
        finally:
            child.kill()
            child.wait()
