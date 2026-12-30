"""Compare two Sigil checkouts with alternating native runs on Linux."""

import argparse
import resource
import statistics
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = {
    "bytes": (12_000_000, ["12000000", "7"]),
    "ints": (4_000_000, ["4000000", "3999999"]),
    "map": (300_000, ["300000", "hello"]),
    "records": (12_000, [str(12_000 * 1024 * 1025 // 2)]),
    "indexed": (20_000_000, ["20000000"]),
    "named": (20_000_000, ["40000000"]),
}


def build(root: Path, folder: Path, optimize: bool) -> Path:
    subprocess.run(
        [
            root / "bin/sigilc",
            HERE / "work.sl",
            "--build-dir",
            folder,
            f"--link-arg={HERE.parent / 'persistent_versions/allocations.c'}",
            "--link-arg=-Wl,--wrap=malloc,--wrap=calloc,--wrap=realloc,--wrap=free",
            *(["--optimize"] if optimize else []),
        ],
        cwd=root,
        check=True,
        timeout=300,
    )
    subprocess.run(["opt", "-passes=verify", "-disable-output", folder / "work.ll"], check=True)
    return folder / "work"


def cpu_ms() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (usage.ru_utime + usage.ru_stime) * 1000


def measure(binary: Path, mode: str) -> tuple[float, int]:
    n, expected = CASES[mode]
    start = cpu_ms()
    output = subprocess.check_output([binary, mode, str(n)], text=True, timeout=60).splitlines()
    elapsed = cpu_ms() - start
    calls = int(output.pop(0)) if mode == "map" else 0
    if output != expected:
        raise SystemExit(f"{binary} {mode}: expected {expected}, got {output}")
    return elapsed, calls


def compare(binaries: list[Path], mode: str, rounds: int) -> None:
    calls = [measure(binary, mode)[1] for binary in binaries]
    times: list[list[float]] = [[], []]
    for i in range(rounds):
        for index in (0, 1) if i % 2 == 0 else (1, 0):
            elapsed, count = measure(binaries[index], mode)
            if count != calls[index]:
                raise SystemExit(f"allocation count changed for {binaries[index]}")
            times[index].append(elapsed)
    before, after = map(statistics.median, times)
    print(f"{mode:8} {before:8.2f} -> {after:8.2f} ms  {after / before - 1:+.1%}")
    if mode == "map":
        print(f"  allocation calls: {calls[0]} -> {calls[1]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--rounds", type=int, default=10)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    roots = [args.baseline.resolve(), HERE.parents[2]]
    for optimize in (False, True):
        print("optimized" if optimize else "default")
        with tempfile.TemporaryDirectory() as temp:
            binaries = [build(root, Path(temp) / str(i), optimize) for i, root in enumerate(roots)]
            for mode in CASES:
                compare(binaries, mode, args.rounds)


if __name__ == "__main__":
    main()
