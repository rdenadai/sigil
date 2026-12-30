"""Compare large seeded samples of the prototype with references, and count the raw words that the calls took.

python tests/benchmarks/distributions/check.py [--compare-modes] [--output FILE.md] [NAME_PREFIX ...]

The seeds, sample sizes and tolerances are fixed here, before the run. A case fails when the p-value of the
Kolmogorov-Smirnov distance or of chi-square is below 1e-4, or a mean, a variance or the mass of a point is more than
4.5 standard errors from its value. The `control` cases compare a sample with a wrong reference and must fail.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
from argparse import ArgumentParser
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

from build import MODES, build
from reference import (
    NORMAL,
    Cdf,
    beta_i,
    chi_square_p,
    gamma_p,
    kolmogorov_p,
    log_binomial,
    log_poisson,
    triangular_cdf,
)

LEAST_P = 1e-4
MOST_Z = 4.5
COUNT = 200_000
MANY = 1_000_000
MAX_COUNT = 2**53 - 1


@dataclass
class Case:
    name: str
    method: str
    reals: tuple[float, ...]
    trials: int = 0
    count: int = COUNT
    # Continuous reference: the distribution function
    cdf: Cdf | None = None
    # Discrete reference: the logarithm of the probability of a value, and the first value of the support
    log_pmf: Callable[[int], float] | None = None
    first: int = 0
    mean: float | None = None
    variance: float | None = None
    # (description, predicate, probability)
    masses: list[tuple[str, Callable[[float], bool], float]] = field(default_factory=list)
    # An extreme case records words and errors only
    extreme: bool = False
    control: bool = False


def continuous(name: str, method: str, reals: tuple[float, ...], cdf: Cdf, **more: object) -> Case:
    return Case(name, method, reals, cdf=cdf, **more)  # type: ignore[arg-type]


def normal_cases() -> list[Case]:
    phi = NORMAL.cdf
    e = math.e
    tail = [("P(Z > 4)", lambda x: x > 4.0, 1.0 - phi(4.0)), ("P(Z < -4)", lambda x: x < -4.0, phi(-4.0))]
    cases = [
        continuous("normal", "normal", (0, 1), phi, mean=0, variance=1, count=MANY, masses=tail),
        continuous("normal-shifted", "normal", (10, 2.5), lambda x: phi((x - 10) / 2.5), mean=10, variance=6.25),
        continuous(
            "lognormal", "lognormal", (0, 1), lambda x: phi(math.log(x)), mean=math.sqrt(e), variance=(e - 1) * e
        ),
        continuous("lognormal-wide", "lognormal", (2, 5), lambda x: phi((math.log(x) - 2) / 5)),
    ]
    for rate in (1.0, 2.5, 1e-200):
        cases.append(
            continuous(
                f"exponential-{rate:g}",
                "exponential",
                (rate,),
                lambda x, r=rate: -math.expm1(-r * x),
                mean=1 / rate,
                variance=1 / rate**2 if rate > 1e-100 else None,
                masses=[("P(X > 10/rate)", lambda x, r=rate: x > 10 / r, math.exp(-10))],
                count=MANY,
            )
        )
    return cases


def triangular_cases() -> list[Case]:
    cases = []
    for low, mode, high in [(0, 1, 4), (-3, -3, 5), (-3, 5, 5), (-1e300, 0, 1e300)]:
        cases.append(
            continuous(
                f"triangular-{low:g},{mode:g},{high:g}",
                "triangular",
                (low, mode, high),
                triangular_cdf(low, mode, high),
                mean=(low + mode + high) / 3,
                variance=(low**2 + mode**2 + high**2 - low * mode - low * high - mode * high) / 18
                if high - low < 1e100
                else None,
            )
        )
    return cases


def gamma_cases() -> list[Case]:
    cases = []
    for shape, scale in [(0.01, 1), (0.1, 1), (0.5, 2), (0.999, 1), (1, 1), (1.001, 1), (2, 0.5), (10, 3), (1000, 1)]:
        masses = []
        if shape < 0.05:
            # The values that round to zero are errors, and count as 0.0 here.
            below = math.exp(shape * (-1075 * math.log(2.0) - math.log(scale)) - math.lgamma(shape + 1.0))
            masses.append(("underflow", lambda x: x == 0.0, below))
        cases.append(
            continuous(
                f"gamma-{shape:g},{scale:g}",
                "gamma",
                (shape, scale),
                lambda x, a=shape, s=scale: gamma_p(a, x / s),
                mean=shape * scale,
                variance=shape * scale**2,
                masses=masses,
            )
        )
    for shape in (1e8, 1e15):
        # Wilson and Hilferty: the cube root of a large gamma is normal, with an error of order 1/shape.
        cdf = lambda x, a=shape: NORMAL.cdf(((x / a) ** (1 / 3) - (1 - 1 / (9 * a))) * math.sqrt(9 * a))  # noqa: E731
        cases.append(continuous(f"gamma-{shape:g}", "gamma", (shape, 1), cdf, mean=shape, variance=shape))
    return cases


def beta_cases() -> list[Case]:
    cases = []
    for a, b in [(2, 3), (0.5, 0.5), (0.1, 3), (0.01, 0.01), (0.001, 0.002), (100, 1), (1, 1), (50, 70)]:
        total = a + b
        masses = []
        if a < 0.05:
            # Below 2^-1075 a value rounds to 0.0, where I(a, b) is x^a / (a B(a, b)).
            log_beta = math.lgamma(a) + math.lgamma(b) - math.lgamma(total)
            to_zero = math.exp(a * -1075 * math.log(2.0) - math.log(a) - log_beta)
            masses.append(("rounds to 0.0", lambda x: x == 0.0, to_zero))
            # Above 1 - 2^-54 a value rounds to 1.0; by symmetry that is I(b, a) at 2^-54.
            masses.append(("rounds to 1.0", lambda x: x == 1.0, beta_i(b, a, 2.0**-54)))
        cases.append(
            continuous(
                f"beta-{a:g},{b:g}",
                "beta",
                (a, b),
                lambda x, a=a, b=b: beta_i(a, b, x),
                mean=a / total,
                variance=a * b / (total**2 * (total + 1)),
                masses=masses,
            )
        )
    huge = 1e8
    deviation = math.sqrt(0.25 / (2 * huge + 1))
    cases.append(continuous("beta-1e8", "beta", (huge, huge), NormalDistribution(0.5, deviation)))
    cases.append(
        Case(
            "beta-1e-300",
            "beta",
            (1e-300, 3e-300),
            cdf=lambda x: 0.75 if x < 1.0 else 1.0,
            masses=[("is 1.0", lambda x: x == 1.0, 0.25), ("is 0.0", lambda x: x == 0.0, 0.75)],
        )
    )
    return cases


class NormalDistribution:
    def __init__(self, mean: float, deviation: float) -> None:
        self.mean, self.deviation = mean, deviation

    def __call__(self, x: float) -> float:
        return NORMAL.cdf((x - self.mean) / self.deviation)


def tail_cases() -> list[Case]:
    cases = []
    for shape, scale in [(3, 2), (0.5, 1), (1.5, 1e-200)]:
        cases.append(
            continuous(
                f"pareto-{shape:g},{scale:g}",
                "pareto",
                (shape, scale),
                lambda x, a=shape, s=scale: -math.expm1(-a * math.log(x / s)) if x > s else 0.0,
                mean=shape * scale / (shape - 1) if shape > 2 else None,
                masses=[("P(X > 100 scale)", lambda x, s=scale: x > 100 * s, 100.0**-shape)],
            )
        )
    for shape, scale in [(1.5, 2), (0.5, 1), (5, 1), (0.05, 1)]:
        first, second = math.gamma(1 + 1 / shape), math.gamma(1 + 2 / shape)
        cases.append(
            continuous(
                f"weibull-{shape:g},{scale:g}",
                "weibull",
                (shape, scale),
                lambda x, k=shape, s=scale: -math.expm1(-((x / s) ** k)),
                mean=scale * first if shape > 0.1 else None,
                variance=scale**2 * (second - first**2) if shape > 0.4 else None,
            )
        )
    return cases


def discrete(name: str, method: str, p: float, log_pmf: Callable[[int], float], **more: object) -> Case:
    return Case(name, method, (p,), log_pmf=log_pmf, **more)  # type: ignore[arg-type]


def poisson_pmf(mu: float) -> Callable[[int], float]:
    return lambda k: k * math.log(mu) - mu - math.lgamma(k + 1)


def binomial_pmf(n: int, p: float) -> Callable[[int], float]:
    def log_pmf(k: int) -> float:
        choose = math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
        if n > 10**7:
            # lgamma loses digits for a large n; here k is small, so sum the factors.
            choose = sum(math.log((n - i) / (i + 1)) for i in range(k))
        return choose + k * math.log(p) + (n - k) * math.log1p(-p)

    return log_pmf


def normal_count(mean: float, variance: float, skew: float) -> Cdf:
    """The normal approximation of a huge count with its skewness, for values moved by one half."""

    def cdf(k: float) -> float:
        z = (k + 0.5 - mean) / math.sqrt(variance)
        return NORMAL.cdf(z) - NORMAL.pdf(z) * (z * z - 1) * skew / 6

    return cdf


def poisson_cases() -> list[Case]:
    cases = []
    for mu in (1e-4, 0.5, 3.5, math.nextafter(10, 0), 10.0, math.nextafter(10, 11), 10.5, 17.3, 30.0, 1000.0, 1e6):
        cases.append(
            discrete(f"poisson-{mu:.17g}", "poisson", mu, poisson_pmf(mu), mean=mu, variance=mu, count=MANY)
        )
    for mu in (1e12, float(MAX_COUNT)):
        cases.append(
            Case(f"poisson-{mu:g}", "poisson", (mu,), cdf=normal_count(mu, mu, mu**-0.5), mean=mu, variance=mu)
        )
    return cases


def binomial_cases() -> list[Case]:
    cases = []
    pairs = [(10, 0.3), (19, 0.5), (20, 0.5), (21, 0.5), (100, math.nextafter(0.1, 0)), (100, 0.1), (25, 0.9)]
    pairs += [(101, math.nextafter(0.5, 1)), (30, 0.5), (60, 0.2), (1000, 0.4), (10**6, 0.5), (10**6, 1e-5)]
    pairs += [(10**12, 3e-12), (10**12, 4e-11)]
    # Around the switch at a mean of 30
    pairs += [(59, 0.5), (60, 0.5), (61, 0.5), (100, math.nextafter(0.3, 0)), (100, 0.3), (100, 0.7), (1000, 0.029)]
    for n, p in pairs:
        cases.append(
            Case(
                f"binomial-{n:g},{p:.17g}",
                "binomial",
                (p,),
                trials=n,
                log_pmf=binomial_pmf(n, p),
                mean=n * p,
                variance=n * p * (1 - p),
                count=MANY,
            )
        )
    for n, p in [(10**15, 0.3), (MAX_COUNT, 0.5), (MAX_COUNT, 0.999999)]:
        q = 1.0 - p
        mean, variance = n * p, n * p * q
        cases.append(
            Case(
                f"binomial-{n:g},{p:g}",
                "binomial",
                (p,),
                trials=n,
                cdf=normal_count(mean, variance, (q - p) / math.sqrt(variance)),
                mean=mean,
                variance=variance,
            )
        )
    return cases


def geometric_cases() -> list[Case]:
    cases = []
    for p in (0.999, 0.5, 0.01):
        cases.append(
            discrete(
                f"geometric-{p:g}",
                "geometric",
                p,
                lambda k, p=p: math.log(p) + (k - 1) * math.log1p(-p),
                first=1,
                mean=1 / p,
                variance=(1 - p) / p**2,
                count=MANY,
            )
        )
    p = 1e-12
    cdf = lambda k, p=p: -math.expm1(math.floor(k) * math.log1p(-p))  # noqa: E731
    cases.append(Case("geometric-1e-12", "geometric", (p,), cdf=cdf, mean=1 / p, variance=(1 - p) / p**2))
    return cases


def extreme_cases() -> list[Case]:
    tiny, huge = 5e-324, 1.7976931348623157e308
    runs: list[tuple[str, tuple[float, ...], int]] = [
        ("normal", (huge, huge), 0),
        ("normal", (0, tiny), 0),
        ("lognormal", (0, 1e300), 0),
        ("exponential", (tiny,), 0),
        ("exponential", (huge,), 0),
        ("triangular", (-huge / 2, 0, huge / 2), 0),
        ("triangular", (0, tiny, tiny), 0),
        ("gamma", (1e-300, 1), 0),
        ("gamma", (1.0, huge), 0),
        ("gamma", (huge, 1), 0),
        ("beta", (huge, huge), 0),
        ("beta", (huge, 1e-300), 0),
        ("pareto", (tiny, 1), 0),
        ("pareto", (huge, huge), 0),
        ("weibull", (tiny, 1), 0),
        ("weibull", (huge, huge), 0),
        ("geometric", (1e-14,), 0),
        ("geometric", (math.nextafter(1.0, 0),), 0),
        ("poisson", (tiny,), 0),
        ("poisson", (10,), 0),
        ("poisson", (float(MAX_COUNT),), 0),
        ("binomial", (tiny,), MAX_COUNT),
        ("binomial", (1 - 2**-53,), MAX_COUNT),
        ("binomial", (0.5,), 60),
        ("binomial", (0.5,), MAX_COUNT),
    ]
    return [
        Case(f"extreme-{method}-{index}", method, reals, trials=trials, count=MANY, extreme=True)
        for index, (method, reals, trials) in enumerate(runs)
    ]


def control_cases() -> list[Case]:
    """Each has a reference that is slightly wrong, which the checks must notice."""
    return [
        continuous("control-normal", "normal", (0, 1), lambda x: NORMAL.cdf(x / 1.02), control=True),
        discrete("control-poisson", "poisson", 10.0, poisson_pmf(10.1), control=True, count=MANY),
        continuous("control-gamma", "gamma", (2, 1), lambda x: gamma_p(2.05, x), control=True),
    ]


def all_cases() -> list[Case]:
    groups = [normal_cases, triangular_cases, gamma_cases, beta_cases, tail_cases, poisson_cases, binomial_cases]
    groups += [geometric_cases, extreme_cases, control_cases]
    return [case for group in groups for case in group()]


def sample(program: Path, case: Case, seed: int, environment: dict[str, str] | None = None) -> str:
    reals = [repr(float(value)) for value in case.reals]
    command = [str(program), case.method, str(case.count), str(seed), str(case.trials), *reals]
    done = subprocess.run(command, capture_output=True, text=True, check=True, timeout=300, env=environment)
    return done.stdout


# Makes glibc take the variants of `log`, `exp` and the rest that a processor without FMA and AVX gets.
OTHER_LIBM = "glibc.cpu.hwcaps=-FMA,-FMA4,-AVX2,-AVX"


def ks_distance(values: list[float], cdf: Cdf, step_values: bool, within: tuple[float, float]) -> float:
    """The distance at 2000 of the sorted values inside `within`, on both sides of a step that is not a point mass."""
    count = len(values)
    most = 0.0
    for index in range(0, count, max(1, count // 2000)):
        x = values[index]
        if not within[0] <= x <= within[1]:
            continue
        expected = cdf(x)
        above = bisect_right(values, x) / count
        most = max(most, abs(above - expected))
        below = bisect_left(values, x) / count
        if not step_values and above - below <= 1 / count:
            most = max(most, abs(below - expected))
    return most


def chi_square(values: list[int], case: Case) -> tuple[float, int]:
    """Chi-square over bins of at least ten expected values."""
    assert case.log_pmf is not None
    observed = Counter(values)
    count = len(values)
    low, high = min(observed), max(observed)
    start = max(case.first, low - 50)
    end = high + 50 if case.method != "binomial" else min(case.trials, high + 50)
    bins: list[tuple[float, int]] = []
    expected, seen, covered_expected, covered_seen = 0.0, 0, 0.0, 0
    for k in range(start, end + 1):
        expected += count * math.exp(case.log_pmf(k))
        seen += observed.get(k, 0)
        if expected >= 10.0:
            bins.append((expected, seen))
            covered_expected += expected
            covered_seen += seen
            expected, seen = 0.0, 0
    rest = (count - covered_expected, count - covered_seen)
    if rest[0] >= 10.0:
        bins.append(rest)
    else:
        last = bins.pop()
        bins.append((last[0] + rest[0], last[1] + rest[1]))
    return sum((seen - want) ** 2 / want for want, seen in bins), len(bins) - 1


def moments(values: list[float], case: Case) -> tuple[float | None, float | None]:
    """How many standard errors the mean and the variance are from their values."""
    if case.mean is None:
        return None, None
    count = len(values)
    # Differences from the reference mean, so that a huge mean does not hide a small spread.
    if case.method in ("poisson", "binomial", "geometric"):
        offsets = [float(int(value) - round(case.mean)) + (round(case.mean) - case.mean) for value in values]
    else:
        offsets = [value - case.mean for value in values]
    scale = max(map(abs, offsets)) or 1.0
    scaled = [offset / scale for offset in offsets]
    first = math.fsum(scaled) / count
    second = math.fsum((x - first) ** 2 for x in scaled) / count
    fourth = math.fsum((x - first) ** 4 for x in scaled) / count
    mean_z = first / math.sqrt(second / count)
    if case.variance is None:
        return mean_z, None
    variance_z = (second - case.variance / scale / scale) / math.sqrt((fourth - second**2) / count)
    return mean_z, variance_z


@dataclass
class Result:
    name: str
    count: int
    test: str
    mean_z: float | None
    variance_z: float | None
    masses: str
    words_mean: float
    words_most: int
    errors: int
    passed: bool


def judge(case: Case, output: str) -> Result:
    lines = output.split()
    total, most = int(lines[-2]), int(lines[-1])
    body = lines[:-3]
    assert len(body) == case.count, (case.name, len(body))
    errors = sum(1 for line in body if line[0] in "SIU")
    words_mean = total / case.count
    if case.extreme:
        return Result(case.name, case.count, "-", None, None, "-", words_mean, most, errors, True)
    passed = True
    underflow_is_zero = case.method == "gamma"
    values = [0.0 if line[0] == "S" and underflow_is_zero else float(line) for line in body]
    if case.log_pmf is not None:
        counts = [int(line) for line in body]
        statistic, freedom = chi_square(counts, case)
        p = chi_square_p(statistic, freedom)
        test = f"chi2 {statistic:.1f}/{freedom} p={p:.3f}"
    else:
        assert case.cdf is not None
        ordered = sorted(values)
        step_values = case.method in ("poisson", "binomial", "geometric") or case.name == "beta-1e-300"
        # A beta of small shapes rounds much of its mass to 0.0 or 1.0, and next to 1 the floats are far apart for
        # the mass there. The masses of the two ends are checked apart.
        within = (5e-324, 1.0 - 1e-6) if case.method == "beta" and not step_values else (-math.inf, math.inf)
        distance = ks_distance(ordered, case.cdf, step_values, within)
        p = kolmogorov_p(distance, case.count)
        test = f"KS {distance:.5f} p={p:.3f}"
    passed &= p >= LEAST_P
    mean_z, variance_z = moments(values, case)
    for z in (mean_z, variance_z):
        passed &= z is None or abs(z) <= MOST_Z
    masses = []
    for label, holds, probability in case.masses:
        seen = sum(1 for value in values if holds(value))
        z = (seen - case.count * probability) / math.sqrt(case.count * probability * (1 - probability))
        passed &= abs(z) <= MOST_Z
        masses.append(f"{label}: {seen / case.count:.3g} vs {probability:.3g} (z={z:+.1f})")
    return Result(
        case.name, case.count, test, mean_z, variance_z, "; ".join(masses) or "-",
        words_mean, most, errors, bool(passed),
    )


def table(results: list[Result]) -> str:
    def number(value: float | None) -> str:
        return "-" if value is None else f"{value:+.2f}"

    rows = [
        "| case | n | distance | mean z | var z | point masses | words/call | most | errors | verdict |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        verdict = "pass" if r.passed else "FAIL"
        rows.append(
            f"| {r.name} | {r.count} | {r.test} | {number(r.mean_z)} | {number(r.variance_z)} | {r.masses} "
            f"| {r.words_mean:.3f} | {r.words_most} | {r.errors} | {verdict} |"
        )
    return "\n".join(rows) + "\n"


def accuracy(folder: Path) -> str:
    """The largest error of the logarithms of probabilities, against 60-digit decimal arithmetic."""
    points: list[tuple[str, float]] = []
    for mu in (10.0, 10.5, 1000.0, 123456.789, 1e9, 1e12, float(MAX_COUNT)):
        for away in (-8, -3, -1, 0, 1, 3, 8, 30):
            k = max(0, int(mu) + int(away * math.sqrt(mu)))
            points.append((f"poisson {k} {mu!r}", log_poisson(k, mu)))
        points.append((f"poisson 0 {mu!r}", log_poisson(0, mu)))
    for n, p in [(20, 0.5), (1000, 0.4), (10**6, 1e-5), (10**9, 0.123), (10**15, 0.3), (MAX_COUNT, 0.5)]:
        for away in (-8, -3, -1, 0, 1, 3, 8, 30):
            k = min(n, max(0, round(n * p) + int(away * math.sqrt(n * p * (1 - p)))))
            points.append((f"binomial {k} {n} {p!r}", log_binomial(k, n, p)))
        points.append((f"binomial {n} {n} {p!r}", log_binomial(n, n, p)))
    program = build("accuracy", folder)
    text = "".join(f"{line}\n" for line, _ in points)
    done = subprocess.run([str(program)], input=text, capture_output=True, text=True, check=True)
    worst: dict[str, tuple[float, str]] = {}
    for (line, want), got in zip(points, done.stdout.split(), strict=True):
        # An error of the logarithm is a relative error of the probability; far tails are relative to their size.
        error = abs(float(got) - want) / max(1.0, abs(want))
        kind = line.split()[0]
        if error >= worst.get(kind, (-1.0, ""))[0]:
            worst[kind] = (error, line)
    lines = [f"{kind}: {error:.2e} at `{line}`" for kind, (error, line) in worst.items()]
    return f"{len(points)} points. Largest error of log p over max(1, |log p|). " + ". ".join(lines) + ".\n"


def main() -> int:
    parser = ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("names", nargs="*", help="run the cases whose names start with one of these")
    parser.add_argument("--compare-modes", action="store_true", help="require the same output in both build modes")
    parser.add_argument("--compare-libm", action="store_true", help="count the values another libm variant changes")
    parser.add_argument("--output", type=Path, help="also write the table here")
    args = parser.parse_args()
    cases = all_cases()
    seeds = {case.name: 20261230 + index for index, case in enumerate(cases)}
    if args.names:
        cases = [case for case in cases if case.name.startswith(tuple(args.names))]
    results, drift = [], []
    changed: list[str] = []
    with TemporaryDirectory(prefix="sigil-check-") as folder:
        programs = {mode: build("sample", Path(folder), mode) for mode in MODES}
        report = "" if args.names else accuracy(Path(folder))
        for case in cases:
            output = sample(programs["optimize"], case, seeds[case.name])
            if args.compare_modes and sample(programs["default"], case, seeds[case.name]) != output:
                drift.append(case.name)
            if args.compare_libm:
                environment = {**os.environ, "GLIBC_TUNABLES": OTHER_LIBM}
                other = sample(programs["optimize"], case, seeds[case.name], environment)
                values, others = output.split("\n"), other.split("\n")
                count = sum(a != b for a, b in zip(values, others, strict=True))
                if count:
                    words = "the same" if values[-2] == others[-2] else "different"
                    changed.append(f"| {case.name} | {count} | {case.count} | {words} |")
            result = judge(case, output)
            results.append(result)
            print(table([result]).splitlines()[-1], flush=True)
    wrong = [r.name for r, case in zip(results, cases, strict=True) if r.passed == case.control]
    report += table(results)
    if args.compare_modes:
        report += f"\nBoth build modes gave the same output in {len(cases) - len(drift)} of {len(cases)} cases.\n"
    if args.compare_libm:
        report += "\n| case | values changed by the other libm variant | of | raw words taken |\n|---|---|---|---|\n"
        report += "".join(f"{row}\n" for row in changed)
    if args.output:
        args.output.write_text(report)
    print(report if not args.output else "")
    print(f"unexpected verdicts: {wrong or 'none'}; mode differences: {drift or 'none'}")
    return 1 if wrong or drift else 0


if __name__ == "__main__":
    sys.exit(main())
