# Built-ins and primitive casts

fn array_value() -> int32:
    print('array element evaluated')
    return 7

# A class takes part in `len` through a method `len(self) -> int64`.
class Shelf:
    books: list[string]

    fn new(books: list[string]) -> Shelf:
        self.books = books
        return self

    pub fn len(self) -> int64:
        return self.books.len()

fn main() -> int32:
    let values: list[int32] = [7, 35]
    let fixed: array[int32, 2] = ![7, 35]
    let tags: set[int32] = {7, 35}
    let counts: map[int32, int32] = {1: 10, 2: 20}

    # Built-ins operate on concrete primitive and collection values.
    # `len` returns int64 for every value that has a length.
    let count: int64 = len(values)
    print(count)
    print(len(fixed))
    print(len(tags))
    print(len(counts))
    print(abs(0 - 7))
    print(min(7, 35))
    print(max(7, 35))
    assert(len(values) == 2)
    print(len([7]))
    print(len('abc'))
    print(len(![array_value()]))
    print(len((7, 'seven', true)))
    print(len(Shelf(['Dune', 'Emma'])))

    # Casts use type(value) syntax and are not ordinary built-ins.
    let wide: int64 = int64(35)
    let decimal: float64 = float64(wide)
    let text: string = string(42)
    let parsed: int32 = int32('7')
    let flag: bool = bool(1)
    let letter: byte = byte(65)
    let code: int32 = int32(c'é')
    let point: complex = complex(real=2, imag=3)
    print(decimal)
    print(text)
    print(parsed)
    print(flag)
    print(letter)
    print(code)
    print(point)

    # A float prints as the shortest text that reads back to the same value.
    let third: float64 = 1.0 / 3.0
    let tenth: float32 = 0.1
    print(third)
    print(string(tenth))
    print(`{third} {tenth}`)

    return 0
