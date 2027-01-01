fn size[T: Sized](value: T) -> int64:
    return len(value)

fn main() -> None:
    print(len(range(10)), len(0..=10), len(range(10, 0, -3)), len(5..0), len(range(0, 0)), len(range(0, 5, -1)))
    print(len(range(int64(9223372036854775807))))
    let matrix: Matrix[int32] = m![[1, 2], [3, 4], [5, 6]]
    print(len(matrix), matrix |> len, size(matrix), size(range(4)), size([1]))
    for value in range(byte(3)):
        print(value)
    for value in range(int8(5), byte(8)):
        print(value)
    print(sum(range(int8(1), int8(100))))
