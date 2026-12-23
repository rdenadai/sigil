# Every stage of a lazy pipeline. A long chain goes in parentheses.

fn is_adult(entry: Entry[string, int32]) -> bool:
    return entry.value >= 18

fn add(total: int32, value: int32) -> int32:
    return total + value

fn show(letter: char) -> None:
    print(letter)

fn main() -> Result[None, PipelineError]:
    # A map gives entries with `key` and `value`.
    let ages: map[string, int32] = {'Ana': 31, 'Bia': 12, 'Caio': 40}
    let names = try (
        ages
        |> filter(is_adult)
        |> transform(lambda entry: Entry[string, int32] => entry.key)
        |> to_list()
    )
    print(names)

    # `skip` and `take` choose a part; `reduce` joins the values into one.
    print(try range(1, 10) |> skip(2) |> take(3) |> to_list())
    print(try range(1, 5) |> reduce(0, add))

    # `each` calls a function for every value; a string gives its characters.
    try 'hé' |> each(show)

    # `next` reads one value. The rest stays for the next reader.
    let cursor = iter([10, 20, 30])
    print((try next(cursor)) ?? 0)
    print(try cursor |> to_list())
    print((try next(cursor)) is None)
    return Ok(None)
