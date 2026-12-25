# `Error` is the protocol of every type with a `message: string`. A function
# that can fail in several ways returns Result[T, Error], and a type test or a
# match finds the type of the error again.
import std.files.fs as fs
from std.data.collections import PersistentMap
from std.files.io import IoError, IoReason

enum Reason:
    Missing
    OutOfRange { limit: int32 }

# A record keeps the reason, so that a program can test it. The text is for people.
record SettingError:
    message: string
    reason: Reason

class TimeoutError:
    pub message: string
    pub waited: int32
    pub fn new(message: string, waited: int32):
        self.message = message
        self.waited = waited

fn parse_size(text: string) -> Result[int32, SettingError]:
    if text == '':
        return Err(SettingError { message: 'no size', reason: Reason.Missing })
    if text.len() > 3:
        return Err(SettingError { message: `size {text} is too large`, reason: Reason.OutOfRange { limit: 999 } })
    return Ok(int32(text.len()))

# `try` turns an IoError or a SettingError into an Error.
fn load(path: string, size: string) -> Result[int32, Error]:
    if path == 'slow':
        return Err(TimeoutError('no answer', 30))
    let text = try fs.read_text(path)
    let wanted = try parse_size(size)
    return Ok(int32(text.len()) + wanted)

fn advice(error: Error) -> string:
    if error is IoError:
        return `check the path: {error.reason}`
    return match error:
        SettingError { reason: Reason.OutOfRange { limit } } => `use at most {limit}`
        setting: SettingError => `write a size: {setting.message}`
        late: TimeoutError => `wait longer than {late.waited} seconds`
        _ => error.message

fn report(result: Result[int32, Error]) -> None:
    match result:
        Ok(size) => print(`loaded {size}`)
        Err(error) => print(advice(error))

# Works for every value that has to be closed. A close can block and can fail.
fn finish[E: Error, C: Closeable[E]](resource: C) -> string:
    return match resource.close():
        Ok(_) => 'closed'
        Err(error) => error.message

# The types of std provide the core protocols too.
fn empty[T: Default]() -> T:
    return T.default()

class Cache:
    pub entries: PersistentMap[string, int32]
    pub fn new(entries: PersistentMap[string, int32]):
        self.entries = entries
    pub static fn default() -> Self:
        return Cache(empty[PersistentMap[string, int32]]())
    # `Self` stands for the class in front of a static member.
    pub fn cleared(self) -> Self:
        return Self.default()

fn main() -> Result[None, Error]:
    let folder = try fs.temp_dir()
    let path = `{folder}/size.txt`
    let file = try fs.create(path)
    try file.write('hello')
    print(finish(file))

    report(load(path, 'ab'))
    report(load(path, ''))
    report(load(path, 'abcd'))
    report(load('slow', 'ab'))
    report(load('/no/such/file', 'ab'))
    try fs.remove_dir(folder, recursive=true)

    let kept: list[Error] = [IoError { reason: IoReason.Closed, message: 'the file is closed' }]
    kept.append(TimeoutError('late', 5))
    for error in kept:
        print(`{error.message}: {error is TimeoutError}`)

    let cache = Cache.default()
    print(cache.entries.set('a', 1).len())
    print(cache.cleared().entries.len())
    return Ok(None)
