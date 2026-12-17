# Methods that query a map and remove its entries

fn main() -> None:
    let scores: map[string, int32] = {'ana': 10, 'bia': 20, 'caio': 30}

    print(scores.contains('bia'))
    print(scores.len())

    # `remove` returns the value that the key had.
    print(scores.remove('bia') ?? 0)
    print(scores.remove('bia') ?? 0)

    print(scores.keys())
    print(scores.values())

    scores.clear()
    print(scores)
