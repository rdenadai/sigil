import std.files.fs as fs
import std.files.path as path
import std.formats.encoding as encoding
from analyzer_graph import prelude_catalog
from analyzer_records import ModuleExports
from codegen_stdlib import standard_source
from codegen_errors import CodegenError
from codegen_unit import CompileUnit, analyze_source, parse_source
from parser_ast import Node

const MAX_SOURCE_BYTES: int64 = 10485760
const MAX_PROJECT_BYTES: int64 = 104857600
const MAX_MODULES: int64 = 256
const ENTRY = '$entry'
const CORE = 'std.language.core'

fn declaration(nodes: list[Node], name: string, filename: string, standard: bool) -> Result[None, CodegenError]:
    let seen = false
    for node in nodes:
        if node.kind == 'ModuleDeclaration':
            if seen:
                return Err(CodegenError { message: `{filename}:{node.token.line}:{node.token.column}: a module can contain only one module declaration` })
            if node.value != name:
                return Err(CodegenError { message: `{filename}:{node.token.line}:{node.token.column}: module declaration '{node.value}' does not match path '{name}'` })
            seen := true
    if standard and not seen:
        return Err(CodegenError { message: `{filename}: standard module must declare 'module {name}'` })
    return Ok(None)

class SourceProject:
    root: string
    prelude: map[string, Node]
    active: set[string] = {}
    analyzed: map[string, ModuleExports] = {}
    sources: map[string, string] = {}
    units: list[CompileUnit] = []
    bytes: int64 = 0

    fn new(root: string, prelude: map[string, Node]):
        self.root = root
        self.prelude = prelude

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

    fn local_path(self, name: string) -> Result[string, Error]:
        let parts = name.split('.')
        let folder = self.root
        for index in 0..(parts.len() - 1):
            folder := path.join(folder, parts.get(index))
            let info = try fs.info(folder, follow=false)
            if info.kind != 'directory':
                return Err(CodegenError { message: `Module path must be a directory: '{folder}'` })
        return Ok(path.join(folder, `{parts.get(parts.len() - 1)}.sl`))

    fn load_import(self, importer: string, filename: string, node: Node) -> Result[None, Error]:
        let name = node.value
        let location = `{filename}:{node.token.line}:{node.token.column}`
        if name == 'std':
            return Err(CodegenError { message: `{location}: 'std' is not a module; import a standard module such as 'std.numbers.math'` })
        if name == CORE:
            return Err(CodegenError { message: `{location}: every module sees the protocols of 'std.language.core'; remove the import` })
        let standard = name.starts_with('std.')
        if importer.starts_with('std.') and not standard:
            return Err(CodegenError { message: `{location}: standard module '{importer}' cannot import local '{name}'` })
        let parts = name.split('.')
        if standard and not importer.starts_with('std.') and (parts.len() > 3 or name == 'std.formats.document'):
            return Err(CodegenError { message: `{location}: unknown standard module '{name}'` })
        if self.analyzed.get(name) is not None:
            return Ok(None)
        if standard:
            let text = standard_source(name)
            if text is not string:
                return Err(CodegenError { message: `{location}: unknown standard module '{name}'` })
            let relative = name.slice(4, name.len()).replace('.', '/')
            return self.load_text(name, `<std>/{relative}.sl`, text)
        let target = try self.local_path(name)
        return self.load_text(name, target, try self.read_source(target))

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
        let nodes = try parse_source(text, filename)
        let declared_name = name == ENTRY ? path.stem(filename) : name
        try declaration(nodes, declared_name, filename, name.starts_with('std.'))
        for node in nodes:
            if node.kind == 'ImportStatement':
                try self.load_import(name, filename, node)
        let compiled = try analyze_source(nodes, filename, name, text, self.analyzed, self.prelude)
        self.analyzed.set(name, compiled.analysis.exports)
        self.units.append(compiled)
        let _ = self.active.remove(name)
        return Ok(None)

    pub fn load_entry(self, filename: string) -> Result[None, Error]:
        return self.load_text(ENTRY, filename, try self.read_source(filename))

    pub fn ordered(self) -> list[CompileUnit]:
        return self.units

export fn load_project(filename: string) -> Result[list[CompileUnit], Error]:
    let source = path.normalize(filename)
    let project = try project_with_prelude(path.parent(source))
    try project.load_entry(source)
    return Ok(project.ordered())

export fn load_project_text(filename: string, text: string) -> Result[list[CompileUnit], Error]:
    let project = try project_with_prelude(path.parent(filename))
    try project.load_text(ENTRY, filename, text)
    return Ok(project.ordered())

fn project_with_prelude(root: string) -> Result[SourceProject, Error]:
    let source = standard_source(CORE)
    if source is not string:
        return Err(CodegenError { message: 'The compiler is missing its standard prelude' })
    let nodes = try parse_source(source, '<std>/language/core.sl')
    return Ok(SourceProject(root, prelude_catalog(nodes)))
