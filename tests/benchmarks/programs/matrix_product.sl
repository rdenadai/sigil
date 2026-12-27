# A matrix product written with `get` and `set`, and the one of `matmul`. The values are whole, so both are exact.

import std.system.env as env
import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

fn filled(size: int64, factor: int64) -> Result[Matrix[float64], MatrixError]:
    let made: Matrix[float64] = matrix.zeros([size, size])
    let i: int64 = 0
    loop i < size:
        let j: int64 = 0
        loop j < size:
            made.set([i, j], float64((i * factor + j) % 10))
            j += 1
        i += 1
    return Ok(made)

fn product(a: Matrix[float64], b: Matrix[float64], size: int64) -> Result[Matrix[float64], MatrixError]:
    let result: Matrix[float64] = matrix.zeros([size, size])
    let i: int64 = 0
    loop i < size:
        let j: int64 = 0
        loop j < size:
            let sum: float64 = 0.0
            let k: int64 = 0
            loop k < size:
                sum += a.get([i, k]) * b.get([k, j])
                k += 1
            result.set([i, j], sum)
            j += 1
        i += 1
    return Ok(result)

fn main() -> Result[None, MatrixError]:
    let size = int64(env.args().get(0))
    let a = try filled(size, 3)
    let b = try filled(size, 7)
    let written = try product(a, b, size)
    print(`{int64(written.sum())} {int64((written * a.matmul(b)).sum())}`)
    return Ok(None)
