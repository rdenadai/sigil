"""`--verify=remove` of the native compiler takes out the checks that the Python reference takes out, and no other one.

Each program is built by both, which must report the same number of removed checks, and the native program runs with and
without removal, which must do the same: a check that stays still stops it.
"""

import os
from pathlib import Path
import re
from shutil import which
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]

HALF = "pure fn half(n: int32) -> int32:\n    requires n >= 0\n    ensures 0 <= result <= n\n    return n // 2\n\n"

# A source, the number of removed checks, and what the program that stops says.
PROGRAMS = {
    "calls": (
        HALF + "pure fn f(n: int32) -> int32:\n    requires n > 0\n    return half(n) + half(n - 2)\n\n"
        "fn main() -> None:\n    print(f(3))\n    print(half(int32(input())))\n",
        5,
        "requires n >= 0",
    ),
    "unproven ensures": (
        "pure fn wrong(n: int32) -> int32:\n    ensures result > 0\n    return n\n\n"
        "pure fn f(n: int32) -> int32:\n    ensures result >= 0\n    return wrong(n)\n\n"
        "fn main() -> None:\n    print(f(0))\n",
        1,
        "ensures result > 0",
    ),
    "asserts": (
        "pure fn f(a: int32) -> int32:\n    assert a > 5\n    assert a > 4\n    return 9 % a\n\n"
        "fn main() -> None:\n    print(f(0))\n",
        0,
        "assert a > 5",
    ),
    "assert that calls": (
        "fn noisy(n: int32) -> bool:\n    print(n)\n    return true\n\n"
        "fn f(n: int32) -> int32:\n    requires n > 0\n    assert noisy(n)\n    assert n != 0\n    return n\n\n"
        "fn main() -> None:\n    print(f(3))\n    print(f(int32(input())))\n",
        2,
        "requires n > 0",
    ),
    "loop": (
        "pure fn f(n: int32) -> int32:\n    requires n > 0\n    let i = n\n    loop i > 0:\n"
        "        invariant i >= 0\n        invariant i != 7\n        decreases i\n        i -= 1\n    return i\n\n"
        "fn main() -> None:\n    print(f(3))\n    print(f(9))\n",
        6,
        "invariant i != 7",
    ),
    "recursion": (
        "pure fn f(n: int32) -> int32:\n    requires n >= 0\n    decreases n\n    return n == 0 ? 0 : f(n - 1)\n\n"
        "fn main() -> None:\n    print(f(1000000))\n    print(f(int32(input())))\n",
        3,
        "requires n >= 0",
    ),
    "recursion without a tail call": (
        "pure fn f(n: int32) -> int32:\n    requires 0 <= n <= 1000\n    decreases n\n"
        "    return n == 0 ? 0 : f(n - 1) + 1\n\n"
        "fn main() -> None:\n    print(f(1000))\n    print(f(int32(input())))\n",
        3,
        "requires 0 <= n <= 1000",
    ),
    "negative measure": (
        "pure fn f(n: int32) -> int32:\n    requires -100 < n < 100\n    decreases n\n"
        "    return n <= 0 ? 0 : f(n - 2)\n\nfn main() -> None:\n    print(f(1))\n",
        3,
        "the value is negative",
    ),
    "measure that grows": (
        "pure fn f(n: int32, by: int32) -> int32:\n    requires 0 <= by <= n\n    decreases n\n"
        "    return n < 9 ? 0 : f(n - by, 0)\n\nfn main() -> None:\n    print(f(10, 1))\n    print(f(10, 0))\n",
        4,
        "did not get smaller",
    ),
    "refinement": (
        "type Small = int32 where value < 9\n\npure fn f(n: int32) -> int32:\n    requires n < 5\n"
        "    let a = Small(n)\n    let b = Small(n + 3)\n    let c = Small(n + 9)\n    return 1\n\n"
        "fn main() -> None:\n    print(f(-20))\n    print(f(0))\n",
        6,
        "Small requires value < 9",
    ),
    "condition of a type": (
        "type Kept = int32 where 100 // value > 1\n\npure fn f(x: int32) -> int32:\n    requires x > 0\n"
        "    return int32(Kept(x))\n\nfn main() -> None:\n    print(f(3))\n    print(int32(Kept(0)))\n",
        1,
        "division by zero",
    ),
    "record": (
        "record Range:\n    low: int32\n    high: int32\n    invariant low <= high\n\n"
        "pure fn good(n: int32) -> int32:\n    requires 0 < n < 9\n    let r = Range { low: 0, high: n }\n"
        "    return r.high\n\n"
        "pure fn bad(n: int32) -> int32:\n    let r = Range { low: 0, high: n }\n    return r.high\n\n"
        "fn main() -> None:\n    print(good(3))\n    print(bad(-1))\n",
        2,
        "low <= high",
    ),
    # A loop computes its measure twice: to test it, and to compare it. Each place has its own checks and proofs.
    "measure with arithmetic": (
        "fn first_multiple(of: int32, above: int32) -> int32:\n    requires 0 < of <= 1000 and 0 <= above <= 1000\n"
        "    let candidate = above\n    loop:\n        decreases above + of - candidate\n        candidate += 1\n"
        "        if candidate % of == 0:\n            break\n    return candidate\n\n"
        "fn main() -> None:\n    print(first_multiple(7, 30))\n    print(first_multiple(int32(input()), 0))\n",
        5,
        "requires 0 < of <= 1000",
    ),
    "call of a module": (
        "import helper\n\npure fn f(n: int32) -> int32:\n    requires 0 < n < 8\n"
        "    return helper.half(n) + helper.half(n - 1)\n\n"
        "fn main() -> None:\n    print(f(3))\n    print(helper.half(int32(input())))\n",
        7,
        "requires n >= 0",
    ),
    # A `match` statement is not known to end, so no check of a contract goes in a function that calls it.
    "call of a function with a match": (
        "fn log(n: int32) -> None:\n    requires n > 0\n    match n:\n        1 => print(1)\n        _ => print(n)\n\n"
        "fn f(n: int32) -> int32:\n    requires n > 0\n    log(n)\n    return n\n\n"
        "fn main() -> None:\n    print(f(3))\n    print(f(int32(input())))\n",
        0,
        "requires n > 0",
    ),
    "a clause that is true": (
        "pure fn same(n: int32) -> int32:\n    requires true\n    ensures true\n    return n\n\n"
        "pure fn f(n: int32) -> int32:\n    requires n > 0\n    return same(n)\n\n"
        "fn main() -> None:\n    print(f(3))\n    print(f(int32(input())))\n",
        0,
        "requires n > 0",
    ),
}
# The other module of the program that imports one.
HELPER = "export " + HALF


@pytest.mark.e2e
@pytest.mark.parametrize("name", PROGRAMS)
def test_removes_what_the_reference_removes(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, name: str
) -> None:
    solver = which("z3")
    if solver is None:
        pytest.skip("requires z3")
    compiler, environment = standalone_linker
    (Path(environment["PATH"]) / "z3").symlink_to(solver)
    program, removed, stop = PROGRAMS[name]
    source = tmp_path / "program.sl"
    source.write_text(program, encoding="utf-8")
    (tmp_path / "helper.sl").write_text(HELPER, encoding="utf-8")

    # The reference must not run a native stage of the environment of the tests.
    python = {key: value for key, value in os.environ.items() if not key.startswith("SIGIL_NATIVE")}

    def built(command: list[str], directory: str, where: Path, env: dict[str, str]) -> str:
        done = subprocess.run(
            [*command, f"--build-dir={tmp_path / directory}", str(source)],
            cwd=where,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout + done.stderr

    reference = built([sys.executable, "-m", "src.main", "--verify=remove"], "reference", ROOT, python)
    plain = built([str(compiler), "build"], "plain", tmp_path, environment)
    native = built([str(compiler), "build", "--verify=remove"], "native", tmp_path, environment)
    counts = [re.search(r"removed (\d+) check\(s\)", said) for said in (reference, native)]
    assert [found and int(found[1]) for found in counts] == [removed, removed], plain + native
    runs = [
        subprocess.run(
            [tmp_path / directory / "program"], input="-4\n", capture_output=True, text=True, timeout=30, check=False
        )
        for directory in ("plain", "native")
    ]
    assert (runs[0].returncode, runs[0].stdout, runs[0].stderr) == (runs[1].returncode, runs[1].stdout, runs[1].stderr)
    assert runs[1].returncode != 0
    assert stop in runs[1].stderr
