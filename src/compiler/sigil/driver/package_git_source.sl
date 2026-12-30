import std.files.path as path
import std.formats.encoding as encoding

export record GitRequest:
    name: string
    source: string
    checksum: string
    ranges: list[string] = []
    repository: string = ''
    version: string = ''
    index_url: string = ''
    manifest: string = 'sigil.lock'
    line: int64 = 0

export record GitUrlProblem:
    message: string
    code: string = 'E0343'

export fn is_local_git(url: string) -> bool:
    return path.is_absolute(url) or url.lower().starts_with('file:')

export fn git_control(text: string) -> bool:
    for letter in text:
        let point = int32(letter)
        if point < 32 or letter == c' ' or (point > 127 and `{letter}`.trim() == ''):
            return true
    return false

fn invalid_url(url: string) -> GitUrlProblem:
    return GitUrlProblem { message: `invalid git URL '{url}'` }

# Validate package source identifiers before showing them in diagnostics or matching a lock.
export fn git_url_problem(url: string) -> Option[GitUrlProblem]:
    let delimiter = url.find('://')
    let scheme = delimiter is int64 ? url.slice(0, delimiter).lower() : ''
    let rest = delimiter is int64 ? url.slice(delimiter + 3, url.len()) : url
    let authority = rest.split('/').get(0)
    let at = authority.find_last('@')
    let user = ''
    let host = authority
    let shown = url
    if at is int64:
        user := authority.slice(0, at)
        host := authority.slice(at + 1, authority.len())
        let redacted = `***@{rest.slice(at + 1, rest.len())}`
        shown := delimiter is int64 ? `{url.slice(0, delimiter + 3)}{redacted}` : redacted
        if user.contains(':') or scheme in ['https', 'http']:
            return GitUrlProblem { message: 'a git URL must not hold credentials; let git authenticate', code: 'E0345' }
    if url.contains('?') or url.contains('#'):
        return GitUrlProblem { message: 'a git URL must not have a query or fragment, which can hold tokens', code: 'E0345' }
    if url == '' or url.starts_with('-') or git_control(url) or url.contains('::'):
        return invalid_url(shown)
    if delimiter is int64:
        if scheme in ['http', 'git']:
            return GitUrlProblem { message: `git URL '{shown}' is not encrypted; use https:// or ssh://`, code: 'E0345' }
        if scheme not in ['https', 'ssh', 'file']:
            return GitUrlProblem { message: `unsupported git URL scheme '{scheme}'` }
        if host.starts_with('-') or user.starts_with('-') or (host == '' and scheme != 'file'):
            return invalid_url(shown)
        if host.contains('[') or host.contains(']'):
            let close_at = host.find(']')
            if not host.starts_with('[') or close_at is not int64 or not host.slice(1, close_at).contains(':'):
                return invalid_url(shown)
        return None
    if path.is_absolute(url):
        return None
    if at is int64 and user != '':
        let colon = rest.find(':')
        if colon is int64 and colon > at + 1:
            let tail = rest.slice(colon + 1, rest.len())
            if tail != '' and not tail.starts_with('-') and not host.starts_with('-'):
                return None
    return GitUrlProblem { message: `git dependency '{shown}' must be a URL or an absolute path` }

export fn quoted_folder(text: string) -> string:
    let items: list[string] = []
    for octet in encoding.utf8(text):
        if ((b'a' <= octet and octet <= b'z') or (b'A' <= octet and octet <= b'Z') or
            (b'0' <= octet and octet <= b'9') or octet in [b'-', b'.', b'_', b'~', b'/']):
            items.append(encoding.from_utf8_lossy([octet]))
        else:
            items.append(`%{encoding.hex([octet]).upper()}`)
    return ''.join(items)

export fn git_source(url: string, folder: string, reference: string) -> string:
    let base = `git+{url}`
    if folder != '':
        base := `{base}?folder={quoted_folder(folder)}`
    return reference == '' ? base : `{base}{folder == '' ? '?' : '&'}{reference}`
