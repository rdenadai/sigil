module std.network.http.forms

import std.formats.encoding as encoding
import std.numbers.random as random
from std.data.collections import MultiMap
from std.network.http.kinds import kind_of
from std.network.http.wire import Fields, Headers, HttpError, HttpReason, add_header, append_all, bytes_between, failed
from std.network.http.wire import head_bytes
from std.network.http.wire import is_blank, is_token, line_at, lower, next_line, trimmed

# Forms with files: multipart/form-data

# The headers of one part
const MAX_HEAD: int64 = 8192
const MAX_BOUNDARY: int64 = 70

# A file in a form
export class Upload:
    # The last part of the name that the other side gave, and never a path. It can be empty.
    pub name: string
    # The content-type that the other side gave. It can be a lie.
    pub kind: string
    pub data: list[byte]

    fn new(name: string, data: list[byte], kind: string = ''):
        self.name = last_part(name)
        self.kind = kind == '' ? kind_of(name) : kind
        self.data = data

export class FormData:
    pub fields: MultiMap[string, string] = MultiMap()
    pub files: MultiMap[string, Upload] = MultiMap()

    fn new(fields: Fields = {}, files: Union[MultiMap[string, Upload], map[string, Upload]] = {}):
        add_to(self.fields, fields)
        add_to(self.files, files)

fn add_to[T](target: MultiMap[string, T], values: Union[MultiMap[string, T], map[string, T]]) -> None:
    if values is map[string, T]:
        for name in values.keys():
            let value = values.get(name)
            if value is T:
                target.add(name, value)
    else:
        for pair in values.to_list():
            target.add(pair.key, pair.value)

fn last_part(path: string) -> string:
    let parts = path.replace('\\', '/').split('/')
    let name = parts.get(parts.len() - 1)
    return name == '.' or name == '..' ? '' : name

fn wrong(message: string) -> HttpError:
    return failed(HttpReason.InvalidBody, message)

# A value with parameters, such as `form-data; name="a"; filename="b.txt"`
class Described:
    pub kind: string
    pub values: map[string, string] = {}

    fn new(kind: string):
        self.kind = kind

fn place_of(data: list[byte], start: int64, wanted: byte) -> int64:
    let at = start
    loop at < data.len() and data.get(at) != wanted:
        at += 1
    return at

fn after_blanks(data: list[byte], start: int64) -> int64:
    let at = start
    loop at < data.len() and is_blank(data.get(at)):
        at += 1
    return at

# None for a text that is not such a value, or that has a name twice
fn described(text: string) -> Option[Described]:
    let data = encoding.utf8(text)
    let at = place_of(data, 0, b';')
    let found = Described(lower(trimmed(bytes_between(data, 0, at), 0)))
    loop at < data.len():
        at := after_blanks(data, at + 1)
        let equals = place_of(data, at, b'=')
        let name = lower(encoding.from_utf8_lossy(bytes_between(data, at, equals)))
        if not is_token(name) or found.values.contains(name):
            return None
        let value: list[byte] = []
        at := equals + 1
        if at < data.len() and data.get(at) == b'"':
            at += 1
            loop at < data.len() and data.get(at) != b'"':
                # Browsers send a single backslash as it is.
                if data.get(at) == b'\\' and at + 1 < data.len() and (data.get(at + 1) == b'"' or data.get(at + 1) == b'\\'):
                    at += 1
                value.append(data.get(at))
                at += 1
            if at >= data.len():
                return None
            at += 1
        else:
            loop at < data.len() and data.get(at) != b';' and not is_blank(data.get(at)):
                value.append(data.get(at))
                at += 1
            if not is_token(encoding.from_utf8_lossy(value)):
                return None
        at := after_blanks(data, at)
        if at < data.len() and data.get(at) != b';':
            return None
        found.values.set(name, encoding.from_utf8_lossy(value))
    return found

fn has_at(data: list[byte], start: int64, wanted: list[byte]) -> bool:
    if start + wanted.len() > data.len():
        return false
    for at in 0..wanted.len():
        if data.get(start + at) != wanted.get(at):
            return false
    return true

export fn is_kind(content_type: string, kind: string) -> bool:
    let found = described(content_type)
    return found is Described ? found.kind == kind : false

# Reads the parts of a body. What two programs could read in two ways is an error.
export fn read_form(data: list[byte], content_type: string, max_parts: int64, max_part: int64) -> Result[FormData, HttpError]:
    let kind = described(content_type)
    let boundary = kind is Described ? kind.values.get('boundary', '') : ''
    if boundary == '' or encoding.utf8(boundary).len() > MAX_BOUNDARY or boundary.ends_with(' '):
        return Err(wrong('the form has no boundary'))
    let mark = encoding.utf8(`--{boundary}`)
    if not has_at(data, 0, mark):
        return Err(wrong('the form does not start with its boundary'))
    let found = FormData()
    let count: int64 = 0
    let at = mark.len()
    loop:
        if has_at(data, at, encoding.utf8('--')):
            if at + 2 != data.len() and not (at + 4 == data.len() and has_at(data, at + 2, encoding.utf8('\r\n'))):
                return Err(wrong('the form has bytes after its end'))
            return Ok(found)
        if not has_at(data, at, encoding.utf8('\r\n')):
            return Err(wrong('a boundary of the form is wrong'))
        count += 1
        if count > max_parts:
            return Err(failed(HttpReason.TooLarge, `the form has more than {max_parts} parts`))
        let headers = Headers()
        at := try read_part_head(data, at + 2, mark, headers)
        let end = try end_of_part(data, at, mark)
        if end - at > max_part:
            return Err(failed(HttpReason.TooLarge, `a part of the form is longer than {max_part} bytes`))
        try add_part(found, headers, bytes_between(data, at, end))
        at := end + 2 + mark.len()

# Where the content of the part starts
fn read_part_head(data: list[byte], start: int64, mark: list[byte], headers: Headers) -> Result[int64, HttpError]:
    let at = start
    loop:
        let end = next_line(data, at)
        if end < 0 or has_at(data, at, mark):
            return Err(wrong('the form ends in the middle'))
        if end - start > MAX_HEAD:
            return Err(failed(HttpReason.TooLarge, `the headers of a part are longer than {MAX_HEAD} bytes`))
        let line = try in_form(line_at(data, at, end))
        at := end + 1
        if line == '':
            return Ok(at)
        try in_form(add_header(headers, line))

# What is wrong in a part is wrong in the body, and not in the message of HTTP around it.
fn in_form[T](found: Result[T, HttpError]) -> Result[T, HttpError]:
    return match found:
        Ok(value) => Ok(value)
        Err(error) => Err(wrong(error.message))

# The place of the line end in front of the next boundary
fn end_of_part(data: list[byte], start: int64, mark: list[byte]) -> Result[int64, HttpError]:
    let at = start
    let is_boundary = has_at(data, at, mark)
    loop not is_boundary:
        let end = next_line(data, at)
        if end < 0:
            return Err(wrong('the form ends in the middle'))
        at := end + 1
        is_boundary := has_at(data, at, mark)
    # Some programs take a boundary behind any line end, and others do not.
    if at < start + 2 or data.get(at - 2) != b'\r':
        return Err(wrong('a boundary of the form is wrong'))
    return Ok(at - 2)

fn add_part(form: FormData, headers: Headers, data: list[byte]) -> Result[None, HttpError]:
    let given = headers.get_all('content-disposition')
    let part = (given.len() == 1 ? described(given.get(0)) : None) ?? Described('')
    let values = part.values
    let name = values.get('name', '')
    # `filename*` is not for forms. A program that knows it sees another name than one that does not.
    if part.kind != 'form-data' or name == '' or values.contains('filename*') or values.contains('name*'):
        return Err(wrong('a part of the form has no name'))
    let coding = lower(headers.get('content-transfer-encoding', 'binary'))
    if not ['binary', '8bit', '7bit'].contains(coding):
        return Err(wrong('a part of the form has a content-transfer-encoding'))
    let file_name = values.get('filename')
    if file_name is string:
        # A browser sends this for a field without a file.
        if file_name != '' or data.len() > 0:
            form.files.add(name, Upload(file_name, data, headers.get('content-type', '')))
        return Ok(None)
    return match encoding.from_utf8(data):
        Ok(text) => Ok(form.fields.add(name, text))
        Err(error) => Err(wrong(`{name}: {error.message}`))

# Nobody can guess it, so it cannot be in a file.
export fn new_boundary() -> Result[string, HttpError]:
    return match random.secure_bytes(16):
        Ok(secret) => Ok(`sigil-{encoding.hex(secret)}`)
        Err(error) => Err(failed(HttpReason.InvalidArgument, error.message))

export fn write_form(form: FormData, boundary: string) -> Result[list[byte], HttpError]:
    let found: list[byte] = []
    for field in form.fields.to_list():
        try add_head(found, boundary, field.key, None)
        append_all(found, encoding.utf8(`{field.value}\r\n`))
    for file in form.files.to_list():
        try add_head(found, boundary, file.key, file.value)
        append_all(found, file.value.data)
        append_all(found, encoding.utf8('\r\n'))
    append_all(found, encoding.utf8(`--{boundary}--\r\n`))
    return Ok(found)

fn add_head(target: list[byte], boundary: string, name: string, file: Option[Upload]) -> Result[None, HttpError]:
    let headers = Headers()
    let about = `form-data; name="{quoted(name)}"`
    if file is Upload:
        headers.set('content-disposition', `{about}; filename="{quoted(file.name)}"`)
        headers.set('content-type', file.kind)
    else:
        headers.set('content-disposition', about)
    append_all(target, try head_bytes(`--{boundary}`, headers))
    return Ok(None)

fn quoted(text: string) -> string:
    return text.replace('\\', '\\\\').replace('"', '\\"')
