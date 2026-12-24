# A refinement type is a type with a condition. A value is checked once, when it gets the type.

type Port = int32 where 1 <= value <= 65535
type Name = string where 0 < len(value) <= 12
# A refinement can narrow another one: a value satisfies both conditions.
type UserPort = Port where value >= 1024

# The condition can call a pure function. For a literal, the compiler runs it.
type Even = int32 where is_even(value)

pure fn is_even(number: int32) -> bool:
    return number % 2 == 0

record Span:
    low: int32
    high: int32

type Ordered = Span where value.low <= value.high

record Server:
    name: Name
    port: Port = 80

# Nothing to check here: `port` is valid already.
fn address(server: Server) -> string:
    return `{server.name}:{server.port}`

# `Port.from` returns a Result, for a value that can be wrong in a correct program.
fn parse(name: string, port: int32) -> Result[Server, RefinementError]:
    let good_name = try Name.from(name)
    let good_port = try Port.from(port)
    return Ok(Server { name: good_name, port: good_port })

fn width(span: Ordered) -> int32:
    return span.high - span.low

fn show(name: string, port: int32) -> None:
    print(match parse(name, port):
        Ok(server) => address(server)
        Err(error) => `{error.type_name} {error.message}`
    )

# `sigil test` calls this with many names and ports, all of them valid.
test 'an address ends with its port'(name: Name, port: Port):
    let shown = address(Server { name: name, port: port })
    assert shown.ends_with(`:{port}`) and len(shown) > 2

fn main() -> None:
    # The compiler checks a literal: `let port: Port = 0` does not compile.
    let port: Port = 8080
    print(address(Server { name: 'web', port: port }))

    show('mail', 25)
    show('', 25)
    show('mail', 70000)

    # An operation gives the base type, since 8080 + 60000 is no port. `UserPort(...)`
    # checks the value again, and stops the program when it is not valid.
    let next: UserPort = UserPort(port + 1)
    print(next)

    let open: list[Port] = [22, next]
    open.append(port)
    print(open)
    let both: all[Port] = all(port, 443)
    print(both > 0 ? 'both are ports' : 'never')

    print(width(Ordered(Span { low: 3, high: 10 })))

    # `let seats: Even = 5` does not compile either.
    let seats: Even = 6
    print(seats // 2)
