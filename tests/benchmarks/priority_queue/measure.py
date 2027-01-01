"""Compare two optimized queue.sl binaries on Linux, validating each run against sorted()."""

from __future__ import annotations

import sys
from argparse import ArgumentParser
from pathlib import Path
from random import Random
from statistics import median
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import Sample, measured, positive  # noqa: E402

SEED = 71293


def model(size: int, shape: str, drain: int) -> str:
    seed = SEED
    values = []
    for i in range(size):
        seed = (seed * 1103515245 + 12345) % 2147483648
        values.append(size - i if shape == "reverse" else i if shape == "sorted" else seed % 10000000)
    values.sort()
    checksum = 0
    for value in values[:drain]:
        checksum = (checksum * 31 + value) % 1000000007
    return f"{size}\n{values[0] if values else None}\n{checksum}\n{size - drain}\n"


def run(binary: Path, args: list[str], scratch: Path, expected: str) -> Sample:
    output, rss = scratch / "output.txt", scratch / "rss.txt"
    # GNU time keeps the Python model's high-water mark out of the child's measurement.
    command = ["/usr/bin/time", "-f", "%M", "-o", str(rss), str(binary), *args]
    sample = measured(command, scratch, output)
    if output.read_text() != expected:
        raise SystemExit(f"{binary} {args}: expected {expected!r}, got {output.read_text()!r}")
    sample["peak_bytes"] = int(rss.read_text()) * 1024
    return sample


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--pairs", type=positive, default=10)
    options = parser.parse_args()
    binaries = [options.before.resolve(), options.after.resolve()]
    order = Random(SEED)
    print("size shape drain | before, after (CPU ms, wall ms, RSS KiB) | paired CPU speedup")
    with TemporaryDirectory() as folder:
        scratch = Path(folder)
        for size in (0, 1, 256, 60000, 300000):
            drain = size if size <= 60000 else 8
            for shape in ("reverse", "random", "sorted"):
                args = [str(size), shape, str(drain), str(SEED)]
                expected = model(size, shape, drain)
                for binary in binaries:
                    run(binary, args, scratch, expected)
                if size < 2:
                    continue
                samples: list[list[Sample]] = [[], []]
                for _ in range(options.pairs):
                    for i in order.sample([0, 1], 2):
                        samples[i].append(run(binaries[i], args, scratch, expected))
                print(size, shape, drain, end=" | ")
                for series in samples:
                    cpu = median(s["cpu_s"] for s in series) * 1000
                    wall = median(s["wall_s"] for s in series) * 1000
                    peak = median(s["peak_bytes"] for s in series) / 1024
                    print(f"{cpu:.2f} {wall:.2f} {peak:.0f}", end=" | ")
                print(f"{median(a['cpu_s'] / b['cpu_s'] for a, b in zip(*samples, strict=True)):.2f}x", flush=True)


if __name__ == "__main__":
    main()
