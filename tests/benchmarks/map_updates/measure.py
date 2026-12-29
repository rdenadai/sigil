"""Compare prebuilt words on Linux. See README.md for build steps."""

import argparse
import json
import random
import subprocess
from pathlib import Path
from statistics import median

# Distinct keys, prefix width, copies per key, deletion period.
CASES = {
    "same": (5000, 0, 1, 0),
    "equal": (5000, 0, 2, 0),
    "long": (5000, 96, 2, 0),
    "sparse": (2900, 0, 2, 0),
    "dense": (5700, 0, 2, 0),
    "remove": (5000, 0, 2, 3),
}
FIELDS = "cpu_ns wall_ns peak_kib hashes comparisons misses allocations table_bytes version".split()


def reference(size, distinct, width, copies, period):
    seed = 1
    counts = {}
    version = size
    misses = 0
    for i in range(size):
        seed = (seed * 1103515245 + 12345) % 2147483648
        key = seed // 8 % distinct
        if period and i % period == 0 and key in counts:
            del counts[key]
            version += 1
        misses += key not in counts
        counts[key] = counts.get(key, 0) + 1
    return version, misses, "".join(f"{' ' * width}word-{k} {v}\n" for k, v in counts.items())


def check(binary, mode, args, expected):
    run = subprocess.run([str(binary), str(mode), *map(str, args)], text=True, capture_output=True)
    errors = (
        "cannot change a map while a method of its elements runs\ncannot change a frozen map\n" if args[1] == 31 else ""
    )
    if run.returncode != 0 or run.stderr != errors:
        raise SystemExit(f"{binary} mode {mode}, {args} exited {run.returncode} with {run.stderr!r}")
    first, _, entries = run.stdout.partition("\n")
    stats = dict(zip(FIELDS, map(int, first.split()), strict=True))
    if (stats["version"], stats["misses"], entries) != expected:
        raise SystemExit(f"Mismatch in {binary} for mode {mode}, {args}")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--size", type=int, default=500000)
    parser.add_argument("--pairs", type=int, default=10)
    options = parser.parse_args()
    if not 1 <= options.size <= 10000000 or options.pairs < 1:
        parser.error("size must be 1..10000000 and pairs must be positive")
    root = options.build.resolve()
    order = random.Random(685)
    cases = dict(CASES, growth=(options.size, 0, 1, 0))
    for args in [(0, 1, 0, 1, 0), (1, 1, 0, 1, 0), (5000, 31, 0, 2, 3), *((10000, *case) for case in CASES.values())]:
        expected = reference(*args)
        for mode in (0, 1):
            check(root / "checked", mode, args, expected)
    for name, case in cases.items():
        args = (options.size, *case)
        expected = reference(*args)
        counters = []
        for mode in (0, 1):
            stats = check(root / "counts", mode, args, expected)
            counters.append({k: stats[k] for k in FIELDS[3:]})
            check(root / "probe", mode, args, expected)
        samples = [[], []]
        for _ in range(options.pairs):
            for mode in order.sample([0, 1], 2):
                stats = check(root / "probe", mode, args, expected)
                samples[mode].append({k: stats[k] for k in FIELDS[:3]})
        ratio = median(a["cpu_ns"] / b["cpu_ns"] for a, b in zip(*samples, strict=True))
        print(json.dumps(dict(case=name, args=args, counters=counters, times=samples, speedup=ratio)), flush=True)


if __name__ == "__main__":
    main()
