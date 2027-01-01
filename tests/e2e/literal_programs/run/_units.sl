module _units

record Meter:
    value: int32

enum Side:
    Left
    Right

const FACTOR = 10

fn next(x: int32) -> int32:
    return x + 1

export literal m: Meter = Meter { value: next($value) * FACTOR }
export literal side: Side = $value < 0 ? Side.Left : Side.Right
export literal marks: list[Meter] = [Meter { value: $value }]
export literal s: int64 = $value
