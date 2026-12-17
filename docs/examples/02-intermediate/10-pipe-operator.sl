# Pipe operator

fn double(x: int32) -> int32:
    return x * 2

fn subtract(a: int32, b: int32) -> int32:
    return a - b

fn main() -> None:
    # `value |> f` is `f(value)`.
    let n: int32 = 5 |> double |> double

    # Arguments on the right follow the piped value.
    let m: int32 = 5 |> subtract(10)

    # `_` marks the piped value inside an arbitrary expression.
    let total: int32 = 1 |> _ * 2 |> _ + 3

    # The second placeholder receives the result of the first stage.
    let ordered: int32 = 10 |> _ - 1 |> _ * 2

    print(n)
    print(m)
    print(total)
    print(ordered)
