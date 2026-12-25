module std.files.fs

from std.files.io import File, IoError, IoReason
from std.files.path import is_absolute, join, matches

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

fn gone(error: IoError) -> bool:
    return error.reason == IoReason.NotFound or error.reason == IoReason.NotDirectory

fn none_if_gone(error: IoError) -> Result[list[string], IoError]:
    if gone(error):
        return Ok([])
    return Err(error)

# What the path itself is, not what a link points to, or '' when nothing has that name.
fn own_kind(path: string) -> Result[string, IoError]:
    let found = stat_link(path)
    return match found:
        Ok(details) => Ok(details.kind)
        Err(error) => gone(error) ? Ok('') : Err(error)
        _ => Ok('')

# Whether a walk can go into `path`. A link that leads nowhere is not a directory.
fn leads_to_dir(path: string) -> Result[bool, IoError]:
    if path == '':
        return Ok(true)
    let kind = try own_kind(path)
    if kind == 'link':
        return Ok(is_dir(path))
    return Ok(kind == 'directory')

# Every entry below `path`. The order is the caller's to set.
fn below(path: string, hidden: bool, only_dirs: bool) -> Result[list[string], IoError]:
    let found: list[string] = []
    let pending = [path]
    loop pending.len() > 0:
        let next = pending.remove(pending.len() - 1)
        for name in try names_in(next):
            if hidden or not name.starts_with('.'):
                let entry = join(next, name)
                let deeper = (try own_kind(entry)) == 'directory'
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
    let found: list[string] = []
    if not try leads_to_dir(base):
        return Ok(found)
    if segment == '**':
        found := try below(base, false, true)
        found.append(base)
    else if not (segment.contains('*') or segment.contains('?') or segment.contains('[')):
        let entry = join(base, segment)
        if (try own_kind(entry)) != '':
            found.append(entry)
    else:
        for name in try names_in(base):
            if matches(name, segment):
                found.append(join(base, name))
    return Ok(found)

export fn glob(pattern: string) -> Result[list[string], IoError]:
    let segments: list[string] = []
    for segment in pattern.split('/'):
        # A second ** in a row finds nothing new.
        let repeated = segment == '**' and segments.len() > 0 and segments.get(segments.len() - 1) == '**'
        if segment != '' and not repeated:
            segments.append(segment)
    # ** as the last part means everything below.
    if pattern.ends_with('/**') or pattern == '**':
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
        let wanted = not pattern.ends_with('/') or try leads_to_dir(path)
        if path != '' and wanted:
            kept.append(path)
    kept.sort()
    return Ok(kept)
