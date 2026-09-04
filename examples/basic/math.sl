fn sum(x, y: int32) -> int32:
    return x + y

fn pipeline(x: int32) -> int32:
    return x * 2 |> _ + 10 |> _ / 2

fn main() -> int32:
    let x = 1_000
    let y: int32 = -2
    let total = sum(x, y)
    print(total)
    return 0