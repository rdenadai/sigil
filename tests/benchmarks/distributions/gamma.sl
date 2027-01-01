# Gamma by George Marsaglia and Wai Wan Tsang, "A Simple Method for Generating Gamma Variables" (ACM TOMS, 2000),
# with their boost for shapes below one, and beta as the quotient of two gammas kept in two parts.

import std.numbers.math as math
from continuous import standard_normal
from errors import DistributionError, out_of_range, positive, unsupported, positive_sample
from special import open_uniform, log1p_minus
from stream import Stream

# Below this, log(u)/shape of both gammas of a beta could be -infinity, and their quotient undefined.
export const SMALLEST_SHAPE: float64 = 1e-300
const THIRD: float64 = 1.0 / 3.0

# A standard gamma value is core * exp(boost): for a small shape, the value itself can be below every float.
export record GammaParts:
    core: float64
    boost: float64

export fn gamma_parts(stream: Stream, shape: float64) -> GammaParts:
    let lifted = shape
    if shape < 1.0:
        stream.mark('gamma.small')
        lifted := shape + 1.0
    let d = lifted - THIRD
    let c = THIRD / math.sqrt(d)
    let core: float64 = 0.0
    loop:
        let x = standard_normal(stream)
        let t = c * x
        if t <= -1.0:
            stream.mark('gamma.negative')
            continue
        let u = open_uniform(stream)
        let square = x * x
        let cube = (1.0 + t) * (1.0 + t) * (1.0 + t)
        if u < 1.0 - 0.0331 * (square * square):
            stream.mark('gamma.squeeze')
            core := d * cube
            break
        # d (1 - v + log v) with v = (1 + t)^3, written without the cancellation of 1 - v + log v
        let bound = 0.5 * square + d * (3.0 * log1p_minus(t) - t * t * (3.0 + t))
        if math.log(u) < bound:
            stream.mark('gamma.log')
            core := d * cube
            break
        stream.mark('gamma.reject')
    let boost: float64 = 0.0
    if shape < 1.0:
        boost := math.log(open_uniform(stream)) / shape
    return GammaParts { core: core, boost: boost }

fn shape_of(method: string, parameter: string, value: float64) -> Result[None, DistributionError]:
    if value < SMALLEST_SHAPE:
        return Err(unsupported(method, parameter, 'of at least 1e-300'))
    return Ok(None)

export fn gamma(stream: Stream, shape: float64, scale: float64) -> Result[float64, DistributionError]:
    try positive('gamma', 'shape', shape)
    try positive('gamma', 'scale', scale)
    try shape_of('gamma', 'shape', shape)
    let parts = gamma_parts(stream, shape)
    if parts.boost == 0.0:
        return positive_sample('gamma', parts.core * scale)
    return positive_sample('gamma', math.exp(math.log(parts.core) + parts.boost + math.log(scale)))

export fn beta(stream: Stream, alpha: float64, other: float64) -> Result[float64, DistributionError]:
    try positive('beta', 'alpha', alpha)
    try positive('beta', 'beta', other)
    try shape_of('beta', 'alpha', alpha)
    try shape_of('beta', 'beta', other)
    let first = gamma_parts(stream, alpha)
    let second = gamma_parts(stream, other)
    # The logarithm of the second gamma over the first
    let ratio = math.log(second.core / first.core) + (second.boost - first.boost)
    if ratio <= 0.0:
        stream.mark('beta.upper')
        return Ok(1.0 / (1.0 + math.exp(ratio)))
    stream.mark('beta.lower')
    let inverse = math.exp(-ratio)
    return Ok(inverse / (1.0 + inverse))
