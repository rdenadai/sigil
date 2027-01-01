import std.files.fs as fs
from analyzer_comptime_eval import CheckBudget
from analyzer_comptime_math import ConstantValue
from analyzer_scalars import integer_literal, fits_integer
from package_git_tree import package_sha256, compiler_sha256
import std.files.path as path
import std.formats.encoding as encoding
from std.files.io import IoError, IoReason
from analyzer_core import module_initializer_kind
from analyzer_graph import prelude_catalog
from analyzer_records import ModuleExports
from codegen_stdlib import standard_source
from codegen_errors import CodegenError
from source_unit import CompileUnit, analyze_source, parse_source
from unused_std import SyntaxModule, without_unused_std
from compiler_diagnostics import Diagnostic, SourceFailure
from injection_lowering import Injection, Lowered, lower_injection
from injection_model import ModuleInjection
from table_lowering import lower_tables
from shared_fixtures import share_fixtures
from lexer_core import source_lines
from parser_ast import Node, ParseIssue
from parser_decorators import attribute_wrapper
from project_manifest import ProjectManifest, find_manifest
from project_packages import PackageResolution, resolve_packages
from project_paths import canonical_path
from script_manifest import source_manifest

const MAX_SOURCE_BYTES: int64 = 10485760
const MAX_PROJECT_BYTES: int64 = 104857600
const MAX_MODULES: int64 = 256
const ENTRY = '$entry'
const CORE = 'std.language.core'
const TASKS = 'std.concurrent.tasks'
const MATRIX = 'std.numbers.matrix'
const REFINEMENT = 'std.language.refinement'

fn uses_matrices(nodes: list[Node]) -> bool:
    for node in nodes:
        if node.kind == 'MatrixLiteral' or node.token.kind == 'IDENTIFIER' and node.token.value == 'Matrix':
            return true
        if uses_matrices(node.children):
            return true
    return false

# The functions that `@inject` and `Resource[T]` stand for.
fn injection_failure(found: ParseIssue, filename: string, lines: list[string]) -> SourceFailure:
    let token = found.token
    let issue = Diagnostic {
        stage: 'analyzer', message: found.message, code: found.code, help: found.help, line: token.line,
        column: token.column, end_column: token.end_column,
    }
    let detail = `{filename}:{token.line}:{token.column}: {found.message}`
    return SourceFailure { message: detail, filename: filename, lines: lines, entries: [issue] }

fn table_source(nodes: list[Node], filename: string, lines: list[string]) -> Result[list[Node], SourceFailure]:
    return match lower_tables(nodes):
        Ok(lowered) => Ok(lowered)
        Err(found) => Err(injection_failure(found, filename, lines))

fn expanded_source(nodes: list[Node], name: string, filename: string, lines: list[string],
                   dependencies: map[string, ModuleInjection],
                   passes: map[string, Injection]) -> Result[Lowered, SourceFailure]:
    return match lower_injection(nodes, name, dependencies, passes):
        Ok(lowered) => Ok(lowered)
        Err(found) => Err(injection_failure(found, filename, lines))

fn uses_refinements(nodes: list[Node]) -> bool:
    for node in nodes:
        if node.kind == 'RefinementDeclaration' or (node.kind == 'TypeAnnotation' and node.value == 'RefinementError'):
            return true
        if uses_refinements(node.children):
            return true
    return false

fn module_failure(message: string, filename: string, lines: list[string], line: int64 = 0, column: int64 = 0,
                  code: string = 'E0387', help: string = '') -> SourceFailure:
    let issue = Diagnostic { stage: 'analyzer', code: code, message: message, line: line, column: column, help: help }
    let detail = line == 0 ? `{filename}: {message}` : `{filename}:{line}:{column}: {message}`
    return SourceFailure { message: detail, filename: filename, lines: lines, entries: [issue] }

# Attributes wrap their target in the syntax tree. An export under
# @derive or @repr still belongs to the module. Inspect its body normally.
fn module_subject(node: Node) -> Node:
    let subject = node
    loop attribute_wrapper(subject.kind):
        subject := subject.children.get(1)
    return subject

fn declaration(nodes: list[Node], name: string, filename: string, lines: list[string], standard: bool,
               entry: bool) -> Result[None, SourceFailure]:
    let declared: Option[Node] = None
    let duplicate: Option[Node] = None
    for node in nodes:
        if not entry and node.kind == 'MainDeclaration':
            return Err(module_failure('only the entry module can declare main', filename, lines, node.token.line, node.token.column))
        if node.kind == 'ModuleDeclaration':
            if declared is None:
                declared := node
            else if duplicate is None:
                duplicate := node
    if standard and declared is None:
        return Err(module_failure(`standard module must declare 'module {name}'`, filename, lines))
    if duplicate is Node:
        return Err(module_failure('a module can contain only one module declaration', filename, lines,
                                  duplicate.token.line, duplicate.token.column))

    # Visit descendants before resolving any import. A nested module is a
    # declaration error and takes precedence over imports and exports.
    let misplaced: Option[Node] = None
    let pending: list[Node] = []
    for node in nodes:
        if node.kind in ['ModuleDeclaration', 'ImportStatement']:
            continue
        for child in module_subject(node).children:
            pending.append(child)
        loop pending.len() > 0:
            let part = pending.get(pending.len() - 1)
            let _ = pending.pop()
            if part.kind == 'ModuleDeclaration':
                return Err(module_failure('module declarations are only allowed at module scope', filename, lines,
                                          part.token.line, part.token.column))
            if misplaced is None and part.kind in ['ImportStatement', 'ExportDeclaration']:
                misplaced := part
            for child in part.children:
                pending.append(child)
    if declared is Node and declared.value != name:
        let message = `module declaration '{declared.value}' does not match path '{name}'`
        return Err(module_failure(message, filename, lines, declared.token.line, declared.token.column))
    if misplaced is Node:
        # A disallowed initializer has priority over a misplaced import.
        for node in nodes:
            if not module_initializer_kind(module_subject(node).kind):
                let message = `Top-level {node.kind} is not supported during module initialization`
                return Err(module_failure(message, filename, lines, node.token.line, node.token.column,
                                          help='Put it in a function; the program starts at `fn main()`'))
        let subject = misplaced.kind == 'ImportStatement' ? 'imports' : 'exports'
        return Err(module_failure(`{subject} are only allowed at module scope`, filename, lines,
                                  misplaced.token.line, misplaced.token.column))
    return Ok(None)

fn read_source(filename: string, max_bytes: int64) -> Result[string, Error]:
    let info = try fs.info(filename, follow=false)
    if info.kind != 'file':
        return Err(CodegenError { message: `Source must be a regular file: '{filename}'` })
    if info.size > max_bytes:
        return Err(CodegenError { message: `Compiler source size limit exceeded at '{filename}'` })
    let file = try fs.open(filename)
    let contents = file.read_text()
    try file.close()
    return Ok(try contents)

# A module that is read and parsed. All of them are, before the first one is analyzed.
class LoadedModule:
    pub filename: string
    pub lines: list[string]
    pub syntax: SyntaxModule

    fn new(filename: string, lines: list[string], syntax: SyntaxModule):
        self.filename = filename
        self.lines = lines
        self.syntax = syntax

record ModuleSource:
    root: string
    relative: string
    display: string
    package: string = ''

# The native interpreter is linked into the compiler. Its build identity
# replaces the Python evaluator's runtime-library identity. A source change
# invalidates cached numbers, but a warm check can still evaluate new sites.
const CACHE_NAME = '.sigil-comptime-native-v1'

fn fingerprint(parts: list[string]) -> string:
    return match package_sha256(''.join(parts)):
        Ok(digest) => digest
        Err(_) => ''

fn source_stamp(name: string, lines: list[string]) -> string:
    let text = '\n'.join(lines)
    return `{name.len()}:{name}:{text.len()}:{text}`

export fn save_comptime_cache(directory: string, units: list[CompileUnit]) -> Result[None, Error]:
    let parts: list[string] = []
    let entries: list[string] = []
    let used = false
    for unit in units:
        if unit.analysis.comptime_values.len() > 0:
            used := true
    if not used:
        return Ok(None)
    for unit in units:
        parts.append(source_stamp(unit.analysis.module_name, unit.source))
        if unit.analysis.module_name != ENTRY:
            continue
        for site, value in unit.analysis.comptime_values:
            if value.kind in ['int8', 'int32', 'int64']:
                entries.append(`{site} {value.kind} {value.number}`)
    let version = try compiler_sha256()
    let digest = fingerprint(parts)
    if digest != '':
        let content = '\n'.join([version, digest, ...entries])
        try fs.write_text(path.join(directory, CACHE_NAME), content, atomic=true)
    return Ok(None)

fn warm_cache(filename: string) -> Result[list[string], Error]:
    let directory = path.join(path.parent(filename), 'build')
    let info = try fs.info(directory, follow=false)
    if info.kind != 'directory':
        return Ok([])
    let text = try read_source(path.join(directory, CACHE_NAME), 1048576)
    let rows = text.split('\n')
    if rows.len() < 2 or rows.get(0) != (try compiler_sha256()):
        return Ok([])
    return Ok(rows)

class SourceProject:
    pub budget: CheckBudget = CheckBudget()
    pub cached_rows: list[string] = []
    source_stamps: list[string] = []

    fn restore_numbers(self, name: string, lines: list[string]) -> None:
        if not self.budget.warm:
            return
        self.source_stamps.append(source_stamp(name, lines))
        if name != ENTRY:
            return
        let digest = fingerprint(self.source_stamps)
        if digest == '' or digest != self.cached_rows.get(1):
            return
        for index in 2..self.cached_rows.len():
            let fields = self.cached_rows.get(index).split(' ')
            if fields.len() == 3 and fields.get(1) in ['int8', 'int32', 'int64']:
                let written = fields.get(2)
                let negative = written.starts_with('-')
                let magnitude = integer_literal(negative ? written.slice(1, written.len()) : written)
                if magnitude is None:
                    continue
                let number = negative ? -(magnitude ?? 0) : magnitude ?? 0
                if string(number) == written and fits_integer(fields.get(1), number):
                    self.budget.cached.set(fields.get(0), ConstantValue(fields.get(1), number))

    deferred_readers: list[CompileUnit] = []
    root: string
    prelude: map[string, Node]
    capture_types: bool
    manifest: Option[ProjectManifest]
    packages: PackageResolution = PackageResolution()
    package_modules: map[string, string] = {}
    active: set[string] = {}
    analyzed: map[string, ModuleExports] = {}
    loaded_names: set[string] = {}
    injections: map[string, ModuleInjection] = {}
    injection_passes: map[string, Injection] = {}
    loaded: list[LoadedModule] = []
    sources: map[string, string] = {}
    units: list[CompileUnit] = []
    bytes: int64 = 0

    fn new(root: string, prelude: map[string, Node], capture_types: bool, manifest: Option[ProjectManifest]):
        self.root = root
        self.prelude = prelude
        self.capture_types = capture_types
        self.manifest = manifest

    fn read_source(self, filename: string) -> Result[string, Error]:
        return read_source(filename, min(MAX_SOURCE_BYTES, MAX_PROJECT_BYTES - self.bytes))

    fn read_module(self, location: ModuleSource) -> Result[string, Error]:
        let parts = location.relative.split('/')
        let folder = location.root
        for index in 0..(parts.len() - 1):
            folder := path.join(folder, parts.get(index))
            let info = try fs.info(folder, follow=false)
            if info.kind != 'directory':
                return Err(CodegenError { message: `Module path must be a directory: '{folder}'` })
        return self.read_source(path.join(folder, parts.get(parts.len() - 1)))

    fn package_source(self, origin: ProjectManifest, importer: string, name: string, first: string,
                      filename: string, lines: list[string], node: Node) -> Result[ModuleSource, SourceFailure]:
        let owner = self.package_modules.get(importer, '')
        let chosen = self.packages.available.get(first)
        let declared = origin.dependencies.contains(first)
        if owner != '' and first != owner and not declared:
            let message = `package '{owner}' cannot import '{name}': '{first}' is not one of its dependencies`
            let help = `a module of '{owner}' imports its own modules as '{owner}.<module>'`
            return Err(module_failure(message, filename, lines, node.token.line, node.token.column, code='E0341', help=help))
        let root = chosen is ProjectManifest ? chosen.root : ''
        if declared and owner == '':
            for local_path in [first, `{first}.sl`]:
                let candidate = path.join(self.root, local_path)
                if filesystem_entry(candidate) and (canonical_path(candidate) ?? candidate) != root:
                    let message = `local '{local_path}' has the name of the dependency '{first}'`
                    return Err(module_failure(message, filename, lines, node.token.line, node.token.column,
                                               code='E0339', help='rename the local module or the dependency key'))
        if not declared and owner == '':
            let exists = filesystem_entry(path.join(self.root, first)) or filesystem_entry(path.join(self.root, `{first}.sl`))
            if exists or (chosen is not ProjectManifest and not self.packages.pending.contains(first)):
                return Ok(self.local_source(name))
            if first != origin.name:
                let message = `'{first}' is not a dependency of this program`
                let help = `add '{first}' to [dependencies]`
                return Err(module_failure(message, filename, lines, node.token.line, node.token.column, code='E0341', help=help))
        if chosen is not ProjectManifest:
            let message = self.packages.pending.get(first, `dependency '{first}' has no resolution in the native driver`)
            return Err(module_failure(message, filename, lines, node.token.line, node.token.column, code='E0342'))
        if name == first:
            let message = `'{first}' is a package, not a module; import one of its modules, such as '{first}.<module>'`
            return Err(module_failure(message, filename, lines, node.token.line, node.token.column))
        let relative = `{name.slice(first.len() + 1, name.len()).replace('.', '/')}.sl`
        let display = root == self.root ? path.join(root, relative) : `<{first}>/{relative}`
        return Ok(ModuleSource { root: root, relative: relative, display: display, package: first })

    fn local_source(self, name: string) -> ModuleSource:
        let relative = `{name.replace('.', '/')}.sl`
        return ModuleSource { root: self.root, relative: relative, display: path.join(self.root, relative) }

    fn import_path(self, importer: string, filename: string, lines: list[string], node: Node) -> Result[ModuleSource, SourceFailure]:
        let manifest = self.manifest
        if manifest is not ProjectManifest:
            return Ok(self.local_source(node.value))
        let first = node.value.split('.').get(0)
        let owner = self.packages.available.get(self.package_modules.get(importer, ''))
        return self.package_source(owner is ProjectManifest ? owner : manifest, importer, node.value, first, filename, lines, node)

    fn load_import(self, importer: string, filename: string, lines: list[string], node: Node) -> Result[None, Error]:
        let name = node.value
        let line = node.token.line
        let column = node.token.column
        if name == 'std':
            return Err(module_failure('\'std\' is not a module; import a standard module such as \'std.numbers.math\'', filename, lines, line, column))
        if name == CORE:
            return Err(module_failure('every module sees the protocols of \'std.language.core\'; remove the import', filename, lines, line, column))
        let standard = name.starts_with('std.')
        if importer.starts_with('std.') and not standard:
            return Err(module_failure(`standard module '{importer}' cannot import local '{name}'`, filename, lines, line, column))
        let parts = name.split('.')
        if standard and not importer.starts_with('std.') and (parts.len() > 3 or name == 'std.formats.document'):
            return Err(module_failure(`unknown standard module '{name}'`, filename, lines, line, column))
        if standard:
            if self.loaded_names.contains(name):
                return Ok(None)
            let text = standard_source(name)
            if text is not string:
                return Err(module_failure(`unknown standard module '{name}'`, filename, lines, line, column))
            let relative = name.slice(4, name.len()).replace('.', '/')
            return self.load_text(name, `<std>/{relative}.sl`, text)
        let location = try self.import_path(importer, filename, lines, node)
        let was_loaded = self.loaded_names.contains(name)
        if ((was_loaded or self.active.contains(name)) and
            self.package_modules.get(name, '') != location.package):
            let first = name.split('.').get(0)
            let message = `module '{name}' names both a local module and a module of package '{first}'`
            return Err(module_failure(message, filename, lines, node.token.line, node.token.column,
                                       code='E0339', help='rename the local module'))
        if was_loaded:
            return Ok(None)
        self.package_modules.set(name, location.package)
        let physical = path.join(location.root, location.relative)
        let shown = location.display.starts_with('<') ? location.display : location.relative
        return match self.read_module(location):
            Ok(text) => self.load_text(name, location.display, text, source_path=physical)
            Err(issue) => Err(import_failure(issue, name, shown, filename, lines, node))

    pub fn load_text(self, name: string, filename: string, text: string, source_path: string = '') -> Result[None, Error]:
        if self.active.contains(name):
            return Err(CodegenError { message: `Cycle while importing module '{name}'` })
        let physical = source_path == '' ? filename : source_path
        if self.sources.get(physical) is not None:
            return Err(CodegenError { message: `Module source '{filename}' has two names` })
        if self.sources.len() == MAX_MODULES:
            return Err(CodegenError { message: 'Compiler module count limit exceeded' })
        let bytes = encoding.utf8(text).len()
        if bytes > MAX_SOURCE_BYTES or self.bytes + bytes > MAX_PROJECT_BYTES:
            return Err(CodegenError { message: `Compiler source size limit exceeded at '{filename}'` })
        self.bytes += bytes
        self.active.add(name)
        self.sources.set(physical, name)
        let lines = source_lines(text)
        let nodes = try parse_source(lines, filename)
        if name == ENTRY and filename != '<stdin>':
            let folder = self.manifest is None ? path.parent(try path.absolute(filename)) : self.root
            let manifest = try source_manifest(folder, path.name(filename), lines, self.manifest)
            self.manifest := manifest
            if manifest is ProjectManifest:
                self.packages := try resolve_packages(manifest)
            let root = manifest is ProjectManifest ? manifest.root : folder
            nodes := try share_fixtures(nodes, filename, root)
        nodes := try table_source(nodes, filename, lines)
        let declared_name = name == ENTRY ? self.entry_name(filename, nodes) : name
        try declaration(nodes, declared_name, filename, lines, name.starts_with('std.'), name == ENTRY)
        for node in nodes:
            if node.kind == 'ImportStatement':
                try self.load_import(name, filename, lines, node)
        # The injections of a module need those of the modules that it imports.
        let lowered = try expanded_source(nodes, name, filename, lines, self.injections, self.injection_passes)
        self.injections.set(name, lowered.injection)
        for node in lowered.nodes:
            # The hidden import of std is new; every other one is loaded.
            if node.kind == 'ImportStatement' and node.value == TASKS and not self.loaded_names.contains(node.value):
                try self.load_import(name, filename, lines, node)
        nodes := lowered.nodes
        if (name != MATRIX and not self.loaded_names.contains(MATRIX) and (text.contains('m![') or text.contains('Matrix')) and
            uses_matrices(nodes)):
            let dependency = Node('ImportStatement', MATRIX, nodes.get(0).token, [])
            try self.load_import(name, filename, lines, dependency)
        if (name != REFINEMENT and not self.loaded_names.contains(REFINEMENT) and
            (text.contains('where') or text.contains('RefinementError')) and uses_refinements(nodes)):
            let dependency = Node('ImportStatement', REFINEMENT, nodes.get(0).token, [])
            try self.load_import(name, filename, lines, dependency)
        self.loaded_names.add(name)
        self.loaded.append(LoadedModule(filename, lines, SyntaxModule(name, nodes)))
        let _ = self.active.remove(name)
        return Ok(None)

    fn analyze_loaded(self) -> Result[None, Error]:
        let modules: list[SyntaxModule] = []
        for unit in self.loaded:
            modules.append(unit.syntax)
        without_unused_std(modules, self.prelude)
        for unit in self.loaded:
            try self.analyze(unit)
        return Ok(None)

    fn analyze(self, unit: LoadedModule) -> Result[None, Error]:
        let name = unit.syntax.name
        self.restore_numbers(name, unit.lines)
        let compiled = try analyze_source(unit.syntax.body, unit.filename, name, unit.lines, self.analyzed,
                                          self.prelude, self.capture_types, self.budget)
        self.analyzed.set(name, compiled.analysis.exports)
        if compiled.analysis.has_imported_defaults() or compiled.analysis.exports.pending_purity:
            self.deferred_readers.append(compiled)
        if self.capture_types:
            compiled.is_dependency := name.starts_with('std.') or self.package_modules.get(name, '') != ''
            let manifest = self.manifest
            if name == ENTRY and manifest is ProjectManifest:
                compiled.verification_root := manifest.root
                compiled.verification_solver := manifest.verification_solver
                compiled.verification_strict := manifest.verification_strict
            self.units.append(compiled)
        return Ok(None)

    fn entry_name(self, filename: string, nodes: list[Node]) -> string:
        let manifest = self.manifest
        if manifest is not ProjectManifest:
            return path.stem(filename)
        let relative = path.relative(filename, self.root) ?? path.name(filename)
        let written = relative.slice(0, relative.len() - path.extension(relative).len()).replace('/', '.')
        if manifest.name != '':
            let qualified = `{manifest.name}.{written}`
            for node in nodes:
                if node.kind == 'ModuleDeclaration' and node.value == qualified:
                    return qualified
        return written

    # Load the program of an entry module with this text, and analyze it.
    pub fn load_program(self, filename: string, text: string) -> Result[None, Error]:
        try self.load_text(ENTRY, filename, text)
        return self.analyze_loaded()

    pub fn load_entry(self, filename: string) -> Result[None, Error]:
        return self.load_program(filename, try self.read_source(filename))

    pub fn ordered(self) -> Result[list[CompileUnit], Error]:
        # Keep the reader's source location even in check-only mode.
        for reader in self.deferred_readers:
            if reader.analysis.has_imported_defaults():
                reader.analysis.report_stale_callable_defaults()
            reader.analysis.report_module_reads()
            if reader.analysis.errors.len() > 0:
                let issue = reader.analysis.errors.get(0)
                let token = issue.token
                let entry = Diagnostic {
                    stage: 'analyzer', message: issue.message, code: issue.code, line: token.line,
                    column: token.column, end_column: token.end_column, note: issue.note, help: issue.help,
                }
                return Err(SourceFailure {
                    message: issue.message, filename: reader.filename, lines: reader.source, entries: [entry]
                })
        return Ok(self.units)

fn import_failure(issue: Error, name: string, relative: string, filename: string, lines: list[string], node: Node) -> SourceFailure:
    let message = `cannot resolve module '{name}': {issue.message}`
    if issue is IoError:
        if issue.reason == IoReason.NotFound:
            message := `module '{name}' not found at '{relative}'`
    return module_failure(message, filename, lines, node.token.line, node.token.column)

fn filesystem_entry(filename: string) -> bool:
    return match fs.info(filename, follow=false):
        Ok(_) => true
        Err(_) => false

export fn load_project(filename: string, capture_types: bool = true,
                       replacement: Option[string] = None, checking: bool = false) -> Result[list[CompileUnit], Error]:
    let source = path.normalize(filename)
    let absolute = path.normalize(try path.absolute(source))
    let manifest = try manifest_for(absolute, source)
    let root = manifest is ProjectManifest ? manifest.root : path.parent(source)
    let project = try project_with_prelude(root, capture_types, manifest)
    if checking:
        project.budget.checking := true
        project.cached_rows := match warm_cache(absolute):
            Ok(rows) => rows
            Err(_) => []
        project.budget.warm := project.cached_rows.len() >= 2
    let entry = manifest is ProjectManifest ? absolute : source
    let loaded = replacement is string ? project.load_program(entry, replacement) : project.load_entry(entry)
    try mark_project_failure(loaded, manifest)
    return project.ordered()

fn mark_project_failure(loaded: Result[None, Error], manifest: Option[ProjectManifest]) -> Result[None, Error]:
    if manifest is not ProjectManifest:
        return loaded
    return match loaded:
        Ok(_) => loaded
        Err(problem) => with_project_root(loaded, problem, manifest.root)

fn with_project_root(loaded: Result[None, Error], problem: Error, root: string) -> Result[None, Error]:
    if problem is SourceFailure:
        return Err(SourceFailure { ...problem, project_root: root })
    return loaded

fn manifest_for(absolute: string, source: string) -> Result[Option[ProjectManifest], SourceFailure]:
    return match find_manifest(path.parent(absolute)):
        Ok(manifest) => Ok(manifest)
        Err(problem) => Err(append_entry_syntax(problem, source))

fn append_entry_syntax(failure: SourceFailure, filename: string) -> SourceFailure:
    return match read_source(filename, MAX_SOURCE_BYTES):
        Ok(text) => append_parser_failure(failure, path.name(filename), text)
        Err(_) => failure

fn append_parser_failure(failure: SourceFailure, filename: string, text: string) -> SourceFailure:
    return match parse_source(source_lines(text), filename):
        Ok(_) => failure
        Err(problem) => append_diagnostics(failure, filename, problem.entries)

fn append_diagnostics(failure: SourceFailure, filename: string, entries: list[Diagnostic]) -> SourceFailure:
    let combined: list[Diagnostic] = []
    for issue in failure.entries:
        combined.append(issue)
    for issue in entries:
        combined.append(Diagnostic { ...issue, filename: filename })
    return SourceFailure { ...failure, entries: combined }

export fn load_project_text(filename: string, text: string) -> Result[list[CompileUnit], Error]:
    let project = try project_with_prelude(path.parent(filename), true)
    try project.load_program(filename, text)
    return project.ordered()

fn project_with_prelude(root: string, capture_types: bool, manifest: Option[ProjectManifest] = None) -> Result[SourceProject, Error]:
    let source = standard_source(CORE)
    if source is not string:
        return Err(CodegenError { message: 'The compiler is missing its standard prelude' })
    let nodes = try parse_source(source_lines(source), '<std>/language/core.sl')
    return Ok(SourceProject(root, prelude_catalog(nodes), capture_types, manifest))
