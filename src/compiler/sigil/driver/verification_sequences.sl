from analyzer_comptime_eval import constant_site
from analyzer_scalars import integer_literal
from analyzer_symbols import Signature
from parser_ast import Node
from source_unit import CompileUnit, arithmetic_proof_site

# A guard on a local list is useful even in routines with unmodeled
# effects. Never carry it over a call, mutation, rebind or loop iteration.
fn positive_length_test(condition: Node, name: string) -> int64:
    if condition.kind not in ['LogicalExpression', 'ComparisonExpression'] or condition.children.len() != 2:
        return 0
    let left = condition.children.get(0)
    let right = condition.children.get(1)
    if (left.kind != 'ClassMemberAccess' or left.value != name or left.children.len() != 1 or
        right.kind != 'IntegerLiteral'):
        return 0
    let member = left.children.get(0)
    if member.kind != 'CallExpression' or member.value != 'len' or member.children.len() != 0:
        return 0
    let limit = integer_literal(right.value)
    if limit is not int64 or limit < 0 or limit >= 9223372036854775807:
        return 0
    return match condition.token.kind:
        '>' => limit + 1
        '>=' => limit
        '==' => limit
        '!=' => limit == 0 ? 1 : 0
        _ => 0

fn guarded_access(unit: CompileUnit, expression: Node, condition: Node, locals: map[string, string],
                  equality: Option[Node] = None) -> None:
    if expression.kind != 'ClassMemberAccess' or expression.children.len() != 1:
        return
    let name = expression.value
    let kind = locals.get(name, '')
    if not integer_sequence(kind):
        return
    let minimum = positive_length_test(condition, name)
    # In the first expression of the equality branch we can transfer
    # a size test across equal lists. Neither operation can mutate them.
    if (minimum == 0 and equality is Node and equality.kind == 'LogicalExpression' and
        equality.token.kind == '==' and equality.children.len() == 2):
        let left = equality.children.get(0)
        let right = equality.children.get(1)
        if (left.kind == 'Identifier' and right.kind == 'Identifier' and
            locals.get(left.value, '') == kind and locals.get(right.value, '') == kind):
            if left.value == name:
                minimum := positive_length_test(condition, right.value)
            else if right.value == name:
                minimum := positive_length_test(condition, left.value)
    known_index(unit, expression.children.get(0), kind, minimum)

fn immediate_read(unit: CompileUnit, statement: Node, condition: Option[Node], locals: map[string, string]) -> None:
    if statement.kind == 'AssignmentExpression':
        if statement.token.kind != ':=' or statement.children.get(0).kind != 'Identifier':
            return
    else if statement.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement']:
        return
    if statement.children.len() == 0:
        return
    let expression = statement.children.get(statement.children.len() - 1)
    if expression.kind == 'TernaryExpression':
        guarded_access(unit, expression.children.get(1), expression.children.get(0), locals, condition)
    else if condition is Node:
        guarded_access(unit, expression, condition, locals)

export fn guarded_sequence_reads(unit: CompileUnit, routine: Signature, kinds: map[string, string],
                                 proofs: SequenceProofs) -> None:
    if routine.asynchronous or routine.proof_only or routine.generics.names.len() != 0:
        return
    proofs.run(routine)
    let locals: map[string, string] = {}
    for index in 0..routine.parameters.len():
        locals.set(routine.parameters.get(index).value, routine.parameter_types.get(index))
    for node in routine.body:
        if node.kind == 'ContractClause' and node.value == 'ensures':
            let test = node.children.get(0)
            if test.kind == 'LogicalExpression' and test.token.kind == 'AND':
                let right = test.children.get(1)
                if right.kind == 'LogicalExpression' and right.token.kind in ['<', '>', '==', '!=', '<=', '>=']:
                    # Only the first operand follows the length test immediately.
                    let result_types: map[string, string] = {'result': routine.return_type}
                    guarded_access(unit, right.children.get(0), test.children.get(0), result_types)
        if node.kind == 'ConditionalStatement':
            for branch in node.children:
                if branch.kind != 'ElseStatement' and branch.children.len() == 2:
                    let body = branch.children.get(1).children
                    if body.len() > 0:
                        immediate_read(unit, body.get(0), branch.children.get(0), locals)
        else:
            immediate_read(unit, node, None, locals)
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration'] and node.children.len() > 0:
            let key = arithmetic_proof_site(node.token, node.kind, node.value)
            let source = node.children.get(node.children.len() - 1)
            let inferred = kinds.get(arithmetic_proof_site(source.token, source.kind, source.value), '')
            locals.set(node.value, kinds.get(key, inferred))

fn integer_sequence(kind: string) -> bool:
    return kind in ['list[int8]', 'list[int32]', 'list[int64]', 'list[byte]']

fn integer_row_sequence(kind: string) -> bool:
    return kind in ['list[list[int8]]', 'list[list[int32]]', 'list[list[int64]]', 'list[list[byte]]']

fn fixed_length(literal_node: Node) -> int64:
    if literal_node.kind != 'ListLiteral':
        return 0
    for item in literal_node.children:
        if item.kind == 'SpreadExpression':
            return 0
    return literal_node.children.len()

fn known_index(unit: CompileUnit, member: Node, kind: string, length: int64) -> None:
    if length <= 0 or member.kind != 'CallExpression' or member.value != 'get' or member.children.len() != 1:
        return
    let argument = member.children.get(0)
    if argument.kind != 'IntegerLiteral':
        return
    let index = integer_literal(argument.value)
    if index is int64 and index >= 0 and index < length and (integer_sequence(kind) or integer_row_sequence(kind)):
        unit.verified_arithmetic.add(arithmetic_proof_site(member.token, kind, 'get'))

# Only track the outer length of fresh containers. Inner lists may be
# aliased and mutated freely. An escape, rebind or unknown operation
# discards the outer fact before inspecting the whole statement.
export class SequenceProofs:
    unit: CompileUnit
    kinds: map[string, string]
    targets: map[string, string] = {}
    factories: map[string, int64] = {}
    readers: set[string] = {}
    fixed: map[string, int64] = {}
    fixed_kinds: map[string, string] = {}

    fn new(unit: CompileUnit, kinds: map[string, string], enabled: bool):
        self.unit = unit
        self.kinds = kinds
        if enabled:
            self.summarize(unit)

    fn summarize(self, unit: CompileUnit) -> None:
        for annotation in unit.analysis.annotations:
            if (annotation.kind == 'CallExpression' and annotation.reference_module == unit.analysis.module_name and
                annotation.reference_name != '' and annotation.reference_name == annotation.value):
                self.targets.set(arithmetic_proof_site(annotation.token, annotation.kind, annotation.value), annotation.reference_name)
        for callee in unit.analysis.signatures:
            if (callee.asynchronous or callee.proof_only or callee.generics.names.len() > 0 or callee.class_callable or
                callee.module_name != unit.analysis.module_name or callee.effects.len() != 0 or
                callee.native_intrinsic != '' or callee.c_import_name != ''):
                continue
            let statements: list[Node] = []
            for node in callee.body:
                if node.kind != 'ContractClause':
                    statements.append(node)
            if statements.len() != 1:
                continue
            let statement = statements.get(0)
            if callee.pure and statement.kind == 'ReturnStatement' and statement.children.len() == 1:
                let length = fixed_length(statement.children.get(0))
                if length > 0 and integer_sequence(callee.return_type):
                    self.factories.set(callee.name, length)
                if callee.return_type in ['int32', 'int64', 'bool']:
                    self.readers.add(callee.name)
            if (callee.parameters.len() == 1 and integer_row_sequence(callee.parameter_types.get(0)) and
                self.only_replaces_row(statement, callee.parameters.get(0).value)):
                self.readers.add(callee.name)

    # Replacing one row with another changes no outer length and passes
    # no reference to the outer container to any other function.
    fn only_replaces_row(self, statement: Node, name: string) -> bool:
        if statement.kind != 'ClassMemberAccess' or statement.value != name or statement.children.len() != 1:
            return false
        let write = statement.children.get(0)
        if (write.kind != 'CallExpression' or write.value != 'set' or write.children.len() != 2 or
            write.children.get(0).kind != 'IntegerLiteral'):
            return false
        let row = write.children.get(1)
        if row.kind != 'ClassMemberAccess' or row.value != name or row.children.len() != 1:
            return false
        let read = row.children.get(0)
        return (read.kind == 'CallExpression' and read.value == 'get' and read.children.len() == 1 and
                read.children.get(0).kind == 'IntegerLiteral')

    fn kind(self, node: Node) -> string:
        return self.kinds.get(arithmetic_proof_site(node.token, node.kind, node.value), '')

    fn target(self, call: Node) -> string:
        return self.targets.get(arithmetic_proof_site(call.token, call.kind, call.value), '')

    fn preserves(self, node: Node, name: string) -> bool:
        if node.kind in ['FunctionDeclaration', 'LambdaExpression', 'LoopStatement', 'ForStatement', 'MatchExpression']:
            return false
        if node.value == name:
            if node.kind != 'ClassMemberAccess' or node.children.len() != 1:
                return false
            let member = node.children.get(0)
            if member.kind != 'CallExpression' or member.value not in ['len', 'get']:
                return false
        if node.kind == 'CallExpression' and node.children.len() == 1 and self.readers.contains(self.target(node)):
            let input = node.children.get(0)
            if input.kind == 'Identifier' and input.value == name:
                return true
        for child in node.children:
            if not self.preserves(child, name):
                return false
        return true

    fn reads(self, node: Node) -> None:
        if node.kind in ['FunctionDeclaration', 'LambdaExpression'] or self.unit.analysis.erased_lemma_statements.contains(constant_site(node)):
            return
        if node.kind == 'ReceiverMember' and node.children.len() == 2:
            let source = node.children.get(0)
            if source.kind == 'CallExpression':
                let length = self.factories.get(self.target(source), 0)
                known_index(self.unit, node.children.get(1), self.kind(source), length)
        if node.kind == 'ClassMemberAccess':
            # A selector in obj.rows.get(i) is not a read of a local
            # named rows. Only descend into arguments of direct calls.
            if node.children.len() == 1:
                let member = node.children.get(0)
                if member.kind == 'CallExpression':
                    let length = self.fixed.get(node.value, 0)
                    if length > 0:
                        known_index(self.unit, member, self.fixed_kinds.get(node.value, ''), length)
                    for argument in member.children:
                        self.reads(argument)
            return
        for child in node.children:
            self.reads(child)

    pub fn run(self, routine: Signature) -> None:
        self.fixed := {}
        self.fixed_kinds := {}
        for node in routine.body:
            for name, _ in self.fixed.clone():
                if not self.preserves(node, name):
                    let _ = self.fixed.remove(name)
                    let _ = self.fixed_kinds.remove(name)
            self.reads(node)
            if node.kind in ['VariableDeclaration', 'ConstantDeclaration'] and node.children.len() > 0:
                let source = node.children.get(node.children.len() - 1)
                let length = fixed_length(source)
                if length > 0 and integer_row_sequence(self.kind(source)):
                    self.fixed.set(node.value, length)
                    self.fixed_kinds.set(node.value, self.kind(source))
