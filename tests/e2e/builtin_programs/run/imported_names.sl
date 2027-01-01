from _shadowing_module import every, sum

fn some(value: string) -> string:
    return value

fn main() -> None:
    print(sum(21), every(), some('x'), 1 |> sum)
