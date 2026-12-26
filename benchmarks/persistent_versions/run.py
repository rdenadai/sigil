"""Compare `PersistentVector` with a list, when only the last version matters and when every version is kept.

    python benchmarks/persistent_versions/run.py --updates 1 1024 --output versions.json

Needs Linux and the GNU linker, which count the allocations. See ../README.md.
"""

from __future__ import annotations

import json
import os
import sys
from argparse import ArgumentParser
from pathlib import Path
from random import sample
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))

from run import measured, metadata, positive  # noqa: E402

WRAPPED = ",".join(f"--wrap={name}" for name in ("malloc", "calloc", "realloc", "free"))
FLAGS = ["--optimize", f"--link-arg={HERE / 'allocations.c'}", f"--link-arg=-Wl,{WRAPPED}"]
SCHEMA = "sigil.benchmarks.persistent_versions/1"
KINDS = ("vector", "list")
NUMBERS = ("update_ns", "read_ns", "allocations", "added_bytes")


def model(size: int, rounds: int, updates: int, versions: str) -> str:
    """The sum of the last version, the sum of all older ones, and their number."""
    stride = size // updates
    values = list(range(size))
    older = 0
    for step in range(rounds):
        older += sum(values)
        for index in range(step % stride, updates * stride, stride):
            values[index] = step + 1
    return f"{sum(values)} {older} {rounds}" if versions == "many" else f"{sum(values)} 0 0"


def compile_program(kind: str, scratch: Path) -> Path:
    command = [sys.executable, "-m", "src.main", str(HERE / f"{kind}.sl"), "--build-dir", str(scratch / kind), *FLAGS]
    measured(command, ROOT, scratch / "compile.txt")
    return scratch / kind / kind


def run(program: Path, arguments: list[str], expected: str, scratch: Path) -> dict[str, int]:
    output = scratch / "run.txt"
    measured([str(program), *arguments], scratch, output)
    numbers, sums = output.read_text().splitlines()
    if sums != expected:
        raise SystemExit(f"{program.name} {' '.join(arguments)} printed {sums!r}; the model says {expected!r}")
    return dict(zip(NUMBERS, map(int, numbers.split()), strict=True))


def show(report: dict[str, Any]) -> None:
    size, rounds = report["size"], report["rounds"]
    print(f"{size} elements, {rounds} rounds, load {median(report['metadata']['load']):.1f}")
    print(f"{'updates':>8} {'versions':9}{'':8}{'ns/update':>11}{'allocs/round':>14}{'KiB/round':>11}{'ns/read':>9}")
    for case in report["cases"]:
        for kind in KINDS:
            update, read, calls, added = (median(each[name] for each in case[kind]) for name in NUMBERS)
            print(
                f"{case['updates']:8} {case['versions']:9}{kind:8}{update / rounds / case['updates']:11.1f}"
                f"{calls / rounds:14.1f}{added / rounds / 1024:11.1f}{read / size:9.1f}"
            )


def main() -> None:
    parser = ArgumentParser(description="Compare PersistentVector with a list.")
    parser.add_argument("--size", type=positive, default=32768, help="elements (default: 32768)")
    parser.add_argument("--rounds", type=positive, default=64, help="versions that are made (default: 64)")
    parser.add_argument("--updates", type=positive, nargs="+", help="elements that change in each round")
    parser.add_argument("--repeats", type=positive, default=5, help="samples of each measure (default: 5)")
    parser.add_argument("--output", type=Path, help="write the samples and the metadata to this JSON file")
    options = parser.parse_args()
    # One element, some, one in each leaf of 32, and all.
    counts = options.updates or [1, 64, max(options.size // 32, 1), options.size]
    if max(counts) > options.size:
        parser.error("--updates cannot be more than --size")
    cases: list[dict[str, Any]] = [
        {"updates": updates, "versions": versions, "vector": [], "list": []}
        for updates in counts
        for versions in ("one", "many")
    ]
    with TemporaryDirectory(prefix="sigil-versions-") as folder:
        scratch = Path(folder)
        programs = {kind: compile_program(kind, scratch) for kind in KINDS}
        expected = [model(options.size, options.rounds, case["updates"], case["versions"]) for case in cases]
        loads = []
        for _ in range(options.repeats):
            loads.append(round(os.getloadavg()[0], 2))
            for number in sample(range(len(cases)), len(cases)):
                case = cases[number]
                arguments = [str(options.size), str(options.rounds), str(case["updates"]), case["versions"]]
                for kind in sample(KINDS, len(KINDS)):
                    case[kind].append(run(programs[kind], arguments, expected[number], scratch))
        floor = measured(["true"], scratch, scratch / "true.txt")["peak_bytes"]
        about = {**metadata(ROOT, FLAGS[:1], floor), "load": loads}
    report = {"schema": SCHEMA, "metadata": about, "size": options.size, "rounds": options.rounds, "cases": cases}
    show(report)
    if options.output:
        options.output.write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
