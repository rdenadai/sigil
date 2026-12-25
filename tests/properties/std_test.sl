# Facts about the standard library that hold for every value. `tests/e2e/properties` runs this file.

import std.chrono.date as date
import std.formats.encoding as encoding
import std.files.io as io
import std.numbers.math as math
import std.files.path as path
import std.system.shared as shared
from std.chrono.date import Date, Locale, TimeUnit
import std.formats.uuid as uuid
from std.formats.encoding import EncodingError
from std.language.testing import Draw, list_of, one_of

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
    assert_eq(encoding.from_utf8_lossy(encoding.utf8(text)), text)

test 'bytes that are not utf-8 decode to text'(data: list[byte]):
    let text = encoding.from_utf8_lossy(data)
    assert text.len() <= data.len()
    assert_eq(encoding.from_utf8_lossy(encoding.utf8(text)), text)

test 'the strict reader accepts what the writer of utf-8 makes'(text: string):
    let found = match encoding.from_utf8(encoding.utf8(text)):
        Ok(read) => read
        Err(error) => error.message
    assert_eq(found, text)

test 'the strict and the lossy reader agree on utf-8'(data: list[byte]):
    let lossy = encoding.from_utf8_lossy(data)
    match encoding.from_utf8(data):
        Ok(text) => assert_eq(lossy, text)
        Err(error) => assert_eq(int32(data.get(error.position)) >= 128, true)

fn same(found: Result[list[byte], EncodingError], data: list[byte]) -> bool:
    return match found:
        Ok(read) => read == data
        _ => false

test 'hex survives the way there and back'(data: list[byte]):
    let text = encoding.hex(data)
    assert_eq(text.len(), 2 * data.len())
    assert same(encoding.from_hex(text), data)
    assert same(encoding.from_hex(text.replace('a', 'A').replace('f', 'F')), data)

test 'base64 survives the way there and back'(data: list[byte]):
    let text = encoding.base64(data)
    assert_eq(text.len(), (data.len() + 2) // 3 * 4)
    assert same(encoding.from_base64(text), data)

test 'base64 for urls survives the way there and back'(data: list[byte]):
    let text = encoding.base64_url(data)
    assert not text.contains('=')
    assert same(encoding.from_base64_url(text), data)
    let standard = encoding.base64(data)
    assert_eq(standard.replace('+', '-').replace('/', '_').replace('=', ''), text)
    assert same(encoding.from_base64_url(standard.replace('+', '-').replace('/', '_')), data)

test 'a text that is read is the one that is written'(text: string):
    match encoding.from_base64(text):
        Ok(data) => assert_eq(encoding.base64(data), text)
        Err(error) => assert_eq(error.position <= text.len(), true)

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

# Any millisecond of the years 1 to 9000 in some zones, and never in the one of the computer
fn any_date() -> Date & {Draw}:
    let zones = ['UTC', 'America/Sao_Paulo', 'Asia/Kolkata']
    let start = read('0001-02-01T00:00:00Z', '').add(int64(perform Draw.int32(0, 3286000)), TimeUnit.Day)
    let found = start.add(int64(perform Draw.int32(0, 86400000)), TimeUnit.Millisecond)
    return match found.to_zone(zones.get(perform Draw.choice(3))):
        Ok(there) => there
        Err(_) => found

fn any_part() -> TimeUnit & {Draw}:
    let parts = [
        TimeUnit.Year, TimeUnit.Month, TimeUnit.Week, TimeUnit.Day, TimeUnit.Hour, TimeUnit.Minute, TimeUnit.Second,
        TimeUnit.Millisecond
    ]
    return parts.get(perform Draw.choice(8))

fn read(text: string, pattern: date.Pattern) -> Date:
    return match date.parse(text, pattern):
        Ok(found) => found
        Err(_) => date.of(1, 1, 1)

test 'a date survives the way to text and back'(day: Date from any_date()):
    assert_eq(read(`{day}`, ''), day)
    let pattern: date.Pattern = 'dddd D/MMMM/YYYY hh:mm:ss.SSS A Z'
    assert_eq(read(day.format(pattern), pattern), day)
    assert_eq(read(day.format(pattern, Locale.Pt), pattern), day)

test 'a text is a date or an error'(text: string):
    let pattern: date.Pattern = 'D MMM YY [é] h A Z'
    assert read(text, '').year() > 0
    assert read(text, pattern).year() > 0

test 'a part holds its date'(day: Date from any_date(), part: TimeUnit from any_part()):
    let start = day.start_of(part)
    let end = day.end_of(part)
    assert start <= day
    assert day <= end
    assert start.is_same(day, part)
    assert_eq(end.add(1, TimeUnit.Millisecond).is_same(day, part), false)

test 'diff counts what add adds'(day: Date from any_date(), other: Date from any_date(), part: TimeUnit from any_part()):
    # Two dates of one zone: `diff` counts days on the clock of its own.
    let first = day.to_utc()
    let last = other.to_utc()
    let count = last.diff(first, part)
    assert_eq(first.diff(last, part), -count)
    if last >= first:
        assert first.add(count, part) <= last
        assert last < first.add(count + 1, part)

test 'an uuid survives as text and as bytes'(first: int64, second: int64):
    let data: list[byte] = []
    for half in [first, second]:
        for place in int64(0)..8:
            data.append(byte((half >> (place * 8)) & 0xff))
    match uuid.from_bytes(data):
        Ok(id) => check_uuid(id, data)
        Err(error) => assert_eq(error.message, '')

fn check_uuid(id: uuid.Uuid, data: list[byte]) -> None:
    assert uuid.to_bytes(id) == data
    match uuid.parse(id.replace('-', '')):
        Ok(read) => assert_eq(read, id)
        Err(error) => assert_eq(error.message, '')
