module std.formats.encoding

# Damaged input. `position` counts from 0: characters of a text, or bytes for `from_utf8`. It is the length of a text
# that is too short.
export record EncodingError:
    message: string
    position: int64

const LETTERS_AND_NUMBERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'

export pure fn from_hex(text: string) -> Result[list[byte], EncodingError]:
    return match hex_bytes(text):
        Ok(data) => Ok(data)
        Err(position) => Err(damaged('from_hex', 'a digit', text, position))

export pure fn base64(data: list[byte]) -> string:
    return base64_text(data, false)

export pure fn from_base64(text: string) -> Result[list[byte], EncodingError]:
    return match base64_bytes(text, false):
        Ok(data) => Ok(data)
        Err(position) => Err(damaged('from_base64', wanted(text, position, '+/'), text, position))

# With `-` and `_` in the place of `+` and `/`, and without `=`
export pure fn base64_url(data: list[byte]) -> string:
    return base64_text(data, true)

# Accepts a text with or without the `=` at the end.
export pure fn from_base64_url(text: string) -> Result[list[byte], EncodingError]:
    return match base64_bytes(text, true):
        Ok(data) => Ok(data)
        Err(position) => Err(damaged('from_base64_url', wanted(text, position, '-_'), text, position))

export pure fn from_utf8(data: list[byte]) -> Result[string, EncodingError]:
    return match utf8_text(data):
        Ok(text) => Ok(text)
        Err(position) => Err(not_utf8(position, data.get(position)))

pure fn not_utf8(position: int64, found: byte) -> EncodingError:
    let message = `from_utf8: expected a character at position {position} but got the byte 0x{hex([found])}`
    return EncodingError { message: message, position: position }

# What base64 has at the position, where the text has something else
pure fn wanted(text: string, position: int64, other_digits: string) -> string:
    if character(text, position - 1) == '=':
        return position % 4 == 0 ? 'the end' : `'='`
    let found = character(text, position)
    if found != '' and `{LETTERS_AND_NUMBERS}{other_digits}`.contains(found):
        return 'a last digit without extra bits'
    return position % 4 < 2 ? 'a digit' : `a digit or '='`

pure fn damaged(reader: string, expected: string, text: string, position: int64) -> EncodingError:
    let found = character(text, position)
    let shown = found == '' ? 'the end' : `'{found}'`
    if found == '\n' or found == '\r':
        shown := 'a new line'
    return EncodingError { message: `{reader}: expected {expected} at position {position} but got {shown}`, position: position }

# The character at the position, and '' outside of the text
pure fn character(text: string, position: int64) -> string:
    let at: int64 = 0
    for symbol in text:
        if at == position:
            return `{symbol}`
        at += 1
    return ''
