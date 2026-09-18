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

    # Indexed iteration binds (index, value) for collections.
    for idx, value in [10, 20, 30]:
        print(idx)
        print(value)
