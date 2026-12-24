# Control flow

# A `loop` with no condition and no `break` never ends normally: no `return` is needed after it.
fn next_multiple(number: int32, of: int32) -> int32:
    loop:
        number++
        if number % of == 0:
            return number

fn main() -> None:
    let x: int32 = 3

    # Compare the number to produce a boolean condition.
    if x > 0:
        print('positive')

    # `else if` and `else` chain alternatives.
    if x == 0:
        print('zero')
    else if x < 0:
        print('negative')
    else:
        print('positive (else branch)')

    # `loop` checks its condition before each iteration.
    loop x > 0:
        print(`Loop: {x}`)
        if x == 2:
            # `continue` skips to the next iteration check.
            x -= 1
            continue
        if x == 1:
            # `break` exits the loop.
            break
        x -= 1
    print(`Stopped at: {x}`)

    print(next_multiple(15, 7))

    # `for` iterates over ranges, arrays, lists, sets, and strings.
    for i in 0..3:
        print(i)

    # A loop keeps the collection it started with.
    let names = ['Ana', 'Bia']
    for name in names:
        names := []
        print(name)
