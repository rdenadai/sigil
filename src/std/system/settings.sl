module std.system.settings

import std.system.env as env
import std.files.fs as fs
from std.formats.document import variant_named, variant_names
from std.files.io import IoReason
from std.formats.json import Json
from std.language.refinement import RefinementError

# The message has the names of the settings that are wrong and never a value, which can be a password in the wrong
# place.
export record SettingsError:
    message: string

export protocol Settings:
    static fn from_settings(given: Given) -> Result[Self, SettingsError]

# A text that does not show itself: only `reveal` gives it.
export class Secret:
    text: string

    fn new(text: string):
        self.text = text

    pub fn reveal(self) -> string:
        return self.text

    pub fn equals(self, other: Secret) -> bool:
        return self.text == other.text

    pub fn to_string(self) -> string:
        return '***'

    pub fn to_json(self) -> Json:
        return '***'

# Each value comes from the environment, then from the file, then from the default of the record.
export fn load[T: Settings](env_file: string = '.env', prefix: string = '') -> Result[T, SettingsError]:
    let values: map[string, string] = {}
    if env_file != '':
        values := try read_file(env_file)
    return T.from_settings(Given(values, env_file, prefix))

record Problem:
    name: string
    what: string

const MISSING = 'is missing'

# The places that have the values, and what is wrong with those that a record asked for
class Given:
    values: map[string, string]
    file: string
    prefix: string
    asked: list[string] = []
    problems: list[Problem] = []

    fn new(values: map[string, string], file: string, prefix: string):
        self.values = values
        self.file = file
        self.prefix = prefix

    fn value(self, field: string) -> Option[string]:
        let name = `{self.prefix}{field}`
        self.asked.append(name)
        if (env.get(name)) is not None:
            return env.get(name)
        return name in self.values ? self.values.get(name, '') : None

    fn wrong(self, field: string, what: string) -> SettingsError:
        self.problems.append(Problem { name: `{self.prefix}{field}`, what: what })
        return SettingsError { message: what }

    fn message(self) -> string:
        let count = self.problems.len()
        let lines = [count == 1 ? '1 setting is wrong' : `{count} settings are wrong`]
        for problem in self.problems:
            lines.append(`  {problem.name}{problem.what == MISSING ? ' ' : ': '}{problem.what}`)
            if problem.what == MISSING:
                self.suggest(problem.name, self.values.keys(), self.file, lines)
                self.suggest(problem.name, env.vars().keys(), 'the environment', lines)
        return '\n'.join(lines)

    fn suggest(self, wanted: string, names: list[string], place: string, lines: list[string]) -> None:
        for name in names:
            if name not in self.asked and is_close(name, wanted):
                lines.append(`  {name} in {place}: did you mean {wanted}?`)

# Two names are close when so few letters change, come, or go: 1 in a short name, and 2 in one of 6 letters or more.
fn is_close(name: string, wanted: string) -> bool:
    let limit = min(int64(2), wanted.len() // 3)
    if abs(name.len() - wanted.len()) > limit:
        return false
    let last: list[int64] = [0]
    for _ in wanted:
        last.append(last.len())
    for letter in name:
        let next = [last.get(0) + 1]
        for other in wanted:
            let place = next.len()
            let changed = last.get(place - 1) + int64(letter == other ? 0 : 1)
            next.append(min(changed, min(last.get(place), next.get(place - 1)) + 1))
        last := next
    return last.get(last.len() - 1) <= limit

# Records. `@derive(Settings)` writes a function that calls these.

fn field_text(given: Given, field: string) -> Option[string]:
    return given.value(field)

fn missing_field(given: Given, field: string) -> SettingsError:
    return given.wrong(field, MISSING)

fn has(given: Given, field: string) -> bool:
    return given.value(field) is not None

fn read_field[T](
    given: Given, field: string, read: Callable[string, Result[T, string]] & {}
) -> Result[T, SettingsError]:
    return match given.value(field):
        None => Err(given.wrong(field, MISSING))
        text: string => field_result(given, field, read(text))

fn read_option[T](
    given: Given, field: string, read: Callable[string, Result[T, string]] & {}
) -> Result[Option[T], SettingsError]:
    if not has(given, field):
        return Ok(None)
    return Ok(try read_field(given, field, read))

fn field_result[T](given: Given, field: string, found: Result[T, string]) -> Result[T, SettingsError]:
    return match found:
        Ok(value) => Ok(value)
        Err(what) => Err(given.wrong(field, what))

fn done(given: Given) -> Result[None, SettingsError]:
    return given.problems.len() == 0 ? Ok(None) : Err(problem(given.message()))

fn problem(message: string) -> SettingsError:
    return SettingsError { message: message }

fn checked[T](found: Result[T, RefinementError]) -> Result[T, string]:
    return match found:
        Ok(value) => Ok(value)
        Err(error) => Err(error.message)

fn read_items[T](text: string, read: Callable[string, Result[T, string]] & {}) -> Result[list[T], string]:
    let found: list[T] = []
    if text.trim() != '':
        for item in text.split(','):
            found.append(try read(item.trim()))
    return Ok(found)

# The error of `parse` has the text in it.
fn expected[T](found: Result[T, string], what: string) -> Result[T, string]:
    return match found:
        Ok(value) => Ok(value)
        Err(_) => Err(`expected {what}`)

fn string_of(text: string) -> Result[string, string]:
    return Ok(text)

fn secret_of(text: string) -> Result[Secret, string]:
    return Ok(Secret(text))

fn bool_of(text: string) -> Result[bool, string]:
    if text == 'true' or text == '1':
        return Ok(true)
    return text == 'false' or text == '0' ? Ok(false) : Err('expected true, false, 1, or 0')

fn enum_of[T](text: string) -> Result[T, string]:
    return match variant_named[T](text):
        None => Err(`expected {variant_names[T]()}`)
        variant: T => Ok(variant)

fn byte_of(text: string) -> Result[byte, string]:
    return expected(byte.parse(text), 'a byte')

fn int8_of(text: string) -> Result[int8, string]:
    return expected(int8.parse(text), 'an int8')

fn int32_of(text: string) -> Result[int32, string]:
    return expected(int32.parse(text), 'an int32')

fn int64_of(text: string) -> Result[int64, string]:
    return expected(int64.parse(text), 'an int64')

fn float32_of(text: string) -> Result[float32, string]:
    return expected(float32.parse(text), 'a float32')

fn float64_of(text: string) -> Result[float64, string]:
    return expected(float64.parse(text), 'a float64')

# The file

fn read_file(path: string) -> Result[map[string, string], SettingsError]:
    let found = fs.read_text(path)
    return match found:
        Ok(text) => entries(path, text)
        Err(error) => path == '.env' and error.reason == IoReason.NotFound ? Ok({}) : Err(problem(error.message))

fn entries(path: string, text: string) -> Result[map[string, string], SettingsError]:
    let found: map[string, string] = {}
    let number = 0
    for line in (text.starts_with('\u{FEFF}') ? text.slice(1) : text).lines():
        number += 1
        let content = line.trim()
        if content != '' and not content.starts_with('#'):
            let (name, value) = try placed(path, number, entry(content))
            found.set(name, value)
    return Ok(found)

fn placed[T](path: string, line: int32, found: Result[T, string]) -> Result[T, SettingsError]:
    return match found:
        Ok(value) => Ok(value)
        Err(what) => Err(problem(`{path}, line {line}: {what}`))

fn entry(line: string) -> Result[tuple[string, string], string]:
    let (start, rest) = line.split_once('=') ?? ('', '')
    let name = start.trim()
    if name.starts_with('export ') or name.starts_with('export\t'):
        name := name.slice(7).trim()
    if not is_name(name):
        return Err('expected NAME=value')
    let value = rest.trim()
    if value.starts_with(`'`):
        return Ok((name, try between_quotes(value.slice(1))))
    if value.starts_with('"'):
        return Ok((name, try with_escapes(value.slice(1))))
    return Ok((name, before_comment(rest)))

fn is_name(name: string) -> bool:
    for letter in name:
        if not (letter.is_letter() or letter.is_digit() or letter == c'_'):
            return false
    return name != '' and not (name.slice(0, 1) >= '0' and name.slice(0, 1) <= '9')

fn before_comment(text: string) -> string:
    let place: int64 = 0
    let after_space = false
    for letter in text:
        if letter == c'#' and after_space:
            return text.slice(0, place).trim()
        after_space := letter.is_space()
        place += 1
    return text.trim()

fn between_quotes(text: string) -> Result[string, string]:
    let found = text.split_once(`'`)
    return match found:
        None => Err(`the quote ' has no end`)
        (value, rest) => ended(value, rest)

fn with_escapes(text: string) -> Result[string, string]:
    let found: list[string] = []
    let place: int64 = 0
    let escaped = false
    for letter in text:
        place += 1
        if escaped:
            found.append(try unescaped(letter))
            escaped := false
        else if letter == c'"':
            return ended(''.join(found), text.slice(place))
        else if letter == c'\\':
            escaped := true
        else:
            found.append(string(letter))
    return Err('the quote " has no end')

fn unescaped(letter: char) -> Result[string, string]:
    return match letter:
        c'n' => Ok('\n')
        c't' => Ok('\t')
        c'"' => Ok('"')
        c'\\' => Ok('\\')
        _ => Err(`inside "..." the escapes are \\n, \\t, \\", and \\\\`)

fn ended(value: string, rest: string) -> Result[string, string]:
    return before_comment(rest) == '' ? Ok(value) : Err('expected nothing after the quotes but a comment')
