# Byte matrices (SEP-059): one byte per element, for images and audio.
# Only the compiler written in Sigil reads `Matrix[byte]`.
import std.numbers.matrix as matrix

fn main() -> Result[None, Error]:
    let image: Matrix[byte] = m![[10, 200], [30, 40]]
    let darker: Matrix[byte] = image - 10
    print(darker)
    # A total of bytes is an int64.
    print(image.sum())
    let wide = try image.convert[int32]()
    print(wide + wide)
    # `darker + 100` stops the program: 190 + 100 does not fit in byte.
    match matrix.add(darker, matrix.full([2, 2], 100)):
        Ok(brighter) => print(brighter)
        Err(problem) => print(problem.message)
    # The matrix product of bytes is an int32 matrix.
    let product: Matrix[int32] = image.matmul(image)
    print(product)
    # Nothing rounds or saturates on the way back to bytes.
    let halved = (image / 3).round().clip(0.0, 255.0)
    print(try halved.convert[byte]())
    return Ok(None)
