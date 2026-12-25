# Ranges and `for in`

fn main() -> None:
    # `..` is the exclusive range form.
    for i in 0..3:
        print(i)

    # `..=` includes the upper bound.
    for i in 0..=3:
        print(i)

    # Reverse bounds iterate descending.
    for i in 3..0:
        print(i)

    # The built-in form accepts one, two, or three integer arguments.
    for i in range(3):
        print(i)
    for i in range(2, 5):
        print(i)
    for i in range(10, 0, 0 - 2):
        print(i)

    # Indexed iteration binds (index, value) for collections.
    for idx, value in [10, 20, 30]:
        print(idx)
        print(value)

    # `len` gives an int64, and `range` accepts it.
    let letters = ['a', 'b']
    for i in range(len(letters)):
        print(letters.get(i))

    # `in` is true for the numbers that the loop visits, whatever the size of the integer.
    let month: int64 = 12
    print(month in 1..=12)
    print(month in 1..12 or month in 9..0)
    print(month not in 0..10 and month in range(0, 20, 4))

    # Two ranges are equal when they are written with the same numbers and the same dots.
    print((0..3) == (0..3))
    print((0..3) == (0..=2))
