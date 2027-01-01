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

# A numbered fragment is a part of a module. Other `.sl.inc` files are stubs of the stage-zero build.
fn is_fragment(filename: string) -> bool:
    let name = path.name(filename)
    return name.ends_with('.sl.inc') and name.slice(0, 1) in '0123456789'

fn holds_fragments(folder: string) -> Result[bool, IoError]:
    for entry in try fs.glob(path.join(folder, '*')):
        if fs.is_file(entry) and is_fragment(entry):
            return Ok(true)
    return Ok(false)

# The folder of a module can group its fragments in folders: their file names give the order.
fn join_fragments(folder: string, destination: string) -> Result[None, IoError]:
    let keys: list[string] = []
    for filename in try fs.walk(folder):
        if is_fragment(filename) and fs.is_file(filename):
            keys.append(`{path.name(filename)}\0{filename}`)
    keys.sort()
    let pieces: list[string] = []
    for key in keys:
        pieces.append(try fs.read_text(key.split('\0').get(1)))
    return fs.write_text(destination, '\n'.join(pieces))

# A folder with numbered fragments is one module. Other folders only group modules by domain.
fn copy_modules(folder: string, destination: string) -> Result[None, IoError]:
    for entry in try fs.glob(path.join(folder, '*')):
        if fs.is_file(entry) and entry.ends_with('.sl'):
            try copy_bytes(entry, path.join(destination, path.name(entry)))
        else if fs.is_dir(entry):
            if try holds_fragments(entry):
                try join_fragments(entry, path.join(destination, `{path.name(entry)}.sl`))
            else:
                try copy_modules(entry, destination)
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
            try copy_modules(stage, destination)
    try bundle_standard_sources(path.join(root, 'src/std'), path.join(destination, 'codegen_stdlib.sl'))
    try bundle_version(root, path.join(destination, 'version_info.sl'))
    return copy_bytes(path.join(root, 'src/compiler/bootstrap/analyzer_c_names.sl'), path.join(destination, 'analyzer_c_names.sl'))

# The tests of the compiler import its modules, so they go into the same folder (tools/compiler_tests.sl).
fn add_tests(folder: string, destination: string) -> Result[None, IoError]:
    for filename in try fs.glob(path.join(folder, '*_test.sl')):
        try copy_bytes(filename, path.join(destination, path.name(filename)))
    return Ok(None)

fn prepare_with_tests(root: string, destination: string, tests: Option[string]) -> Result[None, IoError]:
    try prepare(root, destination)
    if tests is string:
        try add_tests(path.join(root, tests), destination)
    return Ok(None)

fn main() -> int32:
    let args = env.args()
    if args.len() != 2 and args.len() != 3:
        print('usage: prepare_sources REPO_ROOT NEW_OUTPUT_DIR [TESTS_DIR]')
        return 2
    let tests: Option[string] = None
    if args.len() == 3:
        tests := args.get(2)
    return match prepare_with_tests(args.get(0), args.get(1), tests):
        Ok(_) => 0
        Err(problem) => show_error(problem)

fn show_error(problem: IoError) -> int32:
    print(problem.message)
    return 1
