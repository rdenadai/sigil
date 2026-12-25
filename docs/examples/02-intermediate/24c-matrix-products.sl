# The matrix product, transposition, and reductions

import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

fn main() -> Result[None, MatrixError]:
    let samples = m![[1, 2], [3, 4], [5, 6]]
    let weights = m![0.5, 1]

    # A matrix times a vector gives a vector, with one value for each row.
    let scores = samples.matmul(weights)
    print(scores)
    print(scores.sum())
    print(scores.argmax())

    # A reduction with an axis keeps that axis with the length 1, so the result fits the matrix again.
    print(samples.mean(axis=0))
    print(samples - samples.mean(axis=0))
    print(samples.max(axis=1))

    print(samples.transpose())
    print(samples.transpose().matmul(samples))

    # Two vectors give a matrix without an axis. get reads its only element.
    print(weights.matmul(weights).get([]))

    let mask: Matrix[bool] = m![[true, false], [true, true]]
    print(mask.all())
    print(mask.all(axis=0))

    print(try matrix.matmul(samples, m![[1], [1]]))
    match matrix.matmul(samples, samples):
        Ok(product) => print(product)
        Err(error) => print(error.message)
    return Ok(None)
