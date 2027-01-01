import std.files.path as path
import std.formats.toml as toml
from std.formats.json import Json
from compiler_diagnostics import SourceFailure
from package_git_source import git_url_problem
from package_versions import release_version
from project_manifest import manifest_failure, read_metadata

const CACHE_CHECKSUM = 'sha256v2:'
export const OLD_CHECKSUM = 'sha256:'

export record LockEntry:
    version: string
    # A declared empty version differs from an omitted version under --locked.
    has_version: bool
    source: string
    checksum: string
    repository: string

fn bad_lock(display: string, message: string) -> SourceFailure:
    return manifest_failure(display, `invalid lock file: {message}`, code='E0343')

fn lower_hex(text: string, length: int64) -> bool:
    if text.len() != length:
        return false
    for letter in text:
        if not (c'0' <= letter <= c'9' or c'a' <= letter <= c'f'):
            return false
    return true

export fn commit_id(text: string) -> bool:
    return lower_hex(text, 40) or lower_hex(text, 64)

export fn cache_leaf(checksum: string) -> Option[string]:
    if not checksum.starts_with(CACHE_CHECKSUM):
        return None
    let leaf = checksum.slice(CACHE_CHECKSUM.len(), checksum.len())
    return lower_hex(leaf, 64) ? leaf : None

export fn pinned_source(source: string) -> string:
    let marker = source.find_last('#')
    return marker is int64 ? source.slice(0, marker) : source

export fn pinned_commit(source: string) -> string:
    let marker = source.find_last('#')
    return marker is int64 ? source.slice(marker + 1, source.len()) : ''

fn lock_entry(name: string, source: string, fields: map[string, Json], display: string) -> Result[LockEntry, SourceFailure]:
    let absent: Json = None
    let raw_checksum = fields.get('checksum', absent)
    let checksum = raw_checksum is string ? raw_checksum : ''
    let git = source.starts_with('git+')
    let registry = source.starts_with('registry+')
    if raw_checksum is string:
        let valid = cache_leaf(checksum) is not None
        let old = git and checksum.starts_with(OLD_CHECKSUM) and lower_hex(checksum.slice(OLD_CHECKSUM.len(), checksum.len()), 64)
        if not valid and not old:
            return Err(bad_lock(display, `bad checksum for '{name}'`))
    if (git or registry) and (not commit_id(pinned_commit(source)) or checksum == ''):
        return Err(bad_lock(display, `bad git source for '{name}'`))
    let raw_version = fields.get('version', absent)
    let version = raw_version is string ? raw_version : ''
    let raw_repository = fields.get('repository', absent)
    let repository = raw_repository is string ? raw_repository : ''
    if registry != (raw_repository is string):
        return Err(bad_lock(display, `bad registry source for '{name}'`))
    if registry and (not release_version(version) or not commit_id(pinned_commit(repository)) or git_url_problem(pinned_source(repository)) is not None):
        return Err(bad_lock(display, `bad registry source for '{name}'`))
    return Ok(LockEntry { version: version, has_version: raw_version is string, source: source,
                          checksum: checksum, repository: repository })

fn version_display(version: Json) -> string:
    if version is None:
        return 'None'
    if version is bool:
        return version ? 'True' : 'False'
    if version is string:
        return `'{version}'`
    return `{version}`

fn lock_entries(tables: map[string, Json], display: string) -> Result[map[string, LockEntry], SourceFailure]:
    let absent: Json = None
    let version = tables.get('version', absent)
    if not (version is int64 and version == 1 or version is float64 and version == 1.0 or version is bool and version):
        return Err(bad_lock(display, `unsupported version {version_display(version)}`))
    let entries: map[string, LockEntry] = {}
    if not tables.contains('package'):
        return Ok(entries)
    let packages = tables.get('package', absent)
    if packages is not list[Json]:
        return Err(bad_lock(display, '\'package\' must be an array of tables'))
    for fields in packages:
        if fields is not map[string, Json]:
            return Err(bad_lock(display, 'every package entry holds strings'))
        for value in fields.values():
            if value is not string:
                return Err(bad_lock(display, 'every package entry holds strings'))
        let name = fields.get('name', absent)
        let source = fields.get('source', absent)
        if name is not string or source is not string or entries.contains(name):
            return Err(bad_lock(display, 'every package needs a unique name and a source'))
        entries.set(name, try lock_entry(name, source, fields, display))
    return Ok(entries)

export fn read_lock(folder: string, display: string) -> Result[map[string, LockEntry], SourceFailure]:
    let text = try read_metadata(path.join(folder, display), display, false, document=`'{display}'`)
    if text is not string:
        return Ok({})
    return match toml.parse(text):
        Ok(tables) => lock_entries(tables, display)
        Err(issue) => Err(bad_lock(display, issue.message))

export fn quote_toml(text: string) -> string:
    let pieces: list[string] = ['"']
    let digits = '0123456789abcdef'
    for letter in text:
        let point = int64(letter)
        if letter == c'\\':
            pieces.append('\\\\')
        else if letter == c'"':
            pieces.append('\\"')
        else if point < 32 or point == 127:
            let high = point >> 4
            let low = point & 15
            pieces.append(`\\u00{digits.slice(high, high + 1)}{digits.slice(low, low + 1)}`)
        else:
            pieces.append(`{letter}`)
    pieces.append('"')
    return ''.join(pieces)

export fn render_lock(entries: map[string, LockEntry]) -> string:
    let text = ['# Generated by sigil. Do not edit by hand.\nversion = 1\n']
    let names = entries.keys()
    names.sort()
    for name in names:
        let entry = entries.get(name)
        if entry is LockEntry:
            text.append(`\n[[package]]\nname = {quote_toml(name)}\n`)
            if entry.has_version:
                text.append(`version = {quote_toml(entry.version)}\n`)
            text.append(`source = {quote_toml(entry.source)}\n`)
            if entry.repository != '':
                text.append(`repository = {quote_toml(entry.repository)}\n`)
            if entry.checksum != '':
                text.append(`checksum = {quote_toml(entry.checksum)}\n`)
    return ''.join(text)
