# `Result` through two functions with `try`; two calls of `both` in seven fail, and the caller matches on it.

import std.system.env as env

fn check(value: int64) -> Result[int64, string]:
    if value % 7 == 0:
        return Err('seven')
    return Ok(value * 2)

fn both(value: int64) -> Result[int64, string]:
    let first = try check(value)
    let second = try check(value + 1)
    return Ok(first + second)

fn main() -> None:
    let size = int64(env.args().get(0))
    let sum: int64 = 0
    let failed: int64 = 0
    let i: int64 = 0
    loop i < size:
        match both(i):
            Ok(value) => sum += value
            Err(reason) => failed += 1
        i += 1
    print(`{sum} {failed}`)
