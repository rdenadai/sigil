"""Compare explicit iteration, direct recursion and checked recursion on Linux."""

import argparse
import json
import platform
import random
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEPTHS = (1, 1_000, 100_000, 10_000_000)
MODES = ("loop", "tail", "checked")


def checksum(n: int) -> int:
    value = 7
    for left in range(n, 0, -1):
        value = (value * 48271 + left) & 2147483647
    return value


def compile_walk(root: Path, folder: Path, optimize: bool) -> dict:
    flags = ["--optimize"] if optimize else []
    command = [
        root / "bin/sigilc",
        HERE / "walk.sl",
        "--build-dir",
        folder,
        *flags,
        f"--link-arg={HERE / 'probe.c'}",
        f"--link-arg={HERE.parent / 'persistent_versions/allocations.c'}",
        "--link-arg=-Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free",
    ]
    start = time.monotonic()
    subprocess.run(command, check=True, timeout=300)
    elapsed = time.monotonic() - start
    subprocess.run(["opt", "-passes=verify", "-disable-output", folder / "walk.ll"], check=True)
    return {
        "compiler": subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip(),
        "dirty": bool(subprocess.check_output(["git", "-C", root, "status", "--porcelain", "--", "src"])),
        "flags": flags,
        "compile_s": elapsed,
        "bytes": (folder / "walk").stat().st_size,
    }


def run(folder: Path, depth: int, mode: int, probe: bool, expected: int, baseline: bool) -> dict:
    rss = folder / "rss"
    stack = 524288 if probe else 8388608
    result = subprocess.run(
        [
            "/usr/bin/time",
            "-o",
            rss,
            "-f",
            "%M",
            "prlimit",
            "--core=0",
            f"--stack={stack}",
            folder / "walk",
            str(depth),
            str(mode),
            str(int(probe)),
        ],
        capture_output=True,
        timeout=30,
        text=True,
    )
    if result.returncode and baseline and mode and "Runtime error: stack overflow" in result.stderr:
        return {"overflow": True}
    if result.returncode or result.stdout.strip() != str(expected):
        raise SystemExit(f"bad run at {depth}, mode {mode}: {result}")
    ns, allocations, samples, span = map(int, result.stderr.split())
    if samples != (depth + 1 if probe else 0):
        raise SystemExit(f"missing stack samples: {samples}")
    if not baseline and (span or allocations):
        raise SystemExit(f"unexpected stack displacement {span} or allocations {allocations}")
    return dict(ns=ns, allocations=allocations, stack_bytes=span, samples=samples, peak_kib=int(rss.read_text()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="checkout of the prior compiler")
    parser.add_argument("--repeats", type=int, default=10)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("need at least one measured repetition")
    roots = {"current": HERE.parents[2]}
    if args.baseline:
        roots["before"] = args.baseline.resolve()
    report = {
        "host": platform.platform(),
        "llvm": subprocess.check_output(["opt", "--version"], text=True).strip(),
        "repeats": args.repeats,
        "timing_stack_bytes": 8388608,
        "probe_stack_bytes": 524288,
        "builds": {},
        "results": [],
    }
    rng = random.Random(124)
    with tempfile.TemporaryDirectory() as scratch:
        builds = {}
        for label, root in roots.items():
            for optimize in (False, True):
                key = label + ("-optimized" if optimize else "-normal")
                folder = Path(scratch) / key
                builds[key] = folder
                report["builds"][key] = compile_walk(root, folder, optimize)
        for depth in DEPTHS:
            expected = checksum(depth)
            jobs = [(key, mode) for key in builds for mode in range(len(MODES))]
            rows = {}
            for key, mode in jobs:
                probe = run(builds[key], depth, mode, True, expected, key.startswith("before"))
                rows[key, mode] = dict(
                    build=key, mode=MODES[mode], depth=depth, checksum=expected, probe=probe, runs=[]
                )
            for iteration in range(args.repeats + 1):
                rng.shuffle(jobs)
                for key, mode in jobs:
                    row = rows[key, mode]
                    if row.get("overflow"):
                        continue
                    sample = run(builds[key], depth, mode, False, expected, key.startswith("before"))
                    if sample.get("overflow"):
                        row["overflow"] = True
                    elif iteration:
                        row["runs"].append(sample)
            for row in rows.values():
                if row["runs"]:
                    times = [sample["ns"] for sample in row["runs"]]
                    row.update(median_ns=statistics.median(times), min_ns=min(times), max_ns=max(times))
                report["results"].append(row)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
