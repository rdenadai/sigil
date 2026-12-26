import std.files.path as path
import std.formats.encoding as encoding
import std.formats.toml as toml
from std.formats.json import Json
from compiler_diagnostics import Diagnostic, SourceFailure
from lexer_core import source_lines

extern 'C' fn sigilc_open_regular(filename: string, require_owner: int32) -> int32
extern 'C' fn read(descriptor: int32, memory: ptr[byte], count: int64) -> int64
extern 'C' fn close(descriptor: int32) -> int32
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None

const MANIFEST = 'sigil.toml'
const CHUNK_BYTES: int64 = 8192
const MAX_MANIFEST_BYTES: int64 = 10485760

export record ProjectDependency:
    name: string
    line: int64
    local_path: string = ''

export record ProjectManifest:
    root: string
    filename: string
    lines: list[string]
    name: string
    version: string
    dependencies: map[string, ProjectDependency]

export fn manifest_failure(filename: string, message: string, text: string = '', line: int64 = 0,
                           column: int64 = 0, code: string = '') -> SourceFailure:
    let entry = Diagnostic { stage: 'analyzer', message: message, code: code, line: line, column: column,
                             filename: filename }
    return SourceFailure { message: message, filename: filename, lines: source_lines(text), entries: [entry] }

fn manifest_bytes(filename: string, display: string, discover: bool) -> Result[Option[list[byte]], SourceFailure]:
    unsafe:
        let descriptor = sigilc_open_regular(filename, discover ? 1 : 0)
        if descriptor == -2:
            let message = discover ? `refusing to follow symlink '{display}'` : `'{display}' is not a regular file`
            return Err(manifest_failure(display, message, code=discover ? '' : 'E0343'))
        if descriptor == -3 and not discover:
            return Err(manifest_failure(display, `'{display}' is not a regular file`, code='E0343'))
        if descriptor < 0:
            return Ok(None)
        let chunk = calloc(CHUNK_BYTES, 1)
        if chunk.is_null():
            let _ = close(descriptor)
            return Err(manifest_failure(display, 'cannot allocate a buffer for the project file'))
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
            return Err(manifest_failure(display, 'project file exceeds the source size limit'))
        return Ok(bytes)

fn read_manifest(filename: string, display: string, discover: bool) -> Result[Option[string], SourceFailure]:
    let contents = try manifest_bytes(filename, display, discover)
    if contents is not list[byte]:
        return Ok(None)
    return match encoding.from_utf8(contents):
        Ok(text) => Ok(text)
        Err(issue) => Err(manifest_failure(display, `cannot read project file: {issue.message}`))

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

fn package_details(filename: string, text: string, tables: map[string, Json]) -> Result[tuple[string, string], SourceFailure]:
    if tables.contains('workspace') and not tables.contains('package'):
        return Ok(('', ''))
    let absent: Json = None
    let package = tables.get('package', absent)
    if package is map[string, Json]:
        let name = package.get('name', absent)
        if name is string and identifier(name):
            let version = package.get('version', absent)
            if not package.contains('version'):
                return Ok((name, ''))
            if version is string:
                return Ok((name, version))
            return Err(package_field_failure(filename, text, 'version', '[package] version must be a string'))
    return Err(package_field_failure(filename, text, 'name', '[package] name must be an identifier'))

fn workspace_members(filename: string, text: string, section: Json) -> Result[None, SourceFailure]:
    let line = section_lines(text, 'workspace').get('members', 0)
    if section is map[string, Json] and section.len() == 1:
        let absent: Json = None
        let members = section.get('members', absent)
        if members is list[Json]:
            let seen: set[string] = {}
            for item in members:
                if item is not string or item == '':
                    return Err(manifest_failure(filename, '[workspace] every member is the path of a folder', text, line=line, code='E0343'))
                if path.is_absolute(item) or item == '.' or '..' in path.parts(item) or path.normalize(item) != item or item.contains('\\') or item.contains('\0'):
                    return Err(manifest_failure(filename, `[workspace] member '{item}' must be a plain relative path such as 'libs/text'`, text, line=line, code='E0343'))
                if item.contains('*') or item.contains('?') or item.contains('['):
                    return Err(manifest_failure(filename, `[workspace] member '{item}' cannot have a pattern; list each folder`, text, line=line, code='E0343'))
                if not seen.add(item):
                    return Err(manifest_failure(filename, '[workspace] a member is listed twice', text, line=line, code='E0343'))
            return Ok(None)
    return Err(manifest_failure(filename, '[workspace] has exactly the key \'members\', a list of folders', text, line=line, code='E0343'))

fn key_name(value: string) -> string:
    if value.len() >= 2 and ((value.starts_with('"') and value.ends_with('"')) or
        (value.starts_with('\'') and value.ends_with('\''))):
        return value.slice(1, value.len() - 1)
    return value

fn section_lines(text: string, table: string) -> map[string, int64]:
    let keys: map[string, int64] = {}
    let section = ''
    let prefix = `{table}.`
    let number: int64 = 0
    for raw in source_lines(text):
        number += 1
        let line = raw.trim()
        if line.starts_with('['):
            let close_at = line.find(']')
            if close_at is int64:
                section := line.slice(1, close_at).replace(' ', '')
                if section.starts_with(prefix):
                    let key = key_name(section.slice(prefix.len(), section.len()))
                    if not keys.contains(key):
                        keys.set(key, number)
            continue
        let equals = line.find('=')
        if section == table and equals is int64:
            let key = key_name(line.slice(0, equals).trim())
            if not keys.contains(key):
                keys.set(key, number)
    return keys

fn invalid_dependency(filename: string, text: string, item: ProjectDependency, problem: string) -> SourceFailure:
    return manifest_failure(filename, `dependency '{item.name}': {problem}`, text, line=item.line, code='E0343')

fn dependency_at(filename: string, text: string, item: ProjectDependency, value: Json) -> Result[ProjectDependency, SourceFailure]:
    if not identifier(item.name) or item.name == 'std':
        return Err(invalid_dependency(filename, text, item, 'a dependency key must be an identifier other than \'std\''))
    if value is string:
        return Ok(item)
    if value is not map[string, Json]:
        return Err(invalid_dependency(filename, text, item, 'expected a version string or a table such as { path = "..." }'))
    let fields = value.keys()
    fields.sort()
    for key in fields:
        if key not in ['path', 'git', 'tag', 'rev', 'version', 'registry', 'folder']:
            return Err(invalid_dependency(filename, text, item, `unknown key '{key}'`))
    let absent: Json = None
    for key in fields:
        let entry = value.get(key, absent)
        if entry is not string or entry == '':
            return Err(invalid_dependency(filename, text, item, 'every value must be a non-empty string'))
    let folder = value.get('path', absent)
    if folder is string:
        if value.contains('git'):
            return Err(invalid_dependency(filename, text, item, 'give exactly one of \'path\' and \'git\''))
        if fields.len() != 1:
            return Err(invalid_dependency(filename, text, item, 'a path dependency takes only \'path\''))
        return Ok(ProjectDependency { ...item, local_path: folder })
    if not value.contains('git') and not value.contains('version'):
        return Err(invalid_dependency(filename, text, item, 'give one of \'path\', \'git\', and \'version\''))
    return Ok(item)

fn read_dependencies(filename: string, text: string, section: map[string, Json]) -> Result[map[string, ProjectDependency], SourceFailure]:
    let dependencies: map[string, ProjectDependency] = {}
    let locations = section_lines(text, 'dependencies')
    let names = section.keys()
    names.sort()
    let absent: Json = None
    for name in names:
        let item = ProjectDependency { name: name, line: locations.get(name, 0) }
        dependencies.set(name, try dependency_at(filename, text, item, section.get(name, absent)))
    return Ok(dependencies)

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
    let (name, version) = try package_details(filename, text, tables)
    let dependencies: map[string, ProjectDependency] = {}
    if tables.contains('dependencies'):
        let section = tables.get('dependencies', absent)
        if section is not map[string, Json]:
            return Err(manifest_failure(filename, '[dependencies] must be a table', text, code='E0343'))
        if name == '' and section.len() > 0:
            return Err(manifest_failure(filename, '[dependencies] needs a [package]; declare them in a member', text, code='E0343'))
        dependencies := try read_dependencies(filename, text, section)
    return Ok(ProjectManifest { root: folder, filename: filename, lines: source_lines(text),
                                name: name, version: version, dependencies: dependencies })

export fn find_manifest(start: string) -> Result[Option[ProjectManifest], SourceFailure]:
    let folder = start
    loop true:
        let filename = path.join(folder, MANIFEST)
        let text = try read_manifest(filename, filename, true)
        if text is string:
            return Ok(try parse_manifest(folder, filename, text))
        let parent = path.parent(folder)
        if parent == folder:
            return Ok(None)
        folder := parent

export fn read_package_manifest(folder: string, display: string) -> Result[ProjectManifest, SourceFailure]:
    let text = try read_manifest(path.join(folder, MANIFEST), display, false)
    if text is string:
        return parse_manifest(folder, display, text)
    return Err(manifest_failure(display, `package has no manifest '{display}'`, code='E0343'))
