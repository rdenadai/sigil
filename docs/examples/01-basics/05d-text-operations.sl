# Case, parts of a text, and columns

fn main() -> None:
    let title: string = 'Olá, Mundo'
    print(title.lower())
    print(title.upper())

    # The full mapping of Unicode can make a text longer.
    print('Straße'.upper())

    # Positions count characters. One below zero counts from the end.
    print(title.slice(0, 3))
    print(title.slice(-5))

    # The names of HTTP headers have no case.
    let request: string = 'Host: example.com\r\nCONTENT-TYPE: text/html\r\n'
    let headers: map[string, string] = {}
    for line in request.lines():
        let (name, value) = line.split_once(':') ?? ('', '')
        headers.set(name.lower(), value.trim_start())
    print(headers.get('content-type', ''))

    # Lines of a table: `to_string` rounds, and the padding fills up to a width.
    let prices: map[string, float64] = {'tea': 3.5, 'coffee': 12.25}
    for name in prices.keys():
        let price: string = prices.get(name, 0.0).to_string(decimals=2)
        print(`{name.pad_end(8, '.')}{price.pad_start(6)}`)
    print('-'.repeat(14))

    # A `char` knows what it is.
    let letters: int64 = 0
    for c in 'a1 é':
        if c.is_letter():
            letters := letters + 1
    print(letters)
    print(`{c'7'.is_digit()} {c' '.is_space()} {c'é'.upper()}`)

    print('a/b/c'.find_last('/') ?? -1)
