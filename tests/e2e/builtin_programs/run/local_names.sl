fn sum(value: int32) -> int32:
    return value + 100

fn every(value: string) -> string:
    return value

fn main() -> None:
    let some = 3
    print(sum(1), every('x'), some, 2 |> sum)
