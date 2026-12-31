"""Programs for SEP-120, closed error sets, and the output that the SEP asks of each."""

LOWER_MODULE = """\
export record A:
    message: string

export record C:
    message: string

export fn low(n: int32) -> Result[int32, Union[A, C]]:
    if n == 1:
        return Err(A { message: `a{n}` })
    if n == 2:
        return Err(C { message: `c{n}` })
    return Ok(n)

export async fn low_later(n: int32) -> Result[int32, Union[A, C]]:
    return low(n)
"""

FORWARD = """\
import low
from low import A, C

record B:
    message: string


fn operand(n: int32) -> Result[int32, Union[A, C]]:
    print(`eval {n}`)
    return low.low(n)

fn high(n: int32) -> Result[int32, Union[C, B, A]]:
    try:
        let value = try operand(n)
        if value == 3:
            return Err(B { message: `b{value}` })
        return Ok(value * 10)
    finally:
        print(`done {n}`)

fn relay[E](result: Result[int32, E]) -> Result[int32, E]:
    let value = try result
    return Ok(value + 1)

fn widen[T](value: T, result: Result[int32, Union[A, C]]) -> Result[T, Union[B, C, A]]:
    let _ = try result
    return Ok(value)

fn name(error: Union[B, A, C]) -> string:
    return match error:
        x: A => `A {x.message}`
        x: B => `B {x.message}`
        x: C => `C {x.message}`

fn show(result: Result[int32, Union[A, B, C]]) -> None:
    match result:
        Ok(value) => print(`ok {value}`)
        Err(error) => print(name(error))

fn recover(n: int32) -> Result[string, Union[A, B, C]]:
    try:
        let value = try high(n)
        return Ok(`local ok {value}`)
    catch Err(error):
        return Ok(`local {name(error)}`)
    finally:
        print(`done {n}`)

async fn later(n: int32) -> Result[int32, Union[C, B, A]]:
    let value = try await low.low_later(n)
    if value == 3:
        return Err(B { message: `b{value}` })
    return Ok(value)

async fn main():
    for n in [0, 1, 2, 3]:
        show(high(n))
    print('--')
    for n in [0, 1, 2]:
        show(relay(relay(high(n))))
        match widen(`kept {n}`, operand(n)):
            Ok(text) => print(text)
            Err(error) => print(name(error))
    for n in [0, 1, 2, 3]:
        match recover(n):
            Ok(text) => print(text)
            Err(error) => print(name(error))
        show(await later(n))
    print('--')
"""

FORWARD_OUTPUT = """\
eval 0
done 0
ok 0
eval 1
done 1
A a1
eval 2
done 2
C c2
eval 3
done 3
B b3
--
eval 0
done 0
ok 2
eval 0
kept 0
eval 1
done 1
A a1
eval 1
A a1
eval 2
done 2
C c2
eval 2
C c2
eval 0
done 0
done 0
local ok 0
ok 0
eval 1
done 1
done 1
local A a1
A a1
eval 2
done 2
done 2
local C c2
C c2
eval 3
done 3
done 3
local B b3
B b3
--
"""

GENERIC = """\
record A:
    message: string

record B:
    message: string

record C:
    message: string

fn low(n: int32) -> Result[int32, Union[A, C]]:
    if n == 1:
        return Err(A { message: `a{n}` })
    if n == 2:
        return Err(C { message: `c{n}` })
    return Ok(n)

fn relay[E](r: Result[int32, E]) -> Result[int32, Union[E, B]]:
    return Ok(try r)

fn main():
    for n in [0, 1, 2]:
        match relay(low(n)):
            Ok(v) => print(v)
            Err(e) => print(match e:
                a: A => a.message
                b: B => b.message
                c: C => c.message
            )
"""

GENERIC_OUTPUT = "0\na1\nc2\n"
