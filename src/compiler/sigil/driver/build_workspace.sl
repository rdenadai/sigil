import std.files.fs as fs
from std.files.io import IoReason
import std.files.path as path
import std.formats.encoding as encoding
from codegen_errors import CodegenError
from project_paths import canonical_path
from parser_ast import Node

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn __errno_location() -> ptr[int32]
extern 'C' fn strerror(number: int32) -> cstring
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
        if created.is_null():
            let reason = string(strerror(__errno_location().read()))
            free(memory)
            return Err(CodegenError { message: `cannot write to build dir '{parent}': {reason}` })
        let directory = string(created)
        free(memory)
        return Ok(directory)

export fn check_library_entry(nodes: list[Node], source: string, emits: list[string]) -> Result[None, Error]:
    for node in nodes:
        if node.kind == 'MainDeclaration':
            let kind = 'shared' in emits ? 'shared' : 'staticlib'
            return Err(CodegenError { message: `--emit={kind} builds a library for C; remove main from '{source}'.` })
    return Ok(None)

export fn check_destination(source: string, destination: string) -> Result[None, Error]:
    # A script may have no extension, so its executable may name the script itself.
    let kind = match fs.info(destination, follow=false):
        Err(issue) => issue.reason == IoReason.NotFound ? 'missing' : 'invalid'
        Ok(info) => info.kind
    if kind == 'missing':
        return Ok(None)
    if kind == 'invalid':
        return Err(CodegenError { message: `cannot inspect build artifact '{destination}'.` })
    if kind == 'link':
        return Err(CodegenError { message: `refusing to overwrite symlinked artifact '{destination}'.` })
    let target = canonical_path(destination)
    if target is string and target == (canonical_path(source) ?? source):
        return Err(CodegenError { message: `build artifact '{destination}' would overwrite the source file.` })
    return Ok(None)

fn build_path_kind(filename: string) -> Result[string, Error]:
    return match fs.info(filename, follow=false):
        Err(issue) => issue.reason == IoReason.NotFound ? Ok('missing') : Err(issue)
        Ok(info) => Ok(info.kind)

export fn check_build_source(filename: string) -> Result[None, Error]:
    let kind = try build_path_kind(filename)
    if kind == 'missing':
        return Err(CodegenError { message: `File '{filename}' not found.` })
    if kind == 'link':
        return Err(CodegenError { message: `refusing to follow symlink '{filename}'.` })
    if kind != 'file':
        return Err(CodegenError { message: `File '{filename}' is not a regular file.` })
    return Ok(None)

export fn prepare_directory(directory: string) -> Result[None, Error]:
    let kind = try build_path_kind(directory)
    if kind == 'missing':
        try fs.make_dir(directory, parents=true)
        kind := (try fs.info(directory, follow=false)).kind
    if kind == 'link':
        return Err(CodegenError { message: `refusing to operate on symlinked build dir '{directory}'.` })
    if kind != 'directory':
        return Err(CodegenError { message: `build dir '{directory}' is not a directory; pass --build-dir` })
    return Ok(None)
