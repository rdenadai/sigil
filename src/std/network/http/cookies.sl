module std.network.http.cookies

import std.formats.encoding as encoding
from std.network.http.wire import Headers, HttpError, HttpReason, failed, is_token, trimmed, without_start
from std.chrono.time import Duration

# When a browser sends a cookie with a request that another site started
export enum SameSite:
    Strict
    # Only when the user follows a link
    Lax
    # The None of browsers, which want `secure` with it
    Everywhere

# The cookies of a request. When a name comes twice, the first one has the longer path, so it wins.
export fn sent_cookies(headers: Headers) -> map[string, string]:
    let found: map[string, string] = {}
    for line in headers.get_all('cookie'):
        for pair in line.split(';'):
            let name = pair.split('=').get(0)
            if name != pair and not found.contains(plain(name)):
                found.set(plain(name), value_of(pair, name))
    return found

# The cookies that an answer sets, without what else it says about them
export fn new_cookies(headers: Headers) -> map[string, string]:
    let found: map[string, string] = {}
    for line in headers.get_all('set-cookie'):
        let pair = line.split(';').get(0)
        let name = pair.split('=').get(0)
        if name != pair:
            found.set(plain(name), value_of(pair, name))
    return found

fn plain(text: string) -> string:
    return trimmed(encoding.utf8(text), 0)

fn value_of(pair: string, name: string) -> string:
    return plain(without_start(pair, encoding.utf8(name).len() + 1))

# What is wrong with a cookie is an error, and not left out: it would add an option, or another cookie.
export fn cookie_line(name: string, value: string, path: string, max_age: Option[Duration], secure: bool, http_only: bool, same_site: SameSite) -> Result[string, HttpError]:
    if not is_token(name):
        return Err(failed(HttpReason.InvalidArgument, 'the name of a cookie is wrong'))
    if not has_only(value, '",;\\ '):
        return Err(failed(HttpReason.InvalidArgument, `the value of the cookie '{name}' has a character that a cookie cannot have`))
    if not path.starts_with('/') or not has_only(path, ';'):
        return Err(failed(HttpReason.InvalidArgument, `the path of the cookie '{name}' is wrong`))
    if same_site == SameSite.Everywhere and not secure:
        return Err(failed(HttpReason.InvalidArgument, `browsers refuse the cookie '{name}': SameSite.Everywhere needs secure`))
    let words = [`{name}={value}`, `Path={path}`]
    if max_age is Duration:
        words.append(`Max-Age={int64(max_age.seconds())}`)
    if secure:
        words.append('Secure')
    if http_only:
        words.append('HttpOnly')
    words.append(match same_site:
        SameSite.Strict => 'SameSite=Strict'
        SameSite.Lax => 'SameSite=Lax'
        SameSite.Everywhere => 'SameSite=None')
    return Ok('; '.join(words))

# Printable ASCII without those in `others`
fn has_only(text: string, others: string) -> bool:
    let refused = encoding.utf8(others)
    for letter in encoding.utf8(text):
        if int32(letter) < 32 or int32(letter) > 126 or refused.contains(letter):
            return false
    return true
