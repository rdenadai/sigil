# `Json` of std.formats.json: a value whose shape a program learns only when it runs.
#
# It is `Option[Union[bool, int64, float64, string, list[Json], map[string, Json]]]`, so the
# maps and lists are the ordinary ones, and `None` is the `null` of JSON.

from std.formats.json import Json


fn describe(value: Json) -> string:
    return match value:
        None => 'nothing'
        flag: bool => `the flag {flag}`
        number: int64 => `the number {number}`
        real: float64 => `the real {real}`
        text: string => `the text {text}`
        items: list[Json] => `{len(items)} items`
        fields: map[string, Json] => `{len(fields)} fields`


fn depth(value: Json) -> int64:
    let deepest: int64 = 0
    if value is list[Json]:
        for item in value:
            deepest := max(deepest, depth(item))
        return deepest + 1
    if value is map[string, Json]:
        for item in value.values():
            deepest := max(deepest, depth(item))
        return deepest + 1
    return 0


fn main() -> None:
    let order: map[string, Json] = {
        'id': 7,
        'paid': true,
        'note': None,
        'tags': ['new', 1.5],
        'address': {'city': 'Rio', 'number': 10},
    }
    order.set('id', 8)
    for name, value in order:
        print(`{name}: {describe(value)}`)
    print(order)
    print(depth(order))

    let ages: map[string, int64] = {'Ana': 41}
    let people: Json = ages
    let same: Json = {'Ana': 41}
    print(people == same)

    # A plain value compares with what the `Json` holds. A missing field is `None`, which is not 8.
    print(order.get('id') == 8)
    print(order.get('missing') == 8)
    print(order.get('tags') == ['new', 1.5])
    if order.get('address') != None and order.get('id') != '8':
        print('ready')
