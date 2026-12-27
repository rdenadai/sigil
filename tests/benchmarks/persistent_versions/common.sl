import std.system.env as env

extern 'C' fn allocation_calls() -> int64
extern 'C' fn allocated_bytes() -> int64

export record Work:
    size: int64
    rounds: int64
    updates: int64
    keeps_versions: bool

export fn workload() -> Work:
    let args = env.args()
    let size = int64(args.get(0))
    let rounds = int64(args.get(1))
    let updates = int64(args.get(2))
    assert size > 0 and rounds > 0 and 0 < updates <= size
    return Work { size: size, rounds: rounds, updates: updates, keeps_versions: args.get(3) == 'many' }

export fn initial(size: int64) -> list[int64]:
    let values: list[int64] = []
    for slot in 0..size:
        values.append(slot)
    return values

# What is at `index` after `generation` rounds. Round `r` writes `r + 1` at every index with `index % stride == r % stride`.
export fn expected(index: int64, generation: int64, updates: int64, stride: int64) -> int64:
    if index >= updates * stride:
        return index
    let first = index % stride + 1
    if generation < first:
        return index
    return generation - ((generation - first) % stride)

export fn calls() -> int64:
    unsafe:
        return allocation_calls()

export fn bytes() -> int64:
    unsafe:
        return allocated_bytes()
