import std.files.path as path
import std.formats.encoding as encoding
from codegen_errors import CodegenError

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn mkdtemp(pattern: ptr[byte]) -> cstring

export fn temporary_directory(parent: string) -> Result[string, CodegenError]:
    let pattern = path.join(parent, '.sigil-build-XXXXXX')
    let size = encoding.utf8(pattern).len() + 1
    unsafe:
        let memory = calloc(size, 1)
        if memory.is_null():
            return Err(CodegenError { message: 'Could not allocate a build directory name' })
        let _ = snprintf(memory, size, '%s', pattern)
        let created = mkdtemp(memory)
        let directory = created.is_null() ? '' : string(created)
        free(memory)
        if directory == '':
            return Err(CodegenError { message: `Could not create a temporary build directory in '{parent}'` })
        return Ok(directory)
