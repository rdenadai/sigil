# Calls: a recursive function, and a closure that is called through a parameter.

import std.system.env as env

fn fib(n: int32) -> int64:
    if n < 2:
        return int64(n)
    return fib(n - 1) + fib(n - 2)

fn repeated(times: int64, step: Callable[int64, int64]) -> int64:
    let value: int64 = 1
    let i: int64 = 0
    loop i < times:
        value := step(value)
        i += 1
    return value

fn main() -> None:
    let size = int32(env.args().get(0))
    let deep = fib(size)
    let shift = int64(size)
    let last = repeated(deep * 4, lambda value: int64 -> int64 => (value * 31 + shift) % 1000000007)
    print(`{deep} {last}`)
