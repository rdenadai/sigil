# Refinement Types

**Status: implemented.**

A refinement type is a type that you have, with a condition:

```sigil
type Port = int32 where 1 <= value <= 65535
type Name = string where 0 < len(value) <= 12

fn connect(host: string, port: Port) -> None:
    ...                    # port is valid here: nothing to check
```

`value` is the value being tested. The program checks it once, when it becomes a `Port`.
After that every function that takes a `Port` can trust it. In memory a `Port` is an
`int32`, so passing one costs nothing.

Without `where`, `type` only gives a type [another name](../02-intermediate/07-match.md#name-a-type).

## Get a value of the type

| Write | When the condition is false |
|---|---|
| `let port: Port = 8080` | the program does not compile |
| `Port.from(number)` | gives an `Err` |
| `Port(number)` | stops the program |
| `Port.parse(text)` | gives an `Err`, also for text that is no number |

```sigil
let port: Port = 70000
# error[E0401]: 70000 is not a valid Port: requires 1 <= value <= 65535

let port: Port = number
# error[E0300]: Cannot use int32 as Port without a check
```

Use `Port.from` for something that can be wrong in a correct program, such as a text that
a person typed. It returns `Result[Port, RefinementError]`, so it works with
[`try`](../03-advanced/03-result.md). The error has the fields `type_name` and `message`:

```sigil
fn parse(name: string, port: int32) -> Result[Server, RefinementError]:
    let good_name = try Name.from(name)
    let good_port = try Port.from(port)
    return Ok(Server { name: good_name, port: good_port })
```

Use `Port(number)` when a wrong value is a bug. The report is like the one of a broken
[contract](14-contracts.md):

```text
contract violated: Port requires 1 <= value <= 65535
  --> net.sl:1:19
  value: main.sl:12:16
  blame: conversion
```

For a number or a text from a short list, use `in`. A wrong one then does not compile:

```sigil
type KeySize = int32 where value in [128, 192, 256]

let size: KeySize = 200
# error[E0401]: 200 is not a valid KeySize: requires value in [128, 192, 256]
```

For names that your program makes up, such as the parts of a date, use an
[enum](../03-advanced/08-enums.md).

## Use it as the base type

A `Port` goes everywhere an `int32` goes. Operators, methods, `==`, and text are those of
`int32`, and they give an `int32`:

```sigil
let next = port + 1            # int32: 65535 + 1 is no port
let after: Port = Port(next)   # so check it again
port += 1
# error[E0300]: Cannot assign int32 to Port
```

`??` gives the base type too, since the other value can be anything: `maybe_port ?? 0` is an
`int32`. With a valid literal it still fits a `Port`: `let port: Port = maybe_port ?? 80`.

## Refine a refinement

```sigil
type UserPort = Port where value >= 1024
```

A `UserPort` satisfies both conditions, and it is a `Port`. Two types with the same
condition are still two types: a value of one needs a check to become the other.

## What can have a condition

Values that cannot change: numbers, `bool`, `char`, `string`, tuples, records, and other
refinements. A record or a tuple always goes through the check by name:

```sigil
record Span:
    low: int32
    high: int32

type Ordered = Span where value.low <= value.high

let span = Ordered(Span { low: 3, high: 10 })
```

A list, a map, or an object of a class cannot have one, because a later `append` or
assignment could make the condition false:

```sigil
type Some = list[int32] where len(value) > 0
# error[E0400]: A refinement cannot have the base 'list[int32]'
```

When every value of a record must satisfy the condition, write an
[`invariant`](14-contracts.md) in the record instead.

The condition is one expression of type `bool`. It can read constants of the module and call
[pure functions](12-pure-functions.md). For a literal, the compiler runs the condition itself,
as [`comptime`](18-comptime.md) does. When it cannot, because the condition takes too long,
the program checks the literal when it runs.

## In collections and other types

`list[Port]`, `map[Name, Port]`, `Option[Port]`, and a field of type `Port` work like those
of any type. Each element was checked when it went in:

```sigil
let open: list[Port] = [22, 80]
open.append(0)
# error[E0401]: 0 is not a valid Port: requires 1 <= value <= 65535
```

A `list[Port]` is not a `list[int32]`, because someone could add a 0 to the second. Copy
it: `let numbers: list[int32] = [...open]`. A new collection takes the values that you write
in it as the declared type says, so `let found: list[Option[int32]] = [port_of(name)]` works
when `port_of` returns an `Option[Port]`.

`[port, other]` without a declared type is a `list[int32]`. Write the type to keep the
refinement: `let ports: list[Port] = [port, other]`. A
[junction](../03-advanced/04-junctions.md) works in the same way: `any(port, other)` is an
`any[int32]`, and a place of type `any[Port]` checks each member. With a function
`fn open(port: Port)`, the call `open(any(port, 443))` checks both members.

A `Union` can hold a refinement when no other member has its base type:
`Union[Port, string]` works, and `Union[Port, int32]` is error `E0325`, because nothing in
the value 80 says which of the two it is.

## Where it does not go

A C function, a `@repr(C)` record, and a `Matrix` use the base type, because their values
can come from outside or change without a check.

## In a property test

A parameter of a [property test](../02-intermediate/09-testing.md#property-tests) gets
only valid values: `test 'opens'(port: Port)` runs with ports from 1 to 65535.

Run [`31-refinement-types.sl`](../../examples/04-expert/31-refinement-types.sl) for a complete program.

[Previous: Contracts](14-contracts.md) | [Expert](README.md) | Next: [Workers](16-workers.md)

Designed in: [SEP-048: Refinement Types and Type Aliases](../../proposals/048-refinement-types.md).
