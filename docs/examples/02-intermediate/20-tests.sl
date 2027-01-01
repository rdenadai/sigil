# Tests: top-level `test` blocks, the forms of `assert`, and handlers as mocks.
# Run the tests with `sigil test <this file>`.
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
    assert add(-1, 1) == 0
    assert add(1, 1) != 3

test 'a wide value adopts the literal type':
    let total: int64 = 7
    assert total == 7

# A handler installed inside the test replaces the effect, like a mock.
test 'a handler mocks the clock':
    let seconds: int32 = handle elapsed(10):
        effect Clock.now() => resume 25
    assert seconds == 15

# A message is a plain string, and a chain stops at the first pair that fails.
test 'a message and a chain':
    assert 0 <= add(2, 3) < 10, 'a small sum'

# An arm of a match statement can be an assertion.
test 'an arm asserts':
    match parse_digit('7'):
        Ok(digit) => assert digit == 7
        Err(_) => assert false, 'a digit was expected'

# `matches` takes a match pattern.
test 'parse_digit returns a Result':
    assert parse_digit('7') matches Ok(7)
    assert parse_digit('x') matches Err(_)
