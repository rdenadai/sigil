import std.system.env as env

fn main() -> None:
    let args = env.args()
    let n = int64(args.get(0))
    let state = int64(args.get(1))
    let checksum: int64 = 0
    if n == 0:
        print(state // 8)
        print(state % 8)
        return
    for i in 0..n:
        state := (state * 48271) & 2147483647
        let x = state - 1073741824
        checksum += (x // 8) ^ (x % 8)
    print(checksum)
