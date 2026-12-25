# Numeric matrices: one block of elements with a shape

import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

# Matrix alone means Matrix[float64]. A matrix passed to a function is the same matrix, not a copy.
fn add_row_numbers(m: Matrix) -> None:
    for row in 0..m.shape().get(0):
        for column in 0..m.shape().get(1):
            m.set([row, column], m.get([row, column]) + float64(row))

fn convert() -> Result[None, MatrixError]:
    # The element type comes from the expected type, or from the call.
    let ids: Matrix[int32] = try matrix.from_list([7, 8, 9])
    let small = try matrix.from_rows[int8]([[1, 2], [3, 4]])
    print(ids.dtype())
    print(small)

    # Lists and arrays are copies, so a later change does not reach the matrix.
    let copy = try ids.to_list()
    copy.set(0, 100)
    print(ids)

    # The type of the variable gives the length of the array, and the depth of the lists.
    let fixed: array[int32, 3] = try ids.to_array()
    print(fixed)
    let rows: list[list[int8]] = try small.to_nested()
    print(rows)

    # A flat list and a shape describe every matrix, also one with an empty dimension.
    print(try matrix.from_flat[int32](try ids.to_flat_list(), [3, 1]))

    # An Err explains values that do not fit.
    print(matrix.from_rows([[1, 2], [3]]))
    let wide: Result[Matrix[int8], MatrixError] = matrix.from_list([1, 300])
    print(wide)
    return Ok(None)

fn main() -> Result[None, MatrixError]:
    let m = m![[1, 2, 3], [4, 5, 6]]
    print(m)
    print(m.shape())
    print(m.size())
    print(m.get([1, 2]))

    add_row_numbers(m)
    print(m)

    # copy makes an independent matrix; == compares the shape and every element.
    let other = m.copy()
    print(other == m)
    other.set([0, 0], -1.5)
    print(other == m)
    print(other)

    # The element type can be written, and constructors take it too.
    let flags: Matrix[bool] = m![true, false]
    print(flags)
    print(matrix.zeros[int32]([2, 2]))
    print(matrix.full([3], 0.5))
    print(matrix.ones_like(flags))
    return convert()
