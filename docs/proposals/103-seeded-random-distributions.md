---
sep: 103
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Seeded Random Distributions

> **Status:** proposed. Answers [#734](https://git.rdenadai.dev/rdenadai/sigil/issues/734).

## Motivation

The `Rng` of [SEP-060](060-time-and-random.md) produces uniform floats and
bounded integers, and supports choice, shuffle and sampling. Simulations and
randomized fixtures need nonuniform values without selecting a second source
of random state or writing custom sampling arithmetic.

## Proposed interfaces

Add the first three methods to `Rng` from `std.numbers.random`.

| Candidate interface | Contract |
| --- | --- |
| `rng.normal(mean: float64 = 0.0, deviation: float64 = 1.0) -> Result[float64, DistributionError]` | Sample a normal distribution with the given mean and standard deviation. Both are finite, and deviation is nonnegative. |
| `rng.exponential(rate: float64) -> Result[float64, DistributionError]` | Sample a nonnegative waiting time with a positive finite rate, measured as events per unit time. |
| `rng.binomial(trials: int64, probability: float64) -> Result[int64, DistributionError]` | Count successes in `trials` independent trials. Trials are nonnegative and probability is finite and in `[0, 1]`. |

```sigil
import std.numbers.random as random

fn main():
    let rng = random.seeded(42)
    print(rng.normal(mean=10.0, deviation=2.0))
    print(rng.exponential(rate=0.5))
    print(rng.binomial(20, probability=0.25))
```

## Semantics

The methods consume the receiver's existing stream of random bits. On the same
supported build, the same seed and call sequence reproduce the same values and
subsequent draws. Do not promise bit-for-bit identity between different
platform math libraries or algorithm revisions before the stability contract is
decided. Specify any cached state and its behavior across shared aliases; the
first implementation can avoid cached samples.

Invalid parameters produce `InvalidParameter` before advancing the generator.
A normal draw with zero deviation returns its mean, and binomial with zero
trials or probability zero or one returns the fixed result without advancing the
generator. Stochastic draws avoid an undefined logarithm at an endpoint. Return
`SampleOutOfRange` if the computed continuous sample is not representable as
finite `float64`; the random bits spent on that draw stay consumed. A binomial
result is always between zero and the supplied trial count. Prototype a bounded
strategy for large trial counts and extreme probabilities. If the chosen
algorithm needs a narrower published range, report its limit before drawing
and document the reason.

`DistributionError` provides a stable reason and identifies the method and the
offending parameter when applicable. The existing `Rng` methods and secure
entropy API retain their own contracts.

## Validation

Check deterministic fixtures for the chosen algorithms, interleaved existing
uniform calls, degenerate cases, invalid calls that leave state untouched, and
large-count and floating-point edge cases. Compare sample means, variance and
quantiles using pinned seeds and predetermined tolerances. Check default and
optimized builds separately. Measure cost in small and large trial regimes.

Geometric, Poisson, log-normal, Pareto and triangular distributions are follow-up
candidates once this contract is established. Approval should record the initial
algorithms and whether any cross-version reproducibility is promised.
