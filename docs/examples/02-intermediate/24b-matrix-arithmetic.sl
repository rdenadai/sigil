# Arithmetic on every element of a matrix

import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

fn main() -> Result[None, MatrixError]:
    let prices = m![[10, 20, 30], [40, 50, 60]]

    # A number applies to every element.
    print(prices * 1.5 - 5)

    # A row of three fits both rows, and a column of two fits all columns.
    print(prices + m![1, 2, 3])
    print(prices * m![[1], [10]])

    # Integers stay integers, except for /, which gives float64.
    let counts: Matrix[int32] = m![7, 8, 9]
    print(counts - 10)
    print(counts / 2)
    print((counts - 10).abs())

    # An operator makes a new matrix, and so does +=: another name keeps the old one.
    let before = counts
    counts += 1
    print(before)
    print(counts)

    # Shapes that do not fit stop the program. The functions of std.numbers.matrix give a Result instead.
    print(try matrix.add(counts, before))
    let short: Matrix[int32] = m![1, 2]
    match matrix.multiply(counts, short):
        Ok(product) => print(product)
        Err(error) => print(error.message)
    return Ok(None)
