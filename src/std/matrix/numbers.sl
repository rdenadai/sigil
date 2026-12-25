# Lists and matrices of any type as numbers: what std.stats, std.series, std.linalg, and std.cluster share.
module std.matrix.numbers

import std.math as math
import std.matrix as matrix

export fn size(values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> int64:
    return match values:
        numbers: list[float64] => numbers.len()
        m: Matrix[float64] => m.size()
        m: Matrix[float32] => m.size()
        m: Matrix[int32] => m.size()
        m: Matrix[int8] => m.size()

export fn shape_of(m: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> list[int64]:
    return match m:
        m: Matrix[float64] => m.shape()
        m: Matrix[float32] => m.shape()
        m: Matrix[int32] => m.shape()
        m: Matrix[int8] => m.shape()

export fn rows(m: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> int64:
    return shape_of(m).get(0)

# The length of a row, or -1 without rows and columns
export fn columns(m: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> int64:
    let shape = shape_of(m)
    return shape.len() == 2 ? shape.get(1) : -1

# In one dimension
export fn vector(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> Matrix[float64]:
    let numbers = match values:
        numbers: list[float64] => matrix_of(numbers)
        m: Matrix[float64] => m
        m: Matrix[float32] => numbers_of(m)
        m: Matrix[int32] => numbers_of(m)
        m: Matrix[int8] => numbers_of(m)
    return numbers.rank() == 1 ? numbers : numbers.reshape([numbers.size()])

export fn matrix_of(numbers: list[float64]) -> Matrix[float64]:
    return made(matrix.from_list[float64](numbers))

export fn numbers_of(m: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> Matrix[float64]:
    return made(
        match m:
            m: Matrix[float64] => Ok(m)
            m: Matrix[float32] => m.convert[float64]()
            m: Matrix[int32] => m.convert[float64]()
            m: Matrix[int8] => m.convert[float64]()
    )

# Each of these types fits in a float64, so there is always a matrix.
fn made(result: Result[Matrix[float64], matrix.MatrixError]) -> Matrix[float64]:
    return match result:
        Ok(m) => m
        _ => m![]

# A power of two near the largest value. Numbers divided by it stay exact, and their squares are neither too large nor
# too small.
export fn scale_of(largest: float64) -> float64:
    if largest == 0.0 or not math.is_finite(largest):
        return 1.0
    return math.pow(2.0, math.clamp(math.floor(math.log2(largest)), -1022.0, 1023.0))
