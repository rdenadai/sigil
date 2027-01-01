# The Python runner stores unsigned 64-bit choices as JSON numbers. Preserve
# their decimal spelling through parsing, then use the runtime's signed bit pattern.
import std.formats.json as json
import std.formats.encoding as encoding
from std.formats.json import Json
from compiler_diagnostics import json_string

# The test cases of a file share its saved failures. With several jobs, one of
# them at a time reads the file and writes it again.
export class FileLock:
    pub held: bool = false

export class FailureFile:
    pub path: string
    pub legacy: string
    pub name: string
    pub lock: FileLock

    fn new(path: string, legacy: string, name: string, lock: FileLock):
        self.path = path
        self.legacy = legacy
        self.name = name
        self.lock = lock

export record SavedProperty:
    seed: string
    cases: int64
    choices: list[int64]

export fn is_decimal(text: string, maximum: string) -> bool:
    if text == '' or text.len() > maximum.len() or text.len() == maximum.len() and text > maximum:
        return false
    if text.len() > 1 and text.starts_with('0'):
        return false
    for digit in text:
        if digit < c'0' or digit > c'9':
            return false
    return true

fn unsigned_text(word: int64) -> string:
    if word >= 0:
        return string(word)
    # Double the unsigned upper 63 bits without overflowing int64.
    let high = (word >> 1) & int64.highest()
    let low = (high % 10) * 2 + (word & 1)
    return `{(high // 10) * 2 + low // 10}{low % 10}`

fn choice_word(text: string) -> int64:
    let last = text.len() - 1
    if last == 0:
        return int64(text)
    let upper = int64(text.slice(0, last))
    let digit = int64(text.slice(last, last + 1))
    return ((upper * 5 + digit // 2) << 1) | (digit & 1)

fn quote_numbers(text: string) -> string:
    let parts: list[byte] = []
    let quoted = false
    let escaped = false
    let number = false
    for ch in encoding.utf8(text):
        let digit = not quoted and ch >= b'0' and ch <= b'9'
        if digit != number:
            parts.append(b'"')
            number := digit
        parts.append(ch)
        if escaped:
            escaped := false
        else if quoted and ch == b'\\':
            escaped := true
        else if ch == b'"':
            quoted := not quoted
    return encoding.from_utf8_lossy(parts)

fn entry(value: Json) -> Option[SavedProperty]:
    if value is not map[string, Json]:
        return None
    let absent: Json = None
    let seed = value.get('seed', absent)
    let count = value.get('case', absent)
    let data = value.get('choices', absent)
    if seed is not string or count is not string or data is not list[Json]:
        return None
    if not is_decimal(seed, '18446744073709551615') or not is_decimal(count, '9223372036854775807'):
        return None
    if int64(count) == 0 or data.len() >= 65536:
        return None
    let words: list[int64] = []
    for item in data:
        if item is not string or not is_decimal(item, '18446744073709551615'):
            return None
        words.append(choice_word(item))
    return SavedProperty { seed: seed, cases: int64(count), choices: words }

export fn parse_failures(text: string) -> map[string, SavedProperty]:
    let result: map[string, SavedProperty] = {}
    if text == '':
        return result
    let fields = match json.parse(quote_numbers(text)):
        Ok(parsed) => parsed
        Err(_) => {}
    for name, field in fields:
        let saved = entry(field)
        if saved is SavedProperty:
            result.set(name, saved)
    return result

export fn render_failures(saved: map[string, SavedProperty]) -> string:
    let entries: list[string] = []
    for name, value in saved:
        let words: list[string] = []
        for choice in value.choices:
            words.append(unsigned_text(choice))
        entries.append(''.join([json_string(name), ':{"seed":', value.seed, ',"case":', string(value.cases),
                                ',"choices":[', ','.join(words), ']}']))
    return ''.join(['{', ','.join(entries), '}\n'])
