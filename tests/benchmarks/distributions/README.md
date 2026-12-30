# Seeded distributions: the prototype of SEP-103

The evidence that [SEP-103](../../../docs/proposals/103-seeded-random-distributions.md) asks for before
`DistributionVersion.V1` is frozen ([#734](https://git.rdenadai.dev/rdenadai/sigil/issues/734)). Nothing here is
public: the revision is called `candidate`, and `src/` is untouched. [results.md](results.md) has the tables of one run.

| File | What it has |
|---|---|
| `stream.sl` | instrumented copy of the generator of `std.numbers.random`; `parity.sl` compares the two |
| `continuous.sl`, `gamma.sl`, `discrete.sl` | the eleven samplers |
| `special.sl`, `errors.sl`, `dispatch.sl` | numerical helpers, `DistributionError`, one entry by name |
| `vectors.txt`, `replay.sl`, `cases.py` | reviewed vectors, their runner, and the inputs they came from |
| `check.py`, `reference.py`, `sample.sl`, `accuracy.sl` | statistical checks against the Python standard library |
| `measure.py`, `measure.sl` | time, tail and peak memory |

```sh
uv run pytest tests/e2e/test_distribution_vectors.py -q     # vectors and parity, both build modes
uv run python tests/benchmarks/distributions/check.py --compare-modes --compare-libm   # about 4 minutes
uv run python tests/benchmarks/distributions/measure.py     # under a minute
```

## Conventions

- **Integers** are `int64`, reals `float64`. A word is one `xoshiro256**` output, the same as `rng.float()` takes.
- **`float()`** is `(word >> 11) / 2^53`, in [0, 1). **Open uniform** `U` is `float()`, and again while it is 0: it is
  in [2^-53, 1 - 2^-53], symmetric around 1/2. So the largest exponential value is 36.74/rate and |normal z| <= 8.57,
  and an event with a probability below 2^-53 never happens.
- **Rounding** is one IEEE operation at a time, in the order written in the source, ties to even. No `contract`, `fast`
  or `reassoc` flag is in the IR, and no fused instruction is in the x86-64 binary or in an AArch64 assembly of the
  same IR. `product_error` calls `fma` on purpose.
- **Validation** first: each parameter in the order of the signature, finite before its range, then `UnsupportedRange`.
  For `binomial`: trials below 0, then probability, then trials above 2^53 - 1. No word is taken.
- **Constant results** take no word: `normal` with deviation 0 (the mean, sign kept), `lognormal` with deviation 0
  (`exp(mean)`, or `SampleOutOfRange`), `binomial` with 0 trials or probability 0 or 1, `poisson(0)`, `geometric(1)`,
  `triangular` with `low == high`. `-0.0` counts as 0.
- **SampleOutOfRange**: a result that is not finite; 0 from `exponential`, `lognormal`, `gamma`, `pareto`, `weibull`;
  a geometric quotient of 2^63 or more. Words stay taken. `beta` returns 0.0 and 1.0, which are in its support.

## Methods

### Transforms (`continuous.sl`)

`e` is `-log(U)`.

| Method | Words | Formula, in this order | Predicates and endpoints |
|---|---|---|---|
| normal | 2 | `z = sqrt(-2.0 * log(U1)) * cos(TAU * f2)`; `mean + deviation * z` | `U1` open, `f2 = float()`. Box and Muller (1958). The sine is not kept |
| lognormal | 2 | `exp(mean + deviation * z)` | as normal |
| exponential | 1 | `-log(U) / rate` | |
| weibull | 1 | `scale * pow(e, 1.0 / shape)`; else `exp(log(scale) + log(e) / shape)` | the second form when the power is not finite or is below the smallest normal float |
| pareto | 1 | `q = e / shape`; `scale * exp(q)`; else `exp(log(scale) + q)` | same rule. Never below `scale` |
| triangular | 1 | `cut = (mode - low) / (high - low)`; `u < cut`: `low + width * sqrt(u * cut)`; else `high - width * sqrt((1.0 - u) * (1.0 - cut))`; then clamp to [low, high] | `u = float()`, strict `<`. A `high - low` that overflows is `UnsupportedRange` |

### Gamma and beta (`gamma.sl`)

G. Marsaglia and W. W. Tsang, "A Simple Method for Generating Gamma Variables", ACM TOMS 26 (2000).

- `shape < 1.0` (**small shape**): sample shape + 1, then multiply by `U^(1/shape)`, kept as `boost = log(U) / shape`.
  The boost uniform is taken after the rejection loop. `shape == 1.0` takes the direct path.
- `d = lifted - 1/3`, `c = (1/3) / sqrt(d)`. Each attempt: `x` by Box-Muller (2 words), `t = c * x`. If `t <= -1`,
  start again without a third word. Else `u` open uniform (1 word).
- Squeeze: `u < 1.0 - 0.0331 * (x^2 * x^2)`. Else accept when `log(u) < 0.5 * x^2 + d * (3.0 * g(t) - t * t * (3.0 +
  t))`, with `g(t) = log(1 + t) - t`: the paper's `d(1 - v + log v)` without its cancellation, so that a shape of 1e15
  is still accepted correctly. `g` is a series of terms up to t^9 when |t| < 0.01, else `log1p(t) - t`.
- `core = d * (1+t)(1+t)(1+t)`. Result: `core * scale` when `boost == 0`, else `exp(log(core) + boost + log(scale))`.
- **Beta**: the whole gamma of `alpha` (its loop, then its boost), then that of `beta`. `r = log(core_b / core_a) +
  (boost_b - boost_a)`. `r <= 0`: `1 / (1 + exp(r))`; else `k = exp(-r)`, `k / (1 + k)`.
- Shapes below 1e-300 are `UnsupportedRange`: both boosts of a beta could be -infinity.

### Counts (`discrete.sl`)

**Geometric**, 1 word: `q = log(U) / log1p(-p)`; `1 + floor(q)`. `u = (1-p)^k` gives k + 1.

**Poisson** switches at `rate < 10.0` (inversion) against `rate >= 10.0` (PTRS). **Binomial** first returns
`n - X(1 - p)` when `p > 0.5` (strict; `1 - p` is exact there), then switches at `float(n) * p < 10.0` (inversion)
against `>= 10.0` (BTRS). `100, 0.9` is below the switch, because `1 - 0.9` is `0.09999999999999998`.

**Inversion**, 1 word: `u = float()`, `k = 0`, `term = P(0)`; while `u > term` and `k < end`: `u -= term`, `k += 1`,
update `term`. `P(0) = exp(-mu)` and `term * (mu / k)`; or `exp(n * log1p(-p))` and `term * (float(n - k + 1) /
float(k) * (p / (1 - p)))`. `end` is 110, or `min(n, 110)`. If `u > term` at the end, take a new word and start again.

**Rejection**: W. Hormann, "The transformed rejection method for generating Poisson random variables", Insurance:
Mathematics and Economics 12 (1993), and "The generation of binomial random variates", J. Statist. Comput. Simul. 46
(1993). Each attempt takes two words: `u = U - 0.5`, `v = U`, `s = 0.5 - sqrt(u * u)`.

| | PTRS (Poisson) | BTRS (binomial, p <= 0.5) |
|---|---|---|
| setup | `b = 0.931 + 2.53 sqrt(mu)`, `a = -0.059 + 0.02483 b`, `1/alpha = 1.1239 + 1.1328 / (b - 3.4)`, `vr = 0.9277 - 3.6224 / (b - 2)` | `spq = sqrt(np (1 - p))`, `b = 1.15 + 2.53 spq`, `a = -0.0873 + 0.0248 b + 0.01 p`, `vr = 0.92 - 4.2 / b`, `alpha = (2.83 + 5.1 / b) spq`, `mode = floor((n+1) p)` |
| mean | `base = floor(mu)`, `f = mu - base` | `base = floor(np)`, `f = (np - base) + fma(n, p, -np)` |
| candidate | `o = floor((2a/s + b) u + f + 0.43)`, `k = base + o` | `o = floor((2a/s + b) u + f + 0.5)`, `k = base + o` |
| first | `\|o\| >= 4.6e18`: again | `\|o\| >= 4.6e18`: again; `k < 0` or `k > n`: again |
| squeeze | `s >= 0.07` and `v <= vr`: accept | same |
| then | `k < 0`: again; `s < 0.013` and `v > s`: again | - |
| test | `log(v / alpha' / (a/s^2 + b)) <= log P(k)` | `log(v alpha / (a/s^2 + b)) <= log P(k) - log P(mode)` |

Two changes from the papers, both about large means:

1. **The candidate is an integer plus an offset.** The papers take `floor(... + mu)` in floating point, which loses the
   odd integers above 2^53 and rounds the centre far above 2^52.
2. **`log P(k)` is Loader's** (C. Loader, "Fast and Accurate Computation of Binomial Probabilities", 2000):
   `-stirlerr(k) - bd0(k, mu) - log(TAU k) / 2`, and its binomial form. The papers subtract `lgamma(k + 1)` from
   `k log mu`, both near 3e17 at the largest rate, where one step of a float is 32 or 64. No `lgamma` is needed.
   `bd0` uses its series when `|k - mean| < 0.1 (k + mean)`; `stirlerr` is a table up to 15 and five terms above.
   Against 60-digit decimals the largest error of 117 points is 2.7e-15.

## Vectors

`vectors.txt` has 207 cases with 453 calls. A `case` line has the seed, the revision and scripted words, which the
stream gives before those of the seed. A call line has the arguments as bits, the result as bits or the typed error,
the count of words, every word (also the rejected ones), the branches taken, and the next word. They cover every branch
mark of the sources (a test checks it), zero-word calls, each invalid parameter, aliases and old calls in between, both
sides of each switch and the switch, both ends of the uniform value, and the errors after words were taken.

`cases.py` writes a new file from the inputs and refuses to write over one. The test only compares. A frozen revision
must never change them.

Not pinned: the exact point where an acceptance test turns from accept to reject, and `s == 0.07` or `0.013` exactly,
which no uniform value gives; both neighbours are pinned.

## Replay

Made on x86-64 (Intel i7-8750H), Ubuntu glibc 2.43-2ubuntu2.9, LLVM 21.1.8.

- **Build modes**: the default build and `--optimize` gave the same text for the vectors and for all 102 samples of
  `check.py`. AddressSanitizer and leak detection report nothing in either mode.
- **The C library changes values on one machine.** glibc picks `log`, `exp`, `cos`, `pow` and `log1p` by processor.
  With the variant for a processor without FMA and AVX (`--compare-libm`), about 0.1% of the values of the methods that
  call them differ, up to 0.11%; see the end of [results.md](results.md).
  Poisson, binomial and triangular values did not change. No call took a different number of words in that run, but
  nothing rules it out: an acceptance test within one step of its bound can flip, and then all later values differ.
  The vectors pass under both variants, so they are too few to see it.
- **Not verified**: AArch64, macOS, musl and any other machine or glibc version. Only one x86-64 computer was here.

So a "target" for bitwise replay is the machine's C library code path, not the target triple.

## Statistics

Seeds, sizes (2e5 or 1e6) and tolerances are in `check.py`: p >= 1e-4 for Kolmogorov-Smirnov and chi-square, 4.5
standard errors for means, variances and point masses. The 74 statistical cases pass, and the three controls with a
wrong reference fail. 25 more cases run extreme parameters and only count words and errors. One fault was in the harness and was fixed after a first run: a beta with small shapes rounds much of its mass to
0.0 and 1.0, so its distance is now taken between them, and the two masses are checked apart. The tolerances did not
change. The references for huge parameters are approximations (normal with skewness, Wilson and Hilferty), so they see
a wrong centre or spread there, not a fine shape error.

**Retries** end in all runs: the most words of one call, over 1e6 calls at each extreme parameter, was 24. Rejection
takes 2.2 to 2.8 words on average for Poisson and binomial, and 3 to 4.1 for gamma. No loop has a limit of attempts;
there is no proof beyond the acceptance rates of the papers and these runs.

## Measurements

See [results.md](results.md). The machine had other load, so the times are indicative. The times include the clock
(row `clock alone`) in the percentiles, not in the mean. The prototype's `float()` also counts words. Peak memory is
2.2 to 2.6 MiB for every method and parameter: no draw keeps memory.

Poisson and binomial rejection cost the same from a mean of 1000 up to 2^53 - 1. Just above the switch they are the
slowest: `binomial(20, 0.5)` takes about 3 times `binomial(19, 0.5)`, and more than 20 calls of `float()` in a loop,
because each call computes its setup and `log P(mode)`.

## Limits to accept or change before V1

- **Gamma with a small shape** is mostly below the smallest float: `SampleOutOfRange` has a probability of 0.06% at
  shape 0.01 and 47% at shape 0.001, and near 100% at 1e-300.
- **Geometric with a tiny p** passes 2^53, where the float quotient skips integers: probability 1e-4 at p = 1e-15 and
  40% at p = 1e-16.
- **Inversion at the top of the uniform value** depends on rounding: `u = 1 - 2^-53` gives 45 for `poisson(9.5)`, or
  starts again. These cases have a probability near 1e-16, and are pinned.
- **Huge shapes** (gamma above about 1e32) return `shape * scale` itself: the spread is below one step of a float.

## For the implementation in `std`

- `std.numbers.math` has no `log1p` nor `fma`; the prototype declares them as `extern 'C'`.
- A literal quotient such as `1.0 / 3.0` is `float32` when nothing else gives its type, and `(1.0 / 3.0) / x` with a
  `float64` `x` does not compile. The constants are declared `float64`.
