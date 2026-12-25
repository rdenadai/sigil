# std.formats.binary: a small file format of its own. A drawing has a mark, a version, a size, and named points.
import std.formats.binary as binary
import std.formats.encoding as encoding
import std.files.io as io
from std.formats.binary import BinaryError, Order, Reader, Writer

record Point:
    name: string
    x: int64
    y: float64

fn write_drawing(points: list[Point]) -> Result[list[byte], BinaryError]:
    let body = Writer()
    for point in points:
        let name = encoding.utf8(point.name)
        try body.uint(name.len(), bytes=1)
        body.bytes(name)
        try body.int(point.x, bytes=2)
        body.float(point.y, bytes=8)
    let out = Writer()
    out.text('DRAW')
    try out.uint(1, bytes=2)
    # This part is in the other order.
    try out.uint(body.len(), bytes=4, order=Order.Little)
    out.bytes(body.to_bytes())
    return Ok(out.to_bytes())

fn read_points(data: Reader) -> Result[list[Point], BinaryError]:
    let points: list[Point] = []
    loop data.left() > 0:
        let name = try data.text(try data.uint(bytes=1))
        points.append(Point { name: name, x: try data.int(bytes=2), y: try data.float(bytes=8) })
    return Ok(points)

fn main() -> Result[None, Error]:
    let made = try write_drawing([Point { name: 'café', x: -3, y: 0.5 }, Point { name: 'b', x: 300, y: -2.25 }])
    print(made.len())

    # `read_exact` gives all the bytes, or an error. A File and a connection have it too.
    let file = io.buffer()
    try file.write_bytes(made)
    let head = Reader(try file.read_exact(10))
    print(try head.text(4))
    print(try head.uint(bytes=2))
    let body = Reader(try file.read_exact(try head.uint(bytes=4, order=Order.Little)))
    for point in try read_points(body):
        print(point)

    # After an error the reader is where it was.
    let short = Reader([byte(0), byte(5), byte(200)])
    match short.uint(bytes=4):
        Ok(value) => print(value)
        Err(error) => print(`{error.reason} at {error.position}: {error.message}`)
    print(try short.uint(bytes=2))
    match short.text(1):
        Ok(text) => print(text)
        Err(error) => print(`{error.reason} at {error.position}: {error.message}`)
    print(short.left())

    match Writer().uint(70000, bytes=2):
        Ok(_) => print('written')
        Err(error) => print(`{error.reason}: {error.message}`)
    return Ok(None)
