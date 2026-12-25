# Methods that query a map and remove its entries

fn main() -> None:
    let scores: map[string, int32] = {'ana': 10, 'bia': 20, 'caio': 30}

    print(scores.contains('bia'))
    print(scores.len())

    # `in` tests the keys; `by=MapPart.Value` makes `contains` test the values.
    print('ana' in scores)
    print('eva' not in scores)
    print(scores.contains(30, by=MapPart.Value))

    # `remove` returns the value that the key had.
    print(scores.remove('bia') ?? 0)
    print(scores.remove('bia') ?? 0)

    print(scores.keys())
    print(scores.values())

    scores.clear()
    print(scores)

    # A list read from a map is the stored list, so `append` changes the map.
    let groups: map[int64, list[string]] = {}
    for word in ['ant', 'wasp', 'bee']:
        if not groups.contains(len(word)):
            groups.set(len(word), [])
        groups.get(len(word), []).append(word)
    print(groups)
