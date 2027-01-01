import std.files.io as io
import std.files.path as path
from cli_help import help_text
from compiler_diagnostics import report_failure, SourceFailure
from package_fetch import ManifestEdit, sync_packages
from project_lock import quote_toml
from project_paths import canonical_path
from project_manifest import ProjectManifest, find_manifest, manifest_failure, package_identifier, parse_package_manifest, read_metadata
from command_values import separate_value

const ADD_USAGE = 'usage: sigil add NAME [--path FOLDER | --git URL | --registry NAME] [--tag TAG | --rev REV | --version RANGE] [--folder FOLDER]'
const REMOVE_USAGE = 'usage: sigil remove NAME'

record EditOptions:
    name: string
    options: map[string, string]
    help: bool = false

record DependencySection:
    start: int64
    end: int64
    entry: int64
    last: int64

fn parse_options(args: list[string], add: bool) -> Result[EditOptions, SourceFailure]:
    let flags = add ? ['--path', '--git', '--registry', '--tag', '--rev', '--version', '--folder'] : []
    let options: map[string, string] = {}
    let name = ''
    let positional = false
    let index: int64 = 1
    let usage = add ? ADD_USAGE : REMOVE_USAGE
    loop index < args.len():
        let arg = args.get(index)
        index += 1
        if not positional and arg in ['--help', '-h']:
            return Ok(EditOptions { name: '', options: options, help: true })
        if not positional and arg == '--':
            positional := true
        else if not positional and arg.starts_with('-'):
            let equals = arg.find('=')
            let key = equals is int64 ? arg.slice(0, equals) : arg
            if key not in flags:
                return Err(manifest_failure('sigil.toml', usage))
            let value = ''
            if equals is int64:
                value := arg.slice(equals + 1, arg.len())
            else:
                if index >= args.len():
                    return Err(manifest_failure('sigil.toml', usage))
                # Keep unrecognized Git values in the manifest validation path.
                let next = args.get(index)
                if not separate_value(next) and (key != '--git' or next in flags or next in ['--', '-h', '--help']):
                    return Err(manifest_failure('sigil.toml', usage))
                value := args.get(index)
                index += 1
            options.set(key, value)
        else:
            if name != '':
                return Err(manifest_failure('sigil.toml', usage))
            name := arg
    if name == '':
        return Err(manifest_failure('sigil.toml', usage))
    return Ok(EditOptions { name: name, options: options })

fn count_present(options: map[string, string], keys: list[string]) -> int64:
    let count: int64 = 0
    for key in keys:
        if options.contains(key):
            count += 1
    return count

fn dependency_value(project: ProjectManifest, settings: EditOptions) -> Result[string, Error]:
    let options = settings.options
    if count_present(options, ['--path', '--git', '--registry']) > 1:
        return Err(manifest_failure(project.filename, 'choose one of --path, --git, and --registry'))
    if count_present(options, ['--tag', '--rev', '--version']) > 1:
        return Err(manifest_failure(project.filename, 'choose one of --tag, --rev, and --version'))
    let local_folder = options.get('--path')
    if local_folder is string:
        if count_present(options, ['--tag', '--rev', '--version', '--folder']) != 0:
            return Err(manifest_failure(project.filename, '--tag, --rev, --version, and --folder do not apply to --path'))
        let absolute = try path.absolute(local_folder)
        let relative = path.relative(absolute, project.root) ?? absolute
        return Ok(''.join(['{ path = ', quote_toml(relative), ' }']))
    let remote = options.get('--git')
    if remote is not string:
        if count_present(options, ['--tag', '--rev', '--folder']) != 0:
            return Err(manifest_failure(project.filename, '--tag, --rev, and --folder need --git'))
        let version = quote_toml(options.get('--version', '*'))
        let registry = options.get('--registry')
        return Ok(registry is string ? ''.join(['{ version = ', version, ', registry = ', quote_toml(registry), ' }']) : version)
    let fields = [`git = {quote_toml(remote)}`]
    for key in ['folder', 'tag', 'rev', 'version']:
        let value = options.get(`--{key}`)
        if value is string:
            fields.append(`{key} = {quote_toml(value)}`)
    return Ok(''.join(['{ ', ', '.join(fields), ' }']))

fn table_header(raw: string) -> Option[string]:
    let text = raw.trim()
    let close = text.find(']')
    if not text.starts_with('[') or close is not int64:
        return None
    let suffix = text.slice(close + 1, text.len()).trim()
    if suffix != '' and not suffix.starts_with('#'):
        return None
    return text.slice(1, close).trim().replace(' ', '')

fn dependency_key(raw: string, name: string) -> bool:
    let equals = raw.find('=')
    if equals is not int64:
        return false
    let key = raw.slice(0, equals).trim()
    return key in [name, `"{name}"`, `'{name}'`]

fn find_slot(lines: list[string], name: string, filename: string) -> Result[DependencySection, SourceFailure]:
    let start: int64 = -1
    let end = lines.len()
    let entry: int64 = -1
    let last: int64 = -1
    for index in 0..lines.len():
        let line = lines.get(index)
        let header = table_header(line)
        if header is string:
            if header == `dependencies.{name}`:
                return Err(manifest_failure(filename, `'{name}' is declared as a [dependencies.{name}] table; edit sigil.toml by hand`))
            if start < 0 and header == 'dependencies':
                start := index
                last := index
            else if start >= 0 and end == lines.len():
                end := index
        else if start >= 0 and end == lines.len():
            if line.trim() != '':
                last := index
            if entry < 0 and dependency_key(line, name):
                entry := index
    return Ok(DependencySection { start: start, end: end, entry: entry, last: last })

fn source_rows(text: string) -> list[string]:
    let rows = text.split('\n')
    let result: list[string] = []
    for at in 0..rows.len():
        let row = rows.get(at)
        if at + 1 < rows.len():
            result.append(`{row}\n`)
        else if row != '':
            result.append(row)
    return result

fn edited_source(filename: string, text: string, name: string, value: Option[string]) -> Result[string, SourceFailure]:
    let rows = source_rows(text)
    let slot = try find_slot(rows, name, filename)
    if slot.entry < 0 and value is None:
        return Err(manifest_failure(filename, `'{name}' is not a dependency`))
    let edit = value is string ? `{name} = {value}\n` : ''
    if slot.start < 0:
        let prefix = text == '' or text.ends_with('\n') ? text : `{text}\n`
        let gap = prefix.trim() == '' ? '' : '\n'
        return Ok(`{prefix}{gap}[dependencies]\n{edit}`)
    let out: list[string] = []
    for index in 0..rows.len():
        if index == slot.entry:
            out.append(edit)
        else:
            let row = rows.get(index)
            out.append(row)
            if slot.entry < 0 and index == slot.last:
                if not row.ends_with('\n'):
                    out.append('\n')
                out.append(edit)
    return Ok(''.join(out))

fn edit(settings: EditOptions, add: bool) -> Result[None, Error]:
    let name = settings.name
    if not package_identifier(name) or name == 'std':
        return Err(manifest_failure('sigil.toml', `'{name}' is not a dependency name`))
    let project = try find_manifest(try path.absolute('.'))
    if project is not ProjectManifest:
        return Err(manifest_failure('sigil.toml', 'no sigil.toml in this folder or above'))
    let folder = canonical_path(project.root) ?? project.root
    let filename = path.join(folder, 'sigil.toml')
    let original = try read_metadata(filename, filename, false)
    if original is not string:
        return Err(manifest_failure(filename, `no sigil.toml in this folder or above`))
    let value: Option[string] = add ? try dependency_value(project, settings) : None
    let changed = try edited_source(filename, original, name, value)
    let manifest = try parse_package_manifest(folder, filename, changed)
    if manifest.dependencies.contains(name) != add:
        return Err(manifest_failure(filename, 'cannot edit sigil.toml; edit it by hand'))
    let lock_root = canonical_path(project.lock_root) ?? project.lock_root
    let updated = ProjectManifest { ...manifest, lock_root: lock_root }
    let patch = ManifestEdit { filename: filename, before: original, after: changed }
    let _ = try sync_packages(updated, edit=patch)
    return Ok(None)

fn apply_edit(settings: EditOptions, add: bool) -> int32:
    if settings.help:
        print(help_text(add ? 'add' : 'remove'))
        return 0
    return match edit(settings, add):
        Ok(_) => 0
        Err(issue) => report_failure(issue)

fn edit_usage(issue: SourceFailure) -> int32:
    let _ = io.stderr().write_line(issue.message)
    return 2

export fn edit_package_command(args: list[string], add: bool) -> int32:
    return match parse_options(args, add):
        Ok(settings) => apply_edit(settings, add)
        Err(issue) => edit_usage(issue)
