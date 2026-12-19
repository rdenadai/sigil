module std.fs

from std.io import IoError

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
