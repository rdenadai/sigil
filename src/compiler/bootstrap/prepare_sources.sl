import std.files.fs as fs
import std.files.path as path
import std.system.env as env
from std.files.io import IoError

fn copy_bytes(source: string, destination: string) -> Result[None, IoError]:
    return fs.write_bytes(destination, try fs.read_bytes(source))

fn escaped_source(source: string) -> string:
    return source.replace('\\', '\\\\').replace('\'', '\\\'').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t').replace('\0', '\\0')

fn bundle_standard_sources(root: string, destination: string) -> Result[None, IoError]:
    let files: list[string] = []
    for filename in try fs.walk(root):
        if filename.ends_with('.sl') and fs.is_file(filename):
            let relative = path.relative(filename, root) ?? ''
            if relative != '':
                # Compare path components in the same order as the reference source preparer.
                files.append(relative.replace('/', '\0'))
    files.sort()
    let lines = ['export fn standard_source(name: string) -> Option[string]:', '    return match name:']
    for key in files:
        let relative = key.replace('\0', '/')
        let name = relative.slice(0, relative.len() - 3).replace('/', '.')
        let content = escaped_source(try fs.read_text(path.join(root, relative)))
        lines.append(`        'std.{name}' => '{content}'`)
    lines.append('        _ => None')
    lines.append('')
    return fs.write_text(destination, '\n'.join(lines))

fn copy_stage(stage: string, destination: string) -> Result[None, IoError]:
    for entry in try fs.glob(path.join(stage, '*')):
        if fs.is_file(entry) and entry.ends_with('.sl'):
            try copy_bytes(entry, path.join(destination, path.name(entry)))
        else if fs.is_dir(entry):
            let fragments = try fs.glob(path.join(entry, '*.sl.inc'))
            if fragments.len() > 0:
                let pieces: list[string] = []
                for fragment in fragments:
                    pieces.append(try fs.read_text(fragment))
                let name = path.name(entry)
                try fs.write_text(path.join(destination, `{name}.sl`), '\n'.join(pieces))
    return Ok(None)

fn project_version(manifest: string) -> string:
    for line in manifest.split('\n'):
        if line.starts_with('version = "'):
            return line.split('"').get(1)
    return 'unknown'

# The version has one source, pyproject.toml. The build script names the source commit.
fn bundle_version(root: string, destination: string) -> Result[None, IoError]:
    let version = project_version(try fs.read_text(path.join(root, 'pyproject.toml')))
    let revision = env.get('SIGIL_SOURCE_REVISION') ?? 'unknown'
    let lines = ['export fn compiler_version() -> string:', `    return '{escaped_source(version)}'`, '',
                 'export fn source_revision() -> string:', `    return '{escaped_source(revision)}'`, '']
    return fs.write_text(destination, '\n'.join(lines))

fn prepare(root: string, destination: string) -> Result[None, IoError]:
    try fs.make_dir(destination)
    let source = path.join(root, 'src/compiler/sigil')
    for stage in try fs.glob(path.join(source, '*')):
        if fs.is_dir(stage):
            try copy_stage(stage, destination)
    try bundle_standard_sources(path.join(root, 'src/std'), path.join(destination, 'codegen_stdlib.sl'))
    try bundle_version(root, path.join(destination, 'version_info.sl'))
    return copy_bytes(path.join(root, 'src/compiler/bootstrap/analyzer_c_names.sl'), path.join(destination, 'analyzer_c_names.sl'))

fn main() -> int32:
    let args = env.args()
    if args.len() != 2:
        print('usage: prepare_sources REPO_ROOT NEW_OUTPUT_DIR')
        return 2
    return match prepare(args.get(0), args.get(1)):
        Ok(_) => 0
        Err(problem) => show_error(problem)

fn show_error(problem: IoError) -> int32:
    print(problem.message)
    return 1
