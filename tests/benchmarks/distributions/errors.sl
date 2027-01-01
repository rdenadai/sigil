# The error of SEP-103 and the checks that run before any word is taken.

import std.numbers.math as math

export enum DistributionReason:
    InvalidParameter
    UnsupportedRange
    SampleOutOfRange

export record DistributionError:
    reason: DistributionReason
    message: string
    method: string
    parameter: Option[string]

export fn invalid(method: string, parameter: string, rule: string) -> DistributionError:
    return DistributionError {
        reason: DistributionReason.InvalidParameter,
        message: `{method}: {parameter} must be {rule}`,
        method: method,
        parameter: parameter,
    }

export fn unsupported(method: string, parameter: string, rule: string) -> DistributionError:
    return DistributionError {
        reason: DistributionReason.UnsupportedRange,
        message: `{method}: V1 supports only {parameter} {rule}`,
        method: method,
        parameter: parameter,
    }

export fn out_of_range(method: string) -> DistributionError:
    return DistributionError {
        reason: DistributionReason.SampleOutOfRange,
        message: `{method}: the value does not fit its type`,
        method: method,
        parameter: None,
    }

export fn finite(method: string, parameter: string, value: float64) -> Result[None, DistributionError]:
    if not math.is_finite(value):
        return Err(invalid(method, parameter, 'finite'))
    return Ok(None)

export fn positive(method: string, parameter: string, value: float64) -> Result[None, DistributionError]:
    try finite(method, parameter, value)
    if not (value > 0.0):
        return Err(invalid(method, parameter, 'above zero'))
    return Ok(None)

# A continuous result: finite, and above zero where the support excludes zero
export fn real_sample(method: string, value: float64) -> Result[float64, DistributionError]:
    if not math.is_finite(value):
        return Err(out_of_range(method))
    return Ok(value)

export fn positive_sample(method: string, value: float64) -> Result[float64, DistributionError]:
    if not math.is_finite(value) or not (value > 0.0):
        return Err(out_of_range(method))
    return Ok(value)
