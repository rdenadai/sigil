fn main() -> none:
    # `..` is the exclusive range form.
    for i in 0..3:
        print(i)

    # `..=` includes the upper bound.
    for i in 0..=3:
        print(i)

    # Reverse bounds imply reverse iteration when lowered.
    for i in 3..0:
        print(i)

    # Ranges can also be assigned as values.
    let r: int32 = 1..10
    print(r)
