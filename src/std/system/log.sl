module std.system.log

import std.formats.encoding as encoding
import std.formats.json as json
from std.formats.json import Json

export enum Level:
    Debug
    Info
    Warn
    Error

export enum Format:
    Text
    Json

# For the whole program, its workers too. LOG_LEVEL and LOG_FORMAT of the environment win. '' is the standard error
# output.
export fn setup(level: Level = Level.Info, format: Format = Format.Text, file: string = '') -> None:
    start(number(level), format == Format.Json ? 1 : 0, file)

# Whether a line of this level is written. For fields that take long to compute.
export fn enabled(level: Level) -> bool:
    return number(level) >= lowest_level()

export fn debug(message: string, fields: map[string, Json] = {}) -> None:
    log(Level.Debug, message, {}, fields)

export fn info(message: string, fields: map[string, Json] = {}) -> None:
    log(Level.Info, message, {}, fields)

export fn warn(message: string, fields: map[string, Json] = {}) -> None:
    log(Level.Warn, message, {}, fields)

export fn error(message: string, fields: map[string, Json] = {}) -> None:
    log(Level.Error, message, {}, fields)

export fn with_fields(fields: map[string, Json]) -> Logger:
    return Logger(joined(fields, {}))

# Adds its fields to every line.
export class Logger:
    fields: map[string, Json]

    fn new(fields: map[string, Json]):
        self.fields = fields

    pub fn debug(self, message: string, fields: map[string, Json] = {}) -> None:
        log(Level.Debug, message, self.fields, fields)

    pub fn info(self, message: string, fields: map[string, Json] = {}) -> None:
        log(Level.Info, message, self.fields, fields)

    pub fn warn(self, message: string, fields: map[string, Json] = {}) -> None:
        log(Level.Warn, message, self.fields, fields)

    pub fn error(self, message: string, fields: map[string, Json] = {}) -> None:
        log(Level.Error, message, self.fields, fields)

pure fn number(level: Level) -> int32:
    return match level:
        Level.Debug => 0
        Level.Info => 1
        Level.Warn => 2
        Level.Error => 3

fn log(level: Level, message: string, own: map[string, Json], given: map[string, Json]) -> None:
    if enabled(level):
        let fields = joined(own, given)
        write(format_number() == 1 ? as_json(level, message, fields) : as_text(level, message, fields))

# A field of `second` replaces the one of `first` with the same name.
fn joined(first: map[string, Json], second: map[string, Json]) -> map[string, Json]:
    let all_of: map[string, Json] = {}
    for fields in [first, second]:
        let names = fields.keys()
        let values = fields.values()
        for index in 0..names.len():
            all_of.set(names.get(index), values.get(index))
    return all_of

fn as_text(level: Level, message: string, fields: map[string, Json]) -> string:
    let name = match level:
        Level.Debug => 'DEBUG'
        Level.Info => 'INFO '
        Level.Warn => 'WARN '
        Level.Error => 'ERROR'
    let parts = [now(), name, visible(message)]
    let names = fields.keys()
    let values = fields.values()
    for index in 0..names.len():
        let shown = match values.get(index):
            text: string => word(text)
            value => written(value)
        parts.append(`{word(names.get(index))}={shown}`)
    return `{' '.join(parts)}\n`

# The names of the first three are taken, so a field with such a name gets a `_`.
fn as_json(level: Level, message: string, fields: map[string, Json]) -> string:
    let name = match level:
        Level.Debug => 'debug'
        Level.Info => 'info'
        Level.Warn => 'warn'
        Level.Error => 'error'
    let parts = [`"time":"{now()}"`, `"level":"{name}"`, `"message":{written(message)}`]
    let names = fields.keys()
    let values = fields.values()
    for index in 0..names.len():
        let field = names.get(index)
        let shown = field in ['time', 'level', 'message'] ? `{field}_` : field
        parts.append(`{written(shown)}:{written(values.get(index))}`)
    return `\{{','.join(parts)}\}\n`

# A value as JSON
fn written(value: Json) -> string:
    return match json.dump(value):
        Ok(text) => visible(text)
        Err(_) => written(string(value))  # JSON has no form for some numbers, such as the infinite one.

# A text in quotes, where a reader could not tell where it ends
fn word(text: string) -> string:
    if text == '':
        return '""'
    for symbol in text:
        if is_control(symbol) or string(symbol) in [' ', '"', '=']:
            return written(text)
    return text

pure fn is_control(symbol: char) -> bool:
    let code = int32(symbol)
    return code < 32 or 127 <= code < 160

# Line ends and codes for a terminal in the form that JSON has for them, so that no text can look like another line
pure fn visible(text: string) -> string:
    let is_plain = true
    for symbol in text:
        if is_control(symbol):
            is_plain := false
            break
    if is_plain:
        return text
    let parts: list[string] = []
    for symbol in text:
        parts.append(is_control(symbol) ? escaped(symbol) : string(symbol))
    return ''.join(parts)

pure fn escaped(symbol: char) -> string:
    return match string(symbol):
        '\n' => '\\n'
        '\r' => '\\r'
        '\t' => '\\t'
        _ => `\\u00{encoding.hex([byte(int32(symbol))]).upper()}`
