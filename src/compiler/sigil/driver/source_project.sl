import std.files.fs as fs
import std.files.path as path
import std.formats.encoding as encoding
from std.files.io import IoError, IoReason
from analyzer_graph import prelude_catalog
from analyzer_records import ModuleExports
from codegen_stdlib import standard_source
from codegen_errors import CodegenError
from source_unit import CompileUnit, analyze_source, parse_source
from compiler_diagnostics import Diagnostic, SourceFailure
from lexer_core import source_lines
from parser_ast import Node

const MAX_SOURCE_BYTES: int64 = 10485760
const MAX_PROJECT_BYTES: int64 = 104857600
const MAX_MODULES: int64 = 256
const ENTRY = '$entry'
const CORE = 'std.language.core'

fn module_failure(message: string, filename: string, lines: list[string], line: int64 = 0, column: int64 = 0) -> SourceFailure:
    let issue = Diagnostic { stage: 'analyzer', code: 'E0387', message: message, line: line, column: column }
    let detail = line == 0 ? `{filename}: {message}` : `{filename}:{line}:{column}: {message}`
    return SourceFailure { message: detail, filename: filename, lines: lines, entries: [issue] }

fn declaration(nodes: list[Node], name: string, filename: string, lines: list[string], standard: bool,
               entry: bool) -> Result[None, SourceFailure]:
    let seen = false
    for node in nodes:
        if not entry and node.kind == 'MainDeclaration':
            return Err(module_failure('only the entry module can declare main', filename, lines, node.token.line, node.token.column))
        if node.kind == 'ModuleDeclaration':
            if seen:
                return Err(module_failure('a module can contain only one module declaration', filename, lines, node.token.line, node.token.column))
            if node.value != name:
                let message = `module declaration '{node.value}' does not match path '{name}'`
                return Err(module_failure(message, filename, lines, node.token.line, node.token.column))
            seen := true
    if standard and not seen:
        return Err(module_failure(`standard module must declare 'module {name}'`, filename, lines))
    return Ok(None)

class SourceProject:
    root: string
    prelude: map[string, Node]
    capture_types: bool
    active: set[string] = {}
    analyzed: map[string, ModuleExports] = {}
    sources: map[string, string] = {}
    units: list[CompileUnit] = []
    bytes: int64 = 0

    fn new(root: string, prelude: map[string, Node], capture_types: bool):
        self.root = root
        self.prelude = prelude
        self.capture_types = capture_types

    fn read_source(self, filename: string) -> Result[string, Error]:
        let info = try fs.info(filename, follow=false)
        if info.kind != 'file':
            return Err(CodegenError { message: `Source must be a regular file: '{filename}'` })
        if info.size > MAX_SOURCE_BYTES or self.bytes + info.size > MAX_PROJECT_BYTES:
            return Err(CodegenError { message: `Compiler source size limit exceeded at '{filename}'` })
        let file = try fs.open(filename)
        let contents = file.read_text()
        try file.close()
        return Ok(try contents)

    fn read_local_module(self, relative: string) -> Result[string, Error]:
        let parts = relative.split('/')
        let folder = self.root
        for index in 0..(parts.len() - 1):
            folder := path.join(folder, parts.get(index))
            let info = try fs.info(folder, follow=false)
            if info.kind != 'directory':
                return Err(CodegenError { message: `Module path must be a directory: '{folder}'` })
        return self.read_source(path.join(folder, parts.get(parts.len() - 1)))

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
        if self.analyzed.get(name) is not None:
            return Ok(None)
        if standard:
            let text = standard_source(name)
            if text is not string:
                return Err(module_failure(`unknown standard module '{name}'`, filename, lines, line, column))
            let relative = name.slice(4, name.len()).replace('.', '/')
            return self.load_text(name, `<std>/{relative}.sl`, text)
        let relative = `{name.replace('.', '/')}.sl`
        return match self.read_local_module(relative):
            Ok(text) => self.load_text(name, path.join(self.root, relative), text)
            Err(issue) => Err(import_failure(issue, name, relative, filename, lines, node))

    pub fn load_text(self, name: string, filename: string, text: string) -> Result[None, Error]:
        if self.active.contains(name):
            return Err(CodegenError { message: `Cycle while importing module '{name}'` })
        if self.sources.get(filename) is not None:
            return Err(CodegenError { message: `Module source '{filename}' has two names` })
        if self.sources.len() == MAX_MODULES:
            return Err(CodegenError { message: 'Compiler module count limit exceeded' })
        let bytes = encoding.utf8(text).len()
        if bytes > MAX_SOURCE_BYTES or self.bytes + bytes > MAX_PROJECT_BYTES:
            return Err(CodegenError { message: `Compiler source size limit exceeded at '{filename}'` })
        self.bytes += bytes
        self.active.add(name)
        self.sources.set(filename, name)
        let lines = source_lines(text)
        let nodes = try parse_source(lines, filename)
        let declared_name = name == ENTRY ? path.stem(filename) : name
        try declaration(nodes, declared_name, filename, lines, name.starts_with('std.'), name == ENTRY)
        for node in nodes:
            if node.kind == 'ImportStatement':
                try self.load_import(name, filename, lines, node)
        let compiled = try analyze_source(nodes, filename, name, lines, self.analyzed, self.prelude, self.capture_types)
        self.analyzed.set(name, compiled.analysis.exports)
        if self.capture_types:
            self.units.append(compiled)
        let _ = self.active.remove(name)
        return Ok(None)

    pub fn load_entry(self, filename: string) -> Result[None, Error]:
        return self.load_text(ENTRY, filename, try self.read_source(filename))

    pub fn ordered(self) -> list[CompileUnit]:
        return self.units

fn import_failure(issue: Error, name: string, relative: string, filename: string, lines: list[string], node: Node) -> SourceFailure:
    let message = `cannot resolve module '{name}': {issue.message}`
    if issue is IoError:
        if issue.reason == IoReason.NotFound:
            message := `module '{name}' not found at '{relative}'`
    return module_failure(message, filename, lines, node.token.line, node.token.column)

export fn load_project(filename: string, capture_types: bool = true) -> Result[list[CompileUnit], Error]:
    let source = path.normalize(filename)
    let project = try project_with_prelude(path.parent(source), capture_types)
    try project.load_entry(source)
    return Ok(project.ordered())

export fn load_project_text(filename: string, text: string) -> Result[list[CompileUnit], Error]:
    let project = try project_with_prelude(path.parent(filename), true)
    try project.load_text(ENTRY, filename, text)
    return Ok(project.ordered())

fn project_with_prelude(root: string, capture_types: bool) -> Result[SourceProject, Error]:
    let source = standard_source(CORE)
    if source is not string:
        return Err(CodegenError { message: 'The compiler is missing its standard prelude' })
    let nodes = try parse_source(source_lines(source), '<std>/language/core.sl')
    return Ok(SourceProject(root, prelude_catalog(nodes), capture_types))
