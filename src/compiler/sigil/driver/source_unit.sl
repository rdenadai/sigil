from analyzer_core import ScalarAnalysis
from analyzer_records import ModuleExports
from compiler_diagnostics import Diagnostic, SourceFailure, location_message
from lexer_core import Token, scan
from parser_ast import Node
from source_decorators import lower_source_decorators
from parser_core import Parser

export class CompileUnit:
    pub filename: string
    pub nodes: list[Node]
    pub analysis: ScalarAnalysis
    pub source: list[string]
    pub is_dependency: bool = false
    pub verification_root: string = ''
    pub verification_solver: string = ''
    pub verification_strict: bool = false
    pub strict_functions: set[string] = {}
    pub verified_arithmetic: set[string] = {}

    fn new(filename: string, nodes: list[Node], analysis: ScalarAnalysis, source: list[string]):
        self.filename = filename
        self.nodes = nodes
        self.analysis = analysis
        self.source = source

export fn arithmetic_proof_site(token: Token, kind: string, operator: string) -> string:
    return `{token.line}:{token.column}:{kind}:{operator}`

export fn parse_source(lines: list[string], filename: string) -> Result[list[Node], SourceFailure]:
    let lexed = scan(lines)
    if lexed.errors.len() != 0:
        let entries: list[Diagnostic] = []
        for issue in lexed.errors:
            entries.append(Diagnostic { stage: 'lexer', message: issue.message, line: issue.line, column: issue.column })
        return Err(SourceFailure { message: location_message(entries.get(0), filename), filename: filename, lines: lines, entries: entries })
    let parsed = Parser(lexed.tokens).parse()
    if parsed.errors.len() != 0:
        let ends: map[string, int64] = {}
        for token in lexed.tokens:
            ends.set(`{token.line}:{token.column}`, token.end_column)
        let entries: list[Diagnostic] = []
        for issue in parsed.errors:
            let token = issue.token
            entries.append(Diagnostic {
                stage: 'parser', message: issue.message, code: issue.code, line: token.line, column: token.column,
                end_column: ends.get(`{token.line}:{token.column}`, 0),
            })
        let issue = entries.get(0)
        let message = `{filename}:{issue.line}:{issue.column}: {issue.message}`
        return Err(SourceFailure { message: message, filename: filename, lines: lines, entries: entries })
    return Ok(parsed.nodes)

fn verification_declaration(node: Node, strict: set[string]) -> Node:
    if (node.kind == 'ExportDeclaration' and node.value == 'declaration' and node.children.len() == 1 and
        node.children.get(0).kind == 'VerifyAttribute'):
        let subject = verification_declaration(node.children.get(0), strict)
        return Node(node.kind, node.value, node.token, [subject])
    if node.kind != 'VerifyAttribute':
        return node
    let declaration = verification_declaration(node.children.get(1), strict)
    let subject = declaration
    loop subject.kind in ['FinishesAttribute', 'ExportDeclaration']:
        subject := subject.children.get(subject.children.len() - 1)
    strict.add(subject.kind == 'MainDeclaration' ? 'main' : subject.value)
    return declaration

export fn analyze_source(nodes: list[Node], filename: string, name: string, lines: list[string],
                         imports: map[string, ModuleExports], prelude: map[string, Node],
                         capture_types: bool) -> Result[CompileUnit, SourceFailure]:
    let analyzed = ScalarAnalysis()
    analyzed.module_name := name
    analyzed.modules := imports
    analyzed.install_prelude(prelude)
    analyzed.capture_types := capture_types
    analyzed.exports.contract_lines := lines
    let lowered: list[Node] = []
    let strict: set[string] = {}
    for node in nodes:
        lowered.append(verification_declaration(node, strict))
    lowered := lower_source_decorators(lowered)
    analyzed.analyze(lowered)
    if analyzed.errors.len() != 0:
        let entries: list[Diagnostic] = []
        for issue in analyzed.errors:
            let token = issue.token
            entries.append(Diagnostic {
                stage: 'analyzer', message: issue.message, code: issue.code, line: token.line, column: token.column,
                end_column: token.end_column, note: issue.note, help: issue.help,
            })
        return Err(SourceFailure { message: location_message(entries.get(0), filename), filename: filename, lines: lines, entries: entries })
    let missing = analyzed.unsupported
    if missing is not None:
        let anchor = missing ?? nodes.get(0).token
        let issue = Diagnostic {
            stage: 'analyzer', message: 'Native analyzer has no implementation for this feature',
            line: anchor.line, column: anchor.column, end_column: anchor.end_column,
        }
        return Err(SourceFailure { message: location_message(issue, filename), filename: filename, lines: lines, entries: [issue] })
    let unit = CompileUnit(filename, lowered, analyzed, lines)
    unit.strict_functions := strict
    return Ok(unit)
