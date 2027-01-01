# The logarithms of probabilities that the two rejection samplers compare against, for check.py. One line in, one
# number out: `poisson K MU` or `binomial K N P`, with the difference from the mean computed as the sampler does.

import std.numbers.math as math
from special import log_poisson, log_binomial, product_error

fn value_of(parts: list[string]) -> float64:
    let k = int64(parts.get(1))
    if parts.get(0) == 'poisson':
        let mu = float64(parts.get(2))
        let base = int64(math.floor(mu))
        return log_poisson(k, mu, float64(k - base) - (mu - float64(base)))
    let n = int64(parts.get(2))
    let p = float64(parts.get(3))
    let mean = float64(n) * p
    let base = int64(math.floor(mean))
    let fraction = (mean - float64(base)) + product_error(float64(n), p)
    return log_binomial(k, n, p, float64(k - base) - fraction)

fn main() -> None:
    loop:
        let line = input()
        if line == '':
            break
        print(value_of(line.split(' ')))
