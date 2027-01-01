# Times one operation on a byte or an int32 matrix. Arguments: byte|int32, add|sum|matmul, side, rounds.
import std.numbers.matrix as matrix
import std.system.env as env
import std.chrono.time as time

fn bytes(operation: string, side: int64, rounds: int64) -> None:
    let left = matrix.full[byte]([side, side], 3)
    let right = matrix.full[byte]([side, side], 5)
    let checksum: int64 = 0
    let start = time.monotonic()
    for _ in 0..rounds:
        match operation:
            'add' => checksum += int64((left + right).get([0, 0]))
            'sum' => checksum += left.sum()
            _ => checksum += int64(left.matmul(right).get([0, 0]))
    print(`{start.elapsed().nanoseconds()} {checksum}`)

fn integers(operation: string, side: int64, rounds: int64) -> None:
    let left = matrix.full[int32]([side, side], 3)
    let right = matrix.full[int32]([side, side], 5)
    let checksum: int64 = 0
    let start = time.monotonic()
    for _ in 0..rounds:
        match operation:
            'add' => checksum += int64((left + right).get([0, 0]))
            'sum' => checksum += int64(left.sum())
            _ => checksum += int64(left.matmul(right).get([0, 0]))
    print(`{start.elapsed().nanoseconds()} {checksum}`)

fn main() -> Result[None, Error]:
    let arguments = env.args()
    let side = int64(arguments.get(2))
    let rounds = int64(arguments.get(3))
    if arguments.get(0) == 'byte':
        bytes(arguments.get(1), side, rounds)
    else:
        integers(arguments.get(1), side, rounds)
    return Ok(None)
