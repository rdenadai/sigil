module std.files.path

from std.files.io import IoError

# Paths are text. These functions look at names and slashes only, never at the disk.

export fn is_absolute(path: string) -> bool:
    return path.starts_with('/')

export fn join(first: string, second: string) -> string:
    if first == '' or is_absolute(second):
        return second
    if second == '' or first.ends_with('/'):
        return `{first}{second}`
    return `{first}/{second}`

export fn join_all(parts: list[string]) -> string:
    if parts.len() == 0:
        return ''
    let whole = parts.get(0)
    for index in 1..parts.len():
        whole := join(whole, parts.get(index))
    return whole

# Join the parts that `parts` gave, or a list with the same shape: at most one '/' at the start, no empty part.
pure fn assembled(found: list[string]) -> string:
    if found.len() == 0:
        return ''
    if found.get(0) == '/':
        if found.len() == 1:
            return '/'
        let rest: list[string] = []
        for index in 1..found.len():
            rest.append(found.get(index))
        return `/{'/'.join(rest)}`
    return '/'.join(found)

export fn parts(path: string) -> list[string]:
    let found: list[string] = []
    if is_absolute(path):
        found.append('/')
    for part in path.split('/'):
        if part != '':
            found.append(part)
    return found

export fn name(path: string) -> string:
    let end = path.len()
    loop end > 0 and path.slice(end - 1, end) == '/':
        end -= 1
    if end == 0:
        return ''
    let trimmed = path.slice(0, end)
    return match trimmed.find_last('/'):
        None => trimmed
        index: int64 => trimmed.slice(index + 1)

pure fn only_dots(text: string) -> bool:
    for letter in text:
        if letter != c'.':
            return false
    return true

# The extension of a name that has no slash, or ''.
pure fn extension_of(whole: string) -> string:
    return match whole.find_last('.'):
        None => ''
        index: int64 => index == 0 or only_dots(whole.slice(0, index)) ? '' : whole.slice(index)

export fn extension(path: string) -> string:
    return extension_of(name(path))

export fn stem(path: string) -> string:
    let whole = name(path)
    if extension_of(whole) == '':
        return whole
    return match whole.find_last('.'):
        None => whole
        index: int64 => whole.slice(0, index)

export fn parent(path: string) -> string:
    let found = parts(path)
    if found.len() > 1 or not is_absolute(path):
        found.pop()
    return found.len() == 0 ? '.' : assembled(found)

export fn with_extension(path: string, extension: string) -> string:
    let found = parts(path)
    let start = stem(path)
    if start == '' or start == '.' or start == '..':
        return path
    found.pop()
    let dot = extension == '' or extension.starts_with('.') ? '' : '.'
    found.append(`{start}{dot}{extension}`)
    return assembled(found)

export fn normalize(path: string) -> string:
    let kept: list[string] = []
    for part in parts(path):
        let last = kept.len() == 0 ? '' : kept.get(kept.len() - 1)
        if part == '..' and last != '' and last != '..':
            if last != '/':
                kept.pop()
        else if part != '.':
            kept.append(part)
    return kept.len() == 0 ? '.' : assembled(kept)

export fn relative(path: string, base: string) -> Option[string]:
    if is_absolute(path) != is_absolute(base):
        return None
    let target = parts(normalize(path))
    let start = parts(normalize(base))
    let shared: int64 = 0
    loop shared < target.len() and shared < start.len() and target.get(shared) == start.get(shared):
        shared += 1
    let steps: list[string] = []
    for i in shared..start.len():
        # Nobody can name the directory that '..' left without looking at the disk.
        if start.get(i) == '..':
            return None
        if start.get(i) != '.':
            steps.append('..')
    for i in shared..target.len():
        if target.get(i) != '.':
            steps.append(target.get(i))
    return steps.len() == 0 ? '.' : assembled(steps)

export fn absolute(path: string) -> Result[string, IoError]:
    if is_absolute(path):
        return Ok(path)
    return Ok(join(try working_dir(), path))

# Where a pattern goes on after the '[...]' at `start` took the character: -1 when it refuses it,
# and 0 when no ']' closes it, so that the '[' is a plain character.
fn after_class(pattern: list[char], start: int64, letter: char) -> int64:
    let position = start + 1
    let negated = position < pattern.len() and pattern.get(position) == c'!'
    if negated:
        position += 1
    let first = position
    let found = false
    loop position < pattern.len():
        let low = pattern.get(position)
        # A ']' in the first place is one of the characters.
        if low == c']' and position > first:
            return found != negated ? position + 1 : -1
        let high = low
        if position + 2 < pattern.len() and pattern.get(position + 1) == c'-' and pattern.get(position + 2) != c']':
            high := pattern.get(position + 2)
            position += 2
        if int32(low) <= int32(letter) and int32(letter) <= int32(high):
            found := true
        position += 1
    return 0

export fn matches(name: string, pattern: string) -> bool:
    if name.starts_with('.') and not pattern.starts_with('.'):
        return false
    let text: list[char] = []
    for letter in name:
        text.append(letter)
    let wanted: list[char] = []
    for letter in pattern:
        wanted.append(letter)
    let at: int64 = 0
    let next: int64 = 0
    # Where to go on when the last '*' has to take one character more.
    let star: int64 = -1
    let taken: int64 = 0
    loop at < text.len():
        let after: int64 = -1
        if next < wanted.len():
            let kind = wanted.get(next)
            if kind == c'*':
                star := next
                taken := at
                next += 1
                continue
            if kind == c'[':
                after := after_class(wanted, next, text.get(at))
            if after == 0 or kind != c'[':
                after := kind == c'?' or kind == text.get(at) ? next + 1 : -1
        if after >= 0:
            next := after
            at += 1
        else if star >= 0:
            taken += 1
            at := taken
            next := star + 1
        else:
            return false
    loop next < wanted.len() and wanted.get(next) == c'*':
        next += 1
    return next == wanted.len()
