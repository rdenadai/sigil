# Numerical helpers. Only `+ - * / sqrt fma floor` are exactly rounded; `log`, `log1p`, `exp`, `pow` and `cos` come
# from the C library. `bd0` and `stirlerr` are from Catherine Loader, "Fast and Accurate Computation of Binomial
# Probabilities" (2000). They give the logarithm of a probability without subtracting two huge numbers.

import std.numbers.math as math
from stream import Stream

extern 'C' fn log1p(value: float64) -> float64
extern 'C' fn fma(left: float64, right: float64, added: float64) -> float64

export const SMALLEST_NORMAL: float64 = 2.2250738585072014e-308

# A literal expression such as `1.0 / 3.0` is float32 on its own, so each quotient has a float64 name.
const C3: float64 = 1.0 / 3.0
const C6: float64 = 1.0 / 6.0
const C7: float64 = 1.0 / 7.0
const S3: float64 = 1.0 / 12.0
const S5: float64 = 1.0 / 360.0
const S7: float64 = 1.0 / 1260.0
const S9: float64 = 1.0 / 1680.0

export fn log_one_plus(value: float64) -> float64:
    unsafe:
        return log1p(value)

# The rounding error of `left * right`, which `fma` gives exactly
export fn product_error(left: float64, right: float64) -> float64:
    unsafe:
        return fma(left, right, -(left * right))

# A uniform value that is never 0 nor 1: `float()`, and again while it is 0
export fn open_uniform(stream: Stream) -> float64:
    let value = stream.float()
    loop value == 0.0:
        stream.mark('open.zero')
        value := stream.float()
    return value

# `log(1 + t) - t` for t > -1, without the cancellation near zero
export fn log1p_minus(t: float64) -> float64:
    if math.sqrt(t * t) < 0.01:
        let tail = C6 - t * (C7 - t * (0.125 - t / 9.0))
        return -(t * t) * (0.5 - t * (C3 - t * (0.25 - t * (0.2 - t * tail))))
    return log_one_plus(t) - t

# log(n!) - log(sqrt(2 pi n) (n/e)^n), for n >= 1
export fn stirlerr(n: int64) -> float64:
    if n <= 15:
        let table: list[float64] = [
            0.08106146679532726, 0.0413406959554093, 0.02767792568499834, 0.020790672103765093,
            0.016644691189821193, 0.013876128823070748, 0.01189670994589177, 0.010411265261972096,
            0.009255462182712733, 0.00833056343336287, 0.007573675487951841, 0.00694284010720953,
            0.006408994188004207, 0.0059513701127588475, 0.005554733551962801
        ]
        return table.get(n - 1)
    let x = float64(n)
    let square = x * x
    let inner = S7 - (S9 - 1.0 / square / 1188.0) / square
    return (S3 - (S5 - inner / square) / square) / x

# x log(x/m) + m - x, where `d` is x - m, computed by the caller without cancellation
export fn bd0(x: float64, m: float64, d: float64) -> float64:
    if math.sqrt(d * d) < 0.1 * (x + m):
        let v = d / (x + m)
        let total = d * v
        let term = 2.0 * x * v
        let square = v * v
        let odd: float64 = 3.0
        loop:
            term := term * square
            let next = total + term / odd
            if next == total:
                return next
            total := next
            odd := odd + 2.0
    return x * math.log(x / m) - d

# The logarithm of the Poisson probability of k. `d` is k - mu.
export fn log_poisson(k: int64, mu: float64, d: float64) -> float64:
    if k == 0:
        return -mu
    let x = float64(k)
    return -stirlerr(k) - bd0(x, mu, d) - 0.5 * math.log(math.TAU * x)

# The logarithm of the binomial probability of k in n. `d` is k - n p.
export fn log_binomial(k: int64, n: int64, p: float64, d: float64) -> float64:
    let total = float64(n)
    if k == 0:
        return total * log_one_plus(-p)
    if k == n:
        return total * math.log(p)
    let x = float64(k)
    let rest = float64(n - k)
    let mean = total * p
    let other = total - mean
    let corrections = stirlerr(n) - stirlerr(k) - stirlerr(n - k)
    let value = corrections - bd0(x, mean, d) - bd0(rest, other, -d)
    return value - 0.5 * (math.log(math.TAU * x) + log_one_plus(-x / total))
