"""Measure the Sigil programs of `benchmarks/programs`, or compare two earlier measurements.

    python benchmarks/run.py --output new.json --flag=--optimize
    python benchmarks/run.py --compare old.json new.json

Each program is checked against its Python model before anything is measured. See README.md.
"""

from __future__ import annotations

import json
import os
import platform
import random
import subprocess
import sys
import time
from argparse import ArgumentParser, Namespace
from datetime import UTC, datetime
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from models import WORKLOADS

HERE = Path(__file__).resolve().parent
SCHEMA = "sigil.benchmarks/1"
# Two runs of the same build differ by about this much, even when the samples inside each run agree.
SMALLEST_DIFFERENCE = 0.03

# Work that no change of Sigil touches. Its time shows how fast the machine itself was.
REFERENCE = [sys.executable, "-I", "-c", "sum(number * number for number in range(3_000_000))"]

Sample = dict[str, float]


def measured(command: list[str], cwd: Path, output: Path) -> Sample:
    """Run a command to its end: its wall and CPU seconds and its peak memory, with those of the processes it waited for."""
    with output.open("wb") as file:
        started = time.perf_counter()
        process = subprocess.Popen(command, cwd=cwd, stdout=file, stderr=subprocess.STDOUT)
        # Not `getrusage(RUSAGE_CHILDREN)`: its peak is the largest of all the children so far.
        _, status, usage = os.wait4(process.pid, 0)
        wall = time.perf_counter() - started
    process.returncode = os.waitstatus_to_exitcode(status)
    if process.returncode != 0:
        raise SystemExit(f"{' '.join(command)}\nexit status {process.returncode}\n{output.read_text()}")
    unit = 1 if sys.platform == "darwin" else 1024
    return {"wall_s": wall, "cpu_s": usage.ru_utime + usage.ru_stime, "peak_bytes": usage.ru_maxrss * unit}


class Workload:
    """One program at one size, compiled by one compiler with one set of flags."""

    def __init__(self, name: str, size: int, compiler: Path, flags: list[str], scratch: Path) -> None:
        self.name = name
        self.size = size
        # In a process of its own: the memory of a model would raise the smallest peak that this one can measure.
        model = [sys.executable, str(HERE / "models.py"), name, str(size)]
        self.expected = subprocess.run(model, stdout=subprocess.PIPE, text=True, check=True).stdout.strip()
        self._compiler = compiler
        self._flags = flags
        self._scratch = scratch
        self._builds = 0
        self.samples: dict[str, list[Sample]] = {"compile": [], "run": []}

    def compile(self) -> Sample:
        # A new folder for each build: the compiler would take an unchanged program from the cache of the folder.
        self._builds += 1
        build = self._scratch / f"{self.name}-{self._builds}"
        source = HERE / "programs" / f"{self.name}.sl"
        command = [sys.executable, "-m", "src.main", str(source), "--build-dir", str(build), *self._flags]
        sample = measured(command, self._compiler, self._scratch / "compile.txt")
        self._program = build / self.name
        return sample

    def run(self) -> Sample:
        output = self._scratch / "run.txt"
        sample = measured([str(self._program), str(self.size)], self._scratch, output)
        printed = output.read_text().strip()
        if printed != self.expected:
            raise SystemExit(f"{self.name} {self.size} printed {printed!r}; the model says {self.expected!r}")
        return sample


def first_line(command: list[str], cwd: Path) -> str:
    """The first line with a version in what a command prints."""
    try:
        done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)
    except OSError:
        return "unknown"
    lines = [line.strip() for line in done.stdout.splitlines()]
    return next((line for line in lines if "version" in line), lines[0] if lines else "unknown")


def cpu_model() -> str:
    try:
        lines = Path("/proc/cpuinfo").read_text().splitlines()
    except OSError:
        return platform.processor() or "unknown"
    return next((line.split(":", 1)[1].strip() for line in lines if line.startswith("model name")), platform.machine())


def metadata(compiler: Path, flags: list[str], memory_floor: float) -> dict[str, Any]:
    """What a reader needs to judge the numbers. It has no name of the machine or of its user."""
    changes = subprocess.run(
        ["git", "status", "--porcelain", "--", "src"], cwd=compiler, capture_output=True, text=True, check=False
    )
    return {
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": first_line(["git", "rev-parse", "HEAD"], compiler),
        "compiler_changed": bool(changes.stdout.strip()),
        "flags": flags,
        "python": platform.python_version(),
        "llvm": first_line(["opt", "--version"], compiler),
        "c_compiler": first_line(["cc", "--version"], compiler),
        "system": f"{platform.system()} {platform.release()} {platform.machine()}",
        "cpu": cpu_model(),
        "cpus": os.cpu_count(),
        "memory_floor_bytes": memory_floor,
    }


def measure(args: Namespace) -> dict[str, Any]:
    compiler = args.compiler.resolve()
    names = args.workloads or list(WORKLOADS)
    with TemporaryDirectory(prefix="sigil-bench-") as folder:
        scratch = Path(folder)
        workloads = []
        for name in names:
            workload = Workload(name, WORKLOADS[name][2], compiler, args.flag, scratch)
            # Outside the samples: the first build of all also builds the C runtime, and the output must be right.
            workload.compile()
            workload.run()
            workloads.append(workload)
            print(f"checked {name}", file=sys.stderr)
        # A child starts as a copy of this process, so the kernel never reports a smaller peak than this one.
        floor = measured(["true"], scratch, scratch / "true.txt")["peak_bytes"]
        report: dict[str, Any] = {"schema": SCHEMA, "metadata": metadata(compiler, args.flag, floor)}
        loads = [os.getloadavg()[0]]
        reference = []
        for number in range(args.repeats):
            # A new order in each round, so that a slow minute of the machine does not fall on one workload.
            tasks = [(workload, kind) for workload in workloads for kind in ("compile", "run")]
            random.shuffle(tasks)
            for workload, kind in tasks:
                workload.samples[kind].append(workload.compile() if kind == "compile" else workload.run())
            reference.append(measured(REFERENCE, scratch, scratch / "reference.txt"))
            loads.append(os.getloadavg()[0])
            print(f"round {number + 1} of {args.repeats}, load {loads[-1]:.1f}", file=sys.stderr)
    report["metadata"]["load"] = [round(load, 2) for load in loads]
    report["reference"] = reference
    report["workloads"] = {workload.name: {"size": workload.size, **workload.samples} for workload in workloads}
    return report


def values(entry: dict[str, Any], kind: str, key: str) -> list[float]:
    return [sample[key] for sample in entry[kind]]


def middle(samples: list[float]) -> tuple[float, float, float]:
    """The first quartile, the median and the third quartile."""
    if len(samples) < 2:
        return samples[0], samples[0], samples[0]
    low, _, high = quantiles(samples, n=4, method="inclusive")
    return low, median(samples), high


def at_floor(report: dict[str, Any], entry: dict[str, Any]) -> bool:
    """Whether a program used no more memory than the runner, so that its own peak is not known."""
    return median(values(entry, "run", "peak_bytes")) <= report["metadata"]["memory_floor_bytes"] * 1.05


def show(report: dict[str, Any]) -> None:
    """Print the median of each measure, and how far the middle half of the CPU samples reaches from it."""
    about = report["metadata"]
    floor = about["memory_floor_bytes"]
    print(f"{about['commit'][:12]} {' '.join(about['flags'])} on {about['cpu']}, load {median(about['load']):.1f}")
    print(f"{'':16}{'run CPU':>18}{'run wall':>12}{'run peak':>12}{'compile CPU':>20}{'compile wall':>14}")
    for name, entry in report["workloads"].items():
        cells = []
        for kind in ("run", "compile"):
            low, cpu, high = middle(values(entry, kind, "cpu_s"))
            cells += [f"{cpu:.3f} s +-{(high - low) / 2 / cpu:4.0%}", f"{median(values(entry, kind, 'wall_s')):.3f} s"]
        peak = median(values(entry, "run", "peak_bytes"))
        memory = f"< {floor / 2**20:.0f} MiB" if at_floor(report, entry) else f"{peak / 2**20:.0f} MiB"
        print(f"{name:16}{cells[0]:>18}{cells[1]:>12}{memory:>12}{cells[2]:>20}{cells[3]:>14}")


def verdict(old: list[float], new: list[float]) -> tuple[float, str]:
    """The ratio of the medians, and whether the samples show a difference.

    It is noise when the middle halves of the two sets overlap, or when it is one that two equal builds can have.
    """
    old_low, old_middle, old_high = middle(old)
    new_low, new_middle, new_high = middle(new)
    ratio = new_middle / old_middle
    if (new_low <= old_high and old_low <= new_high) or abs(ratio - 1) < SMALLEST_DIFFERENCE:
        return ratio, "noise"
    return ratio, "worse" if ratio > 1 else "better"


def compare(old_path: Path, new_path: Path) -> None:
    reports = [json.loads(path.read_text()) for path in (old_path, new_path)]
    for path, report in zip((old_path, new_path), reports, strict=True):
        if report.get("schema") != SCHEMA:
            raise SystemExit(f"{path} is not a file of this runner")
    old, new = reports
    for label, report in (("old", old), ("new", new)):
        about = report["metadata"]
        changed = ", with changes" if about["compiler_changed"] else ""
        flags = " ".join(about["flags"]) or "no flags"
        print(f"{label}: {about['commit'][:12]}{changed}, {flags}, load {median(about['load']):.1f}")
    for key in ("cpu", "llvm", "c_compiler", "python", "system"):
        if old["metadata"][key] != new["metadata"][key]:
            print(f"warning: {key} is {old['metadata'][key]!r} and {new['metadata'][key]!r}")
    pace, word = verdict(*([sample["cpu_s"] for sample in report["reference"]] for report in reports))
    if word != "noise":
        print(f"warning: the machine itself took {pace:.2f} times as long in the new file; measure both again")
    loads = [median(report["metadata"]["load"]) for report in reports]
    if abs(loads[1] - loads[0]) > 1:
        print("warning: the load was different, and a busy machine is slower; measure both again")
    print(f"\nnew / old\n{'':16}{'run CPU':>16}{'run peak':>16}{'compile CPU':>16}")
    for name, entry in new["workloads"].items():
        before = old["workloads"].get(name)
        if before is None or before["size"] != entry["size"]:
            print(f"{name:16}  not the same work in both files")
            continue
        cells = []
        for kind, key in (("run", "cpu_s"), ("run", "peak_bytes"), ("compile", "cpu_s")):
            if key == "peak_bytes" and at_floor(old, before) and at_floor(new, entry):
                cells.append("not visible")
                continue
            ratio, word = verdict(values(before, kind, key), values(entry, kind, key))
            cells.append(f"{ratio:.2f} {word:>5}")
        print(f"{name:16}" + "".join(f"{cell:>16}" for cell in cells))


def positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise ValueError(text)
    return number


def main() -> None:
    parser = ArgumentParser(description="Measure Sigil programs, or compare two measurements.")
    parser.add_argument("workloads", nargs="*", metavar="workload", help=f"default: all of {', '.join(WORKLOADS)}")
    parser.add_argument("--output", type=Path, help="write the samples and the metadata to this JSON file")
    parser.add_argument("--repeats", type=positive, default=10, help="samples of each measure (default: 10)")
    parser.add_argument("--flag", action="append", default=[], help="a compiler flag, as --flag=--optimize; repeatable")
    parser.add_argument(
        "--compiler", type=Path, default=HERE.parent, help="the checkout whose compiler to measure (default: this one)"
    )
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("OLD", "NEW"), help="compare two JSON files")
    args = parser.parse_args()
    if args.compare:
        compare(*args.compare)
        return
    unknown = set(args.workloads) - set(WORKLOADS)
    if unknown:
        parser.error(f"unknown workload: {', '.join(sorted(unknown))}")
    report = measure(args)
    if args.output:
        args.output.write_text(json.dumps(report, indent=1) + "\n")
    show(report)


if __name__ == "__main__":
    main()
