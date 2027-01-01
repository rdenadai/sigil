"""Measure time per draw, its tail and the peak memory of each method, in both build modes. See README.md.

python tests/benchmarks/distributions/measure.py [--output FILE.md] [--rounds 3]

Times are indicative: they depend on the machine and on its load. Raw words per call, which do not, are in check.py.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from argparse import ArgumentParser
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from build import MODES, build

MAX_COUNT = 2**53 - 1
COUNT = 200_000
# (label, method, trials, parameters)
CASES: list[tuple[str, str, int, tuple[float, ...]]] = [
    ("clock alone", "clock", 0, ()),
    ("uniform, prototype", "uniform", 0, ()),
    ("uniform, production", "production", 0, ()),
    ("normal(0, 1)", "normal", 0, (0, 1)),
    ("lognormal(0, 1)", "lognormal", 0, (0, 1)),
    ("exponential(1)", "exponential", 0, (1,)),
    ("triangular(0, 1, 4)", "triangular", 0, (0, 1, 4)),
    ("pareto(3, 1)", "pareto", 0, (3, 1)),
    ("weibull(1.5, 1)", "weibull", 0, (1.5, 1)),
    ("geometric(1e-12)", "geometric", 0, (1e-12,)),
    ("geometric(1 - 1e-12)", "geometric", 0, (1 - 1e-12,)),
    ("gamma(0.01)", "gamma", 0, (0.01, 1)),
    ("gamma(1)", "gamma", 0, (1, 1)),
    ("gamma(1e6)", "gamma", 0, (1e6, 1)),
    ("beta(0.5, 0.5)", "beta", 0, (0.5, 0.5)),
    ("beta(100, 100)", "beta", 0, (100, 100)),
    ("poisson(0.001)", "poisson", 0, (0.001,)),
    ("poisson(9.99)", "poisson", 0, (9.99,)),
    ("poisson(10)", "poisson", 0, (10,)),
    ("poisson(1000)", "poisson", 0, (1000,)),
    ("poisson(2^53 - 1)", "poisson", 0, (float(MAX_COUNT),)),
    ("binomial(20, 1e-12)", "binomial", 20, (1e-12,)),
    ("binomial(20, 1 - 1e-12)", "binomial", 20, (1 - 1e-12,)),
    ("binomial(19, 0.5)", "binomial", 19, (0.5,)),
    ("binomial(20, 0.5)", "binomial", 20, (0.5,)),
    ("binomial(59, 0.5)", "binomial", 59, (0.5,)),
    ("binomial(60, 0.5)", "binomial", 60, (0.5,)),
    ("binomial(10^6, 0.5)", "binomial", 10**6, (0.5,)),
    ("binomial(2^53 - 1, 0.5)", "binomial", MAX_COUNT, (0.5,)),
    ("binomial(2^53 - 1, 1e-16)", "binomial", MAX_COUNT, (1e-16,)),
    ("Bernoulli loop, n = 20, p = 0.5", "bernoulli", 20, (0.5,)),
    ("Bernoulli loop, n = 1000, p = 0.001", "bernoulli", 1000, (0.001,)),
]


def run(program: Path, mode: str, method: str, count: int, trials: int, reals: tuple[float, ...]) -> list[str]:
    command = [str(program), mode, method, str(count), str(trials), *(repr(float(value)) for value in reals)]
    return subprocess.run(command, capture_output=True, text=True, check=True, timeout=300).stdout.split()


def main() -> int:
    parser = ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--output", type=Path, help="also write the tables here")
    parser.add_argument("--rounds", type=int, default=3, help="samples of each cell; the median is shown")
    args = parser.parse_args()
    load_before = os.getloadavg()[0]
    report = []
    with TemporaryDirectory(prefix="sigil-measure-") as folder:
        for mode in MODES:
            program = build("measure", Path(folder), mode)
            report += [
                f"\nBuild mode `{mode}`:\n",
                "| draw | mean ns | p50 ns | p99 ns | p99.9 ns | max ns | peak RSS KiB |",
                "|---|---|---|---|---|---|---|",
            ]
            for label, method, trials, reals in CASES:
                count = COUNT // 20 if trials == 1000 and method == "bernoulli" else COUNT
                loops = [run(program, "loop", method, count, trials, reals) for _ in range(args.rounds)]
                calls = [run(program, "calls", method, count, trials, reals) for _ in range(args.rounds)]
                percentiles = [median(int(sample[i]) for sample in calls) for i in range(4)]
                mean = median(float(sample[0]) for sample in loops)
                peak = median(int(sample[1]) for sample in loops)
                cells = " | ".join(f"{value:.0f}" for value in percentiles)
                report.append(f"| {label} | {mean:.1f} | {cells} | {peak:.0f} |")
                print(report[-1], flush=True)
    header = (
        f"{platform.machine()}, load {load_before:.1f} before and {os.getloadavg()[0]:.1f} after on "
        f"{os.cpu_count()} logical processors, {args.rounds} rounds of {COUNT} calls.\n"
    )
    text = header + "\n".join(report) + "\n"
    if args.output:
        args.output.write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
