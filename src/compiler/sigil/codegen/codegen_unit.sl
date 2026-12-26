from analyzer_core import ScalarAnalysis
from analyzer_records import ModuleExports
from codegen_errors import CodegenError
from lexer_core import scan, source_lines
from parser_ast import Node
from parser_core import Parser

export class CompileUnit:
    pub filename: string
    pub nodes: list[Node]
    pub analysis: ScalarAnalysis

    fn new(filename: string, nodes: list[Node], analysis: ScalarAnalysis):
        self.filename = filename
        self.nodes = nodes
        self.analysis = analysis

export fn parse_source(source: string, filename: string) -> Result[list[Node], CodegenError]:
    let lexed = scan(source_lines(source))
    if lexed.errors.len() != 0:
        let issue = lexed.errors.get(0)
        return Err(CodegenError { message: `{filename}:{issue.line}:{issue.column}: {issue.message}` })
    let parsed = Parser(lexed.tokens).parse()
    if parsed.errors.len() != 0:
        let issue = parsed.errors.get(0)
        return Err(CodegenError { message: `{filename}:{issue.token.line}:{issue.token.column}: {issue.message}` })
    return Ok(parsed.nodes)

export fn analyze_source(nodes: list[Node], filename: string, name: string,
                         imports: map[string, ModuleExports]) -> Result[CompileUnit, CodegenError]:
    let analyzed = ScalarAnalysis()
    analyzed.module_name := name
    analyzed.modules := imports
    analyzed.capture_types := true
    analyzed.analyze(nodes)
    if analyzed.errors.len() != 0:
        let issue = analyzed.errors.get(0)
        return Err(CodegenError { message: `{filename}:{issue.token.line}:{issue.token.column} {issue.code}: {issue.message}` })
    let missing = analyzed.unsupported
    if missing is not None:
        let anchor = missing ?? nodes.get(0).token
        return Err(CodegenError { message: `{filename}:{anchor.line}:{anchor.column}: Native analyzer has no implementation for this feature` })
    return Ok(CompileUnit(filename, nodes, analyzed))
