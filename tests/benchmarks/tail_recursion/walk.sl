import std.system.env as env

extern 'C' fn sample_stack() -> None
extern 'C' fn start_walk() -> None
extern 'C' fn finish_walk() -> None

fn sample() -> None:
    unsafe:
        sample_stack()

fn walk(n: int64, state: int64, probe: bool) -> int64:
    if probe:
        sample()
    if n == 0:
        return state
    return walk(n - 1, (state * 48271 + n) & 2147483647, probe)

fn checked(n: int64, state: int64, probe: bool) -> int64:
    requires n >= 0
    decreases n
    if probe:
        sample()
    if n == 0:
        return state
    return checked(n - 1, (state * 48271 + n) & 2147483647, probe)

fn iterative(n: int64, state: int64, probe: bool) -> int64:
    let left = n
    let value = state
    loop:
        if probe:
            sample()
        if left == 0:
            return value
        value := (value * 48271 + left) & 2147483647
        left -= 1

fn main() -> None:
    let args = env.args()
    let n = int64(args.get(0))
    let mode = int64(args.get(1))
    let probe = int64(args.get(2)) == 1
    unsafe:
        start_walk()
    let result = mode == 0 ? iterative(n, 7, probe) : (mode == 1 ? walk(n, 7, probe) : checked(n, 7, probe))
    unsafe:
        finish_walk()
    print(result)
