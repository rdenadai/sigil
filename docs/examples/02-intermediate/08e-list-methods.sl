# Methods that read, replace, remove, and reorder the elements of a list

fn main() -> None:
    let names: list[string] = ['Bia', 'Davi', 'Ana']

    names.insert(1, 'Caio')
    names.set(0, 'Bruna')
    print(names.contains('Caio'))

    let places = [(1, 'Ana'), (2, 'Bia')]
    print(places.contains((2, 'Bia')))

    names.sort()
    print(names)
    names.reverse()
    print(names)

    let first: string = names.remove(0)
    print(first)

    # A list can be empty, so `pop` returns an Option.
    print(names.pop() ?? 'empty')
    names.clear()
    print(names.pop() ?? 'empty')
    print(names.len())

    let readings: list[float64] = [2.5, -1.0, 0.25]
    readings.sort()
    print(readings)
