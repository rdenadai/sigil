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

    # Indexed iteration binds (index, value).
    for idx, value in ['a', 'b', 'c']:
        print(`{idx} -> {value}`)

    # Ranges are first-class expressions.
    let r: int32 = 1..10
    print(r)
