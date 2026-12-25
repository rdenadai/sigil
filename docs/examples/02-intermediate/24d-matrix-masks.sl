# Comparisons, masks, and functions on every element of a matrix

import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

fn main() -> Result[None, MatrixError]:
    let readings = m![[1.5, -2, 4], [9, 0.25, 16]]

    # A comparison gives a mask, a Matrix[bool] with the same shape.
    let high = matrix.greater(readings, 1)
    print(high)
    print(high.both(matrix.less(readings, 10)))
    print(high.negated().any())

    # where takes each element from one of two values.
    print(matrix.where(high, readings, 0))
    print(readings.clip(0, 10))
    print(matrix.maximum(readings, 0).sqrt())

    # == compares the matrices as a whole, and gives one bool.
    print(readings == readings.copy())

    # A mask becomes numbers, and then a sum counts its true elements.
    print((try high.convert[int64]()).sum())
    print(try readings.round().convert[int32]())
    match readings.convert[int32]():
        Ok(whole) => print(whole)
        Err(error) => print(error.message)

    # sort returns a copy, and argsort the positions in it.
    print(readings.sort(axis=1))
    print(readings.argsort(axis=1))
    print(readings.cumsum(axis=1))
    print(readings.std(axis=1, ddof=1).round())

    print(readings.reshape([3, 2]))
    print(readings.reshape([1, 2, 3]).permute_axes([2, 0, 1]).shape())
    return Ok(None)
