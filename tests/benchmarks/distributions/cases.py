"""The inputs of vectors.txt: every call, and the scripted words that force an endpoint or a branch.

python tests/benchmarks/distributions/cases.py FILE

Writes a new vector file, with the results that the prototype gives now. It refuses to write over a file: the vectors
are reviewed, and a test never makes its own expected output. To change them, delete the file by hand and review the
difference.
"""

from __future__ import annotations

import math
import struct
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from build import build

STEPS = 2**53
MAX_COUNT = STEPS - 1
INF = math.inf
NAN = math.nan


def bits(value: float) -> str:
    return struct.pack(">d", value).hex()


def up(value: float) -> float:
    return math.nextafter(value, INF)


def down(value: float) -> float:
    return math.nextafter(value, -INF)


def word(uniform: float) -> str:
    """The raw word whose `float()` is the multiple of 2^-53 at or below `uniform`."""
    return f"{min(int(uniform * STEPS), STEPS - 1) << 11:016x}"


ZERO, LOWEST, HIGHEST = word(0.0), word(1 / STEPS), word(1.0)

lines: list[str] = []


def call(method: str, *arguments: float | int, alias: bool = False) -> str:
    """One input line. A `float` goes as its bits, an `int` in decimal."""
    text = [bits(value) if isinstance(value, float) else str(value) for value in arguments]
    return " ".join(["alias" if alias else "call", method, *text])


def case(name: str, *calls: str, seed: int = 42, script: list[str] | None = None, note: str = "") -> None:
    if note:
        lines.append(f"# {note}")
    extra = f" script={','.join(script)}" if script else ""
    lines.append(f"case {name} seed={seed} revision=candidate{extra}")
    lines.extend(calls)


def old_calls() -> None:
    lines.append("## The old calls, and their place between distribution calls")
    case("old-calls", *["call float", call("int_between", 1, 6)] * 3)
    case(
        "sep-example",
        call("poisson", 12.0),
        call("binomial", 13, 1.0),
        call("geometric", 1.0),
        "call float",
        note="the first example of SEP-103: the last two draws take no word",
    )
    case(
        "interleaved-aliases",
        call("normal", 0.0, 1.0),
        call("poisson", 100.0, alias=True),
        "call float",
        call("normal", 0.0, 1.0, alias=True),
        call("exponential", 0.0),
        call("int_between", -5, 5),
        call("gamma", 2.0, 0.5),
        seed=7,
    )


def constants_and_errors() -> None:
    lines.append("## Results that take no word")
    case(
        "constant",
        call("normal", 3.5, 0.0),
        call("normal", -0.0, -0.0),
        call("lognormal", 1.0, 0.0),
        call("lognormal", 1000.0, 0.0),
        call("lognormal", -1000.0, 0.0),
        call("binomial", 0, 0.5),
        call("binomial", 7, 0.0),
        call("binomial", 7, 1.0),
        call("binomial", MAX_COUNT, 1.0),
        call("poisson", 0.0),
        call("geometric", 1.0),
        call("triangular", 2.0, 2.0, 2.0),
    )
    lines.append("## Rejected before the first word")
    invalid: list[tuple[str, list[tuple[float | int, ...]]]] = [
        ("normal", [(NAN, 1.0), (0.0, INF), (0.0, -1.0), (NAN, 0.0)]),
        ("lognormal", [(INF, 1.0), (0.0, NAN), (0.0, -1.0)]),
        ("exponential", [(0.0,), (-1.0,), (NAN,), (INF,)]),
        ("binomial", [(-1, 0.5), (1, -0.1), (1, 1.5), (1, NAN), (0, 2.0), (-1, 2.0), (STEPS, 0.5), (STEPS, 0.0)]),
        ("poisson", [(-1.0,), (NAN,), (INF,), (float(STEPS),)]),
        ("geometric", [(0.0,), (-0.5,), (up(1.0),), (NAN,), (down(1e-14),), (5e-324,)]),
        ("triangular", [(NAN, 0.0, 1.0), (1.0, 0.0, 2.0), (0.0, 2.0, 1.0), (-1e308, 0.0, 1e308)]),
        ("gamma", [(0.0, 1.0), (1.0, 0.0), (INF, 1.0), (1.0, NAN), (1e-301, 1.0)]),
        ("beta", [(0.0, 1.0), (1.0, -1.0), (NAN, 1.0), (1e-301, 1.0), (1.0, 1e-301)]),
        ("pareto", [(0.0, 1.0), (1.0, 0.0), (INF, 1.0)]),
        ("weibull", [(0.0, 1.0), (1.0, -1.0), (1.0, INF)]),
    ]
    for method, arguments in invalid:
        case(f"invalid-{method}", *[call(method, *values) for values in arguments])


def seeded_runs() -> None:
    lines.append("## Seeded runs")
    runs: dict[str, list[tuple[float | int, ...]]] = {
        "normal": [(0.0, 1.0), (10.0, 2.5), (-1.0, 1e-300)],
        "lognormal": [(0.0, 1.0), (2.0, 0.25)],
        "exponential": [(1.0,), (2.5,), (1e-300,)],
        "triangular": [(0.0, 1.0, 4.0), (-3.0, -3.0, 5.0), (-3.0, 5.0, 5.0), (0.0, 5e-324, 1e-323)],
        "gamma": [(2.0, 0.5), (0.5, 1.0), (10.0, 3.0), (0.01, 1.0)],
        "beta": [(2.0, 3.0), (0.5, 0.5), (0.01, 0.01), (100.0, 1.0)],
        "pareto": [(3.0, 2.0), (0.5, 1.0)],
        "weibull": [(1.5, 2.0), (0.5, 1.0)],
        "geometric": [(0.5,), (0.001,), (1e-14,), (down(1.0),)],
        "poisson": [(1e-20,), (0.1,), (3.5,), (50.0,), (1e6,), (1e12,), (float(MAX_COUNT),)],
        "binomial": [(10, 0.3), (1000, 0.4), (1000, 0.999), (10**6, 1e-6), (MAX_COUNT, 0.5), (MAX_COUNT, 1e-16)],
    }
    for method, arguments in runs.items():
        for index, values in enumerate(arguments):
            case(f"seeded-{method}-{index}", *[call(method, *values)] * 4, seed=1000 + index)


def switches() -> None:
    lines.append("## Both sides of every switch of algorithm, and the switch")
    for name, rate in [("below", down(10.0)), ("at", 10.0), ("above", up(10.0))]:
        case(f"poisson-switch-{name}", *[call("poisson", rate)] * 3, note=f"rate {rate!r}")
    pairs = [(59, 0.5), (60, 0.5), (61, 0.5), (100, down(0.3)), (100, 0.3), (100, up(0.3)), (100, 0.7), (100, 0.71)]
    for n, p in pairs:
        case(f"binomial-switch-{n}-{bits(p)}", *[call("binomial", n, p)] * 3, note=f"trials {n}, probability {p!r}")
    for name, p in [("below", down(0.5)), ("at", 0.5), ("above", up(0.5))]:
        case(f"binomial-reflect-{name}", *[call("binomial", 101, p)] * 3, note=f"probability {p!r}")
    for name, shape in [("below", down(1.0)), ("at", 1.0), ("above", up(1.0))]:
        case(f"gamma-switch-{name}", *[call("gamma", shape, 2.0)] * 3, note=f"shape {shape!r}")
    for name, uniform in [("below", 0.25 - 1 / STEPS), ("at", 0.25), ("lowest", 0.0), ("highest", 1.0)]:
        case(f"triangular-{name}", call("triangular", 0.0, 1.0, 4.0), script=[word(uniform)], note="cut at 0.25")
    for mode in (0.0, 4.0):
        for uniform in (0.0, 1.0):
            call_line = call("triangular", 0.0, mode, 4.0)
            case(f"triangular-mode-{mode:g}-u{uniform:g}", call_line, script=[word(uniform)])


def endpoints() -> None:
    lines.append("## The ends of the open uniform value, and the redraw of zero")
    one_uniform: list[tuple[str, tuple[float | int, ...]]] = [
        ("exponential", (2.0,)),
        ("geometric", (0.25,)),
        ("weibull", (2.0, 1.0)),
        ("pareto", (2.0, 1.0)),
    ]
    for method, arguments in one_uniform:
        for name, script in [("lowest", [LOWEST]), ("highest", [HIGHEST]), ("zero", [ZERO, ZERO, word(0.5)])]:
            case(f"{method}-{name}", call(method, *arguments), script=script)
    for name, script in [("far", [LOWEST, ZERO]), ("near", [HIGHEST, HIGHEST]), ("zero", [ZERO, word(0.5), ZERO])]:
        case(f"normal-{name}", call("normal", 0.0, 1.0), script=list(script))
        case(f"lognormal-{name}", call("lognormal", 0.0, 1.0), script=list(script))
    case("geometric-power", call("geometric", 0.5), script=[word(0.5)], note="u = (1-p)^1 gives 2")
    for name, probability in [("floor", 1e-14), ("above-floor", up(1e-14))]:
        for side, uniform in [("lowest", LOWEST), ("highest", HIGHEST)]:
            case(f"geometric-{name}-{side}", call("geometric", probability), script=[uniform])


def out_of_range() -> None:
    lines.append("## Values that do not fit: the words stay taken, and nothing draws again")
    case("normal-overflow", call("normal", 1e308, 1e308), "call float", script=[LOWEST, ZERO])
    case("lognormal-overflow", call("lognormal", 1000.0, 1.0), "call float")
    case("lognormal-underflow", call("lognormal", -1000.0, 1.0), "call float")
    case("exponential-overflow", call("exponential", 5e-324), "call float")
    case("exponential-underflow", call("exponential", 1.7e308), "call float", script=[HIGHEST])
    case("geometric-unsupported", call("geometric", down(1e-14)), call("geometric", 1e-300), "call float")
    case("pareto-overflow", call("pareto", 0.001, 1.0), "call float", script=[LOWEST])
    case("weibull-overflow", call("weibull", 0.001, 1.0), "call float", script=[LOWEST])
    case("weibull-underflow", call("weibull", 0.001, 1.0), "call float", script=[HIGHEST])
    case("gamma-underflow", call("gamma", 0.001, 1.0), "call float", script=[word(0.5), word(0.0), word(0.5), LOWEST])
    case("gamma-overflow", call("gamma", 10.0, 1e308), "call float")
    case("pareto-through-logs", call("pareto", 0.05, 1e-300), script=[LOWEST])
    case("weibull-through-logs", call("weibull", 0.005, 1e-300), script=[LOWEST])


def inversion_restarts() -> None:
    lines.append("## Inversion: the sum of the rounded probabilities ends below the largest uniform value")
    half = word(0.5)
    for mean in (0.5, 1.5, 3.5, 7.25, 9.5):
        case(f"poisson-highest-{mean}", call("poisson", mean), script=[HIGHEST, half])
    for n, p in [(5, 0.3), (19, 0.5), (50, 0.15), (1000, 0.009), (10**15, 3e-15)]:
        case(f"binomial-highest-{n}", call("binomial", n, p), script=[HIGHEST, half])
    case("poisson-lowest", call("poisson", 3.5), script=[ZERO])
    case("binomial-lowest", call("binomial", 19, 0.3), script=[ZERO])


def rejection(name: str, method: str, arguments: tuple[float | int, ...], squeeze: float) -> None:
    """Every branch of PTRS or BTRS. The two words of an attempt are u, moved by one half, and v."""
    tries = {
        "squeeze-side-below": (0.07 - 1 / STEPS, 0.5),
        "squeeze-side-above": (0.07 + 2 / STEPS, 0.5),
        "squeeze-height-below": (0.5, squeeze),
        "squeeze-height-above": (0.5, squeeze + 1 / STEPS),
        "tail-side-below": (0.012, 0.5),
        "tail-side-above": (0.014, 0.5),
        "tail-height-below": (0.012, 0.012 - 1 / STEPS),
        "tail-height-at": (0.012, 0.012),
        "far-left": (1 / STEPS, 1 / STEPS),
        "far-right": (1.0, 1 / STEPS),
        "high-candidate": (0.5, 1.0),
        "zero": (0.0, 0.0),
    }
    for label, (u, v) in tries.items():
        script = [word(u), word(v)]
        if label == "zero":
            script = [ZERO, word(0.5), ZERO, word(0.5)]
        case(f"{name}-{label}", call(method, *arguments), script=script)


def rejections() -> None:
    lines.append("## The branches of the two rejection samplers")
    for mean in (10.0, 1000.0, float(MAX_COUNT)):
        b = 0.931 + 2.53 * math.sqrt(mean)
        rejection(f"ptrs-{mean:g}", "poisson", (mean,), 0.9277 - 3.6224 / (b - 2.0))
    for n, p in [(60, 0.5), (1000, 0.4), (MAX_COUNT, 0.5)]:
        b = 1.15 + 2.53 * math.sqrt(n * p * (1.0 - p))
        rejection(f"btrs-{n}", "binomial", (n, p), 0.92 - 4.2 / b)


def gamma_and_beta() -> None:
    lines.append("## The branches of gamma and the order of beta")
    # Box-Muller of (1e-4, 0.5) is -4.29, which makes 1 + c x negative for shape 1.
    case("gamma-negative", call("gamma", 1.0, 1.0), script=[word(1e-4), word(0.5)])
    case("gamma-squeeze", call("gamma", 2.0, 1.0), script=[word(0.5), word(0.25), word(0.5)])
    case("gamma-log", call("gamma", 2.0, 1.0), script=[word(0.01), word(0.0), word(0.5)])
    case("gamma-reject", call("gamma", 2.0, 1.0), script=[word(0.01), word(0.0), HIGHEST])
    case("gamma-huge", *[call("gamma", shape, 1.0) for shape in (1e6, 1e16, 1e300, 1.7e308)])
    same = [word(0.5), word(0.25), word(0.5)] * 2
    case("beta-equal", call("beta", 2.0, 2.0), script=same, note="equal gammas: the logarithm of their quotient is 0")
    case("beta-huge", *[call("beta", shape, shape) for shape in (1e6, 1e16, 1e300)])
    case("beta-lopsided", call("beta", 1e300, 1.0), call("beta", 1.0, 1e300), call("beta", 1e-300, 1e300))
    case("beta-tiny", *[call("beta", 1e-300, 1e-300)] * 6, note="both gammas are far below every float")
    case("beta-small", *[call("beta", 0.001, 0.002)] * 6)


def inputs() -> list[str]:
    lines.clear()
    lines.append("# Vectors of the prototype of SEP-103, not yet a frozen revision. replay.sl describes the format.")
    lines.append("# x86-64 Linux with glibc; see README.md. cases.py wrote the inputs.")
    old_calls()
    constants_and_errors()
    seeded_runs()
    switches()
    endpoints()
    out_of_range()
    inversion_restarts()
    rejections()
    gamma_and_beta()
    return lines


def main() -> None:
    target = Path(sys.argv[1])
    if target.exists():
        raise SystemExit(f"{target} exists; reviewed vectors are never written over")
    text = "".join(f"{line}\n" for line in inputs())
    with TemporaryDirectory(prefix="sigil-vectors-") as folder:
        program = build("replay", Path(folder))
        done = subprocess.run([str(program)], input=text, capture_output=True, text=True, check=True)
    target.write_text(done.stdout)


if __name__ == "__main__":
    main()
