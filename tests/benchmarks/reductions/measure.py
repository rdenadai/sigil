"""Paired measurements for checked reductions. See README.md for methodology and controls."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
from random import Random
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
# The shared runner moved in #687. Older checkouts keep it at the root.
sys.path.insert(0, str(HERE.parent if (HERE.parent / "run.py").exists() else ROOT / "benchmarks"))

from run import first_line, measured, metadata, positive  # noqa: E402

KINDS = ("count", "bounded", "unrestricted", "prefix")
MODES = ("plain", "checked", "proof")
SOURCE = HERE / "reductions.sl"
CAPACITY = 4096
SEED = 42
GNU_TIME = "GNU" in first_line(["/usr/bin/time", "--version"], ROOT)


def model(rounds: int) -> dict[str, str]:
    """The first element changes each round, the rest are read-only."""
    seed = SEED
    values = []
    for _ in range(CAPACITY):
        seed = (seed * 1103515245 + 12345) % 2147483648
        values.append(seed % 1000)
    total = sum(values[1:]) * rounds + sum(i % 1000 for i in range(rounds))
    count = sum(x < 500 for x in values[1:]) * rounds + sum(i % 1000 < 500 for i in range(rounds))
    return {kind: str(count if kind == "count" else total) for kind in KINDS}


def controls(program: Path) -> None:
    """Check the exact stopping point, including all prefix writes before a failing addition."""
    for kind in KINDS:
        bits = 32 if kind in ("count", "bounded") else 64
        low = -(1 << (bits - 1))
        high = -low - 1
        cases = [[], [low], [high], [low, high], [499, 500, -1, 1]]
        if bits == 32:
            cases += [[low] * CAPACITY, [high] * CAPACITY]
        else:
            # Both mathematical sums fit. The first overflowing intermediate must still stop the program.
            cases += [[0, high, 1, -1], [0, low, -1, 1]]
        for values in cases:
            got = subprocess.run(
                [program, kind, "0", *map(str, values)], cwd=program.parent, capture_output=True, text=True
            )
            printed = []
            total = 0
            for value in values:
                total += (value < 500) if kind == "count" else value
                if not -(1 << 63) <= total < 1 << 63:
                    break
                if kind == "prefix":
                    printed.append(str(total))
            else:
                printed.append(str(total))
            overflow = not -(1 << 63) <= total < 1 << 63
            if overflow:
                line = next(i for i, s in enumerate(SOURCE.read_text().splitlines(), 1) if f"fn {kind}(" in s)
                # Both kernels have the same loop body, with different source locations.
                location = next(
                    i for i, s in enumerate(SOURCE.read_text().splitlines(), 1) if i > line and "total +=" in s
                )
                expected = f"Runtime error: integer overflow\n  --> reductions.sl:{location}:15"
            else:
                expected = ""
            if (
                (got.returncode != 0) != overflow
                or got.stdout.splitlines() != printed
                or got.stderr.strip() != expected
            ):
                raise SystemExit(
                    f"{kind} control {values[:5]} failed: {got.returncode}, {got.stdout!r}, {got.stderr!r}"
                )


def intrinsics(ir: str) -> Counter[str]:
    return Counter(re.findall(r"call .*?@llvm\.(\w+\.with\.overflow\.\w+|vector\.reduce\.add\.\w+)\(", ir))


def inspect_ir(build: Path) -> dict[str, Any]:
    """Locate LLVM remarks after inlining. The program we time never uses this diagnostic copy."""
    source = build / "reductions.ll"
    optimized = (build / "reductions_opt.ll").read_text()
    tagged = build / "tagged.ll"
    # Give every instruction a synthetic line number, after folding the shared array.get into each loop.
    subprocess.run(["opt", "-passes=always-inline,debugify", "-S", source, "-o", tagged], check=True)
    starts = {
        int(line): name.split("___")[-1].split("$")[0]
        for name, line in re.findall(r'!DISubprogram\(name: "([^"]+)".*? line: (\d+),', tagged.read_text())
    }

    def remarks(path: Path) -> list[tuple[str, str]]:
        command = [
            "opt",
            "-O3",
            "-pass-remarks=loop-vectorize",
            "-pass-remarks-analysis=loop-vectorize",
            "-S",
            path,
            "-o",
            build / "replay.ll",
        ]
        messages = subprocess.run(command, check=True, text=True, capture_output=True).stderr
        return re.findall(r"^remark: .*?:(\d+):\d+: (.*)$", messages, re.M)

    raw = remarks(source)
    located = remarks(tagged)
    loops: dict[str, list[str]] = {kind: [] for kind in KINDS}
    for number, message in located:
        name = starts.get(max((line for line in starts if line <= int(number)), default=0))
        if name in loops:
            loops[name].append(message)
    same = sorted(message for _, message in raw) == sorted(message for _, message in located)
    same &= intrinsics(optimized) == intrinsics((build / "replay.ll").read_text())
    if not same or not all(loops.values()):
        print(
            f"warning: inspect LLVM remarks manually for {build.name}, diagnostic replay differs or lacks locations",
            file=sys.stderr,
        )
    return {
        "before": intrinsics(source.read_text()),
        "after": intrinsics(optimized),
        "remarks": [msg for _, msg in raw],
        "diagnostic_replay": loops,
        "replay_matches": same and all(loops.values()),
    }


def compile_one(compiler: Path, source: Path, mode: str, build: Path) -> dict[str, Any]:
    log = build.with_suffix(".json")
    output = build.with_suffix(".txt")
    flags = ["--optimize"]
    if mode in ("proof", "timeout"):
        flags.append("--verify=remove")
    command = [sys.executable, str(HERE / "build.py"), str(log), mode, str(source), "--build-dir", str(build), *flags]
    sample = measured(command, compiler, output)
    info = json.loads(log.read_text())
    verification = output.read_text()
    if mode == "proof" and (not info["queries"] or not re.search(r"verified [1-9]", verification)):
        print("warning: no solver queries or no verified function\n" + verification, file=sys.stderr)
    return {**sample, **info, "flags": flags, "verification": verification}


def execute(binary: Path, kind: str, rounds: int, expected: str) -> dict[str, float]:
    output = binary.parent / "result.txt"
    command = [str(binary), kind, str(rounds), str(SEED)]
    rss = binary.parent / "peak.txt"
    if GNU_TIME:
        # Its child inherits the small time process instead of Python's memory high-water mark.
        command = ["/usr/bin/time", "-f", "%M", "-o", str(rss), *command]
    sample = measured(command, binary.parent, output)
    if GNU_TIME:
        sample["peak_bytes"] = int(rss.read_text()) * 1024
    if output.read_text().strip() != expected:
        raise SystemExit(f"{binary} {kind}: expected {expected}, got {output.read_text()!r}")
    return sample


def measure(compiler: Path, scratch: Path, repeats: int, rounds: int) -> dict[str, Any]:
    ordinary = scratch / SOURCE.name
    # Preserve the location of all other expressions, including the two traps.
    ordinary.write_text(re.sub(r"^ +invariant .*$", "", SOURCE.read_text(), flags=re.M))
    expected = model(rounds)
    cases: dict[str, Any] = {}
    for mode in (*MODES, "timeout"):
        build = scratch / mode
        sample = compile_one(compiler, ordinary if mode == "plain" else SOURCE, mode, build)
        controls(build / "reductions")
        if mode == "timeout":
            if (
                not sample["queries"]
                or (build / "reductions.ll").read_bytes() != (scratch / "checked" / "reductions.ll").read_bytes()
            ):
                raise SystemExit("simulated solver timeout changed checked IR or made no queries")
            break
        for kind in KINDS:
            execute(build / "reductions", kind, rounds, expected[kind])
        cases[mode] = {"ir": inspect_ir(build), "compile": [], "run": {kind: [] for kind in KINDS}}
        print(f"controls passed for {mode}", file=sys.stderr)

    floor = measured(["true"], scratch, scratch / "true.txt")["peak_bytes"]
    random = Random(SEED)
    load = []
    for index in range(repeats):
        load.append(os.getloadavg()[0])
        builds = {mode: scratch / f"{mode}-{index}" for mode in MODES}
        for mode in random.sample(MODES, len(MODES)):
            sample = compile_one(compiler, ordinary if mode == "plain" else SOURCE, mode, builds[mode])
            cases[mode]["compile"].append(sample)
        for kind in random.sample(KINDS, len(KINDS)):
            for mode in random.sample(MODES, len(MODES)):
                sample = execute(builds[mode] / "reductions", kind, rounds, expected[kind])
                cases[mode]["run"][kind].append(sample)
        print(f"round {index + 1}/{repeats}", file=sys.stderr)
    about = metadata(compiler, ["--optimize"], floor)
    about.update(load=load, gnu_time=GNU_TIME, z3=first_line(["z3", "--version"], compiler))
    return {
        "schema": "sigil.benchmarks.reductions/1",
        "metadata": about,
        "rounds": rounds,
        "seed": SEED,
        "cases": cases,
    }


def show(report: dict[str, Any]) -> None:
    print("mode       phase          CPU ms   wall ms  peak MiB")
    for mode, case in report["cases"].items():
        for phase, samples in {"compile": case["compile"], **case["run"]}.items():
            cpu, wall, peak = (median(s[key] for s in samples) for key in ("cpu_s", "wall_s", "peak_bytes"))
            floor = report["metadata"]["memory_floor_bytes"]
            at_floor = not report["metadata"]["gnu_time"] and peak <= floor * 1.05
            rss = ("≤" if at_floor else "") + f"{peak / 2**20:.1f}"
            print(f"{mode:11}{phase:14}{cpu * 1000:7.1f} {wall * 1000:9.1f} {rss:>9}")
        if mode == "proof":
            first = case["compile"][0]
            print(f"selected {', '.join(first['selected'])}, {first['queries']} solver queries")
            print(next(iter(first["verification"].splitlines()), "no verification summary"))
            print(f"solver median wall {median(s['solver_wall_s'] for s in case['compile']) * 1000:.1f} ms")
        ir = case["ir"]
        print("after opt", dict(ir["after"]))
        if ir["replay_matches"]:
            for kind, details in ir["diagnostic_replay"].items():
                print(kind, " | ".join(dict.fromkeys(details)))


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, default=ROOT, help="Sigil checkout to run")
    parser.add_argument("--rounds", type=positive, default=30000)
    parser.add_argument("--repeats", type=positive, default=10)
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    with TemporaryDirectory(prefix="sigil-reductions-") as directory:
        report = measure(options.compiler.resolve(), Path(directory), options.repeats, options.rounds)
    show(report)
    if options.output:
        options.output.write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
