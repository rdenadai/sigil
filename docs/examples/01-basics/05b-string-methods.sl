# Methods that search, split, and join text

fn main() -> None:
    let line: string = '  São Paulo, Recife, Olinda '
    let text: string = line.trim()
    let comma: string = ', '

    let cities: list[string] = text.split(comma)
    print(cities)

    print(text.starts_with('São'))
    print(text.ends_with('Recife'))
    print(text.contains('Olinda'))

    # Positions and lengths count Unicode scalar values, not bytes.
    print(text.len())
    print(text.find('Paulo') ?? -1)
    print(text.find('Natal') ?? -1)

    cities.sort()
    let arrow: string = ' > '
    print(arrow.join(cities))
    print(text.replace(comma, '/'))
