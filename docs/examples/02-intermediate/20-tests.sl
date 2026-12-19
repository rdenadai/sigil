# Tests: top-level `test` blocks, assert_eq, assert_ne, assert_matches, and handlers as mocks.
# Run the tests with `python -m src.main --test <this file>`.
# A normal build leaves the tests out and runs main.

effect Clock:
    fn now() -> int32:
        ...

fn add(a: int32, b: int32) -> int32:
    return a + b

fn parse_digit(text: string) -> Result[int32, string]:
    if text == '7':
        return Ok(7)
    return Err(`not a digit: {text}`)

fn elapsed(start: int32) -> int32 & {Clock}:
    return perform Clock.now() - start

fn main() -> None:
    print(add(2, 3))
    let seconds: int32 = handle elapsed(10):
        effect Clock.now() => resume 42
    print(seconds)

test 'add sums two numbers':
    assert add(2, 3) == 5
    assert_eq(add(-1, 1), 0)
    assert_ne(add(1, 1), 3)

test 'a wide value adopts the literal type':
    let total: int64 = 7
    assert_eq(total, 7)

# A handler installed inside the test replaces the effect, like a mock.
test 'a handler mocks the clock':
    let seconds: int32 = handle elapsed(10):
        effect Clock.now() => resume 25
    assert_eq(seconds, 15)

# The second argument of assert_matches is a match pattern.
test 'parse_digit returns a Result':
    assert_matches(parse_digit('7'), Ok(7))
    assert_matches(parse_digit('x'), Err(_))
