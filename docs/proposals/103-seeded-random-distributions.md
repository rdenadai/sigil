---
sep: 103
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [numerical-computing, testing]
depends-on: [060]
related: [054, 102]
---

# Seeded Random Distributions

> **Status:** accepted on 2026-12-29. Implementation tracked in [#734](https://git.rdenadai.dev/rdenadai/sigil/issues/734).

## Motivation

The `Rng` of [SEP-060](060-time-and-random.md) produces uniform floats and
bounded integers, and supports choice, shuffle and sampling. Simulations and
randomized fixtures need nonuniform values without selecting a second source
of random state or writing custom sampling arithmetic.

## Interfaces

Extend `Rng` in `std.numbers.random`. Each method below returns
`Result[T, DistributionError]`. Parameters are `float64` except for
`trials: int64`. All real parameters must be finite. The notation in
the table gives the exact public argument order and defaults.

| Method | T | Meaning and admissible parameters |
| --- | --- | --- |
| `normal(mean=0.0, deviation=1.0)` | `float64` | Standard deviation at least zero |
| `exponential(rate)` | `float64` | Positive events per unit time, mean 1/rate |
| `binomial(trials, probability)` | `int64` | Successes in a nonnegative number of trials, probability in [0, 1] |
| `poisson(rate)` | `int64` | Nonnegative expected count in a fixed interval |
| `geometric(probability)` | `int64` | Trials through the first success, counting from one, probability in (0, 1] |
| `lognormal(mean=0.0, deviation=1.0)` | `float64` | Mean and nonnegative deviation of the natural logarithm |
| `triangular(low, mode, high)` | `float64` | Lower bound ≤ most likely value ≤ upper bound |
| `gamma(shape, scale=1.0)` | `float64` | Positive shape and scale, mean shape times scale |
| `beta(alpha, beta)` | `float64` | Two positive shapes, support [0, 1] |
| `pareto(shape, scale=1.0)` | `float64` | Positive tail shape and positive minimum, type I |
| `weibull(shape, scale=1.0)` | `float64` | Positive shape and scale |

## Complete examples

```sigil
import std.numbers.random as random

fn main() -> Result[None, Error]:
    try replay_samples()
    return Ok(None)

fn replay_samples() -> Result[None, random.DistributionError]:
    let arrivals = random.seeded(42)
    let replay = random.seeded(42)
    let requests = try arrivals.poisson(rate=12.0)
    let repeated = try replay.poisson(rate=12.0)
    print(requests == repeated)
    print(try arrivals.binomial(requests, probability=1.0))
    print(try arrivals.geometric(probability=1.0))
    print(arrivals.float() == replay.float())
    return Ok(None)
```

The first comparison is true. The binomial returns the original count,
and the geometric draw returns 1. The last comparison is true because
neither deterministic call advanced the stream.

```sigil
import std.numbers.random as random

fn main():
    let rng = random.seeded(7)
    print(rng.gamma(shape=2.0, scale=0.5))
    print(rng.exponential(rate=0.0))
```

The gamma draw has mean 1 over repeated trials. The second call returns
`InvalidParameter` for `rate` without drawing a uniform value.

## Semantics and replay

Preserve the [existing generator](../../src/std/numbers/random.sl) and
every sequence of old calls. Add a named algorithm revision
`DistributionVersion.V1`. The existing `random.seeded(seed)` always selects
V1. A second, explicit `random.seeded_version(seed: int64, version: DistributionVersion) -> Rng`
lets programs select a revision without changing the arity of a stored
`seeded` function. `rng.version()` reports it. A new revision requires a new
identifier and fixtures. Persist the seed, revision and ordered calls for
replay. Revision applies to distribution algorithms alone.

On a fixed target with the same floating-point and math-library behavior
the same inputs and revision must replay across releases. Retain old
implementations when adding revisions. No portable bitwise promise applies
to transcendentals or rejection decisions that can change with rounding.
Record the target and math backend in replay reports. Never enable
reassociation that changes replay in optimized builds.

Aliases share one evolving stream. Avoid hidden spare samples. Validate
every parameter before checking for a constant result. Zero deviation
returns the mean for normal and its exponential for lognormal. Zero trials,
probability 0 or 1 for binomial, zero Poisson rate, geometric probability 1
and coincident triangular endpoints likewise take no bits. All other
draws use the same stream as `rng.float()` and `rng.int_between`.
These distributions are for simulation and testing.

## Error handling

`DistributionError` contains `reason`, `message: string`, `method: string` and
`parameter: Option[string]`. Use `InvalidParameter` for violations of
the table and `UnsupportedRange` for a documented algorithm bound. Reject
before consuming bits. For V1, cap binomial trials and Poisson rate at
2^53 − 1 so consecutive input counts remain distinguishable in float64.
Use exact integer checks on returned counts. Never clip a tail to that
input limit.

Return `SampleOutOfRange` for an unrepresentable integer draw, a nonfinite
continuous result or underflow to zero where support excludes zero.
Consumed bits stay consumed. Never silently redraw until a value fits.
A deterministic overflow such as lognormal with mean 1000 and deviation
zero consumes no bits.

## Implementation notes

Implement V1 in Sigil using the existing stream. The following algorithm
choices are candidates for numerical validation before freezing fixtures.

- Generate an open-unit uniform for logarithms by excluding both endpoints.
  Use an uncached Box–Muller draw for normal and exponentiate for lognormal.
- Use stable inverse transforms for exponential, geometric, Weibull, Pareto
  and triangular draws. Test both triangular modes at the endpoints.
- For low expected counts use inversion, switching to transformed rejection
  for large Poisson and binomial draws. Reflect binomial probabilities above
  one half. Avoid one loop per trial.
- For gamma evaluate a shape-adjusted rejection sampler, with a separate
  path below shape one. Form beta from independent gamma draws in log space
  to avoid dividing two values that have both rounded to zero.

Record exact thresholds, constants, uniform consumption and rounding rules
in the V1 fixtures before freezing V1. Test that retry paths progress for
extreme parameters. Preserve the current secure entropy interface separately.

### Required prototype before accepting V1

Before freezing V1, exercise all eleven methods in a standalone Sigil
prototype under `tests/benchmarks/`. Use an instrumented copy of the
current generator in test code only.
Compare its raw stream with the production generator first. Do not
publish `DistributionVersion.V1` until the following evidence is reviewed.

1. For each method record the algorithm and reference, exact constants,
   integer widths, branch predicates, endpoint conventions and rounding
   order. Include the exact switch points for inversion and rejection,
   the small-shape path for gamma and the composition order for beta.
2. For each vector record the seed, revision, ordered calls, argument and
   result bit patterns or typed error, raw draw count per call and next
   raw word. Include words discarded by rejection. Pin zero-draw cases,
   retries, both sides of every switch and the switch itself. A scripted
   test stream can force endpoint and rejection cases alongside seeded runs.
3. Replay under both optimization modes, compare all fields on the same
   target and run the same inputs on the supported architectures. Publish
   the target, math library and observed differences. Distinguish numerical
   drift from a different number of draws, which affects every later call.
4. Check independent statistical references and declared error tolerances
   as well as replay. A repeatable biased distribution still fails. Measure
   retry tails and rule out non-progress for supported extreme parameters.
   Narrow a parameter range explicitly before freezing if evidence requires it.

Keep reviewed vectors under version control. A change to a frozen algorithm
requires a new revision, preserving the old vectors and implementation.
Routine test runs must never regenerate their own expected outputs.

## Performance and memory

Target constant scratch and expected constant work per draw in the large
count regime. Rejection sampling has variable cost. Under `tests/benchmarks/`
measure median and tail latency, uniform calls per draw and peak RSS across
small and large parameters, including probabilities near 0 and 1. Compare
with uniform draws and a small direct Bernoulli loop in both build modes.

## Alternatives considered and decisions

A single mutable default algorithm would break stored simulations. Keep
versioned replay and a single shared generator. Caching a second normal
would complicate aliasing and interleaved draws. Defer multinomial and
Dirichlet until vector shapes, validation and replay have their own contract.

## Validation

Pin exact sequences including subsequent uniform draws for each supported
target. Replay invalid, deterministic, interleaved and aliased calls across
releases. Use predetermined seeds and tolerances for means, quantiles,
variance where finite and mass at boundaries. Verify count frequencies
against independent small exact distributions. Cover rare events, tail
overflow, extreme shapes and the switch between algorithms. No probabilistic
test should pick a seed at run time.

## Revision history

### Update — 2026-12-28

- Expanded the design to eleven distributions and versioned replay.
- Required prototype measurements and deterministic fixtures before freezing V1 so a
  sampler change cannot silently alter later draws.
- Indexed the proposal under `numerical-computing`, `testing` and recorded
  prerequisites for implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- Accepted the distribution API. The prototype and reviewed vectors
  remain prerequisites for freezing and publishing V1 under #734.
