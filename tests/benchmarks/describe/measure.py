"""Check stats.describe against Python, then time two builds on the same data."""

import math
import statistics
import subprocess
import sys
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import measured  # noqa: E402

SEED = 71293


def reference(size: int, shape: str, rounds: int) -> list[list[float]]:
    seed = SEED
    values = []
    for i in range(size):
        seed = (seed * 1103515245 + 12345) % 2147483648
        value = size - i if shape == "reverse" else i if shape == "sorted" else seed % 10000000
        values.append(value / 8)
    results = []
    for r in range(rounds):
        quartiles = statistics.quantiles(values, method="inclusive")
        results.append([size, statistics.mean(values), statistics.pstdev(values), min(values), *quartiles, max(values)])
        values[0] = float(r)
    return results


def check(output: str, expected: list[list[float]]) -> None:
    for line, row in zip(output.splitlines(), expected, strict=True):
        fields = line.removeprefix("Summary { ").removesuffix(" }").split(", ")
        for field, value in zip(fields, row, strict=True):
            if not math.isclose(float(field.split(": ")[1]), value, rel_tol=1e-14):
                raise SystemExit(f"{field}, expected {value}")


def main() -> None:
    before, after = (str(Path(arg).resolve()) for arg in sys.argv[1:])
    for args in (["-1"], ["0", "random", "1", str(SEED)]):
        runs = [subprocess.run([binary, *args], capture_output=True) for binary in (before, after)]
        if (runs[0].returncode == 0) != (args[0] == "-1") or len(
            {(r.returncode, r.stdout, r.stderr) for r in runs}
        ) != 1:
            raise SystemExit(f"control failed for {args}")
    order = Random(SEED)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        output, rss = root / "output", root / "rss"
        for size, rounds in [(4096, 30), (180000, 3)]:
            for shape in ("random", "sorted", "reverse"):
                expected = reference(size, shape, rounds)
                args = [str(size), shape, str(rounds), str(SEED)]
                samples = {before: [], after: []}
                baseline = None
                for trial in range(11):
                    for binary in order.sample([before, after], 2):
                        command = ["/usr/bin/time", "-f", "%M", "-o", str(rss), binary, *args]
                        sample = measured(command, root, output)
                        result = output.read_text()
                        if baseline is None:
                            check(result, expected)
                            baseline = result
                        if baseline != result:
                            raise SystemExit(f"output mismatch for {args}")
                        if trial:
                            samples[binary].append(
                                (sample["cpu_s"] * 1000, sample["wall_s"] * 1000, int(rss.read_text()))
                            )
                print(size, shape, "CPU ms, wall ms, RSS KiB", end=" ")
                for series in samples.values():
                    print([round(statistics.median(column), 2) for column in zip(*series, strict=True)], end=" ")
                ratios = [a[0] / b[0] for a, b in zip(*samples.values(), strict=True)]
                print(f"{statistics.median(ratios):.2f}x", flush=True)


if __name__ == "__main__":
    main()
