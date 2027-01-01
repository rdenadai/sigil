import std.files.path as path
import std.formats.encoding as encoding
import std.system.env as env

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn realpath(filename: ptr[byte], destination: ptr[byte]) -> cstring
extern 'C' fn uv_os_homedir(buffer: ptr[byte], size: ptr[int64]) -> int32

fn system_home() -> Option[string]:
    unsafe:
        let size = ptr[int64](calloc(1, 8))
        if size.is_null():
            return None
        let capacity: int64 = 256
        loop true:
            let buffer = calloc(capacity, 1)
            if buffer.is_null():
                free(ptr[byte](size))
                return None
            size.write(capacity)
            let status = uv_os_homedir(buffer, size)
            if status == 0:
                let bytes: list[byte] = []
                let index: int64 = 0
                loop index < capacity and buffer.offset(index).read() != b'\0':
                    bytes.append(buffer.offset(index).read())
                    index += 1
                free(buffer)
                free(ptr[byte](size))
                return encoding.from_utf8_lossy(bytes)
            free(buffer)
            let needed = size.read()
            if needed <= capacity:
                free(ptr[byte](size))
                return None
            capacity := needed

export fn xdg_directory(variable: string, fallback: string) -> Option[string]:
    let configured = env.get(variable) ?? ''
    if path.is_absolute(configured):
        return configured
    let home = env.get('HOME') ?? (system_home() ?? '')
    return path.is_absolute(home) ? path.join(home, fallback) : None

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
