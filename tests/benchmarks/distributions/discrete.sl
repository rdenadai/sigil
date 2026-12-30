# Geometric by inversion. Poisson and binomial by sequential inversion below an expected count of 10 and 30, and from
# there by the transformed rejection with squeeze of Wolfgang Hormann: PTRS ("The transformed rejection method for
# generating Poisson random variables", 1993) and BTRS ("The generation of binomial random variates", 1993). The
# probabilities in the acceptance tests are Loader's (special.sl). A candidate is kept as an integer part and an
# offset from the mean, so that no integer is lost above 2^52.

import std.numbers.math as math
from errors import DistributionError, finite, invalid, unsupported
from special import open_uniform, log_one_plus, product_error, log_poisson, log_binomial
from stream import Stream

export const LARGEST_COUNT: int64 = 9007199254740991
export const POISSON_SWITCH: float64 = 10.0
export const BINOMIAL_SWITCH: float64 = 30.0
# From here on no value passes 36.74 / 1e-14, which is below 2^53: a float64 quotient skips no integer.
export const SMALLEST_PROBABILITY: float64 = 1e-14
# Inversion starts again past this count, whose probability is below 1e-28 for a mean below 30. It ends the loop
# when rounding leaves the sum of the probabilities below the uniform value.
export const INVERSION_END: int64 = 110
# An offset this large has a probability of zero. It also keeps the conversion to int64 in range.
const LARGEST_OFFSET: float64 = 4.6e18

export fn geometric(stream: Stream, probability: float64) -> Result[int64, DistributionError]:
    try finite('geometric', 'probability', probability)
    if not (probability > 0.0 and probability <= 1.0):
        return Err(invalid('geometric', 'probability', 'in (0, 1]'))
    if probability == 1.0:
        stream.mark('constant')
        return Ok(1)
    if probability < SMALLEST_PROBABILITY:
        return Err(unsupported('geometric', 'probability', 'of at least 1e-14'))
    return Ok(1 + int64(math.floor(math.log(open_uniform(stream)) / log_one_plus(-probability))))

export fn poisson(stream: Stream, rate: float64) -> Result[int64, DistributionError]:
    try finite('poisson', 'rate', rate)
    if rate < 0.0:
        return Err(invalid('poisson', 'rate', 'at least zero'))
    if rate > float64(LARGEST_COUNT):
        return Err(unsupported('poisson', 'rate', 'up to 2^53 - 1'))
    if rate == 0.0:
        stream.mark('constant')
        return Ok(0)
    if rate < POISSON_SWITCH:
        return Ok(poisson_inversion(stream, rate))
    return Ok(poisson_rejection(stream, rate))

fn poisson_inversion(stream: Stream, mu: float64) -> int64:
    stream.mark('poisson.inversion')
    let zero = math.exp(-mu)
    loop:
        let u = stream.float()
        let term = zero
        let k: int64 = 0
        loop u > term and k < INVERSION_END:
            u := u - term
            k += 1
            term := term * (mu / float64(k))
        if u <= term:
            return k
        stream.mark('inversion.restart')

fn poisson_rejection(stream: Stream, mu: float64) -> int64:
    stream.mark('poisson.ptrs')
    let b = 0.931 + 2.53 * math.sqrt(mu)
    let a = -0.059 + 0.02483 * b
    let inverse_alpha = 1.1239 + 1.1328 / (b - 3.4)
    let squeeze = 0.9277 - 3.6224 / (b - 2.0)
    let base = int64(math.floor(mu))
    let fraction = mu - float64(base)
    loop:
        let u = open_uniform(stream) - 0.5
        let v = open_uniform(stream)
        let side = 0.5 - math.sqrt(u * u)
        let offset = math.floor((2.0 * a / side + b) * u + fraction + 0.43)
        if not (offset > -LARGEST_OFFSET and offset < LARGEST_OFFSET):
            stream.mark('ptrs.huge')
            continue
        let k = base + int64(offset)
        if side >= 0.07 and v <= squeeze:
            stream.mark('ptrs.squeeze')
            return k
        if k < 0:
            stream.mark('ptrs.below')
            continue
        if side < 0.013 and v > side:
            stream.mark('ptrs.tail')
            continue
        if math.log(v * inverse_alpha / (a / (side * side) + b)) <= log_poisson(k, mu, offset - fraction):
            stream.mark('ptrs.log')
            return k
        stream.mark('ptrs.reject')

export fn binomial(stream: Stream, trials: int64, probability: float64) -> Result[int64, DistributionError]:
    if trials < 0:
        return Err(invalid('binomial', 'trials', 'at least zero'))
    try finite('binomial', 'probability', probability)
    if not (probability >= 0.0 and probability <= 1.0):
        return Err(invalid('binomial', 'probability', 'in [0, 1]'))
    if trials > LARGEST_COUNT:
        return Err(unsupported('binomial', 'trials', 'up to 2^53 - 1'))
    if trials == 0 or probability == 0.0:
        stream.mark('constant')
        return Ok(0)
    if probability == 1.0:
        stream.mark('constant')
        return Ok(trials)
    if probability > 0.5:
        # Exact: 1 - p has no rounding for p in [0.5, 1]
        stream.mark('binomial.reflect')
        return Ok(trials - binomial_half(stream, trials, 1.0 - probability))
    return Ok(binomial_half(stream, trials, probability))

fn binomial_half(stream: Stream, n: int64, p: float64) -> int64:
    if float64(n) * p < BINOMIAL_SWITCH:
        return binomial_inversion(stream, n, p)
    return binomial_rejection(stream, n, p)

fn binomial_inversion(stream: Stream, n: int64, p: float64) -> int64:
    stream.mark('binomial.inversion')
    let zero = math.exp(float64(n) * log_one_plus(-p))
    let ratio = p / (1.0 - p)
    let end = min(n, INVERSION_END)
    loop:
        let u = stream.float()
        let term = zero
        let k: int64 = 0
        loop u > term and k < end:
            u := u - term
            k += 1
            term := term * (float64(n - k + 1) / float64(k) * ratio)
        if u <= term:
            return k
        stream.mark('inversion.restart')

fn binomial_rejection(stream: Stream, n: int64, p: float64) -> int64:
    stream.mark('binomial.btrs')
    let total = float64(n)
    let mean = total * p
    let spread = math.sqrt(mean * (1.0 - p))
    let b = 1.15 + 2.53 * spread
    let a = -0.0873 + 0.0248 * b + 0.01 * p
    let squeeze = 0.92 - 4.2 / b
    let alpha = (2.83 + 5.1 / b) * spread
    let base = int64(math.floor(mean))
    let fraction = (mean - float64(base)) + product_error(total, p)
    let mode = int64(math.floor(float64(n + 1) * p))
    let at_mode = log_binomial(mode, n, p, float64(mode - base) - fraction)
    loop:
        let u = open_uniform(stream) - 0.5
        let v = open_uniform(stream)
        let side = 0.5 - math.sqrt(u * u)
        let offset = math.floor((2.0 * a / side + b) * u + fraction + 0.5)
        if not (offset > -LARGEST_OFFSET and offset < LARGEST_OFFSET):
            stream.mark('btrs.huge')
            continue
        let k = base + int64(offset)
        if k < 0 or k > n:
            stream.mark('btrs.outside')
            continue
        if side >= 0.07 and v <= squeeze:
            stream.mark('btrs.squeeze')
            return k
        let height = math.log(v * alpha / (a / (side * side) + b))
        if height <= log_binomial(k, n, p, float64(offset) - fraction) - at_mode:
            stream.mark('btrs.log')
            return k
        stream.mark('btrs.reject')
