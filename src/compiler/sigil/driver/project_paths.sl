import std.formats.encoding as encoding

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn realpath(filename: ptr[byte], destination: ptr[byte]) -> cstring

# Package identity is the directory the supplied path resolves to on the filesystem.
export fn canonical_path(filename: string) -> Option[string]:
    if filename.contains('\0'):
        return None
    let size = encoding.utf8(filename).len() + 1
    unsafe:
        let buffer = calloc(size, 1)
        if buffer.is_null():
            return None
        let _ = snprintf(buffer, size, '%s', filename)
        let resolved = realpath(buffer, ptr[byte]())
        free(buffer)
        if resolved.is_null():
            return None
        let text = string(resolved)
        free(ptr[byte](resolved))
        return text
