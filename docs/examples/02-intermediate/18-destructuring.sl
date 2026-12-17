record Point:
    x: int32
    y: int32

record PointTail:
    y: int32

class Marker:
    pub value: int32 = 4

effect PairChoice:
    fn pair() -> tuple[int32, int32]:
        ...

export let (width, height) = (10, 20)
export let Point { x: origin_x, y: origin_y } = Point { x: 1, y: 2 }
export const (scale, offset) = (2, 3)

fn count_head(values: tuple[int32, ...]) -> int32:
    const (head, ...tail) = values
    let empty: Option[tuple[int32, ...]] = None
    if tail == empty:
        return head
    return head + 1

fn whole_head(values: tuple[int32, ...]) -> int32:
    let (...whole,) = values
    let (head, ..._) = whole
    return head

fn list_score(values: list[int32]) -> int32:
    return match values:
        [] => 0
        [head, ...tail] => head + int32(tail.len())
        _ => 0

fn point_score(point: Point) -> int32:
    return match point:
        Point { x: 1, ...tail: PointTail } => tail.y
        _ => 0

fn tuple_tail_score(tail: tuple[int32]) -> int32:
    let (value,) = tail
    return value

fn tuple_score(values: tuple[int32, int32]) -> int32:
    return match values:
        (1, ...tail) => tuple_tail_score(tail)
        _ => 0

fn add_pair(first: int32, second: int32) -> int32:
    return first + second

fn effect_pair_score() -> int32 & {PairChoice}:
    let (first, second) = perform PairChoice.pair()
    return first + second

fn handled_pair_score() -> int32:
    return handle effect_pair_score():
        effect PairChoice.pair() => resume (1, 2)

fn main() -> int32:
    const Marker { value: bonus } = Marker()
    let marked = 0
    Marker { value: marked } := Marker()
    let Point { x, y: vertical } = Point { x: width, y: height }
    let (first, ...remaining) = (x, vertical, 5)
    let (second, third, ...empty) = remaining
    let () = empty
    (first, second) := (second, first)
    let extra = [20, 30]
    let pair = (1, 2)
    let spread_result: Result[int32, string] = Ok(...(42,))
    let missing: Option[int32] = None
    let optional_point: Option[Point] = Point { x: 1, y: 2 }
    let updated = Point { ...Point { x: 1, y: 2 }, x: 3 }
    return first + 2 * second + 3 * third + 4 * origin_x + 5 * origin_y + scale + offset + bonus + count_head((8,)) + count_head((8, 9)) + list_score([10, ...extra]) + point_score(Point { x: 1, y: 2 }) + tuple_score((1, 2)) + updated.x + add_pair(...pair) + (missing ?? 3) + (optional_point?.x ?? 0) + handled_pair_score() + marked + whole_head((1, 2)) - 8
