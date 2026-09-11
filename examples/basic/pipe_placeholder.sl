fn double(x: int32) -> int32:
    return x * 2


fn add(a: int32, b: int32) -> int32:
    return a + b


fn main() -> none:
    # A bare function name receives the piped value as its first argument.
    let n: int32 = 5 |> double |> double
    # Arguments written on the right follow the piped value.
    let m: int32 = 5 |> add(10)
    # `_` marks the piped value inside an arbitrary expression.
    let total: int32 = 1 |> _ * 2 |> _ + 3
    print(n)
    print(m)
    print(total)
