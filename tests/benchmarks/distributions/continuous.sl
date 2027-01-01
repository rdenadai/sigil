# The six samplers that are a transform of one or two uniform words.

import std.numbers.math as math
from errors import DistributionError, finite, invalid, unsupported, out_of_range, positive, real_sample, positive_sample
from special import open_uniform, SMALLEST_NORMAL
from stream import Stream

# Box-Muller, two words, the sine half is not kept: a kept value would be state that aliases share.
export fn standard_normal(stream: Stream) -> float64:
    let first = open_uniform(stream)
    let second = stream.float()
    return math.sqrt(-2.0 * math.log(first)) * math.cos(math.TAU * second)

export fn normal(stream: Stream, mean: float64, deviation: float64) -> Result[float64, DistributionError]:
    try finite('normal', 'mean', mean)
    try finite('normal', 'deviation', deviation)
    if deviation < 0.0:
        return Err(invalid('normal', 'deviation', 'at least zero'))
    if deviation == 0.0:
        stream.mark('constant')
        return Ok(mean)
    return real_sample('normal', mean + deviation * standard_normal(stream))

export fn lognormal(stream: Stream, mean: float64, deviation: float64) -> Result[float64, DistributionError]:
    try finite('lognormal', 'mean', mean)
    try finite('lognormal', 'deviation', deviation)
    if deviation < 0.0:
        return Err(invalid('lognormal', 'deviation', 'at least zero'))
    if deviation == 0.0:
        stream.mark('constant')
        return positive_sample('lognormal', math.exp(mean))
    return positive_sample('lognormal', math.exp(mean + deviation * standard_normal(stream)))

export fn exponential(stream: Stream, rate: float64) -> Result[float64, DistributionError]:
    try positive('exponential', 'rate', rate)
    return positive_sample('exponential', -math.log(open_uniform(stream)) / rate)

# `scale * base`, or through logarithms when `base` alone does not fit a normal float
fn scaled(stream: Stream, scale: float64, base: float64, log_base: float64) -> float64:
    if math.is_finite(base) and base >= SMALLEST_NORMAL:
        return scale * base
    stream.mark('scaled.log')
    return math.exp(math.log(scale) + log_base)

export fn weibull(stream: Stream, shape: float64, scale: float64) -> Result[float64, DistributionError]:
    try positive('weibull', 'shape', shape)
    try positive('weibull', 'scale', scale)
    let e = -math.log(open_uniform(stream))
    let base = math.pow(e, 1.0 / shape)
    return positive_sample('weibull', scaled(stream, scale, base, math.log(e) / shape))

export fn pareto(stream: Stream, shape: float64, scale: float64) -> Result[float64, DistributionError]:
    try positive('pareto', 'shape', shape)
    try positive('pareto', 'scale', scale)
    let power = -math.log(open_uniform(stream)) / shape
    return positive_sample('pareto', scaled(stream, scale, math.exp(power), power))

export fn triangular(stream: Stream, low: float64, mode: float64, high: float64) -> Result[float64, DistributionError]:
    try finite('triangular', 'low', low)
    try finite('triangular', 'mode', mode)
    try finite('triangular', 'high', high)
    if mode < low:
        return Err(invalid('triangular', 'mode', 'at least low'))
    if high < mode:
        return Err(invalid('triangular', 'high', 'at least mode'))
    if low == high:
        stream.mark('constant')
        return Ok(low)
    let width = high - low
    if not math.is_finite(width):
        return Err(unsupported('triangular', 'high', 'with a finite high - low'))
    let cut = (mode - low) / width
    let u = stream.float()
    let value: float64 = 0.0
    if u < cut:
        stream.mark('triangular.left')
        value := low + width * math.sqrt(u * cut)
    else:
        stream.mark('triangular.right')
        value := high - width * math.sqrt((1.0 - u) * (1.0 - cut))
    # Rounding can pass a bound by one step
    return Ok(math.clamp(value, low, high))
