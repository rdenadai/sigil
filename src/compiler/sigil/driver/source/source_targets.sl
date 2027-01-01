import std.files.fs as fs
from std.files.fs import FileInfo
import std.files.path as path
from codegen_errors import CodegenError
from project_manifest import read_metadata

export record SourceTarget:
    text: string
    mode: int32

# Explicit targets are checked before reading and reopened as regular files
# without following links. A link to a directory must not expand to its files.
export fn read_target(filename: string) -> Result[SourceTarget, CodegenError]:
    let details = match fs.info(filename, follow=false):
        Ok(info) => info
        Err(_) => None
    if details is FileInfo and details.kind == 'link':
        return Err(CodegenError { message: `refusing to follow symlink '{filename}'.` })
    if path.extension(filename).lower() != '.sl':
        return Err(CodegenError { message: `'{filename}' is not a .sl file.` })
    if details is None:
        return Err(CodegenError { message: `File '{filename}' not found.` })
    if details.kind != 'file':
        return Err(CodegenError { message: `'{filename}' is not a regular file.` })
    if details.size > 10485760:
        return Err(CodegenError { message: `'{filename}' exceeds the 10485760-byte size limit.` })
    let source: Result[Option[string], CodegenError] = match read_metadata(filename, filename, false, document='source'):
        Ok(text) => Ok(text)
        Err(issue) => Err(CodegenError { message: `cannot read '{filename}': {issue.message}` })
    let text = try source
    if text is None:
        return Err(CodegenError { message: `File '{filename}' not found.` })
    return Ok(SourceTarget { text: text, mode: details.mode })

export fn directory_sources(folder: string) -> Result[list[string], Error]:
    let normalized = path.normalize(folder)
    let escaped = normalized.replace('[', '[[]').replace('*', '[*]').replace('?', '[?]')
    let sources: list[string] = []
    for filename in try fs.glob(path.join(escaped, '**/*.sl')):
        let is_source = match fs.info(filename, follow=false):
            Ok(info) => info.kind == 'file'
            Err(_) => false
        if is_source:
            sources.append(path.normalize(filename))
    return Ok(sources)
