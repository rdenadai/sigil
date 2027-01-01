"""Time the integer formatter of the C runtime alone, and compare it with that of another checkout.

    python tests/benchmarks/integer_format/run.py --old-compiler ../main --output format.json

Needs Linux and the GNU linker, which count the allocations. See ../README.md.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from argparse import ArgumentParser
from pathlib import Path
from random import sample
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from run import ROOT, measured, metadata, paired_verdict, positive  # noqa: E402

ALLOCATIONS = HERE.parent / "persistent_versions" / "allocations.c"
WRAPPED = ",".join(f"--wrap={name}" for name in ("malloc", "calloc", "realloc", "free"))
SCHEMA = "sigil.benchmarks.integer_format/1"
BITS = (32, 64)


def model(count: int, bits: int) -> dict[str, int]:
    """What each build of format.c must print last, from the same values: the sum of the lengths and the hash."""
    state, total, digest = 1, 0, 0
    for _ in range(count):
        state = (state * 6364136223846793005 + 1442695040888963407) % 2**64
        value = (state - 2**64 if state >= 2**63 else state) >> ((state >> 1) % 63)
        if bits == 32:
            value = (value + 2**31) % 2**32 - 2**31
        text = str(value).encode()
        total += len(text)
        for byte in (*text, 0):
            digest = (digest ^ byte) * 1099511628211 % 2**64
    return {"timed": total, "counted": digest}


def build(compiler: Path, output: Path) -> dict[str, Path]:
    """Link format.c with the optimized runtime of a checkout: once to time it, and once to count allocations."""
    script = (
        "import json; from src.runtime_sources import OPTIMIZED_RUNTIME, runtime_inputs; "
        "print(json.dumps([OPTIMIZED_RUNTIME, runtime_inputs()]))"
    )
    found = subprocess.run([sys.executable, "-c", script], cwd=compiler, capture_output=True, text=True, check=True)
    flags, sources = json.loads(found.stdout)
    include = f"-I{compiler / 'src' / 'runtime'}"
    command = ["cc", *flags, include, str(HERE / "format.c"), *sources]
    counting = ["-DCOUNT_ALLOCATIONS", str(ALLOCATIONS), f"-Wl,{WRAPPED}"]
    programs = {"timed": output, "counted": output.with_name(f"{output.name}-counted")}
    for kind, program in programs.items():
        extra = counting if kind == "counted" else []
        subprocess.run([*command, *extra, "-lm", "-o", str(program)], check=True)
    return programs


def run(programs: dict[str, Path], count: int, bits: int, expected: dict[str, int], scratch: Path) -> dict[str, float]:
    output = scratch / "run.txt"
    numbers, usages = {}, {}
    for kind, program in programs.items():
        usages[kind] = measured([str(program), str(count), str(bits)], scratch, output)
        numbers[kind], printed = map(int, output.read_text().split())
        if printed != expected[kind]:
            raise SystemExit(f"{program.name}, int{bits}: printed {printed}; the model says {expected[kind]}")
    return {
        "ns": numbers["timed"] / count,
        "allocations": numbers["counted"] / count,
        "peak_bytes": usages["timed"]["peak_bytes"],
    }


def show(report: dict[str, Any]) -> None:
    about = report["metadata"]
    print(f"{about['commit'][:12]}, {report['count']} values, {about['libc']}, load {median(about['load']):.1f}")
    print(f"{'':8}{'side':6}{'ns/call':>10}{'allocs/call':>13}{'peak MiB':>10}")
    for case in report["cases"]:
        sides = case["samples"]
        for side, samples in sides.items():
            ns, calls, peak = (median(each[name] for each in samples) for name in ("ns", "allocations", "peak_bytes"))
            print(f"int{case['bits']:<5}{side:6}{ns:10.1f}{calls:13.1f}{peak / 2**20:10.1f}")
        if "old" in sides:
            ratio, word = paired_verdict(*([each["ns"] for each in sides[side]] for side in ("old", "new")))
            print(f"int{case['bits']:<5}new / old {ratio:.2f} {word}")


def main() -> None:
    parser = ArgumentParser(description="Time the integer formatter of the runtime.")
    parser.add_argument("--count", type=positive, default=5_000_000, help="calls in a sample (default: 5000000)")
    parser.add_argument("--repeats", type=positive, default=10, help="samples of each measure (default: 10)")
    parser.add_argument("--old-compiler", type=Path, help="also measure this checkout, in turns, and compare")
    parser.add_argument("--output", type=Path, help="write the samples and the metadata to this JSON file")
    options = parser.parse_args()
    checkouts = {"new": ROOT}
    if options.old_compiler is not None:
        checkouts = {"old": options.old_compiler.resolve(), **checkouts}
    cases: list[dict[str, Any]] = [{"bits": bits, "samples": {side: [] for side in checkouts}} for bits in BITS]
    with TemporaryDirectory(prefix="sigil-format-") as folder:
        scratch = Path(folder)
        programs = {side: build(checkout, scratch / side) for side, checkout in checkouts.items()}
        expected = {bits: model(options.count, bits) for bits in BITS}
        loads = []
        for _ in range(options.repeats):
            loads.append(round(os.getloadavg()[0], 2))
            for case in sample(cases, len(cases)):
                for side in sample(list(programs), len(programs)):
                    bits = case["bits"]
                    result = run(programs[side], options.count, bits, expected[bits], scratch)
                    case["samples"][side].append(result)
        floor = measured(["true"], scratch, scratch / "true.txt")["peak_bytes"]
        about = {**metadata(ROOT, [], floor), "libc": " ".join(platform.libc_ver()), "load": loads}
        if "old" in checkouts:
            about["old_commit"] = metadata(checkouts["old"], [], floor)["commit"]
    report = {"schema": SCHEMA, "metadata": about, "count": options.count, "cases": cases}
    show(report)
    if options.output:
        options.output.write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
