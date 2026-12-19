module std.fs

from std.io import File, IoError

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
