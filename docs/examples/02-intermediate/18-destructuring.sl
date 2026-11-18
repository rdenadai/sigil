record Point:
    x: int32
    y: int32

export let (width, height) = (10, 20)
export let Point { x: origin_x, y: origin_y } = Point { x: 1, y: 2 }

fn main() -> int32:
    let Point { x, y: vertical } = Point { x: width, y: height }
    let (first, ...remaining) = (x, vertical, 5)
    let (second, third, ...empty) = remaining
    let () = empty
    return first + 2 * second + 3 * third + 4 * origin_x + 5 * origin_y
