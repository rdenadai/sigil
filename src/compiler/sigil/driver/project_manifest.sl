import std.files.path as path
import std.formats.encoding as encoding
import std.formats.toml as toml
from std.formats.json import Json
from compiler_diagnostics import Diagnostic, SourceFailure
from lexer_core import source_lines

extern 'C' fn sigilc_open_owned_regular(filename: string) -> int32
extern 'C' fn read(descriptor: int32, memory: ptr[byte], count: int64) -> int64
extern 'C' fn close(descriptor: int32) -> int32
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None

const MANIFEST = 'sigil.toml'
const CHUNK_BYTES: int64 = 8192
const MAX_MANIFEST_BYTES: int64 = 10485760

export record ProjectManifest:
    root: string
    name: string
    dependencies: map[string, Json]

fn manifest_failure(filename: string, message: string, text: string = '', line: int64 = 0,
                    column: int64 = 0, code: string = '') -> SourceFailure:
    let entry = Diagnostic { stage: 'analyzer', message: message, code: code, line: line, column: column,
                             filename: filename }
    return SourceFailure { message: message, filename: filename, lines: source_lines(text), entries: [entry] }

fn manifest_bytes(filename: string) -> Result[Option[list[byte]], SourceFailure]:
    unsafe:
        let descriptor = sigilc_open_owned_regular(filename)
        if descriptor == -2:
            return Err(manifest_failure(filename, `refusing to follow symlink '{filename}'`))
        if descriptor < 0:
            return Ok(None)
        let chunk = calloc(CHUNK_BYTES, 1)
        if chunk.is_null():
            let _ = close(descriptor)
            return Err(manifest_failure(filename, 'cannot allocate a buffer for the project file'))
        let bytes: list[byte] = []
        let length = read(descriptor, chunk, CHUNK_BYTES)
        loop length > 0 and bytes.len() + length <= MAX_MANIFEST_BYTES:
            for index in 0..length:
                bytes.append(chunk.offset(index).read())
            length := read(descriptor, chunk, CHUNK_BYTES)
        let _ = close(descriptor)
        free(chunk)
        if length < 0:
            return Ok(None)
        if length != 0:
            return Err(manifest_failure(filename, 'project file exceeds the source size limit'))
        return Ok(bytes)

fn read_manifest(filename: string) -> Result[Option[string], SourceFailure]:
    let contents = try manifest_bytes(filename)
    if contents is not list[byte]:
        return Ok(None)
    return match encoding.from_utf8(contents):
        Ok(text) => Ok(text)
        Err(issue) => Err(manifest_failure(filename, `cannot read project file: {issue.message}`))

fn identifier(text: string) -> bool:
    if text == '':
        return false
    let first = true
    for letter in text:
        let alpha = letter == c'_' or c'a' <= letter <= c'z' or c'A' <= letter <= c'Z'
        if not alpha and (first or not (c'0' <= letter <= c'9')):
            return false
        first := false
    return true

fn package_field_failure(filename: string, text: string, field: string, message: string) -> SourceFailure:
    let package = false
    let number: int64 = 0
    for raw in source_lines(text):
        number += 1
        let line = raw.trim()
        if line.starts_with('['):
            let close_at = line.find(']')
            package := (close_at is int64 and line.slice(1, close_at).trim() == 'package' and
                (line.slice(close_at + 1, line.len()).trim() == '' or line.slice(close_at + 1, line.len()).trim().starts_with('#')))
        else if package and line.starts_with(field) and line.slice(field.len(), line.len()).trim().starts_with('='):
            let index = raw.find(field) ?? 0
            return manifest_failure(filename, message, text, line=number, column=index + 1)
    return manifest_failure(filename, message, text)

fn package_name(filename: string, text: string, tables: map[string, Json]) -> Result[string, SourceFailure]:
    if tables.contains('workspace') and not tables.contains('package'):
        return Ok('')
    let absent: Json = None
    let package = tables.get('package', absent)
    if package is map[string, Json]:
        let name = package.get('name', absent)
        if name is string and identifier(name):
            let version = package.get('version', absent)
            if not package.contains('version') or version is string:
                return Ok(name)
            return Err(package_field_failure(filename, text, 'version', '[package] version must be a string'))
    return Err(package_field_failure(filename, text, 'name', '[package] name must be an identifier'))

fn workspace_members(filename: string, text: string, section: Json) -> Result[None, SourceFailure]:
    if section is map[string, Json] and section.len() == 1:
        let absent: Json = None
        let members = section.get('members', absent)
        if members is list[Json]:
            let seen: set[string] = {}
            for item in members:
                if item is not string or item == '':
                    return Err(manifest_failure(filename, '[workspace] every member is the path of a folder', text, code='E0343'))
                if path.is_absolute(item) or item == '.' or '..' in path.parts(item) or path.normalize(item) != item or item.contains('\\') or item.contains('\0'):
                    return Err(manifest_failure(filename, `[workspace] member '{item}' must be a plain relative path such as 'libs/text'`, text, code='E0343'))
                if item.contains('*') or item.contains('?') or item.contains('['):
                    return Err(manifest_failure(filename, `[workspace] member '{item}' cannot have a pattern; list each folder`, text, code='E0343'))
                if not seen.add(item):
                    return Err(manifest_failure(filename, '[workspace] a member is listed twice', text, code='E0343'))
            return Ok(None)
    return Err(manifest_failure(filename, '[workspace] has exactly the key \'members\', a list of folders', text, code='E0343'))

fn manifest_tables(filename: string, text: string) -> Result[map[string, Json], SourceFailure]:
    return match toml.parse(text):
        Ok(value) => Ok(value)
        Err(issue) => Err(manifest_failure(filename, `cannot read project file: {issue.message}`, text,
                                           line=issue.line, column=issue.column))

fn parse_manifest(folder: string, filename: string, text: string) -> Result[ProjectManifest, SourceFailure]:
    let tables = try manifest_tables(filename, text)
    let absent: Json = None
    if tables.contains('workspace'):
        try workspace_members(filename, text, tables.get('workspace', absent))
    let name = try package_name(filename, text, tables)
    let dependencies: map[string, Json] = {}
    if tables.contains('dependencies'):
        let section = tables.get('dependencies', absent)
        if section is not map[string, Json]:
            return Err(manifest_failure(filename, '[dependencies] must be a table', text, code='E0343'))
        if name == '' and section.len() > 0:
            return Err(manifest_failure(filename, '[dependencies] needs a [package]; declare them in a member', text, code='E0343'))
        dependencies := section
    return Ok(ProjectManifest { root: folder, name: name, dependencies: dependencies })

export fn find_manifest(start: string) -> Result[Option[ProjectManifest], SourceFailure]:
    let folder = start
    loop true:
        let filename = path.join(folder, MANIFEST)
        let text = try read_manifest(filename)
        if text is string:
            return Ok(try parse_manifest(folder, filename, text))
        let parent = path.parent(folder)
        if parent == folder:
            return Ok(None)
        folder := parent
