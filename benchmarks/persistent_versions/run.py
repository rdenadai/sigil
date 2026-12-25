"""Measure paired PersistentVector and list updates with live snapshots."""

from __future__ import annotations

import json
import os
import sys
from argparse import ArgumentParser
from pathlib import Path
from random import Random
from statistics import median
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))

from run import measured, metadata  # noqa: E402

FLAGS = ["--optimize"]
SCHEMA = "sigil.benchmarks.persistent_versions/1"
REPRESENTATIONS = ("vector", "list")


def model(size: int, rounds: int, updates: int, retention: str) -> tuple[int, int, int]:
    """Compute the checksum without holding any old versions."""
    initial = size * (size - 1) // 2
    if updates == size:
        # Each dense pass overwrites the whole collection with its generation.
        older = initial + size * rounds * (rounds - 1) // 2 if retention == "many" else 0
        return size * rounds, older, rounds if retention == "many" else 0
    stride = size // updates
    values = {}
    total = initial
    history = 0
    for step in range(rounds):
        if retention == "many":
            history += total
        for index in range(step % stride, updates * stride, stride):
            total += step + 1 - values.get(index, index)
            values[index] = step + 1
    return total, history, rounds if retention == "many" else 0


def compile_program(representation: str, scratch: Path) -> Path:
    build = scratch / representation
    source = HERE / f"{representation}.sl"
    measured(
        [sys.executable, "-m", "src.main", str(source), "--build-dir", str(build), *FLAGS],
        ROOT,
        scratch / "compile.txt",
    )
    return build / representation


def run_sample(program: Path, args: list[str], expected: tuple[int, int, int], scratch: Path) -> dict:
    output = scratch / "run.txt"
    sample = measured([str(program), *args], scratch, output)
    text = output.read_text().strip()
    try:
        elapsed, initial, retained, final, previous, versions = map(int, text.split())
    except ValueError:
        raise SystemExit(f"{program.name} {args} printed an invalid sample: {text!r}") from None
    actual = final, previous, versions
    if actual != expected:
        raise SystemExit(f"{program.name} {args} printed {actual!r}; the model says {expected!r}")
    if args[-1] == "rss" and (initial <= 0 or retained <= 0):
        raise SystemExit(f"{program.name} could not sample VmRSS from /proc/self/status: {text!r}")
    return {
        **sample,
        "update_ns": elapsed,
        "initial_rss_bytes": None if initial < 0 else initial * 1024,
        "retained_rss_bytes": None if retained < 0 else retained * 1024,
    }


def positive(value: str) -> int:
    count = int(value)
    if count < 1:
        raise ValueError("expected a positive integer")
    return count


def print_summary(workloads: dict[str, dict], floor: float) -> None:
    print(f"{'scenario':16} {'type':8} {'updates':>10} {'retained RSS':>15} {'peak RSS':>13}")
    for name, workload in workloads.items():
        for representation, samples in workload["measurements"].items():
            elapsed = median(sample["update_ns"] for sample in samples) / 1e6
            retained = "n/a"
            if samples[0]["retained_rss_bytes"] is not None:
                value = median(sample["retained_rss_bytes"] for sample in samples) / 2**20
                retained = f"{value:.1f} MiB"
            peak = median(sample["peak_bytes"] for sample in samples)
            shown = f"< {floor / 2**20:.1f} MiB" if peak <= floor else f"{peak / 2**20:.1f} MiB"
            print(f"{name:16} {representation:8} {elapsed:7.2f} ms {retained:>15} {shown:>13}")


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=positive, default=32768)
    parser.add_argument("--rounds", type=positive, default=64)
    parser.add_argument("--repeats", type=positive, default=5)
    parser.add_argument("--density", choices=("sparse", "dense"))
    parser.add_argument("--retention", choices=("one", "many"))
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    report_workloads = {}
    cases = {}
    rss = "rss" if sys.platform == "linux" and Path("/proc/self/status").is_file() else "no-rss"
    for density in (options.density,) if options.density else ("sparse", "dense"):
        for retention in (options.retention,) if options.retention else ("one", "many"):
            updates = options.size if density == "dense" else min(8, options.size)
            expected = model(options.size, options.rounds, updates, retention)
            name = f"{density}-{retention}"
            cases[name] = ([str(options.size), str(options.rounds), str(updates), retention, rss], expected)
            report_workloads[name] = {
                "writes_per_round": updates,
                "final_sum": expected[0],
                "history_sum": expected[1],
                "retained_versions": expected[2],
                "measurements": {label: [] for label in REPRESENTATIONS},
            }
    rng = Random(557)
    with TemporaryDirectory(prefix="sigil-persistent-versions-") as folder:
        scratch = Path(folder)
        programs = {label: compile_program(label, scratch) for label in REPRESENTATIONS}
        floor = measured(["true"], scratch, scratch / "true.txt")["peak_bytes"]
        about = metadata(ROOT, FLAGS, floor)
        loads = []
        for _ in range(options.repeats):
            loads.append(os.getloadavg()[0])
            for name in rng.sample(list(cases), len(cases)):
                argv, expected = cases[name]
                for label in rng.sample(REPRESENTATIONS, len(REPRESENTATIONS)):
                    sample = run_sample(programs[label], argv, expected, scratch)
                    report_workloads[name]["measurements"][label].append(sample)
    report = {
        "schema": SCHEMA,
        "metadata": {**about, "load": loads},
        "size": options.size,
        "rounds": options.rounds,
        "repeats": options.repeats,
        "workloads": report_workloads,
    }
    print_summary(report_workloads, floor)
    if options.output:
        options.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
