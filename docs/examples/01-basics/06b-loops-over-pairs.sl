# Loops that take apart the entries of a map and the tuples of a list
from std.data.collections import SortedMap

record Point:
    x: int32
    y: int32

fn main() -> Result[None, PipelineError]:
    # One name gives the keys of a map, and two names each key with its value.
    let ages = {'Ana': 31, 'Bia': 27}
    for name in ages:
        print(name)
    for name, age in ages:
        print(`{name} is {age}`)

    # A pattern takes each element apart. `_` leaves a part out.
    let cities = [('Ana', 'Recife'), ('Bia', 'Natal')]
    for (name, city) in cities:
        print(`{name} lives in {city}`)
    for index, (name, _) in cities:
        print(`{index}: {name}`)
    for Point { x, y } in [Point { x: 1, y: 2 }, Point { x: 3, y: 4 }]:
        print(x * y)

    # With two names, the second can be a pattern for the value of the map.
    let ranges = {'low': (0, 9), 'high': (10, 99)}
    for name, (first, last) in ranges:
        print(`{name}: {last - first + 1}`)

    # The maps of std.data.collections give a key and a value too. They use an iterator, which can fail.
    let sales = SortedMap[string, int32]({'march': 12, 'april': 7})
    for month, count in sales:
        print(`{month}: {count}`)

    for month in sales:
        print(month)

    # `iter` gives entries, for example to count them.
    for index, (name, age) in iter(ages):
        print(`{index}: {name} {age}`)
    return Ok(None)
