# SEP-124 warns only if every modeled path reaches a direct self call.
# Keep the True and False continuations separate through short circuits.
from analyzer_core import ScalarAnalysis
from analyzer_records import ModuleExports
from analyzer_symbols import Signature
from compiler_diagnostics import Diagnostic
from lexer_core import Token
from parser_ast import Node

const NESTED = ['FunctionDeclaration', 'Decorator', 'LambdaExpression', 'ClassDeclaration']
const POSSIBLE_EXIT = ['TryExpression', 'TryStatement', 'HandleExpression', 'PerformExpression', 'ForStatement',
                       'LoopStatement', 'AbortExpression', 'AwaitExpression', 'AssertStatement',
                       'ComptimeExpression', 'PipeExpression']

record Outcomes:
    yes: bool = false
    no: bool = false

fn position(token: Token) -> string:
    return `{token.line}:{token.column}`

# Only resolved calls in this module can refer to the declaration under
# review. A parameter or imported function can have the same spelling.
class Calls:
    pub local: map[string, string] = {}
    pub exits: set[string] = {}

    fn new(analysis: ScalarAnalysis):
        for item in analysis.annotations:
            if item.kind not in ['CallExpression', 'IndexedCall'] or item.reference_module.starts_with('@') or item.reference_name == '':
                continue
            let site = position(item.token)
            let home = item.reference_module == analysis.module_name
            let unit = home ? analysis.exports : analysis.modules.get(item.reference_module)
            if unit is ModuleExports:
                let target = unit.proof_functions.get(item.reference_name)
                if target is Signature:
                    if target.native_intrinsic == 'sigil_process_exit':
                        self.exits.add(site)
                    else if home:
                        self.local.set(site, target.name)

class FirstCalls:
    calls: Calls
    name: string
    escaped: bool = false
    first: Option[Token] = None

    fn new(calls: Calls, name: string):
        self.calls = calls
        self.name = name

    fn sequence(self, nodes: list[Node], start: int64 = 0) -> bool:
        for index in start..nodes.len():
            if self.escaped or not self.continues(nodes.get(index)):
                return false
        return true

    fn outcomes(self, node: Node) -> Outcomes:
        let children = node.children
        if node.kind == 'LogicalExpression' and node.value in ['AND', 'OR']:
            let left = self.outcomes(children.get(0))
            if node.value == 'AND' and left.yes:
                let right = self.outcomes(children.get(1))
                return Outcomes { yes: right.yes, no: left.no or right.no }
            if node.value == 'OR' and left.no:
                let right = self.outcomes(children.get(1))
                return Outcomes { yes: left.yes or right.yes, no: right.no }
            return left
        if node.kind == 'UnaryExpression' and node.value == 'NOT':
            let inner = self.outcomes(children.get(0))
            return Outcomes { yes: inner.no, no: inner.yes }
        if node.kind == 'TernaryExpression':
            let condition = self.outcomes(children.get(0))
            let left = condition.yes ? self.outcomes(children.get(1)) : Outcomes {}
            let right = condition.no ? self.outcomes(children.get(2)) : Outcomes {}
            return Outcomes { yes: left.yes or right.yes, no: left.no or right.no }
        # Treat ordinary conditions as unknown, even when foldable.
        let possible = self.continues(node)
        return Outcomes { yes: possible, no: possible }

    fn continues(self, node: Node) -> bool:
        let kind = node.kind
        let children = node.children
        if kind in NESTED or kind == 'ContractClause':
            return true
        if kind in POSSIBLE_EXIT or self.escaped:
            self.escaped := true
            return false
        if kind == 'ConditionalStatement':
            let falls = false
            for arm in children:
                if arm.kind == 'ElseStatement':
                    return self.sequence(arm.children) or falls
                let paths = self.outcomes(arm.children.get(0))
                if paths.yes:
                    falls := self.sequence(arm.children, 1) or falls
                if not paths.no:
                    return falls
            return true
        if kind == 'TernaryExpression' or kind == 'LogicalExpression' and node.value in ['AND', 'OR']:
            let paths = self.outcomes(node)
            return paths.yes or paths.no
        if kind in ['MatchStatement', 'MatchExpression']:
            if not self.continues(children.get(0)):
                return false
            let falls = false
            # The analyzer already checked exhaustiveness, including matches
            # with no wildcard. A guard needs control flow we do not model.
            for index in 1..children.len():
                let arm = children.get(index)
                if arm.children.len() != 2:
                    self.escaped := true
                    return false
                falls := self.continues(arm.children.get(1)) or falls
            return falls
        if kind in ['SafeMemberExpression', 'CoalesceExpression', 'ChainedComparisonExpression']:
            let chain = kind == 'ChainedComparisonExpression'
            let operands = chain ? children.get(1).children : children
            let required: int64 = chain ? 2 : 1
            for index in 0..required:
                if not self.continues(operands.get(index)):
                    return false
            # The skipped path continues. Visit the optional path as well
            # to find an earlier self call or a possible exit.
            let _ = self.sequence(operands, required)
            return true
        if not self.sequence(children):
            return false
        if kind == 'ReturnStatement':
            self.escaped := true
            return false
        if kind in ['CallExpression', 'IndexedCall']:
            let site = position(node.token)
            if self.calls.exits.contains(site):
                self.escaped := true
                return false
            if self.calls.local.get(site, '') == self.name:
                let first = self.first
                let token = node.token
                if first is None or token.line < first.line or token.line == first.line and token.column < first.column:
                    self.first := token
                return false
        return true

    pub fn finding(self, body: list[Node]) -> Option[Diagnostic]:
        if self.sequence(body) or self.escaped:
            return None
        let token = self.first
        if token is not Token:
            return None
        let name = self.name
        let message = `'{name}' has no return path without a direct recursive call`
        return Diagnostic { stage: 'lint', rule: 'unconditional-recursion', code: 'L0503', message: message,
                            line: token.line, column: token.column, end_column: token.column + name.len() }

export fn recursion_findings(program: list[Node], analysis: ScalarAnalysis) -> list[Diagnostic]:
    let findings: list[Diagnostic] = []
    let calls = Calls(analysis)
    for statement in program:
        let declaration = statement.kind == 'ExportDeclaration' and statement.value == 'declaration' ?
                          statement.children.get(0) : statement
        if declaration.kind != 'FunctionDeclaration':
            continue
        # Native analysis keeps contract checks on the original function.
        # Visit just its body once, excluding defaults and contract clauses.
        let signature = analysis.exports.proof_functions.get(declaration.value)
        if signature is not Signature or signature.asynchronous or signature.generator_element != '':
            continue
        let walker = FirstCalls(calls, declaration.value)
        let diagnostic = walker.finding(signature.body)
        if diagnostic is Diagnostic:
            findings.append(diagnostic)
    return findings
