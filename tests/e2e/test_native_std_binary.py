"""Native behaviour of `std.formats.binary`, compared with Python, in a plain build and under AddressSanitizer.

Coverage program: docs/examples/02-intermediate/34-binary-data.sl.
"""

from __future__ import annotations

import math
import random
import struct
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

LARGEST = 2**63 - 1
IMPORTS = """import std.formats.binary as binary
import std.formats.encoding as encoding
import std.files.io as io
from std.formats.binary import BinaryError, Order, Reader, Writer

"""
# One line for each value, as the reasons and texts of an error, or as hex
CALLS = (
    IMPORTS
    + """fn number(text: string) -> int64:
    return match int64.parse(text):
        Ok(value) => value
        Err(_) => 0

fn hex_of(out: Writer) -> string:
    return encoding.hex(out.to_bytes())

fn order_of(name: string) -> Order:
    return name == 'little' ? Order.Little : Order.Big

fn read(kind: string, size: int64, order: Order, data: list[byte]) -> Result[string, BinaryError]:
    let source = Reader(data, order)
    if kind == 'uint':
        return Ok(string(try source.uint(size)))
    if kind == 'int':
        return Ok(string(try source.int(size)))
    let out = Writer()
    out.float(try source.float(size), bytes=8)
    return Ok(hex_of(out))

fn write(kind: string, size: int64, order: Order, value: string) -> Result[string, Error]:
    let out = Writer(order)
    if kind == 'uint':
        try out.uint(number(value), size)
    if kind == 'int':
        try out.int(number(value), size)
    if kind == 'float':
        out.float(try Reader(try encoding.from_hex(value)).float(8), size)
    return Ok(hex_of(out))

fn main() -> Result[None, Error]:
    for line in io.stdin().lines():
        let words = line.split(' ')
        let size = number(words.get(2))
        let order = order_of(words.get(3))
        if words.get(0) == 'read':
            match read(words.get(1), size, order, try encoding.from_hex(words.get(4))):
                Ok(found) => print(found)
                Err(error) => print(error.reason)
        else:
            match write(words.get(1), size, order, words.get(4)):
                Ok(found) => print(found)
                Err(_) => print('refused')
    return Ok(None)
"""
)


def test_each_size_and_order_as_python(tmp_path: Path) -> None:
    generator = random.Random(85)
    lines: list[str] = []
    expected: list[str] = []

    def add(line: str, answer: object) -> None:
        lines.append(line)
        expected.append(str(answer))

    for order in ("big", "little"):
        for size in range(1, 9):
            top = 1 << (8 * size)
            numbers = {0, 1, top - 1, top // 2, top // 2 - 1, 255, 256, *(generator.randrange(top) for _ in range(20))}
            for number in sorted(number for number in numbers if number < top):
                data = number.to_bytes(size, order)
                signed = int.from_bytes(data, order, signed=True)
                add(f"read uint {size} {order} {data.hex()}", number if number <= LARGEST else "DoesNotFit")
                add(f"read int {size} {order} {data.hex()}", signed)
                add(f"write int {size} {order} {signed}", data.hex())
                if number <= LARGEST:
                    add(f"write uint {size} {order} {number}", data.hex())
            if size < 8:
                add(f"write uint {size} {order} {top}", "refused")
                add(f"write int {size} {order} {top // 2}", "refused")
                add(f"write int {size} {order} {-top // 2 - 1}", "refused")
            add(f"write uint {size} {order} -1", "refused")
        mark = ">" if order == "big" else "<"
        values = [
            0.0,
            -0.0,
            1.5,
            -0.1,
            math.inf,
            -math.inf,
            5e-324,
            1.7976931348623157e308,
            3.4028234663852886e38,
            1e-45,
        ]
        values += [generator.uniform(-1e6, 1e6) for _ in range(30)]
        for value in values:
            wide = struct.pack(">d", value).hex()
            add(f"write float 8 {order} {wide}", struct.pack(f"{mark}d", value).hex())
            add(f"read float 8 {order} {struct.pack(f'{mark}d', value).hex()}", wide)
            if value == 1.7976931348623157e308:
                add(f"write float 4 {order} {wide}", struct.pack(f"{mark}f", math.inf).hex())
                continue
            narrow = struct.pack(f"{mark}f", value)
            add(f"write float 4 {order} {wide}", narrow.hex())
            add(f"read float 4 {order} {narrow.hex()}", struct.pack(">d", *struct.unpack(f"{mark}f", narrow)).hex())
        nan = struct.pack(f"{mark}f", math.nan)
        add(f"write float 4 {order} {struct.pack('>d', math.nan).hex()}", nan.hex())
        add(f"read float 4 {order} {nan.hex()}", struct.pack(">d", math.nan).hex())
    run_with_asan(tmp_path, CALLS, "\n".join(expected) + "\n", input_data="\n".join(lines) + "\n")


def test_data_that_is_cut_at_each_byte(tmp_path: Path) -> None:
    """A step that does not fit moves nothing, and the values before it are there."""
    source = (
        IMPORTS
        + """fn steps(data: Reader, done: list[string]) -> Result[None, BinaryError]:
    done.append(string(try data.uint(2)))
    done.append(string(try data.int(3, order=Order.Little)))
    done.append(string(try data.float(4)))
    done.append(string(try data.bytes(2)))
    try data.skip(1)
    done.append(try data.text(3))
    return Ok(None)

fn main() -> Result[None, Error]:
    let out = Writer()
    try out.uint(515, 2)
    try out.int(-2, 3, order=Order.Little)
    out.float(1.5, 4)
    out.bytes([byte(7), byte(8), byte(9)])
    out.text('aé')
    let whole = out.to_bytes()
    print(out.len() == whole.len())
    for size in 0..whole.len() + 1:
        let part: list[byte] = []
        for index in 0..size:
            part.append(whole.get(index))
        let data = Reader(part)
        let done: list[string] = []
        match steps(data, done):
            Ok(_) => print(`{done} {data.left()}`)
            Err(error) => print(`{done} {error.reason} {error.position == data.position()} {data.position()}`)
    return Ok(None)
"""
    )
    ends = [2, 5, 9, 11, 12, 15]
    shown = ["515", "-2", "1.5", "[7, 8]", None, "aé"]
    lines = ["true"]
    for size in range(15):
        done = [text for text, end in zip(shown, ends, strict=True) if end <= size and text is not None]
        start = max([0, *(end for end in ends if end <= size)])
        lines.append(f"[{', '.join(done)}] TooShort true {start}")
    lines.append(f"[{', '.join(text for text in shown if text is not None)}] 0")
    run_with_asan(tmp_path, source, "\n".join(lines) + "\n")


def test_errors_move_nothing_and_say_where(tmp_path: Path) -> None:
    source = (
        IMPORTS
        + """fn say[T](found: Result[T, BinaryError]) -> None:
    match found:
        Ok(_) => print('ok')
        Err(error) => print(`{error.reason} {error.position} {error.message}`)

fn main() -> Result[None, Error]:
    let data = Reader(try encoding.from_hex('ffffffffffffffff61c8'))
    say(data.uint(8))
    say(data.uint(0))
    say(data.int(9))
    say(data.float(3))
    say(data.bytes(-1))
    say(data.skip(-9223372036854775807))
    say(data.text(9223372036854775807))
    say(data.bytes(8))
    say(data.text(2))
    say(data.text(1))
    say(data.float(4))
    say(data.skip(1))
    say(data.bytes(0))
    say(data.text(0))
    say(Reader([]).int(1))
    let out = Writer()
    out.text('ab')
    say(out.uint(70000, bytes=2))
    say(out.int(-129, bytes=1))
    say(out.uint(1, bytes=-9223372036854775807))
    say(out.int(1, bytes=9223372036854775807))
    print(out.to_bytes())
    return Ok(None)
"""
    )
    expected = """DoesNotFit 0 uint: the number in the 8 bytes is over 9223372036854775807
DoesNotFit 0 uint: a number takes 1 to 8 bytes, not 0
DoesNotFit 0 int: a number takes 1 to 8 bytes, not 9
DoesNotFit 0 float: a number takes 4 or 8 bytes, not 3
DoesNotFit 0 bytes: the count -1 is negative
DoesNotFit 0 skip: the count -9223372036854775807 is negative
TooShort 0 text: expected 9223372036854775807 bytes at position 0 but the data ends after 10
ok
NotText 9 text: the byte at position 9 is not UTF-8
ok
TooShort 9 float: expected 4 bytes at position 9 but the data ends after 1
ok
ok
ok
TooShort 0 int: expected 1 byte at position 0 but the data ends after 0
DoesNotFit 2 uint: with bytes=2 the value is from 0 to 65535, not 70000
DoesNotFit 2 int: with bytes=1 the value is from -128 to 127, not -129
DoesNotFit 2 uint: a number takes 1 to 8 bytes, not -9223372036854775807
DoesNotFit 2 int: a number takes 1 to 8 bytes, not 9223372036854775807
[97, 98]
"""
    run_with_asan(tmp_path, source, expected)


def test_random_writes_are_read_back(tmp_path: Path) -> None:
    source = """import std.formats.binary as binary
import std.numbers.random as random
from std.formats.binary import BinaryError, Order

fn order_from(rng: random.Rng) -> Order:
    return rng.bool() ? Order.Little : Order.Big

fn limit(size: int64) -> int64:
    return 9223372036854775807 >> (64 - 8 * size)

fn round(seed: int64) -> Result[bool, BinaryError]:
    let rng = random.seeded(seed)
    let out = binary.Writer(order_from(rng))
    for _ in 0..200:
        let size = rng.int_between(1, 8)
        let order = order_from(rng)
        let value = rng.int_between(-limit(size) - 1, limit(size))
        try out.int(value, size, order)
        try out.uint(rng.int_between(0, limit(size)), size, order=order)
        out.float(rng.float(), 8, order)
        out.text(rng.choice(['', 'a', 'é🌍']))
    # The same choices again
    let again = random.seeded(seed)
    let data = binary.Reader(out.to_bytes(), order_from(again))
    for _ in 0..200:
        let size = again.int_between(1, 8)
        let order = order_from(again)
        if again.int_between(-limit(size) - 1, limit(size)) != try data.int(size, order):
            return Ok(false)
        if again.int_between(0, limit(size)) != try data.uint(size, order):
            return Ok(false)
        if again.float() != try data.float(8, order=order):
            return Ok(false)
        let text = again.choice(['', 'a', 'é🌍'])
        if text != try data.text(text == '' ? 0 : text == 'a' ? 1 : 6):
            return Ok(false)
    return Ok(data.left() == 0)

fn main() -> Result[None, Error]:
    for seed in 0..20:
        if not try round(seed):
            print(seed)
    print('done')
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "done\n")


def test_a_subclass_a_generic_and_a_constant(tmp_path: Path) -> None:
    source = """import std.formats.binary as binary
from std.formats.binary import BinaryError, Order, Reader, Writer

protocol Packed:
    fn pack(self, out: Writer) -> Result[None, BinaryError]:
        ...

class Point:
    x: int64
    y: float64

    fn new(self, x: int64, y: float64):
        self.x = x
        self.y = y

    pub fn pack(self, out: Writer) -> Result[None, BinaryError]:
        try out.int(self.x, bytes=2)
        out.float(self.y, bytes=8)
        return Ok(None)

class Tagged(Writer):
    fn new(self, order: Order):
        super(order)

    pub fn tag(self, name: string) -> Result[None, BinaryError]:
        try self.uint(name.len(), bytes=1)
        self.text(name)
        return Ok(None)

fn pack_all[T: Packed](items: list[T], out: Writer) -> Result[None, BinaryError]:
    for item in items:
        try item.pack(out)
    return Ok(None)

fn bits_of_one() -> int64:
    let out = Writer()
    out.float(1.0, 4)
    return match Reader(out.to_bytes()).uint(4):
        Ok(bits) => bits
        Err(_) => 0

const ONE = comptime(bits_of_one())

async fn later(data: Reader) -> Result[int64, BinaryError]:
    return data.int(bytes=2)

async fn main() -> Result[None, Error]:
    let out = Tagged(Order.Little)
    try out.tag('ab')
    try pack_all([Point(1, 0.5), Point(-2, 2.25)], out)
    let bytes = out.to_bytes()
    bytes.append(byte(1))
    let data = Reader(bytes, Order.Little)
    print(try data.text(try data.uint(1)))
    loop data.left() > 1:
        print(`{try await later(data)} {try data.float(8)}`)
    print(`{len(out)} {ONE}`)
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "ab\n1 0.5\n-2 2.25\n23 1065353216\n")


def test_a_writer_copies_the_bytes_that_it_gets(tmp_path: Path) -> None:
    source = (
        IMPORTS
        + """fn main() -> None:
    let out = Writer()
    let part: list[byte] = []
    out.bytes(part)
    print(out.len())
    for index in 0..300:
        part.append(byte(index & 255))
    let whole: list[byte] = []
    for turn in 0..40:
        out.bytes(part)
        whole := [...whole, ...part]
        part.set(turn, byte(7))
    out.text('é')
    out.bytes(encoding.utf8('z'))
    part.append(byte(1))
    print(out.to_bytes() == [...whole, byte(0xc3), byte(0xa9), byte(0x7a)])
    print(`{out.len()} {part.len()}`)
"""
    )
    run_with_asan(tmp_path, source, "0\ntrue\n12003 301\n")
