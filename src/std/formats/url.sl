module std.formats.url

import std.formats.encoding as encoding
from std.data.collections import MultiMap

# `position` counts characters from 0.
export record UrlError:
    message: string
    position: int64

const HEX_DIGITS: list[byte] = [
    b'0', b'1', b'2', b'3', b'4', b'5', b'6', b'7', b'8', b'9', b'A', b'B', b'C', b'D', b'E', b'F'
]
const PORTS: map[string, int32] = {'http': 80, 'https': 443, 'ws': 80, 'wss': 443, 'ftp': 21}

# What each place takes besides letters, digits, and `-._~`
const IN_HOST = '!$&\'()*+,;='
const IN_USER = '!$&\'()*+,;=:'
const IN_PATH = '!$&\'()*+,;=:@/'
const IN_FRAGMENT = '!$&\'()*+,;=:@/?'

export class Url:
    pub scheme: string = ''
    pub user: string = ''
    pub password: string = ''
    pub host: string = ''
    # 0 when neither the text nor the scheme has one
    pub port: int32 = 0
    # As in the text: `a%2Fb` is one part, and `a/b` are two.
    pub path: string = ''
    pub query: MultiMap[string, string] = MultiMap[string, string]()
    pub fragment: string = ''

    pub fn to_string(self) -> string:
        # One template writes the whole URL, and '' stands for what it does not have.
        let scheme = escaped(self.scheme, '+')
        let colon = self.scheme == '' ? '' : ':'
        # Without its own slashes, a path that starts with two would give the URL a host.
        let has_slashes = self.host != '' or self.scheme == 'file' or self.path.starts_with('//')
        let slashes = has_slashes ? '//' : ''
        let user = ''
        let at = ''
        let open = ''
        let host = ''
        let close = ''
        let port_colon = ''
        let port = ''
        if self.host != '':
            # URLs end up in logs, so the text does not have the password.
            if self.password != '':
                user := encode(self.user)
                at := ':***@'
            else if self.user != '':
                user := encode(self.user)
                at := '@'
            if is_ipv6(self.host):
                open := '['
                host := self.host
                close := ']'
            else:
                host := escaped(self.host, IN_HOST)
            if self.port != 0 and self.port != PORTS.get(self.scheme, 0):
                port_colon := ':'
                port := string(self.port)
        let slash = has_slashes and self.path != '' and not self.path.starts_with('/') ? '/' : ''
        let path = escaped(self.path, IN_PATH, escapes=true)
        let mark = ''
        let pairs_text = ''
        if self.query.len() > 0:
            mark := '?'
            pairs_text := query(self.query)
        let hash = self.fragment == '' ? '' : '#'
        let fragment = escaped(self.fragment, IN_FRAGMENT)
        return `{scheme}{colon}{slashes}{user}{at}{open}{host}{close}{port_colon}{port}{slash}{path}{mark}{pairs_text}{hash}{fragment}`

    pub fn parts(self) -> list[string]:
        let found: list[string] = []
        for part in self.path.split('/'):
            if part != '':
                let data = encoding.utf8(part)
                found.append(encoding.from_utf8_lossy(plain_bytes(data, 0, data.len(), false)))
        return found

    # RFC 3986, 5.2.2
    pub fn join(self, reference: string) -> Result[Url, UrlError]:
        let link = Text(reference)
        if link.scheme != '' or link.host_start >= 0:
            let other = try link.url(link.scheme == '' ? self.scheme : link.scheme)
            other.path := without_dots(other.path)
            return Ok(other)
        let found = Url()
        found.scheme := self.scheme
        found.user := self.user
        found.password := self.password
        found.host := self.host
        found.port := self.port
        # A new Url has an empty query already.
        if link.query_start >= 0:
            found.query := try link.query()
        found.fragment := try link.fragment()
        let path = try link.path()
        if path == '':
            found.path := self.path
            if link.query_start < 0:
                found.query := self.query.clone()
        else if path.starts_with('/'):
            found.path := without_dots(path)
        else if self.path == '' and self.host != '':
            found.path := without_dots(`/{path}`)
        else:
            let around = self.path.split('/')
            around.set(around.len() - 1, path)
            found.path := without_dots('/'.join(around))
        return Ok(found)

# A URL or a link, and where its parts start: -1 for one that is missing. Each part ends where the next one starts.
class Text:
    data: list[byte] = []
    scheme: string = ''
    host_start: int64 = -1
    path_start: int64 = 0
    path_end: int64 = 0
    query_start: int64 = -1
    query_end: int64 = 0
    fragment_start: int64 = -1

    fn new(text: string):
        let data = encoding.utf8(text)
        self.data := data
        let start: int64 = 0
        let colon = scheme_end(data)
        if colon > 0:
            self.scheme := lower(data, 0, colon)
            start := colon + 1
        self.fragment_start := after(data, start, data.len(), b'#')
        self.query_end := self.fragment_start < 0 ? data.len() : self.fragment_start - 1
        self.query_start := after(data, start, self.query_end, b'?')
        self.path_end := self.query_start < 0 ? self.query_end : self.query_start - 1
        if start + 1 < self.path_end and data.get(start) == b'/' and data.get(start + 1) == b'/':
            self.host_start := start + 2
            let slash = after(data, start + 2, self.path_end, b'/')
            start := slash < 0 ? self.path_end : slash - 1
        self.path_start := start

    fn url(self, scheme: string) -> Result[Url, UrlError]:
        let found = Url()
        found.scheme := scheme
        found.port := PORTS.get(scheme, 0)
        if self.host_start >= 0:
            try self.read_host(found)
        if found.host == '' and (scheme in PORTS or found.user != '' or found.password != ''):
            return Err(problem(self.data, self.host_start < 0 ? self.path_start : self.host_start, 'expected a host'))
        found.path := try self.path()
        # A new Url has an empty query already.
        if self.query_start >= 0:
            found.query := try self.query()
        found.fragment := try self.fragment()
        return Ok(found)

    fn read_host(self, found: Url) -> Result[None, UrlError]:
        let data = self.data
        let start = self.host_start
        let end = self.path_start
        # The last `@` ends the user name, and one before it is an error there: no two readers see different hosts.
        for at in self.host_start..end:
            if data.get(at) == b'@':
                start := at + 1
        if start > self.host_start:
            let user_end = start - 1
            try check(data, self.host_start, user_end, IN_USER)
            let password = after(data, self.host_start, user_end, b':')
            if password >= 0:
                found.password := try decoded(data, password, user_end)
                user_end := password - 1
            found.user := try decoded(data, self.host_start, user_end)
        let host_end = end
        if start < end and data.get(start) == b'[':
            let bracket = after(data, start, end, b']')
            let address = bracket < 0 ? '' : lower(data, start + 1, bracket - 1)
            if not is_ipv6(address):
                return Err(problem(data, start, 'expected an IPv6 address in brackets'))
            host_end := bracket
            found.host := address
            if host_end < end and data.get(host_end) != b':':
                return Err(problem(data, host_end, `expected ':' or '/' after the address`))
        else:
            let port = after(data, start, end, b':')
            if port >= 0:
                host_end := port - 1
            for at in start..host_end:
                if data.get(at) == b'%' or int32(data.get(at)) >= 0x80:
                    return Err(problem(data, at, `expected a host in ASCII, as 'xn--...'`))
            try check(data, start, host_end, IN_HOST)
            found.host := lower(data, start, host_end)
        if host_end + 1 < end:
            found.port := try self.port(host_end + 1, end)
        return Ok(None)

    fn port(self, start: int64, end: int64) -> Result[int32, UrlError]:
        let number: int32 = 0
        for at in start..end:
            let digit = self.data.get(at)
            if digit < b'0' or digit > b'9' or number > 65535:
                number := 0
                break
            number := number * 10 + int32(digit - b'0')
        if number < 1 or number > 65535:
            return Err(problem(self.data, start, 'expected a port from 1 to 65535'))
        return Ok(number)

    fn path(self) -> Result[string, UrlError]:
        try check(self.data, self.path_start, self.path_end, IN_PATH)
        return Ok(text_of(self.data, self.path_start, self.path_end))

    fn query(self) -> Result[MultiMap[string, string], UrlError]:
        try check(self.data, self.query_start, self.query_end, IN_FRAGMENT)
        return pairs(self.data, self.query_start, self.query_end)

    fn fragment(self) -> Result[string, UrlError]:
        if self.fragment_start < 0:
            return Ok('')
        try check(self.data, self.fragment_start, self.data.len(), IN_FRAGMENT)
        return decoded(self.data, self.fragment_start, self.data.len())

export fn parse(text: string) -> Result[Url, UrlError]:
    let whole = Text(text)
    if whole.scheme == '':
        return Err(problem(whole.data, 0, `expected a scheme, as 'https:'`))
    return whole.url(whole.scheme)

# The text as one part of a path or a query
export pure fn encode(text: string) -> string:
    return escaped(text, '')

export pure fn decode(text: string) -> Result[string, UrlError]:
    if not text.contains('%'):
        return Ok(text)
    let data = encoding.utf8(text)
    return decoded(data, 0, data.len())

# What stands behind the `?` of a URL, or in the body of a form
export fn parse_query(text: string) -> Result[MultiMap[string, string], UrlError]:
    let data = encoding.utf8(text)
    return pairs(data, 0, data.len())

export fn query(values: Union[MultiMap[string, string], map[string, string]]) -> string:
    let pieces: list[string] = []
    if values is map[string, string]:
        for name, value in values:
            add_pair(pieces, name, value)
    else:
        for pair in values.to_list():
            add_pair(pieces, pair.key, pair.value)
    return ''.join(pieces)

fn add_pair(pieces: list[string], name: string, value: string) -> None:
    if pieces.len() > 0:
        pieces.append('&')
    pieces.append(encode(name))
    pieces.append('=')
    pieces.append(encode(value))

fn pairs(data: list[byte], start: int64, end: int64) -> Result[MultiMap[string, string], UrlError]:
    let found = MultiMap[string, string]()
    let at = start
    loop at < end:
        let next = after(data, at, end, b'&')
        let pair_end = next < 0 ? end : next - 1
        if pair_end > at:
            let value = after(data, at, pair_end, b'=')
            let name = try decoded(data, at, value < 0 ? pair_end : value - 1, form=true)
            found.add(name, value < 0 ? '' : try decoded(data, value, pair_end, form=true))
        at := pair_end + 1
    return Ok(found)

pure fn problem(data: list[byte], at: int64, message: string) -> UrlError:
    let position: int64 = 0
    for place in 0..at:
        # Only the first byte of a character counts.
        if data.get(place) & 0xc0 != 0x80:
            position += 1
    return UrlError { message: `{message} at position {position}`, position: position }

# Each character has to be one that stands for itself in this place, or `%` and two digits.
pure fn check(data: list[byte], start: int64, end: int64, allowed: string) -> Result[None, UrlError]:
    for at in start..end:
        let letter = data.get(at)
        if letter == b'%':
            if not is_escape(data, at, end):
                return Err(no_escape(data, at))
        else if not is_unreserved(letter) and not has(allowed, letter):
            let next = at + 1
            loop next < end and data.get(next) & 0xc0 == 0x80:
                next += 1
            let found = text_of(data, at, next)
            let shown = letter == b' ' ? 'a space' : letter < b' ' ? 'a control character' : `'{found}'`
            return Err(problem(data, at, `expected {encode(found)} in the place of {shown}`))
    return Ok(None)

pure fn no_escape(data: list[byte], at: int64) -> UrlError:
    return problem(data, at, 'expected two hexadecimal digits after the %')

pure fn is_escape(data: list[byte], at: int64, end: int64) -> bool:
    return at + 2 < end and hexadecimal(data.get(at + 1)) >= 0 and hexadecimal(data.get(at + 2)) >= 0

pure fn hexadecimal(digit: byte) -> int32:
    if digit >= b'0' and digit <= b'9':
        return int32(digit - b'0')
    let letter = byte(digit | 0x20)
    return letter >= b'a' and letter <= b'f' ? int32(letter - b'a') + 10 : -1

pure fn is_letter(letter: byte) -> bool:
    let small = byte(letter | 0x20)
    return small >= b'a' and small <= b'z'

pure fn is_letter_or_digit(letter: byte) -> bool:
    return is_letter(letter) or letter >= b'0' and letter <= b'9'

pure fn is_unreserved(letter: byte) -> bool:
    return is_letter_or_digit(letter) or letter == b'-' or letter == b'.' or letter == b'_' or letter == b'~'

# Where the colon behind the scheme is, or -1
pure fn scheme_end(data: list[byte]) -> int64:
    for at in 0..data.len():
        let letter = data.get(at)
        if letter == b':':
            return at > 0 ? at : -1
        let later = at > 0 and (is_letter_or_digit(letter) or letter == b'+' or letter == b'-' or letter == b'.')
        if not is_letter(letter) and not later:
            return -1
    return -1

# Whether an ASCII text has this byte. It makes no list of the bytes of the text.
pure fn has(text: string, wanted: byte) -> bool:
    for symbol in text:
        if int32(symbol) == int32(wanted):
            return true
    return false

# Whether `escaped` gives the text back as it is
pure fn stays(text: string, allowed: string, escapes: bool) -> bool:
    let digits_due = 0
    for symbol in text:
        let code = int32(symbol)
        if code >= 0x80:
            return false
        let letter = byte(code)
        if digits_due > 0:
            if hexadecimal(letter) < 0:
                return false
            digits_due -= 1
        else if escapes and letter == b'%':
            digits_due := 2
        else if not is_unreserved(letter) and not has(allowed, letter):
            return false
    return digits_due == 0

# With `escapes`, the text has some already, and they stay.
pure fn escaped(text: string, allowed: string, escapes: bool = false) -> string:
    # Most texts have nothing to escape.
    if stays(text, allowed, escapes):
        return text
    let data = encoding.utf8(text)
    let written: list[byte] = []
    for at in 0..data.len():
        let letter = data.get(at)
        let is_kept = is_unreserved(letter) or has(allowed, letter)
        if is_kept or escapes and letter == b'%' and is_escape(data, at, data.len()):
            written.append(letter)
        else:
            written.append(b'%')
            written.append(HEX_DIGITS.get(int64(letter >> 4)))
            written.append(HEX_DIGITS.get(int64(letter & 0x0f)))
    return encoding.from_utf8_lossy(written)

# In a form, `+` is a space.
pure fn plain_bytes(data: list[byte], start: int64, end: int64, form: bool) -> list[byte]:
    let found: list[byte] = []
    let at = start
    loop at < end:
        let letter = data.get(at)
        if letter == b'%' and is_escape(data, at, end):
            found.append(byte(hexadecimal(data.get(at + 1)) * 16 + hexadecimal(data.get(at + 2))))
            at += 3
        else:
            found.append(form and letter == b'+' ? b' ' : letter)
            at += 1
    return found

pure fn decoded(data: list[byte], start: int64, end: int64, form: bool = false) -> Result[string, UrlError]:
    for at in start..end:
        if data.get(at) == b'%' and not is_escape(data, at, end):
            return Err(no_escape(data, at))
    return match encoding.from_utf8(plain_bytes(data, start, end, form)):
        Ok(text) => Ok(text)
        Err(error) => Err(problem(data, source_of(data, start, error.position), 'expected bytes that are UTF-8'))

# The place that this byte of the plain text comes from
pure fn source_of(data: list[byte], start: int64, count: int64) -> int64:
    let at = start
    for _ in 0..count:
        at += data.get(at) == b'%' ? int64(3) : 1
    return at

pure fn text_of(data: list[byte], start: int64, end: int64) -> string:
    if start >= end:
        return ''
    let found: list[byte] = []
    for at in start..end:
        found.append(data.get(at))
    return encoding.from_utf8_lossy(found)

pure fn lower(data: list[byte], start: int64, end: int64) -> string:
    let found: list[byte] = []
    for at in start..end:
        let letter = data.get(at)
        found.append(letter >= b'A' and letter <= b'Z' ? byte(letter | 0x20) : letter)
    return encoding.from_utf8_lossy(found)

# The place behind the first `wanted`, or -1
pure fn after(data: list[byte], start: int64, end: int64, wanted: byte) -> int64:
    for at in start..end:
        if data.get(at) == wanted:
            return at + 1
    return -1

# RFC 3986, 5.2.4
pure fn without_dots(path: string) -> string:
    if not path.contains('.'):
        return path
    let kept: list[string] = []
    let last = ''
    for part in path.split('/'):
        last := part
        if part == '..':
            # The empty part in front of the first slash stays.
            if kept.len() > 1 or kept.len() == 1 and kept.get(0) != '':
                kept.pop()
        else if part != '.':
            kept.append(part)
    if last == '.' or last == '..':
        kept.append('')
    return '/'.join(kept)

pure fn is_ipv4(text: string) -> bool:
    let parts = text.split('.')
    for part in parts:
        if part == '' or part.len() > 3 or part.len() > 1 and part.starts_with('0'):
            return false
        let number: int32 = 0
        for digit in encoding.utf8(part):
            if digit < b'0' or digit > b'9':
                return false
            number := number * 10 + int32(digit - b'0')
        if number > 255:
            return false
    return parts.len() == 4

pure fn is_ipv6(text: string) -> bool:
    if not text.contains(':'):
        return false
    let halves = text.split('::')
    let count: int32 = 0
    for index in 0..halves.len():
        let half = halves.get(index)
        if half == '':
            continue
        let groups = half.split(':')
        for place in 0..groups.len():
            let group = groups.get(place)
            # The last two groups can be an IPv4 address.
            if index == halves.len() - 1 and place == groups.len() - 1 and is_ipv4(group):
                count += 2
                continue
            if group == '' or group.len() > 4:
                return false
            for digit in encoding.utf8(group):
                if hexadecimal(digit) < 0:
                    return false
            count += 1
    return halves.len() == 2 and count < 8 or halves.len() == 1 and count == 8
