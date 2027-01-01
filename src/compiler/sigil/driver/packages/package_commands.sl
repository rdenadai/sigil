from cli_help import help_text
from compiler_diagnostics import report_failure
import std.files.fs as fs
import std.files.io as io
import std.files.path as path
from package_edit import edit_package_command
from package_fetch import PackageSync, fetch_command, package_target, sync_packages
from package_publish import publish_command
from project_lock import pinned_source
from project_manifest import ProjectManifest, manifest_failure, package_identifier
from command_values import separate_value

const NEW_USAGE = 'usage: sigil new FOLDER'
const TREE_USAGE = 'usage: sigil tree [project folder or script]'
const UPDATE_USAGE = 'usage: sigil update [--target PROJECT] [PACKAGE ...]'

fn command_error(message: string) -> int32:
    let _ = io.stderr().write_line(`Error: {message}`)
    return 1

fn usage_error(usage: string) -> int32:
    let _ = io.stderr().write_line(usage)
    return 2

fn write_template(folder: string, filename: string, contents: string) -> Result[None, Error]:
    let stream = try fs.create_new(path.join(folder, filename))
    let written = stream.write(contents)
    let closed = stream.close()
    try written
    try closed
    return Ok(None)

fn new_package(target: string) -> Result[None, Error]:
    let name = path.name(target)
    if not package_identifier(name):
        return Err(manifest_failure(target, `'{name}' is not a package name; use an identifier such as my_app`))
    let exists = match fs.info(target, follow=false):
        Ok(_) => true
        Err(_) => false
    if exists:
        return Err(manifest_failure(target, `'{target}' already exists`))
    try fs.make_dir(path.parent(target), parents=true)
    try fs.make_dir(target)
    try write_template(target, 'sigil.toml', `[package]\nname = "{name}"\nversion = "0.1.0"\n`)
    try write_template(target, 'main.sl', 'fn main() -> None:\n    print(\'hello, world\')\n')
    try write_template(target, '.gitignore', 'build/\n')
    print(`Created package '{name}' in {target}`)
    return Ok(None)

fn new_command(args: list[string]) -> int32:
    let target = ''
    let positional = false
    for index in 1..args.len():
        let arg = args.get(index)
        if not positional and arg in ['--help', '-h']:
            print(help_text('new'))
            return 0
        if not positional and arg == '--':
            positional := true
        else if (not positional and arg.starts_with('-')) or target != '':
            return usage_error(NEW_USAGE)
        else:
            target := arg
    if target == '':
        return usage_error(NEW_USAGE)
    return match new_package(target):
        Ok(_) => 0
        Err(issue) => report_failure(issue)

fn tree_dependencies(sync: PackageSync, manifest: ProjectManifest, prefix: string,
                     shown: set[string], lines: list[string]) -> None:
    let names = manifest.dependencies.keys()
    names.sort()
    for name in names:
        let entry = sync.resolution.entries.get(name)
        let child = sync.resolution.manifests.get(name)
        if entry is not None and child is ProjectManifest:
            let source = entry.source
            if source.starts_with('registry+'):
                let index = pinned_source(source)
                source := `index {index.slice(9, index.len())}`
            let version = entry.version == '' ? '' : ` {entry.version}`
            let repeated = shown.contains(name)
            let marker = repeated and child.dependencies.len() != 0 ? ' (*)' : ''
            lines.append(`{prefix}{name}{version} ({source}){marker}`)
            if not repeated:
                shown.add(name)
                tree_dependencies(sync, child, `{prefix}  `, shown, lines)

fn print_tree(project: ProjectManifest, sync: PackageSync) -> int32:
    let roots = project.members is None ? [project] : sync.roots
    let lines: list[string] = []
    for root in roots:
        let name = root.name == '' ? root.filename : root.name
        lines.append(root.version == '' ? name : `{name} {root.version}`)
        let shown: set[string] = {}
        tree_dependencies(sync, root, '  ', shown, lines)
    if lines.len() != 0:
        print('\n'.join(lines))
    return 0

fn tree(target: string) -> Result[int32, Error]:
    let project = try package_target(target)
    return Ok(print_tree(project, try sync_packages(project)))

fn tree_command(args: list[string]) -> int32:
    let target = ''
    let positional = false
    for index in 1..args.len():
        let arg = args.get(index)
        if not positional and arg in ['--help', '-h']:
            print(help_text('tree'))
            return 0
        if not positional and arg == '--':
            positional := true
        else if (not positional and arg.starts_with('-')) or target != '':
            return usage_error(TREE_USAGE)
        else:
            target := arg
    return match tree(target == '' ? '.' : target):
        Ok(status) => status
        Err(issue) => report_failure(issue)

fn update(target: string, names: list[string]) -> Result[int32, Error]:
    let project = try package_target(target)
    let sync = try sync_packages(project, refresh=names, refresh_all=names.len() == 0)
    names.sort()
    for name in names:
        if not sync.resolution.entries.contains(name):
            return Ok(command_error(`'{name}' is not a dependency`))
    return Ok(0)

fn update_command(args: list[string]) -> int32:
    let target = '.'
    let names: list[string] = []
    let positional = false
    let index: int64 = 1
    loop index < args.len():
        let arg = args.get(index)
        index += 1
        if not positional and arg in ['--help', '-h']:
            print(help_text('update'))
            return 0
        if not positional and arg == '--':
            positional := true
        else if not positional and arg == '--target':
            if index >= args.len() or not separate_value(args.get(index)):
                return usage_error(UPDATE_USAGE)
            target := args.get(index)
            index += 1
        else if not positional and arg.starts_with('--target='):
            target := arg.slice(9, arg.len())
        else if not positional and arg.starts_with('-'):
            return usage_error(UPDATE_USAGE)
        else:
            names.append(arg)
    return match update(target, names):
        Ok(status) => status
        Err(issue) => report_failure(issue)

export fn is_package_command(name: string) -> bool:
    return name in ['new', 'fetch', 'tree', 'update', 'add', 'remove', 'publish']

export fn package_command(args: list[string]) -> int32:
    return match args.get(0):
        'new' => new_command(args)
        'fetch' => fetch_command(args)
        'tree' => tree_command(args)
        'update' => update_command(args)
        'add' => edit_package_command(args, true)
        'remove' => edit_package_command(args, false)
        'publish' => publish_command(args)
        _ => 2
