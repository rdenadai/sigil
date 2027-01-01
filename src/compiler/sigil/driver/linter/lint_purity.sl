from analyzer_classes import ClassField, ClassLayout, ClassMethod
from analyzer_core import ScalarAnalysis
from analyzer_symbols import Signature
from compiler_diagnostics import Diagnostic
from lexer_core import Token
from parser_ast import Node

fn pure_finding(name: string, token: Token) -> Diagnostic:
    let message = ''.join([`'{name}' has no effects; declare it `, '`pure fn`'])
    return Diagnostic { stage: 'lint', rule: 'pure-candidate', code: 'L0201', message: message,
                        line: token.line, column: token.column, end_column: token.end_column }

fn methods_in(analysis: ScalarAnalysis, layout: ClassLayout, findings: list[Diagnostic]) -> None:
    let fields: map[string, string] = {}
    for name in layout.fields.keys():
        let field = layout.fields.get(name)
        if field is ClassField:
            fields.set(name, field.kind)
    for name in layout.methods.keys():
        let method = layout.methods.get(name)
        if method is ClassMethod and name != 'new' and not method.is_abstract and not method.synthetic:
            if analysis.can_mark_pure(method.signature, `{layout.node.value}.{name}`, fields):
                findings.append(pure_finding(name, method.node.token))

fn find_declaration(functions: map[string, Signature], declaration: Node) -> Option[Signature]:
    let signature = functions.get(declaration.value)
    if signature is Signature and signature.token.line == declaration.token.line and signature.token.column == declaration.token.column:
        return signature
    return None

export fn pure_findings(program: list[Node], analysis: ScalarAnalysis) -> list[Diagnostic]:
    let findings: list[Diagnostic] = []
    let functions = analysis.exports.proof_functions
    for statement in program:
        let declaration = statement.kind == 'ExportDeclaration' and statement.value == 'declaration' ?
                          statement.children.get(0) : statement
        if declaration.kind == 'FunctionDeclaration':
            let signature = find_declaration(functions, declaration)
            if signature is Signature and analysis.can_mark_pure(signature, signature.name, {}):
                findings.append(pure_finding(signature.name, declaration.token))
    for layout in analysis.class_order:
        methods_in(analysis, layout, findings)
    return findings
