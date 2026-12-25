# Lay out records as C structs. Calls of C and access to C memory are in unsafe blocks.

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None

# `@repr(C)` keeps the fields in order with C alignment, so C code can
# declare the same struct. `--emit=header` writes it for the exports.
@repr(C)
record Score:
    player: int32
    points: float64

extern 'C' fn qsort(base: ptr[Score], count: int64, size: int64, compare: cfn[ptr[Score], ptr[Score], int32]) -> None

# Reading through a pointer is unsafe: the compiler cannot check it.
fn by_points(left: ptr[Score], right: ptr[Score]) -> int32:
    unsafe:
        let difference = right.read().points - left.read().points
    if difference > 0.0:
        return 1
    if difference < 0.0:
        return -1
    return 0

fn main() -> int32:
    # Score is 16 bytes in C: an int32, 4 bytes of padding, a double.
    unsafe:
        let memory = calloc(3, 16)
    # ptr[T](pointer) views the same address as another pointer type.
    let scores = ptr[Score](memory)
    if scores.is_null():
        return 1

    # An unsafe block opens no scope: names declared in it stay visible.
    unsafe:
        scores.write(Score{player: 1, points: 7.5})
        scores.offset(1).write(Score{player: 2, points: 9.25})
        scores.offset(2).write(Score{player: 3, points: 3.0})

        qsort(scores, 3, 16, by_points)
        for index in range(3):
            let score = scores.offset(int64(index)).read()
            print(`player {score.player}: {score.points}`)

    # ptr[T]() is the null pointer.
    print(ptr[Score]().is_null())
    unsafe:
        free(memory)
    return 0
