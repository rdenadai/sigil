import std.files.fs as fs
import std.files.path as path
import std.formats.toml as toml
from std.files.io import IoError, IoReason
from std.formats.json import Json
from compiler_diagnostics import SourceFailure
from package_git_source import GitUrlProblem, git_control, git_url_problem, is_local_git
from package_versions import release_after, release_version
from project_lock import cache_leaf, commit_id, pinned_commit, pinned_source, quote_toml
from project_manifest import manifest_failure
from project_paths import xdg_directory

export fn registry_config_path() -> Option[string]:
    let base = xdg_directory('XDG_CONFIG_HOME', '.config')
    return base is string ? path.join(base, 'sigil/config.toml') : None

fn bad_config(filename: string, detail: string) -> SourceFailure:
    return manifest_failure(filename, `cannot read user configuration: {detail}`, code='E0343')

fn read_config(filename: string) -> Result[Option[string], SourceFailure]:
    return match fs.read_text(filename):
        Ok(text) => Ok(text)
        Err(issue) => unreadable_config(filename, issue)

fn unreadable_config(filename: string, issue: IoError) -> Result[Option[string], SourceFailure]:
    if issue.reason == IoReason.NotFound:
        return Ok(None)
    return Err(bad_config(filename, issue.message))

fn selected_index(filename: string, values: map[string, Json]) -> Result[string, SourceFailure]:
    let absent: Json = None
    let registry = values.get('registry', absent)
    if registry is not map[string, Json] or not registry.contains('index'):
        return Ok('')
    let index = registry.get('index', absent)
    if index is not string or index == '':
        return Err(manifest_failure(filename, '[registry] index must be a git URL', code='E0343'))
    let trouble = git_url_problem(index)
    if trouble is GitUrlProblem:
        return Err(manifest_failure(filename, `[registry] index: {trouble.message}`, code=trouble.code))
    return Ok(index)

export fn read_default_index() -> Result[string, SourceFailure]:
    let filename = registry_config_path()
    if filename is not string:
        return Ok('')
    let text = try read_config(filename)
    if text is not string:
        return Ok('')
    return match toml.parse(text):
        Ok(values) => selected_index(filename, values)
        Err(issue) => Err(bad_config(filename, issue.message))

export record RegistryVersion:
    version: string
    tag: string
    repository: string
    checksum: string
    yanked: bool

fn bad_index(display: string, name: string, detail: string) -> SourceFailure:
    return manifest_failure(display, `invalid index file for '{name}': {detail}`, code='E0343')

fn version_entry(fields: map[string, Json], display: string, name: string, index: string) -> Result[RegistryVersion, SourceFailure]:
    let required = ['version', 'git', 'tag', 'commit', 'checksum']
    let absent: Json = None
    let active: Json = false
    let yanked = fields.get('yanked', active)
    let count = fields.contains('yanked') ? required.len() + 1 : required.len()
    let fields_error = 'every version has exactly the string keys version, git, tag, commit, checksum, and may have the boolean \'yanked\''
    if fields.len() != count or yanked is not bool:
        return Err(bad_index(display, name, fields_error))
    let values: map[string, string] = {}
    for key in required:
        let field = fields.get(key, absent)
        if field is not string:
            return Err(bad_index(display, name, fields_error))
        values.set(key, field)
    let version = values.get('version', '')
    let git = values.get('git', '')
    let tag = values.get('tag', '')
    let commit = values.get('commit', '')
    let checksum = values.get('checksum', '')
    if not release_version(version):
        return Err(bad_index(display, name, `bad or repeated version '{version}'`))
    if not commit_id(commit) or cache_leaf(checksum) is None:
        return Err(bad_index(display, name, `bad commit or checksum for version {version}`))
    if tag.starts_with('-') or git_control(tag):
        return Err(bad_index(display, name, `bad tag for version {version}`))
    let trouble = git_url_problem(git)
    if trouble is GitUrlProblem:
        return Err(manifest_failure(display, `index file for '{name}': {trouble.message}`, code=trouble.code))
    if not is_local_git(index) and is_local_git(git):
        return Err(manifest_failure(display, `{display} names a local repository`, code='E0343'))
    return Ok(RegistryVersion { version: version, tag: tag, repository: `{git}#{commit}`, checksum: checksum, yanked: yanked })

fn index_versions(tables: map[string, Json], display: string, name: string, index: string) -> Result[list[RegistryVersion], SourceFailure]:
    let absent: Json = None
    let declared = tables.get('name', absent)
    if declared is not string or declared != name:
        return Err(bad_index(display, name, 'its name does not match the package'))
    if not tables.contains('version'):
        return Ok([])
    let versions = tables.get('version', absent)
    if versions is not list[Json]:
        return Err(bad_index(display, name, '\'version\' must be an array of tables'))
    let seen: set[string] = {}
    let entries: list[RegistryVersion] = []
    for fields in versions:
        if fields is not map[string, Json]:
            return Err(bad_index(display, name, 'every version must be a table'))
        let entry = try version_entry(fields, display, name, index)
        if seen.contains(entry.version):
            return Err(bad_index(display, name, `bad or repeated version '{entry.version}'`))
        seen.add(entry.version)
        entries.append(entry)
    return Ok(entries)

export fn parse_registry_index(content: string, name: string, index: string) -> Result[list[RegistryVersion], SourceFailure]:
    let display = `{index}/{name}.toml`
    return match toml.parse(content):
        Ok(tables) => index_versions(tables, display, name, index)
        Err(issue) => Err(bad_index(display, name, issue.message))

fn ordered_releases(entries: list[RegistryVersion]) -> list[RegistryVersion]:
    let ordered: list[RegistryVersion] = []
    let previous = ''
    for _ in 0..entries.len():
        let next: Option[RegistryVersion] = None
        for entry in entries:
            if release_after(entry.version, previous):
                let candidate = next is RegistryVersion ? next.version : ''
                if candidate == '' or release_after(candidate, entry.version):
                    next := entry
        if next is RegistryVersion:
            ordered.append(next)
            previous := next.version
    return ordered

export fn render_registry_index(name: string, entries: list[RegistryVersion]) -> string:
    let text = [`# Generated by sigil publish. Do not edit by hand.\nname = {quote_toml(name)}\n`]
    for entry in ordered_releases(entries):
        let repository = pinned_source(entry.repository)
        let commit = pinned_commit(entry.repository)
        text.append(`\n[[version]]\nversion = {quote_toml(entry.version)}\n`)
        text.append(`git = {quote_toml(repository)}\ntag = {quote_toml(entry.tag)}\n`)
        text.append(`commit = {quote_toml(commit)}\nchecksum = {quote_toml(entry.checksum)}\n`)
        if entry.yanked:
            text.append('yanked = true\n')
    return ''.join(text)
