module std.language.testing

export Draw

# What a generator asks for. In a test the runner answers from the choices of the case; a program can
# handle Draw itself, for example to build sample data.
effect Draw:
    # A number from `low` to `high`, both included.
    fn int32(low: int32, high: int32) -> int32:
        ...
    fn int64(low: int64, high: int64) -> int64:
        ...
    fn float64(low: float64, high: float64) -> float64:
        ...
    fn bool() -> bool:
        ...
    # How many elements a collection should get. It grows from case to case.
    fn size() -> int32:
        ...
    # An index from 0 to `count - 1`.
    fn choice(count: int32) -> int32:
        ...

export fn list_of[T](element: Callable[T] & {Draw}) -> list[T] & {Draw}:
    let made: list[T] = []
    let count = perform Draw.size()
    for i in range(count):
        made.append(element())
    return made

export fn one_of[T](generators: list[Callable[T] & {Draw}]) -> T & {Draw}:
    let chosen = generators.get(perform Draw.choice(int32(generators.len())))
    return chosen()

# Like one_of, but the generator at an index is chosen `weights.get(index)` times as often as one of weight 1.
export fn frequency[T](weights: list[int32], generators: list[Callable[T] & {Draw}]) -> T & {Draw}:
    let total = 0
    for weight in weights:
        total += weight
    let left = perform Draw.choice(total)
    let index = 0
    loop left >= weights.get(index):
        left -= weights.get(index)
        index += 1
    let chosen = generators.get(index)
    return chosen()
