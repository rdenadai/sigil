"""Measure the Sigil programs of `tests/benchmarks/programs`, or compare two earlier measurements.

    python tests/benchmarks/run.py --output new.json --flag=--optimize
    python tests/benchmarks/run.py --flag=--optimize --old-compiler ../main
    python tests/benchmarks/run.py --compare old.json new.json
    python tests/benchmarks/run.py --phases calls docs/examples/02-intermediate/33-archives.sl

Each program is checked against its Python model before anything is measured. See README.md.
"""

from __future__ import annotations

import json
import os
import platform
import random
import shlex
import subprocess
import sys
import time
from argparse import ArgumentParser
from datetime import UTC, datetime
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from models import WORKLOADS
from phases import PHASES

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCHEMA = "sigil.benchmarks/1"
PHASES_SCHEMA = "sigil.benchmark-phases/1"
# Two runs of the same build differ by about this much, even when the samples inside each run agree.
SMALLEST_DIFFERENCE = 0.03

# Work that no change of Sigil touches. Its time shows how fast the machine itself was.
REFERENCE = [sys.executable, "-I", "-c", "sum(number * number for number in range(3_000_000))"]

Sample = dict[str, float]


def measured(command: list[str], cwd: Path, output: Path, environment: dict[str, str] | None = None) -> Sample:
    """Run a command to its end: its wall and CPU seconds and its peak memory, with those of the processes it waited for."""
    with output.open("wb") as file:
        started = time.perf_counter()
        process = subprocess.Popen(command, cwd=cwd, stdout=file, stderr=subprocess.STDOUT, env=environment)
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

    def __init__(self, name: str, size: int, expected: str, compiler: Path, flags: list[str], scratch: Path) -> None:
        self.name = name
        self.size = size
        self.expected = expected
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


def model_result(name: str, size: int) -> str:
    """What the Python model prints. Its own process: its memory would raise the smallest peak that this one measures."""
    command = [sys.executable, str(HERE / "models.py"), name, str(size)]
    return subprocess.run(command, stdout=subprocess.PIPE, text=True, check=True).stdout.strip()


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


def measure(names: list[str], repeats: int, sides: list[tuple[Path, list[str]]]) -> list[dict[str, Any]]:
    """Measure the programs with each side, a compiler and its flags, and return the report of each.

    The two samples of a pair follow each other, so both meet the same machine.
    """
    with TemporaryDirectory(prefix="sigil-bench-") as folder:
        root = Path(folder)
        pairs = []
        for name in names:
            size = WORKLOADS[name][2]
            expected = model_result(name, size)
            pair = []
            for number, (compiler, flags) in enumerate(sides):
                scratch = root / str(number)
                scratch.mkdir(exist_ok=True)
                workload = Workload(name, size, expected, compiler, flags, scratch)
                # Outside the samples: the first build of all also builds the C runtime, and the output must be right.
                workload.compile()
                workload.run()
                pair.append(workload)
            pairs.append(pair)
            print(f"checked {name}", file=sys.stderr)
        # A child starts as a copy of this process, so the kernel never reports a smaller peak than this one.
        floor = measured(["true"], root, root / "true.txt")["peak_bytes"]
        about = [metadata(compiler, flags, floor) for compiler, flags in sides]
        loads = [os.getloadavg()[0]]
        reference = []
        for number in range(repeats):
            # A new order in each round, so that a slow minute of the machine does not fall on one workload or side.
            tasks = [(pair, kind) for pair in pairs for kind in ("compile", "run")]
            random.shuffle(tasks)
            for pair, kind in tasks:
                for workload in random.sample(pair, len(pair)):
                    workload.samples[kind].append(workload.compile() if kind == "compile" else workload.run())
            reference.append(measured(REFERENCE, root, root / "reference.txt"))
            loads.append(os.getloadavg()[0])
            print(f"round {number + 1} of {repeats}, load {loads[-1]:.1f}", file=sys.stderr)
    load = [round(load, 2) for load in loads]
    return [
        {
            "schema": SCHEMA,
            "metadata": {**about[side], "load": load},
            "reference": reference,
            "workloads": {pair[side].name: {"size": pair[side].size, **pair[side].samples} for pair in pairs},
        }
        for side in range(len(sides))
    ]


# What a build finds, by whether it runs `llc` and whether it compiles the C runtime.
CASES = {"same folder": (False, False), "new folder": (True, False), "cold runtime": (True, True)}


class PhasedBuilds:
    """The builds of one program. All of them must give the same object file, and the program must work."""

    def __init__(self, source: Path, compiler: Path, flags: list[str], scratch: Path, runtime_cache: Path) -> None:
        self._source = source
        self._compiler = compiler
        self._flags = flags
        self._scratch = scratch
        self._runtime_cache = runtime_cache
        self._builds = 0
        self._object = b""
        self.samples: dict[str, list[dict[str, Any]]] = {case: [] for case in CASES}
        self._build("new folder", scratch / "same folder")  # Fills both caches, outside the samples.

    def measure(self, case: str) -> None:
        self._builds += 1
        folder = self._scratch / ("same folder" if case == "same folder" else str(self._builds))
        self.samples[case].append(self._build(case, folder))

    def _build(self, case: str, folder: Path) -> dict[str, Any]:
        cache = folder / "runtime" if case == "cold runtime" else self._runtime_cache
        environment = {**os.environ, "XDG_CACHE_HOME": str(cache)}
        report = self._scratch / "phases.json"
        script = [sys.executable, str(HERE / "phases.py"), str(report), str(time.monotonic())]
        command = [*script, str(self._source), "--build-dir", str(folder), *self._flags]
        total = measured(command, self._compiler, self._scratch / "compile.txt", environment)
        found = json.loads(report.read_text())
        phases = found["phases"]
        phases["other"] = {
            key: phases["other"][key] + total[key] - sum(phase[key] for phase in phases.values())
            for key in ("cpu_s", "wall_s")
        }
        self._check(case, folder, found["tools"])
        return {"phases": phases, "tools": found["tools"], "total": total}

    def _check(self, case: str, folder: Path, tools: dict[str, int]) -> None:
        name = self._source.stem
        if self._object:
            ran = (tools.get("llc", 0) > 0, tools.get("C compile", 0) > 0)
            if ran != CASES[case]:
                raise SystemExit(f"{name}, {case}: this build is not one of that case, it ran {tools}")
        contents = (folder / f"{name}.o").read_bytes()
        if self._object not in (b"", contents):
            raise SystemExit(f"{name}, {case}: the object file is not the one of the first build")
        self._object = contents
        if self._source.parent == HERE / "programs":
            model, size, _ = WORKLOADS[name]
            done = subprocess.run([str(folder / name), str(size)], capture_output=True, text=True, check=False)
            if done.stdout.strip() != model(size):
                raise SystemExit(f"{name}, {case}: {size} printed {done.stdout.strip()!r}, not {model(size)!r}")


def measure_phases(sources: list[Path], repeats: int, compiler: Path, flags: list[str]) -> dict[str, Any]:
    """Build each program in each case, in a new random order for each round."""
    with TemporaryDirectory(prefix="sigil-bench-") as folder:
        root = Path(folder)
        programs = []
        for number, source in enumerate(sources):
            scratch = root / str(number)
            scratch.mkdir()
            programs.append(PhasedBuilds(source.resolve(), compiler, flags, scratch, root / "cache"))
        tasks = [(program, case) for program in programs for case in CASES]
        loads = [os.getloadavg()[0]]
        for number in range(repeats):
            for program, case in random.sample(tasks, len(tasks)):
                program.measure(case)
            loads.append(os.getloadavg()[0])
            print(f"round {number + 1} of {repeats}, load {loads[-1]:.1f}", file=sys.stderr)
        floor = measured(["true"], root, root / "true.txt")["peak_bytes"]
        return {
            "schema": PHASES_SCHEMA,
            "metadata": {**metadata(compiler, flags, floor), "load": [round(load, 2) for load in loads]},
            "programs": {str(source): program.samples for source, program in zip(sources, programs, strict=True)},
        }


def show_phases(report: dict[str, Any]) -> None:
    """Print the median CPU milliseconds of each phase, and the wall time of the whole build."""
    about = report["metadata"]
    print(f"{about['commit'][:12]} {' '.join(about['flags'])} on {about['cpu']}, load {median(about['load']):.1f}")
    for source, cases in report["programs"].items():
        print(f"\n{Path(source).stem + ', CPU ms':28}" + "".join(f"{case:>14}" for case in cases))
        rows = {
            phase: [[each["phases"][phase]["cpu_s"] for each in case] for case in cases.values()] for phase in PHASES
        }
        rows["total"] = [[each["total"]["cpu_s"] for each in case] for case in cases.values()]
        rows["total, wall"] = [[each["total"]["wall_s"] for each in case] for case in cases.values()]
        for label, samples in rows.items():
            print(f"  {label:26}" + "".join(f"{1000 * median(each):14.0f}" for each in samples))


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


def paired_verdict(old: list[float], new: list[float]) -> tuple[float, str]:
    """The median of the ratios of the pairs, and whether nine of ten pairs show the same difference."""
    ratios = [after / before for before, after in zip(old, new, strict=True)]
    ratio = median(ratios)
    agree = sum((each > 1) == (ratio > 1) for each in ratios)
    if agree < 0.9 * len(ratios) or abs(ratio - 1) < SMALLEST_DIFFERENCE:
        return ratio, "noise"
    return ratio, "worse" if ratio > 1 else "better"


def load_reports(paths: list[Path]) -> tuple[list[dict[str, Any]], bool]:
    """The old and the new report, from the file of one paired run or from two files, and whether they are pairs."""
    files = [json.loads(path.read_text()) for path in paths]
    if any(file.get("schema") != SCHEMA for file in files):
        raise SystemExit("--compare needs files of this runner")
    pair = len(files) == 1
    reports = files[0].get("pair", []) if pair else files
    if len(reports) != 2 or any("metadata" not in report for report in reports):
        raise SystemExit("--compare needs the file of one paired run, or two files of single runs")
    return reports, pair


def compare(reports: list[dict[str, Any]], *, paired: bool) -> None:
    judge = paired_verdict if paired else verdict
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
            ratio, word = judge(values(before, kind, key), values(entry, kind, key))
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
    parser.add_argument(
        "--phases", action="store_true", help="measure the phases of a build instead; also takes the path of a program"
    )
    parser.add_argument("--output", type=Path, help="write the samples and the metadata to this JSON file")
    parser.add_argument("--repeats", type=positive, default=10, help="samples of each measure (default: 10)")
    parser.add_argument("--flag", action="append", default=[], help="a compiler flag, as --flag=--optimize; repeatable")
    parser.add_argument(
        "--compiler", type=Path, default=ROOT, help="the checkout whose compiler to measure (default: this one)"
    )
    parser.add_argument("--old-compiler", type=Path, help="also measure this checkout, in turns, and compare")
    parser.add_argument(
        "--old-flags", type=shlex.split, help='also measure these flags, in turns, and compare; "" for no flags'
    )
    parser.add_argument(
        "--compare", nargs="+", type=Path, metavar="FILE", help="compare OLD and NEW, or the file of one paired run"
    )
    args = parser.parse_args()
    if args.compare:
        reports, paired = load_reports(args.compare)
        compare(reports, paired=paired)
        return
    if args.phases:
        names = args.workloads or list(WORKLOADS)
        sources = [HERE / "programs" / f"{name}.sl" if name in WORKLOADS else Path(name) for name in names]
        if missing := [str(source) for source in sources if not source.is_file()]:
            parser.error(f"unknown workload or file: {', '.join(missing)}")
        report = measure_phases(sources, args.repeats, args.compiler.resolve(), args.flag)
        if args.output:
            args.output.write_text(json.dumps(report, indent=1) + "\n")
        show_phases(report)
        return
    unknown = set(args.workloads) - set(WORKLOADS)
    if unknown:
        parser.error(f"unknown workload: {', '.join(sorted(unknown))}")
    sides = [(args.compiler.resolve(), args.flag)]
    if args.old_compiler is not None or args.old_flags is not None:
        old_flags = args.flag if args.old_flags is None else args.old_flags
        sides.insert(0, ((args.old_compiler or args.compiler).resolve(), old_flags))
    reports = measure(args.workloads or list(WORKLOADS), args.repeats, sides)
    if args.output:
        content = reports[0] if len(reports) == 1 else {"schema": SCHEMA, "pair": reports}
        args.output.write_text(json.dumps(content, indent=1) + "\n")
    for report in reports:
        show(report)
    if len(reports) == 2:
        compare(reports, paired=True)


if __name__ == "__main__":
    main()
