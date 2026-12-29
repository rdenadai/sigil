"""Compare identical inputs on two builds. Report phase durations in nanoseconds."""

import argparse
import json
import random
import subprocess
from bisect import bisect_left
from pathlib import Path
from tempfile import TemporaryDirectory

PHASES = ("generate", "sort", "manual", "native")


def reference(n, seed, shape):
    prefix = "café/日本語/🐦/café/日本語/🐦/" if shape == "unicode" else ""
    values = []
    for i in range(n):
        seed = (seed * 1103515245 + 12345) % 2147483648
        key = {"sorted": i, "reverse": n - i - 1, "duplicates": seed % 32}.get(shape, seed % 100000000)
        values.append(f"{prefix}{1000000000 + key}")
    queries = [word if i % 2 == 0 else word + "!" for i, word in enumerate(values)] + ["", "~"]
    values.sort()
    checksum = 0
    for key in queries:
        i = bisect_left(values, key)
        match = i < n and values[i] == key
        checksum = (checksum * 31 + (i + 1 if match else 0)) % 1000000007
    return "\n".join([str(checksum), str(checksum), *values, "[bb, aa, dd, c, e]", ""]).encode()


def run(root, binary, args, expected, rss):
    command = ["/usr/bin/time", "-f", "%M", "-o", rss, root / binary / "strings", *args]
    result = subprocess.run(command, capture_output=True, check=True)
    if result.stdout != expected:
        raise SystemExit(f"Reference mismatch for {command}")
    sample = {"rss_kib": int(rss.read_text())}
    for index, (phase, line) in enumerate(zip(PHASES, result.stderr.splitlines(), strict=True), 1):
        number, cpu, wall, comparisons, allocations, equalities, retains = map(int, line.split())
        if number != index:
            raise SystemExit(f"Unexpected phase {number}")
        if binary == "timed":
            sample[phase] = {"cpu_ns": cpu, "wall_ns": wall}
        else:
            sample[phase] = {
                "comparisons": comparisons,
                "allocations": allocations,
                "equalities": equalities,
                "retains": retains,
            }
    return sample


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", nargs=2, type=Path)
    parser.add_argument("--size", type=int, default=100000)
    parser.add_argument("--pairs", type=int, default=7)
    parser.add_argument("--seed", type=int, default=698)
    options = parser.parse_args()
    if not 2 <= options.size <= 100000000 or not 0 <= options.seed < 2**31 or options.pairs < 1:
        parser.error("Expected size in 2..100000000, seed in 0..2147483647 and positive pairs")
    order = random.Random(options.seed)
    with TemporaryDirectory() as folder:
        rss = Path(folder) / "rss"
        for size in (0, 1, options.size):
            for shape in ("sorted", "reverse", "duplicates", "random", "unicode"):
                args = [str(size), str(options.seed), shape]
                expected = reference(size, options.seed, shape)
                for build in options.builds:
                    counts = run(build, "counts", args, expected, rss)
                    if size > 1 and not all(counts[p]["comparisons"] for p in PHASES[1:]):
                        raise SystemExit("Missing comparison instrumentation")
                    print(json.dumps(dict(args=args, build=str(build), counts=counts)))
                for trial in range(1 if size < 2 else options.pairs + 1):
                    for build in order.sample(options.builds, 2):
                        sample = run(build, "timed", args, expected, rss)
                        if trial:
                            print(json.dumps(dict(args=args, build=str(build), trial=trial, sample=sample)), flush=True)


if __name__ == "__main__":
    main()
