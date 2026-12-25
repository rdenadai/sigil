module std.numbers.math

export const PI: float64 = 3.141592653589793
export const TAU: float64 = 6.283185307179586
export const E: float64 = 2.718281828459045
# Twice the largest float64, and what no number is
export const INFINITY: float64 = 2.0 * 1.7976931348623157e308
export const NAN: float64 = INFINITY - INFINITY

export fn is_nan(x: float64) -> bool:
    return not (x == x)

export fn is_finite(x: float64) -> bool:
    return (x - x) == float64(0)

export fn clamp(x: float64, low: float64, high: float64) -> float64:
    assert(low <= high)
    if x < low:
        return low
    if x > high:
        return high
    return x

export fn radians(x: float64) -> float64:
    return x * (PI / float64(180))

export fn degrees(x: float64) -> float64:
    return x * (float64(180) / PI)
