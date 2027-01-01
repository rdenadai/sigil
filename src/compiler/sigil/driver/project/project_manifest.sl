import std.files.path as path
import std.formats.encoding as encoding
import std.formats.toml as toml
import std.formats.regex as regex
from std.formats.json import Json
from compiler_diagnostics import Diagnostic, SourceFailure
from lexer_core import source_lines
from package_git_source import GitUrlProblem, git_control, git_source, git_url_problem
from package_versions import valid_version_range
from project_paths import canonical_path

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
    source: string = ''
    version_range: string = ''
    index: string = ''

export record ProjectManifest:
    root: string
    filename: string
    lines: list[string]
    name: string
    version: string
    has_version: bool
    dependencies: map[string, ProjectDependency]
    members: Option[list[string]] = None
    members_line: int64 = 0
    registries: map[string, string] = {}
    lock_root: string = ''
    lock_name: string = 'sigil.lock'
    cached: bool = false
    inherited_index: string = ''
    verification_solver: string = ''
    verification_strict: bool = false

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
        if descriptor == -4 and not discover:
            return Err(manifest_failure(display, `cannot read '{display}'`, code='E0343'))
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
            if not discover:
                return Err(manifest_failure(display, `cannot read '{display}'`, code='E0343'))
            return Ok(None)
        if length != 0:
            return Err(manifest_failure(display, 'project file exceeds the source size limit'))
        return Ok(bytes)

export fn read_metadata(filename: string, display: string, discover: bool,
                        document: string = 'project file') -> Result[Option[string], SourceFailure]:
    let contents = try manifest_bytes(filename, display, discover)
    if contents is not list[byte]:
        return Ok(None)
    return match encoding.from_utf8(contents):
        Ok(text) => Ok(text)
        Err(issue) => Err(manifest_failure(display, `cannot read {document}: {issue.message}`, code=document == 'project file' ? '' : 'E0343'))

export fn package_identifier(text: string) -> bool:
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

fn package_details(filename: string, text: string, tables: map[string, Json]) -> Result[tuple[string, string, bool], SourceFailure]:
    if tables.contains('workspace') and not tables.contains('package'):
        return Ok(('', '', false))
    let absent: Json = None
    let package = tables.get('package', absent)
    if package is map[string, Json]:
        let name = package.get('name', absent)
        if name is string and package_identifier(name):
            let version = package.get('version', absent)
            if not package.contains('version'):
                return Ok((name, '', false))
            if version is string:
                return Ok((name, version, true))
            return Err(package_field_failure(filename, text, 'version', '[package] version must be a string'))
    return Err(package_field_failure(filename, text, 'name', '[package] name must be an identifier'))

fn visible_member(text: string) -> string:
    let parts: list[string] = []
    for scalar in text:
        let point = int64(scalar)
        if point < 32 or point == 127:
            parts.append(''.join(['\\x', encoding.hex([byte(point)])]))
        else:
            parts.append(`{scalar}`)
    return ''.join(parts)

fn workspace_members(filename: string, text: string, section: Json, line: int64) -> Result[list[string], SourceFailure]:
    if section is map[string, Json] and section.len() == 1:
        let absent: Json = None
        let members = section.get('members', absent)
        if members is list[Json]:
            let seen: set[string] = {}
            let folders: list[string] = []
            for item in members:
                if item is not string or item == '':
                    return Err(manifest_failure(filename, '[workspace] every member is the path of a folder', text, line=line, code='E0343'))
                for scalar in item:
                    if int64(scalar) < 32 or int64(scalar) == 127:
                        return Err(manifest_failure(filename, `[workspace] member '{visible_member(item)}' has a control character`, text, line=line, code='E0343'))
                if path.is_absolute(item) or item == '.' or '..' in path.parts(item) or path.normalize(item) != item or item.contains('\\'):
                    return Err(manifest_failure(filename, `[workspace] member '{item}' must be a plain relative path such as 'libs/text'`, text, line=line, code='E0343'))
                if item.contains('*') or item.contains('?') or item.contains('['):
                    return Err(manifest_failure(filename, `[workspace] member '{item}' cannot have a pattern; list each folder`, text, line=line, code='E0343'))
                if not seen.add(item):
                    return Err(manifest_failure(filename, '[workspace] a member is listed twice', text, line=line, code='E0343'))
                folders.append(item)
            return Ok(folders)
    return Err(manifest_failure(filename, '[workspace] has exactly the key \'members\', a list of folders', text, line=line, code='E0343'))

fn key_name(value: string) -> string:
    if value.len() >= 2 and ((value.starts_with('"') and value.ends_with('"')) or
        (value.starts_with('\'') and value.ends_with('\''))):
        return value.slice(1, value.len() - 1)
    return value

export fn section_lines(text: string, table: string) -> map[string, int64]:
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

fn dependency_at(filename: string, text: string, item: ProjectDependency, value: Json,
                 registries: map[string, string]) -> Result[ProjectDependency, SourceFailure]:
    if not package_identifier(item.name) or item.name == 'std':
        return Err(invalid_dependency(filename, text, item, 'a dependency key must be an identifier other than \'std\''))
    if value is string:
        return with_range(filename, text, item, value)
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
    let git = value.get('git', absent)
    if git is string:
        return git_dependency(filename, text, item, value, git)
    if value.contains('tag') or value.contains('rev') or value.contains('folder'):
        return Err(invalid_dependency(filename, text, item, '\'tag\', \'rev\', and \'folder\' need \'git\''))
    let requested = value.get('version', absent)
    if requested is not string:
        return Err(invalid_dependency(filename, text, item, 'give one of \'path\', \'git\', and \'version\''))
    let registry = value.get('registry', absent)
    if registry is string:
        let index = registries.get(registry)
        if index is not string:
            return Err(invalid_dependency(filename, text, item, `registry '{registry}' is not declared in [registries]`))
        return with_range(filename, text, ProjectDependency { ...item, index: index }, requested)
    return with_range(filename, text, item, requested)

fn with_range(filename: string, text: string, item: ProjectDependency, requested: string) -> Result[ProjectDependency, SourceFailure]:
    if not valid_version_range(requested):
        return Err(invalid_dependency(filename, text, item, `invalid version range '{requested}'`))
    return Ok(ProjectDependency { ...item, version_range: requested })

fn git_dependency(filename: string, text: string, item: ProjectDependency, value: map[string, Json],
                  url: string) -> Result[ProjectDependency, SourceFailure]:
    if value.contains('registry'):
        return Err(invalid_dependency(filename, text, item, '\'registry\' takes a version, not \'git\''))
    let selectors = 0
    for key in ['tag', 'rev', 'version']:
        if value.contains(key):
            selectors += 1
    if selectors > 1:
        return Err(invalid_dependency(filename, text, item, 'give at most one of \'tag\', \'rev\', and \'version\''))
    let trouble = git_url_problem(url)
    if trouble is GitUrlProblem:
        return Err(manifest_failure(filename, `dependency '{item.name}': {trouble.message}`, text, line=item.line, code=trouble.code))
    let absent: Json = None
    let reference = ''
    for selector in ['tag', 'rev']:
        let entry = value.get(selector, absent)
        if entry is string:
            if entry.starts_with('-') or git_control(entry):
                return Err(invalid_dependency(filename, text, item, `invalid {selector} '{entry}'`))
            reference := `{selector}={entry}`
    let raw_folder = value.get('folder', absent)
    let folder = raw_folder is string ? raw_folder : ''
    if folder != '' and (path.is_absolute(folder) or folder == '.' or '..' in path.parts(folder) or
                         path.normalize(folder) != folder or folder.contains('\\') or folder.contains('\0')):
        return Err(invalid_dependency(filename, text, item, `folder '{folder}' must be a plain relative path such as 'libs/text'`))
    let dependency = ProjectDependency { ...item, source: git_source(url, folder, reference) }
    if reference != '':
        return Ok(dependency)
    let requested = value.get('version', absent)
    return with_range(filename, text, dependency, requested is string ? requested : '*')

fn field_line(lines: map[string, int64], name: string, offset: int64) -> int64:
    let number = lines.get(name, 0)
    return number == 0 ? 0 : number + offset

fn read_registries(filename: string, text: string, tables: map[string, Json],
                   offset: int64) -> Result[map[string, string], SourceFailure]:
    let registries: map[string, string] = {}
    if not tables.contains('registries'):
        return Ok(registries)
    let absent: Json = None
    let section = tables.get('registries', absent)
    if section is not map[string, Json]:
        return Err(manifest_failure(filename, '[registries] must be a table', text, code='E0343'))
    let locations = section_lines(text, 'registries')
    for name, url in section:
        let line = field_line(locations, name, offset)
        if not package_identifier(name) or url is not string or url == '':
            let message = `registry '{name}' must be an identifier set to a git URL`
            return Err(manifest_failure(filename, message, text, line=line, code='E0343'))
        let problem = git_url_problem(url)
        if problem is GitUrlProblem:
            return Err(manifest_failure(filename, `registry '{name}': {problem.message}`, text, line=line, code=problem.code))
        registries.set(name, url)
    return Ok(registries)

fn read_dependencies(filename: string, text: string, section: map[string, Json], registries: map[string, string],
                     offset: int64) -> Result[map[string, ProjectDependency], SourceFailure]:
    let dependencies: map[string, ProjectDependency] = {}
    let locations = section_lines(text, 'dependencies')
    let names = section.keys()
    names.sort()
    let absent: Json = None
    for name in names:
        let item = ProjectDependency { name: name, line: field_line(locations, name, offset) }
        dependencies.set(name, try dependency_at(filename, text, item, section.get(name, absent), registries))
    return Ok(dependencies)

fn verification_settings(filename: string, text: string, tables: map[string, Json]) -> Result[tuple[string, bool], SourceFailure]:
    if not tables.contains('verify'):
        return Ok(('', false))
    let absent: Json = None
    let settings = tables.get('verify', absent)
    if settings is not map[string, Json]:
        return Err(manifest_failure(filename, '[verify] must be a table', text))
    let locations = section_lines(text, 'verify')
    let solver = ''
    let strict = false
    for key, value in settings:
        let problem = ''
        if key == 'mode':
            if value is string and value == 'strict':
                strict := true
            else:
                problem := '[verify] mode can only be "strict"'
        else if key == 'solver':
            if value is string and regex.compile(r'^(z3|cvc5)( +[0-9]+(\.[0-9]+)*)?$').match(value):
                solver := value
            else:
                problem := '[verify] solver must be "z3" or "cvc5", with a version if you like, as in "z3 4.13"'
        else:
            problem := `unknown [verify] key '{key}'; use mode or solver`
        if problem != '':
            return Err(manifest_failure(filename, problem, text, line=field_line(locations, key, 0)))
    return Ok((solver, strict))

fn parse_manifest(folder: string, filename: string, text: string, tables: map[string, Json],
                  script: bool = false, offset: int64 = 0) -> Result[ProjectManifest, SourceFailure]:
    let absent: Json = None
    let members: Option[list[string]] = None
    let members_line: int64 = 0
    if not script and tables.contains('workspace'):
        members_line := section_lines(text, 'workspace').get('members', 0)
        members := try workspace_members(filename, text, tables.get('workspace', absent), members_line)
    let (name, version, has_version) = script ? ('', '', false) : try package_details(filename, text, tables)
    let registries = try read_registries(filename, text, tables, offset)
    let dependencies: map[string, ProjectDependency] = {}
    if tables.contains('dependencies'):
        let section = tables.get('dependencies', absent)
        if section is not map[string, Json]:
            return Err(manifest_failure(filename, '[dependencies] must be a table', text, code='E0343'))
        if not script and name == '' and section.len() > 0:
            return Err(manifest_failure(filename, '[dependencies] needs a [package]; declare them in a member', text, code='E0343'))
        dependencies := try read_dependencies(filename, text, section, registries, offset)
    let (solver, strict) = script ? ('', false) : try verification_settings(filename, text, tables)
    return Ok(ProjectManifest { root: folder, filename: filename, lines: source_lines(text),
                                name: name, version: version, has_version: has_version,
                                dependencies: dependencies, registries: registries,
                                members: members, members_line: members_line,
                                verification_solver: solver, verification_strict: strict })

export fn parse_script_manifest(folder: string, filename: string, text: string, offset: int64) -> Result[ProjectManifest, SourceFailure]:
    return match toml.parse(text):
        Ok(tables) => parse_manifest(folder, filename, text, tables, script=true, offset=offset)
        Err(issue) => Err(manifest_failure(filename, `cannot read script block: {issue.message}`, text,
                                            line=issue.line + offset, column=issue.column))

fn workspace_header(text: string) -> bool:
    for raw in source_lines(text):
        let line = raw.trim()
        let closing = line.find(']')
        if line.starts_with('[') and closing is int64 and line.slice(1, closing).trim() == 'workspace':
            return true
    return false

fn read_declared(folder: string, filename: string, text: string, tables: map[string, Json],
                 workspace_only: bool) -> Result[Option[ProjectManifest], SourceFailure]:
    if workspace_only and not tables.contains('workspace'):
        return Ok(None)
    return Ok(try parse_manifest(folder, filename, text, tables))

fn unreadable_manifest(filename: string, text: string, issue: toml.TomlError,
                       workspace_only: bool) -> Result[Option[ProjectManifest], SourceFailure]:
    if workspace_only and not workspace_header(text):
        return Ok(None)
    return Err(manifest_failure(filename, `cannot read project file: {issue.message}`, text, line=issue.line, column=issue.column))

fn read_declared_manifest(folder: string, filename: string, text: string,
                          workspace_only: bool = false) -> Result[Option[ProjectManifest], SourceFailure]:
    return match toml.parse(text):
        Ok(tables) => read_declared(folder, filename, text, tables, workspace_only)
        Err(issue) => unreadable_manifest(filename, text, issue, workspace_only)

fn scan_manifest(start: string, workspace_only: bool) -> Result[Option[ProjectManifest], SourceFailure]:
    let folder = start
    loop true:
        let filename = path.join(folder, MANIFEST)
        let text = try read_metadata(filename, filename, true)
        if text is string:
            let found = try read_declared_manifest(folder, filename, text, workspace_only)
            if found is ProjectManifest:
                return Ok(found)
        let parent = path.parent(folder)
        if parent == folder:
            return Ok(None)
        folder := parent

export fn find_manifest(start: string) -> Result[Option[ProjectManifest], SourceFailure]:
    let project = try scan_manifest(start, false)
    if project is not ProjectManifest:
        return Ok(None)
    let parent = path.parent(project.root)
    if project.members is not None or parent == project.root:
        return Ok(ProjectManifest { ...project, lock_root: project.root })
    let workspace = try scan_manifest(parent, true)
    if workspace is ProjectManifest:
        let members = workspace.members ?? []
        let root = canonical_path(workspace.root) ?? workspace.root
        let selected = canonical_path(project.root) ?? project.root
        for member in members:
            if path.join(root, member) == selected:
                return Ok(ProjectManifest { ...project, lock_root: workspace.root })
    return Ok(ProjectManifest { ...project, lock_root: project.root })

export fn parse_package_manifest(folder: string, display: string, text: string) -> Result[ProjectManifest, SourceFailure]:
    let found = try read_declared_manifest(folder, display, text)
    if found is ProjectManifest:
        return Ok(found)
    return Err(manifest_failure(display, `package has no manifest '{display}'`, code='E0343'))

export fn read_package_manifest(folder: string, display: string) -> Result[ProjectManifest, SourceFailure]:
    let text = try read_metadata(path.join(folder, MANIFEST), display, false)
    if text is string:
        return parse_package_manifest(folder, display, text)
    return Err(manifest_failure(display, `package has no manifest '{display}'`, code='E0343'))
