import std.files.fs as fs
import std.files.path as path
import std.formats.toml as toml
from std.files.io import IoError, IoReason
from std.formats.json import Json
from compiler_diagnostics import SourceFailure
from package_git_source import GitUrlProblem, git_url_problem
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
