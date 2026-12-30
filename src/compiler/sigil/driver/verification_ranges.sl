# Local certificates for individual checks, independent of unproved clauses.
# All interval arithmetic uses int64 over operands no wider than int32. A
# missing bound means we keep the check, including in partial functions.
from analyzer_comptime_eval import constant_site
from analyzer_scalars import integer_literal, refinement_storage
from analyzer_symbols import Signature
from analyzer_records import RefinementLayout
from parser_ast import Node
from source_unit import CompileUnit, arithmetic_proof_site

record Span:
    low: int64
    high: int64

fn domain(kind: string) -> Option[Span]:
    return match refinement_storage(kind):
        'int8' => Span { low: -128, high: 127 }
        'int32' => Span { low: -2147483648, high: 2147483647 }
        'byte' => Span { low: 0, high: 255 }
        _ => None

fn literal_number(node: Node) -> Option[int64]:
    if node.kind == 'IntegerLiteral':
        return integer_literal(node.value)
    if node.kind == 'UnaryExpression' and node.token.kind == '-' and node.children.get(0).kind == 'IntegerLiteral':
        let number = integer_literal(node.children.get(0).value)
        if number is int64 and number >= 0:
            return -number
    return None

fn always(left: Span, op: string, right: Span) -> bool:
    return match op:
        '<=' => left.high <= right.low
        '<' => left.high < right.low
        '>=' => left.low >= right.high
        '>' => left.low > right.high
        '!=' => left.high < right.low or left.low > right.high
        '==' => left.low == left.high and left.low == right.low and right.low == right.high
        _ => false

fn fits(value: Span, limit: Span) -> bool:
    return limit.low <= value.low and value.high <= limit.high

fn plain_bound(node: Node, name: string, interval: Span) -> Option[Span]:
    if node.kind == 'Identifier' and node.value == name:
        return interval
    let number = literal_number(node)
    if number is int64:
        return Span { low: number, high: number }
    return None

fn holds(predicate: Node, name: string, interval: Span) -> bool:
    if predicate.kind == 'ChainedComparisonExpression':
        let parts = predicate.children.get(1).children
        let index: int64 = 0
        for op in predicate.children.get(0).children:
            let left = plain_bound(parts.get(index), name, interval)
            let right = plain_bound(parts.get(index + 1), name, interval)
            if left is not Span or right is not Span or not always(left, op.token.kind, right):
                return false
            index += 1
        return true
    if predicate.kind == 'LogicalExpression':
        let left = plain_bound(predicate.children.get(0), name, interval)
        let right = plain_bound(predicate.children.get(1), name, interval)
        return left is Span and right is Span and always(left, predicate.token.kind, right)
    return false

fn stable(node: Node, pure_calls: bool = false) -> bool:
    if node.kind == 'CallExpression' and not pure_calls:
        return false
    if node.kind not in ['Identifier', 'UnaryExpression', 'BinaryExpression', 'LogicalExpression', 'ChainedComparisonExpression',
                         'ComparisonOperands', 'ComparisonOperators', 'ComparisonOperator', 'TernaryExpression', 'CastExpression',
                         'CallExpression', 'ContractClause', 'IntegerLiteral', 'BooleanLiteral', 'Parenthesized'] or node.token.kind in ['++', '--']:
        return false
    for child in node.children:
        if not stable(child, pure_calls):
            return false
    return true

class LocalProofs:
    unit: CompileUnit
    kinds: map[string, string] = {}
    locals: set[string] = {}
    narrowed: map[string, Span] = {}
    pure_calls: bool = false

    fn new(unit: CompileUnit):
        self.unit = unit
        for annotation in unit.analysis.annotations:
            let site = arithmetic_proof_site(annotation.token, annotation.kind, annotation.value)
            self.kinds.set(site, annotation.inferred)

    fn kind(self, node: Node) -> string:
        return self.kinds.get(arithmetic_proof_site(node.token, node.kind, node.value), '')

    fn remove(self, node: Node, kind: string, check: string) -> None:
        self.unit.verified_arithmetic.add(arithmetic_proof_site(node.token, kind, check))

    fn interval(self, node: Node) -> Option[Span]:
        let kind = self.kind(node)
        let limit = domain(kind)
        if node.kind == 'Identifier' and limit is Span:
            let tighter = self.narrowed.get(node.value)
            if tighter is Span and fits(tighter, limit):
                return tighter
        let number = literal_number(node)
        if number is int64 and number >= -2147483648 and number <= 2147483647:
            return Span { low: number, high: number }
        if node.kind == 'Parenthesized':
            return self.interval(node.children.get(0))
        if node.kind == 'CastExpression' and limit is Span:
            let inner = self.interval(node.children.get(0))
            if inner is Span and fits(inner, limit):
                return inner
        if node.kind == 'CallExpression' and kind.starts_with('.refined.') and node.children.len() == 1:
            let layout = self.unit.analysis.records.refinements.get(kind)
            let raw = self.interval(node.children.get(0))
            if (layout is RefinementLayout and layout.parent == '' and raw is Span and limit is Span and fits(raw, limit) and
                node.value == layout.source_name and holds(layout.node.children.get(1).children.get(0), 'value', raw)):
                self.remove(node, kind, 'refinement')
                return raw
        if node.kind != 'BinaryExpression' or limit is not Span or kind not in ['int8', 'int32']:
            return limit
        let op = node.token.kind
        let left = self.interval(node.children.get(0))
        let right = self.interval(node.children.get(1))
        if right is not Span:
            return limit
        if op in ['<<', '>>'] and right.low >= 0 and right.high < (kind == 'int8' ? 8 : 32):
            self.remove(node, kind, 'shift')
        if op in ['//', '%']:
            let constant = literal_number(node.children.get(1))
            let specialized = constant is int64 and constant > 0 and constant <= limit.high and (constant & (constant - 1)) == 0
            if not specialized:
                if right.low > 0 or right.high < 0:
                    self.remove(node, kind, 'divisor')
                if op == '//' and (right.low > -1 or right.high < -1 or left is Span and left.low > limit.low):
                    self.remove(node, kind, 'quotient')
            if right.low == right.high and right.low > 0:
                if op == '%':
                    return Span { low: 0, high: right.low - 1 }
                if left is Span:
                    return Span { low: left.low // right.low, high: left.high // right.low }
            return limit
        if left is not Span or op not in ['+', '-', '*']:
            return limit
        let low = left.low + right.low
        let high = left.high + right.high
        if op == '-':
            low := left.low - right.high
            high := left.high - right.low
        else if op == '*':
            low := min(min(left.low * right.low, left.low * right.high), min(left.high * right.low, left.high * right.high))
            high := max(max(left.low * right.low, left.low * right.high), max(left.high * right.low, left.high * right.high))
        let result = Span { low: low, high: high }
        if fits(result, limit):
            self.remove(node, kind, op)
            return result
        return limit

    # Induct on a local initialized immediately before a guarded loop. A
    # complete step is a single positive update. The final header, including
    # a step that overshoots the bound, is part of the proof.
    fn induction(self, declaration: Node, node: Node) -> None:
        if declaration.kind != 'VariableDeclaration' or declaration.children.len() == 0:
            return
        let name = declaration.value
        let initial = literal_number(declaration.children.get(declaration.children.len() - 1))
        let tests = node.children.get(0).children
        let statements = node.children.get(1).children
        if initial is not int64 or initial != 0 or tests.len() != 1 or statements.len() < 1:
            return
        let condition = tests.get(0)
        if condition.token.kind != '<' or condition.children.len() != 2:
            return
        let counter = condition.children.get(0)
        if counter.kind != 'Identifier' or counter.value != name or self.kind(counter) != 'int32':
            return
        let limit = condition.children.get(1)
        if not stable(limit):
            return
        let upper = self.interval(limit)
        if upper is not Span:
            return
        let step = statements.get(statements.len() - 1)
        if (step.kind != 'AssignmentExpression' or step.token.kind != '+=' or step.children.len() != 2 or
            step.children.get(0).kind != 'Identifier' or step.children.get(0).value != name):
            return
        let amount = literal_number(step.children.get(1))
        if amount is not int64 or amount < 1 or amount > 2147483647:
            return
        for index in 0..(statements.len() - 1):
            let item = statements.get(index)
            if item.kind != 'ContractClause' or not stable(item.children.get(0)):
                return
        let maximum = max(int64(0), upper.high - 1 + amount)
        if maximum > 2147483647:
            return
        self.remove(step, 'int32', '+')
        let header = Span { low: 0, high: maximum }
        for index in 0..(statements.len() - 1):
            let clause = statements.get(index)
            let test = clause.children.get(0)
            if clause.value == 'invariant' and holds(test, name, header):
                self.remove(clause, 'loop', 'invariant')
            if (clause.value == 'decreases' and test.kind == 'BinaryExpression' and test.token.kind == '-' and
                test.children.get(1).kind == 'Identifier' and test.children.get(1).value == name and self.kind(test) == 'int32'):
                let start = test.children.get(0)
                let base = self.interval(start)
                if base is Span and base.low - maximum >= -2147483648:
                    self.remove(test, 'int32', '-')
                    if literal_number(start) is int64:
                        self.remove(clause, 'loop', 'descent')
                        if base.low >= maximum:
                            self.remove(clause, 'loop', 'nonnegative')
                    else if start.kind == 'CastExpression' and start.children.len() == 1:
                        let fixed = start.children.get(0)
                        if (fixed.kind == 'Identifier' and fixed.value != name and self.locals.contains(fixed.value) and
                            self.kind(fixed) in ['int8', 'int32', 'byte']):
                            self.remove(clause, 'loop', 'descent')
                            if (limit.kind == 'CastExpression' and self.kind(limit) == 'int32' and
                                limit.children.get(0).kind == 'Identifier' and limit.children.get(0).value == fixed.value):
                                self.remove(clause, 'loop', 'nonnegative')

    # Restrict the parameter on the two paths separately. Discard
    # restrictions before the next expression, including after nesting.
    fn split_order(self, node: Node) -> bool:
        let condition = node.children.get(0)
        if condition.token.kind not in ['<', '<='] or condition.children.len() != 2:
            return false
        let tested = condition.children.get(0)
        let pivot = literal_number(condition.children.get(1))
        if (tested.kind != 'Identifier' or not self.locals.contains(tested.value) or pivot is not int64 or
            self.kind(tested) not in ['int8', 'int32'] or not stable(node, self.pure_calls)):
            return false
        let outer = domain(self.kind(tested))
        if outer is not Span or pivot <= outer.low or pivot >= outer.high:
            return false
        let split = condition.token.kind == '<' ? pivot : pivot + 1
        let previous = self.narrowed
        self.narrowed := previous.clone()
        self.narrowed.set(tested.value, Span { low: outer.low, high: split - 1 })
        self.walk(node.children.get(1))
        self.narrowed.set(tested.value, Span { low: split, high: outer.high })
        self.walk(node.children.get(2))
        self.narrowed := previous
        return true

    # A direct zero test on the same local protects the corresponding
    # division arm. Calls, mutable globals and side effects are excluded.
    fn guarded_division(self, node: Node) -> None:
        let condition = node.children.get(0)
        if condition.token.kind not in ['==', '!='] or condition.children.len() != 2:
            return
        let tested = condition.children.get(0)
        if tested.kind != 'Identifier' or not self.locals.contains(tested.value) or literal_number(condition.children.get(1)) != 0:
            return
        let arm = node.children.get(condition.token.kind == '==' ? 2 : 1)
        if arm.kind != 'BinaryExpression' or arm.token.kind not in ['//', '%']:
            return
        let numerator = arm.children.get(0)
        let divisor = arm.children.get(1)
        if (numerator.kind in ['Identifier', 'IntegerLiteral'] and divisor.kind == 'Identifier' and
            divisor.value == tested.value and self.kind(arm) in ['int8', 'int32'] and self.kind(tested) in ['int8', 'int32']):
            self.remove(arm, self.kind(arm), 'divisor')

    # Avoid evaluating interval endpoints with int64 arithmetic here.
    # Only MIN / -1 overflows. A smaller signed width, byte, or a
    # nonnegative literal can never supply that numerator.
    fn wide_division(self, node: Node) -> None:
        let numerator = node.children.get(0)
        let divisor = literal_number(node.children.get(1))
        if divisor is int64 and divisor > 0 and (divisor & (divisor - 1)) == 0:
            return
        if divisor is int64 and divisor != 0:
            self.remove(node, 'int64', 'divisor')
        if node.token.kind == '%':
            return
        let value = literal_number(numerator)
        if (value is int64 and value >= 0 or self.kind(numerator) in ['byte', 'int8', 'int32'] or
            divisor is int64 and divisor != -1):
            self.remove(node, 'int64', 'quotient')

    fn walk(self, node: Node) -> None:
        if self.unit.analysis.erased_lemma_statements.contains(constant_site(node)):
            return
        if node.kind == 'BinaryExpression' and node.token.kind in ['//', '%'] and self.kind(node) == 'int64':
            self.wide_division(node)
        if node.kind == 'TernaryExpression':
            if self.split_order(node):
                return
            self.guarded_division(node)
        if node.kind == 'ContractClause' and node.value == 'requires':
            let condition = node.children.get(0)
            if condition.kind == 'BooleanLiteral' and condition.value == 'true':
                self.remove(node, 'contract', 'requires')
        if node.kind in ['FunctionDeclaration', 'LambdaExpression', 'Decorator']:
            return
        if node.kind == 'BinaryExpression' or node.kind == 'CallExpression' and self.kind(node).starts_with('.refined.'):
            let _ = self.interval(node)
        if node.kind == 'AssertStatement':
            let test = node.children.get(0)
            if test.token.kind == '==' and test.children.len() == 2:
                let left = test.children.get(0)
                let right = test.children.get(1)
                if (left.kind == 'Identifier' and right.kind == 'Identifier' and left.value == right.value and
                    self.locals.contains(left.value) and domain(self.kind(left)) is Span):
                    self.remove(node, 'assert', 'holds')
        for child in node.children:
            self.walk(child)

    fn constrain(self, condition: Node) -> None:
        if condition.kind != 'LogicalExpression':
            return
        let left = condition.children.get(0)
        let right = condition.children.get(1)
        if condition.token.kind == 'AND':
            self.constrain(left)
            self.constrain(right)
            return
        if left.kind != 'Identifier' or not self.locals.contains(left.value) or condition.token.kind not in ['>', '>=', '<', '<=']:
            return
        let pivot = literal_number(right)
        let span = domain(self.kind(left))
        if span is not Span or pivot is not int64 or pivot < span.low or pivot > span.high:
            return
        let current = self.narrowed.get(left.value, span)
        let new_low = condition.token.kind == '>' ? pivot + 1 : condition.token.kind == '>=' ? pivot : current.low
        let new_high = condition.token.kind == '<' ? pivot - 1 : condition.token.kind == '<=' ? pivot : current.high
        let low = max(current.low, new_low)
        let high = min(current.high, new_high)
        if low <= high:
            self.narrowed.set(left.value, Span { low: low, high: high })

    # Entry predicates run before the recursive measure. Restrict their
    # scope to that measure and an immediate, write-free return expression.
    fn entry_bounds(self, routine: Signature) -> None:
        for node in routine.body:
            if node.kind != 'ContractClause':
                if node.kind == 'ReturnStatement' and node.children.len() == 1 and stable(node.children.get(0), self.pure_calls):
                    self.walk(node.children.get(0))
                break
            if node.value == 'requires':
                self.constrain(node.children.get(0))
        let measure = routine.recursive_measure
        if measure is Node and stable(measure.children.get(0)):
            let span = self.interval(measure.children.get(0))
            if span is Span and span.low >= 0:
                self.remove(measure, 'function', 'nonnegative')
        self.narrowed := {}

    pub fn verify(self, routine: Signature) -> None:
        for parameter in routine.parameters:
            self.locals.add(parameter.value)
        self.pure_calls := routine.pure
        self.entry_bounds(routine)
        for index in 0..routine.body.len():
            let node = routine.body.get(index)
            if node.kind == 'LoopStatement' and index > 0:
                self.induction(routine.body.get(index - 1), node)
            self.walk(node)
            if node.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                self.locals.add(node.value)

export fn local_proofs(unit: CompileUnit, routine: Signature) -> None:
    if routine.proof_only or routine.generics.names.len() > 0 or routine.class_callable:
        return
    LocalProofs(unit).verify(routine)
