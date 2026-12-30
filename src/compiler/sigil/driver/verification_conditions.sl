from analyzer_comptime_eval import constant_site
from analyzer_scalars import integer_literal, integer_type, refinement_storage
from analyzer_records import RefinementLayout
from analyzer_symbols import Signature
from lexer_core import Token
from source_text import decode_source_text
from parser_ast import Node
from source_unit import CompileUnit, arithmetic_proof_site

record ProofTerm:
    kind: string
    value: string
    length: string = ''

record ProofBranch:
    condition: string
    values: map[string, ProofTerm]

export record ProofObligation:
    token: Token
    message: string
    facts: int64
    goal: string = ''
    consistency: bool = false
    removal: string = ''
    recursive_entry: bool = false

export record FunctionProof:
    facts: list[string] = []
    obligations: list[ProofObligation] = []
    names: list[string] = []
    parameters: list[string] = []
    kinds: list[string] = []
    unsupported: Option[Token] = None
    reason: string = ''

fn proof_site(kind: string, token: Token, value: string) -> string:
    return `{token.line}:{token.column}:{kind}:{value}`

fn proof_limit(kind: string, lower: bool) -> string:
    return match kind:
        'int8' => lower ? '(- 128)' : '127'
        'int32' => lower ? '(- 2147483648)' : '2147483647'
        'int64' => lower ? '(- 9223372036854775808)' : '9223372036854775807'
        'byte' => lower ? '0' : '255'
        _ => ''

fn bounds(kind: string, value: string) -> string:
    return `(and (<= {proof_limit(kind, true)} {value}) (<= {value} {proof_limit(kind, false)}))`

fn both(left: string, right: string) -> string:
    if left == 'false' or right == 'false':
        return 'false'
    if left == 'true':
        return right
    return right == 'true' ? left : `(and {left} {right})`

fn either(left: string, right: string) -> string:
    if left == 'true' or right == 'true':
        return 'true'
    if left == 'false':
        return right
    return right == 'false' ? left : `(or {left} {right})`

fn negated(value: string) -> string:
    return value == 'true' ? 'false' : value == 'false' ? 'true' : `(not {value})`

class VerificationConditions:
    kinds: map[string, string] = {}
    comparison_checks: set[string] = {}
    length_calls: set[string] = {}
    sequences: int64 = 0
    text_ids: map[string, int64] = {'': 0}
    values: map[string, ProofTerm] = {}
    original: map[string, ProofTerm] = {}
    facts: list[string] = []
    obligations: list[ProofObligation] = []
    names: list[string] = []
    parameter_names: list[string] = []
    parameter_kinds: list[string] = []
    recursive_name: string = ''
    entry_measure: string = ''
    measure_clause: Option[Node] = None
    requirements: list[Node] = []
    path_condition: string = 'true'
    unsupported: Option[Token] = None
    reason: string = ''
    steps: int64 = 0
    lemma_calls: set[string] = {}
    lemmas: map[string, Signature] = {}
    proving_lemma: bool = false
    unrun: bool = false
    defined: string = 'true'

    fn new(unit: CompileUnit, lemmas: map[string, Signature]):
        self.lemma_calls := unit.analysis.erased_lemma_statements
        self.lemmas := lemmas
        for annotation in unit.analysis.annotations:
            let site = proof_site(annotation.kind, annotation.token, annotation.value)
            self.kinds.set(site, annotation.inferred)
            if annotation.kind == 'CallExpression' and annotation.value == 'len' and annotation.reference_module == '':
                self.length_calls.add(site)
            if annotation.reference_module == '@assert-comparison':
                self.comparison_checks.add(site)

    fn unsupported_at(self, node: Node, reason: string) -> ProofTerm:
        if self.unsupported is None:
            self.unsupported := node.token
            self.reason := reason
        return ProofTerm { kind: '', value: '' }

    fn check(self, token: Token, message: string, condition: string, removal: string = '', recursive_entry: bool = false) -> None:
        let claim = self.path_condition == 'true' ? condition : `(=> {self.path_condition} {condition})`
        if self.unrun:
            # A check in an erased argument cannot stop execution. Restrict
            # the lemma's conclusion instead of assuming that it succeeded.
            self.defined := both(self.defined, claim)
            return
        self.obligations.append(ProofObligation {
            token: token, message: message, facts: self.facts.len(), goal: claim, removal: removal,
            recursive_entry: recursive_entry,
        })
        self.facts.append(`(assert {claim})`)

    fn kind_of(self, node: Node) -> string:
        return self.kinds.get(proof_site(node.kind, node.token, node.value), '')

    # Text identity distinguishes equal-length literals. Neither source
    # spelling nor UTF-8 byte length represents Sigil string equality.
    fn text_literal(self, node: Node) -> ProofTerm:
        return match decode_source_text(node.value):
            Ok(text) => self.known_text(text)
            Err(_) => self.unsupported_at(node, 'it contains invalid source text')

    fn known_text(self, text: string) -> ProofTerm:
        if not self.text_ids.contains(text):
            self.text_ids.set(text, self.text_ids.len())
        return ProofTerm { kind: 'string', value: string(self.text_ids.get(text, 0)), length: string(text.len()) }

    fn sequence_length(self, node: Node, receiver: ProofTerm) -> ProofTerm:
        if receiver.length != '' and (receiver.kind == 'string' or receiver.kind.starts_with('list[')):
            return ProofTerm { kind: 'int64', value: receiver.length }
        return self.unsupported_at(node, 'it takes the length of an unmodeled value')

    fn sized_choice(self, condition: string, yes: ProofTerm, no: ProofTerm) -> ProofTerm:
        let length = self.named_term(ProofTerm { kind: 'int64', value: `(ite {condition} {yes.length} {no.length})` })
        return self.named_term(ProofTerm { kind: yes.kind, value: `(ite {condition} {yes.value} {no.value})`, length: length.value })

    fn text_pattern(self, pattern: Node, subject: ProofTerm) -> string:
        if pattern.kind == 'WildcardPattern':
            return 'true'
        if pattern.kind == 'OrPattern':
            let any_match = 'false'
            for choice in pattern.children:
                any_match := either(any_match, self.text_pattern(choice, subject))
            return any_match
        if pattern.kind == 'StringLiteral':
            let known = self.text_literal(pattern)
            return both(`(= {subject.length} {known.length})`, `(= {subject.value} {known.value})`)
        let _ = self.unsupported_at(pattern, 'it uses an unmodeled string pattern')
        return 'false'

    fn text_match(self, node: Node, depth: int64) -> ProofTerm:
        let subject = self.term(node.children.get(0), depth)
        if subject.kind != 'string':
            return self.unsupported_at(node, 'it matches an unmodeled subject')
        let outer = self.path_condition
        let pending = 'true'
        let kind = self.kind_of(node)
        let result = ProofTerm { kind: '', value: '' }
        for index in 1..node.children.len():
            let arm = node.children.get(index)
            let pattern = self.text_pattern(arm.children.get(0), subject)
            let taken = both(pending, pattern)
            self.path_condition := both(outer, taken)
            if arm.children.len() == 3:
                let guard = self.term(arm.children.get(1), depth)
                if guard.kind != 'bool':
                    self.path_condition := outer
                    return self.unsupported_at(arm, 'it uses an unmodeled match guard')
                taken := both(taken, guard.value)
                self.path_condition := both(outer, taken)
            let value = self.term(arm.children.get(arm.children.len() - 1), depth)
            self.path_condition := outer
            if not ((kind == value.kind and kind in ['string', 'bool']) or
                    (integer_type(kind) and integer_type(value.kind))):
                return self.unsupported_at(arm, 'it returns an unmodeled match value')
            if result.kind == '':
                result := ProofTerm { ...value, kind: kind }
            else if kind == 'string':
                result := self.sized_choice(taken, value, result)
            else:
                result := self.named_term(ProofTerm { kind: kind, value: `(ite {taken} {value.value} {result.value})` })
            # A failed guard leaves the subject available to later arms.
            if pattern == 'true' and arm.children.len() == 2:
                return result
            pending := self.named_term(ProofTerm { kind: 'bool', value: both(pending, negated(taken)) }).value
        return self.unsupported_at(node, 'it lacks an unconditional fallback for text')

    # There are no writes or calls with unknown effects in this model.
    # A copied reference keeps its identity. Distinct parameters can be
    # modeled independently even when the caller aliases them.
    fn sequence(self, kind: string, length: string) -> ProofTerm:
        if self.sequences == 0:
            self.facts.append('(declare-fun item (Int Int) Int)')
        self.sequences += 1
        return ProofTerm { kind: kind, value: string(self.sequences), length: length }

    fn sequence_literal(self, node: Node, depth: int64) -> ProofTerm:
        let kind = self.kind_of(node)
        if kind not in ['list[int8]', 'list[int32]', 'list[int64]', 'list[byte]']:
            return self.unsupported_at(node, 'it creates an unmodeled sequence')
        let result = self.sequence(kind, string(node.children.len()))
        for index in 0..node.children.len():
            let value = self.term(node.children.get(index), depth)
            if not integer_type(value.kind):
                return self.unsupported_at(node, 'it constructs a list from unmodeled values')
            self.facts.append(`(assert (= (item {result.value} {index}) {value.value}))`)
        return result

    fn sequence_read(self, member: Node, receiver: ProofTerm, depth: int64) -> ProofTerm:
        let index = self.term(member.children.get(0), depth)
        if not integer_type(index.kind):
            return self.unsupported_at(member, 'it indexes a list with an unmodeled position')
        let element = receiver.kind.slice(5, receiver.kind.len() - 1)
        let valid = `(and (<= 0 {index.value}) (< {index.value} {receiver.length}))`
        self.check(member.token, 'cannot prove that this index is within the list', valid,
                   arithmetic_proof_site(member.token, receiver.kind, 'get'))
        let value = self.named_term(ProofTerm { kind: element, value: `(item {receiver.value} {index.value})` })
        self.facts.append(`(assert (=> {self.path_condition} {bounds(element, value.value)}))`)
        return value

    fn term(self, node: Node, depth: int64 = 0) -> ProofTerm:
        self.steps += 1
        if depth >= 128 or self.steps >= 20000:
            return self.unsupported_at(node, 'it exceeds the verification expression limit')
        if node.kind == 'ListLiteral':
            return self.sequence_literal(node, depth + 1)
        if node.kind == 'MatchExpression':
            return self.text_match(node, depth + 1)
        if node.kind == 'StringLiteral' and self.kind_of(node) != 'char':
            return self.text_literal(node)
        if node.kind == 'StringTemplate' and node.children.len() == 1 and node.children.get(0).kind == 'TemplateText':
            return self.text_literal(node.children.get(0))
        if node.children.len() == 1 and self.length_calls.contains(proof_site(node.kind, node.token, node.value)):
            return self.sequence_length(node, self.term(node.children.get(0), depth + 1))
        if node.kind in ['ClassMemberAccess', 'ReceiverMember'] and node.children.len() > 0:
            let member = node.children.get(node.children.len() - 1)
            if member.kind == 'CallExpression' and member.value == 'get' and member.children.len() == 1:
                if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
                    let receiver = self.values.get(node.value)
                    if receiver is ProofTerm and receiver.kind.starts_with('list['):
                        return self.sequence_read(member, receiver, depth + 1)
            if member.kind == 'CallExpression' and member.value == 'len' and member.children.len() == 0:
                if node.kind == 'ReceiverMember':
                    return self.sequence_length(node, self.term(node.children.get(0), depth + 1))
                let receiver = self.values.get(node.value)
                if receiver is ProofTerm:
                    return self.sequence_length(node, receiver)
        if node.kind == 'Parenthesized':
            return self.term(node.children.get(0), depth + 1)
        if node.kind == 'Identifier':
            let value = self.values.get(node.value)
            if value is ProofTerm:
                return value
        else if node.kind == 'BooleanLiteral':
            return ProofTerm { kind: 'bool', value: node.value }
        else if node.kind == 'IntegerLiteral' or node.kind == 'ByteLiteral':
            let number = integer_literal(node.value)
            let kind = self.kind_of(node)
            if number is int64 and integer_type(kind):
                return ProofTerm { kind: kind, value: string(number) }
        else if node.kind == 'UnaryExpression':
            return self.unary(node, depth + 1)
        else if node.kind in ['BinaryExpression', 'ComparisonExpression', 'LogicalExpression']:
            return self.binary(node, depth + 1)
        else if node.kind == 'ChainedComparisonExpression':
            return self.comparison_chain(node, depth + 1)
        else if node.kind == 'TernaryExpression':
            return self.ternary(node, depth + 1)
        else if node.kind == 'CastExpression' and node.children.len() == 1:
            let value = self.term(node.children.get(0), depth + 1)
            let kind = self.kind_of(node)
            if integer_type(kind) and integer_type(value.kind):
                if (kind != value.kind and (kind in ['byte', 'int8'] or value.kind == 'int64')):
                    return self.checked_number(node, kind, value.value, 'conversion')
                return ProofTerm { kind: kind, value: value.value }
        return self.unsupported_at(node, `it uses {node.kind}`)

    fn unary(self, node: Node, depth: int64) -> ProofTerm:
        let part = self.term(node.children.get(0), depth)
        if part.kind == '':
            return part
        if node.token.kind == 'NOT' and part.kind == 'bool':
            return ProofTerm { kind: 'bool', value: `(not {part.value})` }
        let kind = self.kind_of(node)
        if node.token.kind == '-' and integer_type(kind):
            let removable = kind in ['int8', 'int32', 'int64'] and node.children.get(0).kind != 'IntegerLiteral'
            let removal = removable ? arithmetic_proof_site(node.token, kind, 'negate') : ''
            return self.checked_number(node, kind, `(- {part.value})`, 'negation', removal)
        return self.unsupported_at(node, `it uses the operator '{node.token.value}'`)

    fn comparison_chain(self, node: Node, depth: int64) -> ProofTerm:
        let operators = node.children.get(0).children
        let operands = node.children.get(1).children
        let left = self.term(operands.get(0), depth)
        let previous = self.path_condition
        let condition = 'true'
        for index in 0..operators.len():
            # Later operands execute only after each earlier comparison succeeded.
            self.path_condition := both(previous, condition)
            let right = self.term(operands.get(index + 1), depth)
            self.path_condition := previous
            let operator = operators.get(index).token.kind
            if (not integer_type(left.kind) or not integer_type(right.kind) or
                operator not in ['<', '>', '<=', '>=', '==', '!=']):
                return self.unsupported_at(node, 'it uses a comparison outside the modeled types')
            let op = operator == '==' ? '=' : operator == '!=' ? 'distinct' : operator
            let comparison = `({op} {left.value} {right.value})`
            let joined = self.named_term(ProofTerm { kind: 'bool', value: both(condition, comparison) })
            condition := joined.value
            left := right
        return ProofTerm { kind: 'bool', value: condition }

    fn binary(self, node: Node, depth: int64) -> ProofTerm:
        let operator = node.token.kind
        let left = self.term(node.children.get(0), depth)
        if left.kind == '':
            return left
        let previous = self.path_condition
        if operator in ['AND', 'OR']:
            let predicate = operator == 'AND' ? left.value : negated(left.value)
            self.path_condition := both(previous, predicate)
        let right = self.term(node.children.get(1), depth)
        self.path_condition := previous
        if right.kind == '':
            return right
        if left.kind.starts_with('list[') or right.kind.starts_with('list['):
            return self.unsupported_at(node, 'it compares sequence contents')
        if left.kind == 'string' or right.kind == 'string':
            if left.kind != right.kind or operator not in ['==', '!=']:
                return self.unsupported_at(node, 'it uses an unmodeled text operation')
            let same = both(`(= {left.length} {right.length})`, `(= {left.value} {right.value})`)
            return ProofTerm { kind: 'bool', value: operator == '==' ? same : negated(same) }
        if operator in ['AND', 'OR', '==', '!=', '<', '>', '<=', '>=']:
            let op = match operator:
                'AND' => 'and'
                'OR' => 'or'
                '==' => '='
                '!=' => 'distinct'
                _ => operator
            return ProofTerm { kind: 'bool', value: `({op} {left.value} {right.value})` }
        let kind = self.kind_of(node)
        if integer_type(kind) and integer_type(left.kind) and integer_type(right.kind):
            if operator in ['+', '-', '*']:
                let action = operator == '+' ? 'sum' : operator == '-' ? 'difference' : 'product'
                let removal = kind in ['int8', 'int32', 'int64'] ? arithmetic_proof_site(node.token, kind, operator) : ''
                return self.checked_number(node, kind, `({operator} {left.value} {right.value})`, action, removal)
            if operator in ['//', '%']:
                return self.integer_division(node, kind, left.value, right.value)
        return self.unsupported_at(node, `it uses the operator '{node.token.value}'`)

    fn integer_division(self, node: Node, kind: string, left: string, right: string) -> ProofTerm:
        let anchor = Token { ...node.token, end_column: 0 }
        let quotient = node.token.kind == '//'
        self.check(anchor, 'cannot prove that this divisor is not 0', `(distinct {right} 0)`)
        if quotient and kind != 'byte':
            let lowest = proof_limit(kind, true)
            self.check(anchor, `cannot prove that this quotient fits {kind}`,
                       `(not (and (= {left} {lowest}) (= {right} (- 1))))`)
        let operator = quotient ? 'div' : 'mod'
        let positive = `({operator} {left} {right})`
        let inverted = `({operator} (- {left}) (- {right}))`
        let negative = quotient ? inverted : `(- {inverted})`
        return self.named_term(ProofTerm { kind: kind, value: `(ite (> {right} 0) {positive} {negative})` })

    fn ternary(self, node: Node, depth: int64) -> ProofTerm:
        let condition = self.term(node.children.get(0), depth)
        if condition.kind != 'bool':
            return self.unsupported_at(node, 'it has a condition outside the modeled types')
        let previous = self.path_condition
        self.path_condition := both(previous, condition.value)
        let yes = self.term(node.children.get(1), depth)
        self.path_condition := both(previous, negated(condition.value))
        let no = self.term(node.children.get(2), depth)
        self.path_condition := previous
        let kind = self.kind_of(node)
        if kind == 'string' and yes.kind == 'string' and no.kind == 'string':
            return self.sized_choice(condition.value, yes, no)
        if ((kind == 'bool' and yes.kind == 'bool' and no.kind == 'bool') or
            (integer_type(kind) and integer_type(yes.kind) and integer_type(no.kind))):
            return self.named_term(ProofTerm { kind: kind, value: `(ite {condition.value} {yes.value} {no.value})` })
        return self.unsupported_at(node, 'it has alternatives outside the modeled types')

    fn checked_number(self, node: Node, kind: string, expression: string, action: string, removal: string = '') -> ProofTerm:
        self.check(Token { ...node.token, end_column: 0 }, `cannot prove that this {action} fits {kind}`,
                   bounds(kind, expression), removal)
        return self.named_term(ProofTerm { kind: kind, value: expression })

    fn named_term(self, term: ProofTerm) -> ProofTerm:
        let name = `t{self.steps}_{self.facts.len()}`
        let sort = term.kind == 'bool' ? 'Bool' : 'Int'
        self.facts.append(`(define-fun {name} () {sort} {term.value})`)
        return ProofTerm { ...term, value: name }

    fn parameter(self, parameter: Node, kind: string, property_test: bool) -> bool:
        if kind in ['list[int8]', 'list[int32]', 'list[int64]', 'list[byte]'] and not property_test:
            let length = `v{self.names.len() + 1}`
            self.facts.append(`(declare-const {length} Int)`)
            self.facts.append(`(assert (and (<= 0 {length}) (<= {length} 281474976710656)))`)
            let items = self.sequence(kind, length)
            self.values.set(parameter.value, items)
            self.original.set(parameter.value, items)
            self.parameter_names.append(parameter.value)
            self.parameter_kinds.append(kind)
            self.names.append(length)
            return true
        if kind == 'string' and not property_test:
            # An identity is meaningful only at a given length. Report the
            # length in counterexamples, never the solver's private identity.
            let length = `v{self.names.len() + 1}`
            let identity = `text_{length}`
            self.facts.append(`(declare-const {length} Int)`)
            self.facts.append(`(declare-const {identity} Int)`)
            self.facts.append(`(assert (and (<= 0 {length}) (<= {length} 281474976710656)))`)
            self.facts.append(`(assert (=> (= {length} 0) (= {identity} 0)))`)
            let text = ProofTerm { kind: kind, value: identity, length: length }
            self.values.set(parameter.value, text)
            self.original.set(parameter.value, text)
            self.parameter_names.append(parameter.value)
            self.parameter_kinds.append(kind)
            self.names.append(length)
            return true
        if kind != 'bool' and not integer_type(kind):
            let _ = self.unsupported_at(parameter, `it takes a parameter of type {kind}`)
            return false
        let variable = `v{self.names.len() + 1}`
        let sort = kind == 'bool' ? 'Bool' : 'Int'
        self.facts.append(`(declare-const {variable} {sort})`)
        if integer_type(kind):
            self.facts.append(`(assert {bounds(kind, variable)})`)
        let value = ProofTerm { kind: kind, value: variable }
        self.values.set(parameter.value, value)
        self.original.set(parameter.value, value)
        self.parameter_names.append(parameter.value)
        self.parameter_kinds.append(kind)
        self.names.append(variable)
        return true

    fn tail_transfer(self, call: Node) -> bool:
        let clause = self.measure_clause
        if clause is not Node or call.children.len() != self.parameter_names.len():
            let _ = self.unsupported_at(call, 'the recursive call has implicit arguments')
            return false
        let arguments: map[string, ProofTerm] = {}
        for index in 0..call.children.len():
            let value = self.term(call.children.get(index))
            if value.kind != self.parameter_kinds.get(index):
                let _ = self.unsupported_at(call, 'the recursive call converts an argument')
                return false
            arguments.set(self.parameter_names.get(index), value)
        let previous = self.values
        self.values := arguments
        let next = self.term(clause.children.get(0))
        let guard = `(and (>= {next.value} 0) (< {next.value} {self.entry_measure}))`
        let before = self.obligations.len()
        for requirement in self.requirements:
            let condition = self.term(requirement)
            if condition.kind != 'bool' or self.obligations.len() != before:
                let _ = self.unsupported_at(call, 'the recursive entry check has additional obligations')
                return false
            guard := both(guard, condition.value)
        self.values := previous
        self.check(call.token, 'cannot prove the recursive entry contracts', guard,
                   arithmetic_proof_site(call.token, 'tail', self.recursive_name), recursive_entry=true)
        self.path_condition := 'false'
        return true

    fn lemma_call(self, call: Node) -> bool:
        let lemma = self.lemmas.get(call.value)
        # An unproved or unavailable lemma contributes no facts. In
        # particular, recursive calls cannot establish their own claims.
        if call.kind != 'CallExpression' or lemma is not Signature or lemma.parameters.len() != call.children.len():
            if self.proving_lemma:
                let _ = self.unsupported_at(call, 'this proof depends on a lemma without a complete proof')
                return false
            return true
        let arguments: map[string, ProofTerm] = {}
        self.defined := self.path_condition
        self.unrun := true
        for index in 0..call.children.len():
            let value = self.term(call.children.get(index))
            if value.kind != lemma.parameter_types.get(index) or value.kind not in ['int8', 'int32', 'int64', 'byte', 'bool']:
                self.unrun := false
                return self.unsupported is None
            arguments.set(lemma.parameters.get(index).value, value)
        let caller = self.values
        self.values := arguments
        let conclusion = 'true'
        for clause in lemma.body:
            if clause.kind != 'ContractClause':
                continue
            let test = self.term(clause.children.get(0))
            if test.kind != 'bool' or clause.value not in ['requires', 'ensures']:
                self.values := caller
                self.unrun := false
                return self.unsupported is None
            if clause.value == 'requires':
                self.defined := both(self.defined, test.value)
            else:
                conclusion := both(conclusion, test.value)
        self.values := caller
        self.unrun := false
        self.facts.append(`(assert (=> {self.defined} {conclusion}))`)
        return true

    fn statement(self, node: Node, postconditions: list[Node]) -> bool:
        if self.lemma_calls.contains(constant_site(node)):
            return self.lemma_call(node)
        if node.kind == 'PassStatement':
            return true
        if node.kind == 'ConditionalStatement':
            return self.conditional(node, postconditions)
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration', 'AssignmentExpression']:
            let assigning = node.kind == 'AssignmentExpression'
            let variable = assigning ? node.children.get(0).value : node.value
            if assigning and (node.token.kind != ':=' or node.children.get(0).kind != 'Identifier' or self.values.get(variable) is None):
                let _ = self.unsupported_at(node, 'it uses an assignment outside the modeled local bindings')
                return false
            if not assigning and self.values.contains(variable):
                let _ = self.unsupported_at(node, 'it shadows a modeled local binding')
                return false
            let value = self.term(node.children.get(node.children.len() - 1))
            if value.kind != '':
                let existing = self.values.get(variable)
                let kind = existing is ProofTerm ? existing.kind : value.kind
                self.values.set(variable, ProofTerm { ...value, kind: kind })
            return value.kind != ''
        if node.kind == 'AssertStatement':
            let value = self.term(node.children.get(0))
            if value.kind == 'bool':
                self.check(node.token, 'cannot prove the assertion', value.value,
                           arithmetic_proof_site(node.token, 'assert', 'holds'))
            return value.kind == 'bool'
        if self.comparison_checks.contains(proof_site(node.kind, node.token, node.value)):
            let left = self.term(node.children.get(0))
            let right = self.term(node.children.get(1))
            if (left.kind == 'bool' and right.kind == 'bool') or (integer_type(left.kind) and integer_type(right.kind)):
                let comparator = node.value == 'assert_eq' ? '=' : 'distinct'
                self.check(node.token, 'cannot prove the assertion', `({comparator} {left.value} {right.value})`)
                return true
            return false
        if node.kind == 'ReturnStatement':
            if node.children.len() == 1 and postconditions.len() == 0 and self.recursive_name != '':
                let call = node.children.get(0)
                if call.kind == 'CallExpression' and call.value == self.recursive_name:
                    return self.tail_transfer(call)
            let value = node.children.len() == 0 ? ProofTerm { kind: 'none', value: '' } : self.term(node.children.get(0))
            if value.kind == '':
                return false
            let locals = self.values
            self.values := self.original.clone()
            self.values.set('result', value)
            for clause in postconditions:
                let value = self.term(clause.children.get(0))
                if value.kind != 'bool':
                    return false
                self.check(clause.token, 'cannot prove the postcondition', value.value,
                           arithmetic_proof_site(clause.token, 'contract', 'ensures'))
            self.values := locals
            self.path_condition := 'false'
            return true
        let _ = self.unsupported_at(node, `it uses {node.kind}`)
        return false

    fn block(self, statements: list[Node], postconditions: list[Node]) -> bool:
        for node in statements:
            if node.kind == 'ContractClause':
                continue
            if self.path_condition == 'false':
                return true
            if not self.statement(node, postconditions):
                if self.unsupported is None:
                    let _ = self.unsupported_at(node, 'it has a value outside the modeled types')
                return false
        return true

    fn conditional(self, node: Node, postconditions: list[Node]) -> bool:
        let outer = self.values
        let remaining = self.path_condition
        let continued: list[ProofBranch] = []
        for branch in node.children:
            if remaining == 'false':
                break
            self.values := outer.clone()
            self.path_condition := remaining
            let body = branch.children
            if branch.kind == 'ElseStatement':
                remaining := 'false'
            else:
                let condition = self.term(branch.children.get(0))
                if condition.kind != 'bool':
                    return false
                self.path_condition := both(remaining, condition.value)
                remaining := both(remaining, negated(condition.value))
                body := branch.children.get(1).children
            if not self.block(body, postconditions):
                return false
            if self.path_condition != 'false':
                continued.append(ProofBranch { condition: self.path_condition, values: self.values })
        self.values := outer
        self.path_condition := remaining
        for branch in continued:
            self.path_condition := either(self.path_condition, branch.condition)
        for name, inherited in outer.clone():
            let merged = inherited
            for branch in continued:
                let value = branch.values.get(name, inherited)
                if inherited.kind == 'string' or inherited.kind.starts_with('list['):
                    merged := self.sized_choice(branch.condition, value, merged)
                else if merged.value != value.value:
                    merged := self.named_term(ProofTerm {
                        kind: inherited.kind,
                        value: `(ite {branch.condition} {value.value} {merged.value})`,
                    })
            self.values.set(name, merged)
        return true

    fn result(self) -> FunctionProof:
        return FunctionProof {
            facts: self.facts, obligations: self.obligations, names: self.names, parameters: self.parameter_names,
            kinds: self.parameter_kinds, unsupported: self.unsupported, reason: self.reason,
        }

    # A solver-generated counterexample must inhabit the same domain as
    # random arguments. Predicates see only their own implicit value.
    fn property_domain(self, unit: CompileUnit, parameter: Node, kind: string) -> bool:
        let chain: list[RefinementLayout] = []
        let current = kind
        loop current.starts_with('.refined.'):
            let layout = unit.analysis.records.refinements.get(current)
            if layout is not RefinementLayout:
                let _ = self.unsupported_at(parameter, 'it uses an unavailable refinement')
                return false
            chain.append(layout)
            current := layout.parent
        let previous = self.values
        let argument = previous.get(parameter.value)
        if argument is not ProofTerm:
            return false
        self.values := {}
        self.values.set('value', argument)
        let index = chain.len()
        loop index > 0:
            index -= 1
            let predicate = chain.get(index).node.children.get(1).children.get(0)
            let test = self.term(predicate)
            if test.kind != 'bool':
                self.values := previous
                let _ = self.unsupported_at(parameter, 'it has an unsupported refinement predicate')
                return false
            self.facts.append(`(assert {test.value})`)
        self.values := previous
        return true

    fn function(self, unit: CompileUnit, signature: Signature, property_test: bool) -> FunctionProof:
        self.proving_lemma := signature.proof_only
        if signature.generics.names.len() != 0 or signature.asynchronous:
            self.unsupported := signature.token
            self.reason := signature.asynchronous ? 'it is async' : 'it is generic'
            return self.result()
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            let kind = signature.parameter_types.get(index)
            let storage = property_test ? refinement_storage(kind) : kind
            if not self.parameter(parameter, storage, property_test):
                return self.result()
            if storage != kind and not self.property_domain(unit, parameter, kind):
                return self.result()
        let postconditions: list[Node] = []
        let precondition: Option[Token] = None
        for node in signature.body:
            if node.kind == 'ContractClause':
                if node.value == 'ensures':
                    postconditions.append(node)
                else if node.value == 'requires':
                    let value = self.term(node.children.get(0))
                    if value.kind != 'bool':
                        return self.result()
                    self.facts.append(`(assert {value.value})`)
                    precondition := node.token
                    self.requirements.append(node.children.get(0))
                else if node.value == 'decreases' and signature.measure_group != '' and signature.pure and node.children.get(0).kind == 'Identifier':
                    let measure = self.term(node.children.get(0))
                    if not integer_type(measure.kind):
                        let _ = self.unsupported_at(node, 'its measure is not an integer')
                        return self.result()
                    self.recursive_name := signature.name
                    self.measure_clause := node
                    self.entry_measure := measure.value
                else:
                    let _ = self.unsupported_at(node, `it uses a {node.value} clause`)
                    return self.result()
        if self.entry_measure != '':
            # Entry guards are retained, including the first nonnegative check.
            self.facts.append(`(assert (>= {self.entry_measure} 0))`)
        if precondition is Token:
            self.obligations.append(ProofObligation {
                token: precondition, message: 'the preconditions contradict one another', facts: self.facts.len(), consistency: true,
            })
        if (self.block(signature.body, postconditions) and self.path_condition != 'false' and
            postconditions.len() != 0 and self.unsupported is None):
            if signature.proof_only:
                self.values := self.original.clone()
                for clause in postconditions:
                    let value = self.term(clause.children.get(0))
                    if value.kind != 'bool':
                        let _ = self.unsupported_at(clause, 'it has an unsupported lemma conclusion')
                        return self.result()
                    self.check(clause.token, 'cannot prove the postcondition', value.value)
            else:
                let _ = self.unsupported_at(postconditions.get(0), 'it has a postcondition on an implicit return')
        return self.result()

export fn verification_conditions(unit: CompileUnit, routine: Signature, property_test: bool = false,
                                  lemmas: map[string, Signature] = {}) -> FunctionProof:
    return VerificationConditions(unit, lemmas).function(unit, routine, property_test)
