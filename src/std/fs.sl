module std.fs

from std.io import File, IoError
from std.path import is_absolute, join, matches

export File

export record FileInfo:
    kind: string
    size: int64
    modified_ms: int64
    mode: int32

export fn info(path: string, follow: bool = true) -> Result[FileInfo, IoError]:
    if follow:
        return stat_path(path)
    return stat_link(path)

fn has_kind(path: string, kind: string) -> bool:
    let found = stat_path(path)
    return match found:
        Ok(details) => details.kind == kind
        _ => false

export fn exists(path: string) -> bool:
    let found = stat_path(path)
    return match found:
        Ok(details) => true
        _ => false

export fn is_file(path: string) -> bool:
    return has_kind(path, 'file')

export fn is_dir(path: string) -> bool:
    return has_kind(path, 'directory')

export fn make_dir(path: string, parents: bool = false) -> Result[None, IoError]:
    if parents:
        return make_all_dirs(path)
    return make_one_dir(path)

export fn remove_dir(path: string, recursive: bool = false) -> Result[None, IoError]:
    if recursive:
        return remove_tree(path)
    return remove_empty_dir(path)

export fn write_text(path: string, text: string, atomic: bool = false) -> Result[None, IoError]:
    if atomic:
        return replace_text(path, text)
    return overwrite_text(path, text)

export fn write_bytes(path: string, data: list[byte], atomic: bool = false) -> Result[None, IoError]:
    if atomic:
        return replace_bytes(path, data)
    return overwrite_bytes(path, data)

fn opened(path: string, how: int32) -> Result[File, IoError]:
    return Ok(File(try open_file(path, how)))

export fn open(path: string) -> Result[File, IoError]:
    return opened(path, 0)

export fn create(path: string) -> Result[File, IoError]:
    return opened(path, 1)

export fn create_new(path: string) -> Result[File, IoError]:
    return opened(path, 2)

export fn append(path: string) -> Result[File, IoError]:
    return opened(path, 3)

export fn edit(path: string) -> Result[File, IoError]:
    return opened(path, 4)

export fn temp_file() -> Result[File, IoError]:
    return Ok(File(try open_temporary()))

# The names in a directory, or none when it has gone since its name was read.
fn names_in(path: string) -> Result[list[string], IoError]:
    let found = list_dir(path == '' ? '.' : path)
    return match found:
        Err(error) => none_if_gone(error)
        _ => found

fn none_if_gone(error: IoError) -> Result[list[string], IoError]:
    if error.code == 'not_found':
        return Ok([])
    return Err(error)

# What the path itself is, not what a link points to.
fn own_kind(path: string) -> string:
    let found = stat_link(path)
    return match found:
        Ok(details) => details.kind
        _ => ''

# Every entry below `path`. The order is the caller's to set.
fn below(path: string, hidden: bool, only_dirs: bool) -> Result[list[string], IoError]:
    let found: list[string] = []
    let pending = [path]
    loop pending.len() > 0:
        let next = pending.remove(pending.len() - 1)
        for name in try names_in(next):
            if hidden or not name.starts_with('.'):
                let entry = join(next, name)
                let deeper = own_kind(entry) == 'directory'
                if deeper:
                    pending.append(entry)
                if deeper or not only_dirs:
                    found.append(entry)
    return Ok(found)

export fn walk(path: string) -> Result[list[string], IoError]:
    # Unlike a directory that goes away later, this one has to exist.
    try list_dir(path)
    let found = try below(path, true, false)
    found.sort()
    return Ok(found)

fn without_repeats(paths: list[string]) -> list[string]:
    let seen: set[string] = {}
    let kept: list[string] = []
    for path in paths:
        if seen.add(path):
            kept.append(path)
    return kept

fn expand(base: string, segment: string) -> Result[list[string], IoError]:
    if segment == '**':
        let dirs = try below(base, false, true)
        dirs.append(base)
        return Ok(dirs)
    let found: list[string] = []
    if not (segment.contains('*') or segment.contains('?') or segment.contains('[')):
        let entry = join(base, segment)
        if own_kind(entry) != '':
            found.append(entry)
    else if base == '' or is_dir(base):
        for name in try names_in(base):
            if matches(name, segment):
                found.append(join(base, name))
    return Ok(found)

export fn glob(pattern: string) -> Result[list[string], IoError]:
    let segments: list[string] = []
    for segment in pattern.split('/'):
        if segment != '':
            segments.append(segment)
    if pattern.ends_with('**'):
        segments.append('*')
    let found = [is_absolute(pattern) ? '/' : '']
    for segment in segments:
        let next: list[string] = []
        for base in found:
            for entry in try expand(base, segment):
                next.append(entry)
        found := without_repeats(next)
    let kept: list[string] = []
    for path in found:
        # A slash at the end asks for directories.
        if path != '' and (not pattern.ends_with('/') or is_dir(path)):
            kept.append(path)
    kept.sort()
    return Ok(kept)
