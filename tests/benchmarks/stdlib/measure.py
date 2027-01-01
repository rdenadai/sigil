"""Check the stdlib workloads, count their allocations and time them. See README.md.

python tests/benchmarks/stdlib/measure.py --flag=--optimize --output new.json
python tests/benchmarks/stdlib/measure.py json_ url_parse --old-compiler ../main
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
from argparse import ArgumentParser
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from run import ROOT, measured, metadata, paired_verdict, positive  # noqa: E402
from stdlib import CASES, Case  # noqa: E402

SCHEMA = "sigil.benchmark-stdlib/1"
# The probe writes one line with the counts at exit, among whatever the program prints to stderr.
ALLOCATIONS = "sigil allocations "


class Side:
    """The programs that one compiler builds with one set of flags."""

    def __init__(self, compiler: Path, flags: list[str], folder: Path, programs: set[str]) -> None:
        self.compiler = compiler
        self.flags = flags
        self.folder = folder
        for program in sorted(programs):
            source = str(HERE / f"{program}.sl")
            command = [sys.executable, "-m", "src.main", source, "--build-dir", str(folder / program), *flags]
            subprocess.run(command, cwd=compiler, check=True, capture_output=True)

    def command(self, case: Case, count: int) -> list[str]:
        return [str(self.folder / case.program / case.program), *case.arguments, str(count)]


def check(name: str, output: bytes, expected: str) -> None:
    if output != expected.encode():
        raise SystemExit(f"{name}: printed {output!r}, not {expected!r}")


def allocated(side: Side, case: Case, count: int, probe: Path) -> tuple[int, int]:
    """The allocation calls of one run, and the bytes that they ask for. The same in every run."""
    command = side.command(case, count)
    # The probe joins the environment of this process, which the program may need: a cleared one would drop
    # LD_LIBRARY_PATH and PATH, and the program would fail to start.
    done = subprocess.run(command, env={**os.environ, "LD_PRELOAD": str(probe)}, capture_output=True, check=True)
    check(" ".join(command), done.stdout, case.expected(count))
    message = done.stderr.decode("utf-8", "replace")
    lines = [line for line in message.splitlines() if line.startswith(ALLOCATIONS)]
    if len(lines) != 1:
        raise SystemExit(f"{' '.join(command)}: printed {message!r}, not one {ALLOCATIONS.strip()!r} line")
    calls, size = (int(word) for word in lines[0][len(ALLOCATIONS) :].split())
    return calls, size


def timed(side: Side, name: str, count: int, output: Path) -> dict[str, float]:
    sample = measured(side.command(CASES[name], count), side.folder, output)
    check(name, output.read_bytes(), CASES[name].expected(count))
    return sample


def measure(names: list[str], sides: list[Side], counts: dict[str, int], pairs: int, folder: Path) -> dict[str, Any]:
    output = folder / "output"
    probe = None
    if sys.platform == "linux":
        probe = folder / "count.so"
        subprocess.run(["cc", "-O2", "-shared", "-fPIC", str(HERE / "count.c"), "-o", str(probe)], check=True)
    found: dict[str, Any] = {name: {"count": counts[name], "sides": [{} for _ in sides]} for name in names}
    for name in names:
        for side, result in zip(sides, found[name]["sides"], strict=True):
            # Also the warm-up: the first run of each program, outside the samples.
            timed(side, name, counts[name], output)
            if probe:
                empty = allocated(side, CASES[name], 0, probe)
                full = allocated(side, CASES[name], counts[name], probe)
                result["allocations"] = {"startup": empty, "run": full}
            result["startup"], result["run"] = [], []
    # The order changes from run to run, so no side is always the first one and meets the colder machine.
    order = random.Random()
    for number in range(pairs):
        for name in order.sample(names, len(names)):
            # The samples of a pair follow each other, so both meet the same machine.
            for index in order.sample(range(len(sides)), len(sides)):
                result = found[name]["sides"][index]
                result["startup"].append(timed(sides[index], name, 0, output))
                result["run"].append(timed(sides[index], name, counts[name], output))
        print(f"round {number + 1} of {pairs}", file=sys.stderr)
    return found


def show(found: dict[str, Any], pairs: int, floor: float) -> None:
    """One line for each case and side. The work is the run without the startup, which does no operation."""
    print(f"{'':34}{'count':>8}{'start ms':>10}{'run ms':>9}{'ns/op':>9}{'peak MiB':>10}{'allocs/op':>11}{'B/op':>9}")
    for name, case in found.items():
        count = case["count"]
        for index, side in enumerate(case["sides"]):
            startup, run = (median(each["cpu_s"] for each in side[kind]) for kind in ("startup", "run"))
            peak = median(each["peak_bytes"] for each in side["run"]) / 2**20
            # The kernel never reports less than the peak of the runner itself.
            memory = f"< {floor / 2**20:.0f}" if peak * 2**20 <= floor * 1.05 else f"{peak:.0f}"
            # The medians are of separate samples, so noise can make the run look shorter than the startup.
            work = max(run - startup, 0.0)
            line = f"{name if index == 0 else '':34}{count:8}{1000 * startup:10.1f}{1000 * run:9.1f}"
            line += f"{1e9 * work / count:9.0f}{memory:>10}"
            if "allocations" in side:
                empty, full = side["allocations"]["startup"], side["allocations"]["run"]
                line += "".join(f"{(full[i] - empty[i]) / count:{width}.2f}" for i, width in ((0, 11), (1, 9)))
            print(line)
        if len(case["sides"]) == 2 and pairs > 1:
            old, new = ([each["cpu_s"] for each in side["run"]] for side in case["sides"])
            ratio, word = paired_verdict(old, new)
            print(f"{'':34}run CPU, new / old: {ratio:.2f} {word}")


def chosen(wanted: list[str]) -> list[str]:
    """The cases whose names start with one of the words, or all of them."""
    for word in wanted:
        if not any(name.startswith(word) for name in CASES):
            raise SystemExit(f"no case starts with {word!r}; the cases are {', '.join(CASES)}")
    return [name for name in CASES if not wanted or name.startswith(tuple(wanted))]


def main() -> None:
    parser = ArgumentParser(description="Measure the stdlib workloads.")
    parser.add_argument("cases", nargs="*", help="the start of the names of cases; default: all")
    parser.add_argument("--pairs", type=positive, default=10, help="samples of each measure (default: 10)")
    parser.add_argument("--count", type=positive, help="operations of each run, in the place of the count of the case")
    parser.add_argument("--output", type=Path, help="write the samples and the metadata to this JSON file")
    parser.add_argument("--flag", action="append", default=[], help="a compiler flag, as --flag=--optimize; repeatable")
    parser.add_argument("--compiler", type=Path, default=ROOT, help="the checkout whose compiler to measure")
    parser.add_argument("--old-compiler", type=Path, help="also measure this checkout, in turns, and compare")
    args = parser.parse_args()
    names = chosen(args.cases)
    counts = {name: args.count or CASES[name].count for name in names}
    compilers = [args.compiler.resolve()]
    if args.old_compiler:
        compilers.insert(0, args.old_compiler.resolve())
    with TemporaryDirectory(prefix="sigil-bench-") as scratch:
        folder = Path(scratch)
        programs = {CASES[name].program for name in names}
        sides = [Side(each, args.flag, folder / str(i), programs) for i, each in enumerate(compilers)]
        floor = measured(["true"], folder, folder / "true.txt")["peak_bytes"]
        found = measure(names, sides, counts, args.pairs, folder)
        about = [metadata(side.compiler, side.flags, floor) for side in sides]
    if args.output:
        args.output.write_text(json.dumps({"schema": SCHEMA, "metadata": about, "cases": found}, indent=1) + "\n")
    for each in about:
        print(f"{each['commit'][:12]} {' '.join(each['flags'])} {each['llvm']} on {each['cpu']}")
    show(found, args.pairs, floor)


if __name__ == "__main__":
    main()
