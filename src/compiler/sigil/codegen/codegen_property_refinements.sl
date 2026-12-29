from analyzer_records import RefinementLayout, signed_integer_literal
from analyzer_scalars import floating_type, integer_type, refinement_storage
from analyzer_symbols import Signature
from codegen_errors import CodegenError
from codegen_literals import float_constant
from codegen_types import LoweredTypes, function_symbol, tuple_parts, variadic_tuple_element
from parser_ast import Node
from source_unit import CompileUnit
import std.files.path as path
import std.numbers.math as math

class PropertyDomain:
    pub low: int64 = 0
    pub high: int64 = 0
    pub step: int64 = 1
    pub remainder: int64 = 0
    pub shortest: int64 = 0
    pub longest: int64 = -1
    pub low_real: Option[float64] = None
    pub high_real: Option[float64] = None

    fn new(self, storage: string):
        self.low := match storage:
            'byte' => 0
            'int8' => -128
            'int32' => -2147483648
            'int64' => int64.lowest()
            _ => 0
        self.high := match storage:
            'byte' => 255
            'int8' => 127
            'int32' => 2147483647
            'int64' => int64.highest()
            _ => 0

    pub fn empty(self) -> None:
        self.low := 1
        self.high := 0

    pub fn bound(self, operator: string, limit: int64, length: bool) -> None:
        if operator == '>' and limit == int64.highest() or operator == '<' and limit == int64.lowest():
            self.empty()
            return
        if length and ((operator in ['<', '<='] or operator == '==') and limit < 0 or operator == '<' and limit == 0):
            self.empty()
            return
        if operator in ['>', '>=', '==']:
            let first = operator == '>' ? limit + 1 : limit
            if length:
                self.shortest := max(self.shortest, first)
            else:
                self.low := max(self.low, first)
        if operator in ['<', '<=', '==']:
            let last = operator == '<' ? limit - 1 : limit
            if length:
                self.longest := self.longest < 0 ? last : min(self.longest, last)
            else:
                self.high := min(self.high, last)

    pub fn factors(self) -> None:
        if self.step == 1 or self.low > self.high:
            return
        # C computes step * factor before adding the remainder. Keep both intermediate values in range.
        if self.low < int64.lowest() + self.step - 1:
            self.step := 1
            self.remainder := 0
            return
        self.low := self.low // self.step + (self.low % self.step > self.remainder ? 1 : 0)
        self.high := self.high // self.step - (self.high % self.step < self.remainder ? 1 : 0)

    pub fn bound_real(self, operator: string, end: float64) -> None:
        let single = float64(float32(end))
        if not math.is_finite(end) or not math.is_finite(single):
            return
        # The expression may compare with a literal rounded to either precision. Keep both possibilities.
        if operator in ['>', '>=', '==']:
            let first = min(end, single)
            let earlier = self.low_real
            if earlier is not float64 or first > earlier:
                self.low_real := first
        if operator in ['<', '<=', '==']:
            let last = max(end, single)
            let earlier = self.high_real
            if earlier is not float64 or last < earlier:
                self.high_real := last

fn real_end(node: Node) -> Option[float64]:
    if node.kind == 'FloatLiteral':
        return match float64.parse(node.value.replace('_', '')):
            Ok(value) => value
            Err(_) => None
    if node.kind == 'Parenthesized':
        return real_end(node.children.get(0))
    if node.kind == 'UnaryExpression' and node.token.kind in ['-', '+']:
        let number = real_end(node.children.get(0))
        if number is float64:
            return node.token.kind == '-' ? -number : number
    let number = signed_integer_literal(node)
    return number is int64 ? float64(number) : None

fn length_base(storage: string) -> bool:
    return storage == 'string' or storage.starts_with('tuple[') or variadic_tuple_element(storage) != ''

fn value_node(node: Node) -> bool:
    return node.kind == 'Identifier' and node.value == 'value'

fn length_node(node: Node, owner: CompileUnit) -> bool:
    if node.kind == 'ClassMemberAccess' and node.value == 'value' and node.children.len() == 1:
        let member = node.children.get(0)
        return member.kind == 'CallExpression' and member.value == 'len' and member.children.len() == 0
    if node.kind != 'CallExpression' or node.value != 'len' or node.children.len() != 1 or not value_node(node.children.get(0)):
        return false
    # User functions have an explicit reference in the typed predicate, including functions imported as len.
    let builtin = false
    for mark in owner.analysis.annotations:
        if mark.token == node.token and mark.kind == node.kind and mark.value == node.value:
            if mark.reference_module != '' or mark.binding_index >= 0:
                return false
            builtin := mark.inferred == 'int64'
    return builtin

fn flipped(operator: string) -> string:
    return match operator:
        '<' => '>'
        '<=' => '>='
        '>' => '<'
        '>=' => '<='
        _ => operator

fn limit_from_comparison(domain: PropertyDomain, operator: string, left: Node, right: Node,
                         owner: CompileUnit, storage: string) -> None:
    if operator not in ['<', '<=', '>', '>=', '==']:
        return
    if floating_type(storage) and (value_node(left) or value_node(right)):
        let limit = real_end(value_node(left) ? right : left)
        if limit is float64:
            domain.bound_real(value_node(left) ? operator : flipped(operator), limit)
        return
    let limit = signed_integer_literal(right)
    if limit is not int64:
        if signed_integer_literal(left) is int64:
            limit_from_comparison(domain, flipped(operator), right, left, owner, storage)
        return
    if length_base(storage) and length_node(left, owner):
        domain.bound(operator, limit, true)
    if not integer_type(storage):
        return
    if value_node(left):
        domain.bound(operator, limit, false)
    if (operator == '==' and domain.step == 1 and left.kind == 'BinaryExpression' and left.token.kind == '%' and
        value_node(left.children.get(0))):
        let divisor = signed_integer_literal(left.children.get(1))
        if divisor is int64 and divisor > 1:
            domain.step := divisor
            domain.remainder := limit % divisor

fn add_limits(domain: PropertyDomain, node: Node, owner: CompileUnit, storage: string) -> None:
    if node.kind == 'Parenthesized':
        add_limits(domain, node.children.get(0), owner, storage)
    else if node.kind == 'LogicalExpression' and node.token.kind == 'AND':
        for child in node.children:
            add_limits(domain, child, owner, storage)
    else if node.kind == 'ChainedComparisonExpression':
        let operators = node.children.get(0).children
        let nodes = node.children.get(1).children
        for index in 0..operators.len():
            limit_from_comparison(domain, operators.get(index).token.kind, nodes.get(index), nodes.get(index + 1), owner, storage)
    else if node.kind == 'LogicalExpression' and node.token.kind == 'IN' and integer_type(storage) and value_node(node.children.get(0)):
        let bounds = node.children.get(1)
        if bounds.kind != 'RangeExpression':
            return
        let first = signed_integer_literal(bounds.children.get(0))
        let last = signed_integer_literal(bounds.children.get(1))
        if first is int64 and last is int64:
            let inclusive = bounds.value == '..='
            if first <= last:
                domain.bound('>=', first, false)
                domain.bound(inclusive ? '<=' : '<', last, false)
            else:
                domain.bound('<=', first, false)
                domain.bound(inclusive ? '>=' : '>', last, false)
    else if node.kind in ['LogicalExpression', 'BinaryExpression'] and node.children.len() == 2:
        limit_from_comparison(domain, node.token.kind, node.children.get(0), node.children.get(1), owner, storage)

fn property_refinement(layouts: LoweredTypes, kind: string) -> Option[RefinementLayout]:
    for unit in layouts.modules.values():
        let found = unit.analysis.records.refinements.get(kind)
        if found is RefinementLayout:
            return found
    return None

export fn add_refinement(lines: list[string], names: map[string, string], prefix: string, kind: string,
                         layouts: LoweredTypes, declarations: map[string, string]) -> Result[string, CodegenError]:
    if not kind.starts_with('.refined.'):
        return Ok('null')
    let layout = property_refinement(layouts, kind)
    if layout is not RefinementLayout:
        return Err(CodegenError { message: `Missing property refinement data for '{kind}'` })
    let chain = [layout]
    let base = layout.parent
    loop base != '':
        let parent = property_refinement(layouts, base)
        if parent is not RefinementLayout:
            return Err(CodegenError { message: `Missing ancestor of property refinement '{layout.source_name}'` })
        chain.append(parent)
        base := parent.parent
    let held = `@{prefix}.holds`
    let ty = layouts.llvm_type(kind)
    let storage = refinement_storage(kind)
    let domain = PropertyDomain(storage)
    let conditions: list[string] = []
    lines.append(`define internal i8 {held}(ptr %candidate) \{`)
    lines.append('entry:')
    lines.append(`    %value = load {ty}, ptr %candidate`)
    let index = chain.len()
    loop index > 0:
        index -= 1
        let check = chain.get(index)
        let predicate = check.predicate
        if predicate is not Signature:
            return Err(CodegenError { message: `Missing property refinement predicate for '{check.source_name}'` })
        let owner = layouts.modules.get(predicate.module_name)
        if owner is not CompileUnit:
            return Err(CodegenError { message: `Missing module of property refinement '{check.source_name}'` })
        let clause = check.node.children.get(1)
        add_limits(domain, clause.children.get(0), owner, storage)
        let entry = layouts.modules.get('$entry')
        let filename = owner.filename
        if entry is CompileUnit and not filename.starts_with('<std>/'):
            filename := path.relative(filename, path.parent(entry.filename)) ?? filename
        let place = `{filename}:{clause.token.line}:{clause.token.column}`
        let report = `{prefix}.predicate.{index}`
        names.set(report, `{check.source_name} requires {check.clause}\n  --> {place}`)
        declarations.set('sigil_contract_enter', 'declare ptr @sigil_contract_enter(ptr)')
        declarations.set('sigil_contract_leave', 'declare void @sigil_contract_leave(ptr)')
        conditions.append(check.clause)
        let callee = function_symbol(predicate.module_name, predicate.name)
        lines.append(`    %outer{index} = call ptr @sigil_contract_enter(ptr @{report})`)
        lines.append(`    %holds{index} = call i1 {callee}({ty} %value)`)
        lines.append(`    call void @sigil_contract_leave(ptr %outer{index})`)
        lines.append(`    br i1 %holds{index}, label %accepted{index}, label %rejected`)
        lines.append(`accepted{index}:`)
    lines.append('    ret i8 1')
    lines.append('rejected:')
    lines.append('    ret i8 0')
    lines.append('}')
    domain.factors()
    if storage.starts_with('tuple['):
        let count = tuple_parts(storage).len()
        if count < domain.shortest or domain.longest >= 0 and count > domain.longest:
            domain.empty()
    names.set(`{prefix}.refined-name`, layout.source_name)
    names.set(`{prefix}.condition`, ', and '.join(conditions))
    let description = `@{prefix}.refined`
    let structure = '{ ptr, ptr, ptr, i64, i64, i64, i64, double, double, i64, i64 }'
    let low = domain.low_real
    let high = domain.high_real
    let first = low is float64 ? float_constant(low.to_string()) : '0xFFF0000000000000'
    let last = high is float64 ? float_constant(high.to_string()) : '0x7FF0000000000000'
    lines.append(`{description} = private constant {structure} \{ ptr {held}, ptr @{prefix}.refined-name, ptr @{prefix}.condition, i64 {domain.low}, i64 {domain.high}, i64 {domain.step}, i64 {domain.remainder}, double {first}, double {last}, i64 {domain.shortest}, i64 {domain.longest} \}`)
    return Ok(description)
