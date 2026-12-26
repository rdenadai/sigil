import std.files.fs as fs
import std.files.path as path
from analyzer_records import ModuleExports
from codegen_errors import CodegenError
from codegen_unit import CompileUnit, analyze_source, parse_source

const MAX_SOURCE_BYTES: int64 = 10485760
const MAX_PROJECT_BYTES: int64 = 104857600
const MAX_MODULES: int64 = 256

class SourceProject:
    root: string
    active: set[string] = {}
    analyzed: map[string, ModuleExports] = {}
    sources: map[string, string] = {}
    units: list[CompileUnit] = []
    bytes: int64 = 0

    fn new(root: string):
        self.root = root

    fn read_source(self, filename: string) -> Result[string, Error]:
        let info = try fs.info(filename, follow=false)
        if info.kind != 'file':
            return Err(CodegenError { message: `Source must be a regular file: '{filename}'` })
        if info.size > MAX_SOURCE_BYTES or self.bytes + info.size > MAX_PROJECT_BYTES:
            return Err(CodegenError { message: `Compiler source size limit exceeded at '{filename}'` })
        let file = try fs.open(filename)
        let contents = file.read_text()
        try file.close()
        let text = try contents
        if text.len() > MAX_SOURCE_BYTES or self.bytes + text.len() > MAX_PROJECT_BYTES:
            return Err(CodegenError { message: `Compiler source size limit exceeded at '{filename}'` })
        self.bytes += text.len()
        return Ok(text)

    fn resolve(self, name: string) -> Result[string, Error]:
        if name == 'std' or name.starts_with('std.'):
            return Err(CodegenError { message: `Native project compilation has no standard module loader for '{name}'` })
        let parts = name.split('.')
        let folder = self.root
        for index in 0..(parts.len() - 1):
            folder := path.join(folder, parts.get(index))
            let info = try fs.info(folder, follow=false)
            if info.kind != 'directory':
                return Err(CodegenError { message: `Module path must be a directory: '{folder}'` })
        return Ok(path.join(folder, `{parts.get(parts.len() - 1)}.sl`))

    pub fn load(self, name: string, filename: string) -> Result[None, Error]:
        if self.analyzed.get(name) is not None:
            return Ok(None)
        if self.active.contains(name):
            return Err(CodegenError { message: `Cycle while importing module '{name}'` })
        if self.sources.get(filename) is not None:
            return Err(CodegenError { message: `Module source '{filename}' has two names` })
        if self.sources.len() == MAX_MODULES:
            return Err(CodegenError { message: 'Compiler module count limit exceeded' })
        self.active.add(name)
        self.sources.set(filename, name)
        let text = try self.read_source(filename)
        let nodes = try parse_source(text, filename)
        for node in nodes:
            if node.kind == 'ImportStatement':
                let target = try self.resolve(node.value)
                try self.load(node.value, target)
        let compiled = try analyze_source(nodes, filename, name, self.analyzed)
        self.analyzed.set(name, compiled.analysis.exports)
        self.units.append(compiled)
        let _ = self.active.remove(name)
        return Ok(None)

    pub fn ordered(self) -> list[CompileUnit]:
        return self.units

export fn load_project(filename: string) -> Result[list[CompileUnit], Error]:
    let source = path.normalize(filename)
    let project = SourceProject(path.parent(source))
    try project.load(path.stem(source), source)
    return Ok(project.ordered())
