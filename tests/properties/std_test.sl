# Facts about the standard library that hold for every value. `tests/e2e/properties` runs this file.

import std.io as io
import std.math as math
import std.path as path
import std.shared as shared
from std.testing import Draw, list_of, one_of

fn letter() -> string & {Draw}:
    let letters = ['a', 'b', '.', '..', 'é', '-']
    return letters.get(perform Draw.choice(6))

# A name for a file: some letters and dots, never empty.
fn file_name() -> string & {Draw}:
    let text = 'n'
    for part in list_of(letter):
        text := `{text}{part}`
    return text

fn slash() -> string & {Draw}:
    return '/'

fn dots() -> string & {Draw}:
    return '..'

fn any_path() -> string & {Draw}:
    let text = ''
    for part in list_of(path_part):
        text := `{text}{part}`
    return text

fn path_part() -> string & {Draw}:
    return one_of([slash, letter, dots])

test 'utf-8 survives the way there and back'(text: string):
    assert_eq(io.decode_utf8(io.encode_utf8(text)), text)

test 'bytes that are not utf-8 decode to text'(data: list[byte]):
    let text = io.decode_utf8(data)
    assert text.len() <= data.len()
    assert_eq(io.decode_utf8(io.encode_utf8(text)), text)

test 'a buffer gives back its lines'(lines: list[int32]):
    let buffer = io.buffer()
    for line in lines:
        assert_matches(buffer.write_line(`{line}`), Ok(_))
    for line in lines:
        assert_eq(buffer.read_line() |> text_of(), `{line}`)
    assert_eq(buffer.read_line() |> text_of(), 'end')

fn text_of(found: Result[Option[string], io.IoError]) -> string:
    return match found:
        Ok(line) => line ?? 'end'
        Err(error) => `{error.reason}`

test 'a joined path ends with its name'(folder: string from any_path(), name: string from file_name()):
    assert_eq(path.name(path.join(folder, name)), name)

test 'stem and extension make up the name'(name: string from file_name()):
    assert_eq(`{path.stem(name)}{path.extension(name)}`, name)

test 'normalize is done at once'(text: string from any_path()):
    let once = path.normalize(text)
    assert_eq(path.normalize(once), once)
    assert_eq(path.is_absolute(once), path.is_absolute(text))

test 'a name matches itself and a star'(name: string from file_name()):
    assert path.matches(name, name)
    assert path.matches(name, '*')

test 'a square root squares back'(number: float64 from perform Draw.float64(0.0, 1000000.0)):
    let root = math.sqrt(number)
    assert root >= 0.0
    assert abs(root * root - number) <= number * 0.000000001

test 'shared memory keeps every value'(bits: int64, number: int32, real: float64, at: int32 from perform Draw.int32(0, 8)):
    let made = shared.allocate(16)
    match made:
        Ok(buffer) => check_views(buffer, int64(at), bits, number, real)
        Err(error) => assert_eq(`{error.reason}`, 'none')

fn check_views(buffer: shared.SharedBuffer, at: int64, bits: int64, number: int32, real: float64) -> None:
    shared.set_i64(buffer, at, bits)
    assert_eq(shared.get_i64(buffer, at), bits)
    shared.set_i32(buffer, at, number)
    assert_eq(shared.get_i32(buffer, at), number)
    shared.set_f64(buffer, at, real)
    assert_eq(shared.get_f64(buffer, at), real)

test 'shared memory keeps its bytes'(data: list[byte], at: int32 from perform Draw.int32(0, 9)):
    let made = shared.allocate(200)
    match made:
        Ok(buffer) => check_bytes(buffer, int64(at), data)
        Err(error) => assert_eq(`{error.reason}`, 'none')

fn check_bytes(buffer: shared.SharedBuffer, at: int64, data: list[byte]) -> None:
    shared.write_bytes(buffer, at, data)
    assert_eq(shared.read_bytes(buffer, at, data.len()), data)
