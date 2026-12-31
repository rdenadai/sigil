from analyzer_graph import verification_declaration
from analyzer_core import ScalarAnalysis
from analyzer_comptime_eval import CheckBudget
from analyzer_records import ModuleExports
from compiler_diagnostics import Diagnostic, SourceFailure, location_message
from injection_nodes import COPY_COLUMNS
from lexer_core import Token, scan
from parser_ast import Node
from source_decorators import generic_identity_candidate, lower_source_decorators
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
    # The checks that `--verify=remove` leaves out: calls that skip the checks at entry, and other checks.
    pub verified_calls: set[string] = {}
    pub verified_arithmetic: set[string] = {}
    # The functions that need a second entry, without those checks.
    pub proven_entries: set[string] = {}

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
                end_column: ends.get(`{token.line}:{token.column}`, 0), help: issue.help,
            })
        let issue = entries.get(0)
        let message = `{filename}:{issue.line}:{issue.column}: {issue.message}`
        return Err(SourceFailure { message: message, filename: filename, lines: lines, entries: entries })
    return Ok(parsed.nodes)

export fn analyze_source(nodes: list[Node], filename: string, name: string, lines: list[string],
                         imports: map[string, ModuleExports], prelude: map[string, Node],
                         capture_types: bool, budget: CheckBudget) -> Result[CompileUnit, SourceFailure]:
    let analyzed = ScalarAnalysis()
    analyzed.module_name := name
    analyzed.modules := imports
    analyzed.install_prelude(prelude)
    analyzed.capture_types := capture_types
    analyzed.check_budget := budget
    analyzed.deferred_comptime := budget.checking and not budget.warm
    analyzed.exports.source_filename := filename
    analyzed.exports.contract_lines := lines
    let lowered: list[Node] = []
    let strict: set[string] = {}
    for node in nodes:
        lowered.append(verification_declaration(node, strict))
    let identities: map[string, Node] = {}
    for declaration in lowered:
        if declaration.kind != 'ImportStatement':
            continue
        let provider = imports.get(declaration.value)
        if provider is ModuleExports:
            for item in declaration.children:
                if item.kind == 'ImportedName' and item.children.len() == 0:
                    let candidate = provider.identity_templates.get(item.value)
                    if candidate is Node:
                        identities.set(item.value, candidate)
    lowered := lower_source_decorators(lowered, identities)
    analyzed.analyze(lowered)
    analyzed.validate_open_options()
    analyzed.check_other_constants(lowered)
    if analyzed.errors.len() != 0:
        let entries: list[Diagnostic] = []
        let reported: set[string] = {}
        for issue in analyzed.errors:
            let token = issue.token
            # Generated functions have their columns shifted; report it where it was written, once.
            let column = token.column % COPY_COLUMNS
            let place = `{token.line}:{column}:{issue.message}`
            if reported.contains(place):
                continue
            reported.add(place)
            entries.append(Diagnostic {
                stage: 'analyzer', message: issue.message, code: issue.code, line: token.line, column: column,
                end_column: token.end_column % COPY_COLUMNS, note: issue.note, help: issue.help,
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
    for declaration in lowered:
        let subject = declaration.kind == 'ExportDeclaration' and declaration.value == 'declaration' ? declaration.children.get(0) : declaration
        if generic_identity_candidate(subject) and analyzed.exports.functions.contains(subject.value):
            analyzed.exports.identity_templates.set(subject.value, subject)
    let unit = CompileUnit(filename, lowered, analyzed, lines)
    unit.strict_functions := strict
    return Ok(unit)
