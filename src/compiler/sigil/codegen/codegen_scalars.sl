import std.formats.encoding as encoding
from analyzer_scalars import integer_literal
from analyzer_records import signed_integer_literal
from analyzer_symbols import Annotation, Signature
from codegen_unit import CompileUnit
from codegen_errors import CodegenError, unsupported
from codegen_literals import decode_text, float_constant
from lexer_core import Token
from parser_ast import Node

fn width(kind: string) -> int64:
    return match kind:
        'bool' => 1
        'byte' => 8
        'int8' => 8
        'int32' => 32
        'char' => 32
        'int64' => 64
        'float32' => 32
        'float64' => 64
        'string' => 64
        _ => 0

fn llvm_type(kind: string) -> string:
    return match kind:
        'none' => 'void'
        'float32' => 'float'
        'float64' => 'double'
        'string' => 'ptr'
        _ => `i{width(kind)}`

fn floating(kind: string) -> bool:
    return kind in ['float32', 'float64']

fn signed(kind: string) -> bool:
    return kind in ['int8', 'int32', 'int64']

record Operand:
    kind: string
    value: string
    owned: bool = false

record StorageSlot:
    kind: string
    address: string

fn qualified(scope: string, name: string) -> string:
    return `{scope}:{name}`

fn symbol(scope: string, name: string) -> string:
    return name == 'main' ? '@main' : `@sigil_{encoding.hex(encoding.utf8(qualified(scope, name)))}`

fn key(kind: string, token: Token, value: string) -> string:
    return `{kind}:{token.line}:{token.column}:{token.end_column}:{value}`

record LoopLabels:
    entry: string
    exit: string
    scope_start: int64

class ScalarFunction:
    lines: list[string] = []
    allocations: list[string] = []
    managed_slots: list[StorageSlot] = []
    constants: map[string, string]
    loops: list[LoopLabels] = []
    values: map[string, StorageSlot] = {}
    returns: string = ''
    entry: bool = false
    kinds: map[string, Annotation] = {}
    scope: string = ''
    source_label: string = ''
    signatures: map[string, Signature]
    cursor: int64 = 0

    fn new(unit: CompileUnit, signatures: map[string, Signature], constants: map[string, string]):
        self.scope := unit.analysis.module_name
        self.source_label := `.source.{encoding.hex(encoding.utf8(unit.filename))}`
        self.signatures = signatures
        self.constants = constants
        self.constants.set(self.source_label, unit.filename)
        for annotation in unit.analysis.annotations:
            let id = key(annotation.kind, annotation.token, annotation.value)
            if annotation.reference_module != '' or self.kinds.get(id) is None:
                self.kinds.set(id, annotation)

    fn next_label(self) -> string:
        self.cursor += 1
        return self.cursor.to_string()

    fn output(self, instruction: string) -> string:
        let result = `%v{self.next_label()}`
        self.lines.append(`    {result} = {instruction}`)
        return result

    fn checked(self, operation: string, kind: string, left: string, right: string, token: Token) -> string:
        let ty = llvm_type(kind)
        let pair_type = `\{ {ty}, i1 \}`
        let pair = self.output(`call {pair_type} @llvm.{operation}.with.overflow.{ty}({ty} {left}, {ty} {right})`)
        let value = self.output(`extractvalue {pair_type} {pair}, 0`)
        let overflow = self.output(`extractvalue {pair_type} {pair}, 1`)
        self.guard(overflow, '.integer_overflow', token)
        return value

    fn guard(self, predicate: string, reason: string, token: Token) -> None:
        let label = self.next_label()
        let place = (token.line << 32) | token.column
        self.lines.append(`    br i1 {predicate}, label %trap{label}, label %continue{label}`)
        self.lines.append(`trap{label}:`)
        self.lines.append(`    call void @sigil_trap_report(ptr @{reason}, ptr @{self.source_label}, i64 {place})`)
        self.lines.append('    call void @sigil_stop(i32 -2)')
        self.lines.append('    unreachable')
        self.lines.append(`continue{label}:`)

    fn node_kind(self, node: Node) -> string:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        return info is Annotation ? info.inferred : ''

    fn coerce(self, operand: Operand, target: string, node: Node) -> Result[string, CodegenError]:
        if operand.kind == target:
            return Ok(operand.value)
        if operand.kind == 'string' or target == 'string':
            return Err(unsupported(node))
        let original = width(operand.kind)
        let next = width(target)
        if original == 0 or next == 0:
            return Err(unsupported(node))
        let from_type = llvm_type(operand.kind)
        let to_type = llvm_type(target)
        if floating(target):
            let conversion = (floating(operand.kind) ? (original < next ? 'fpext' : 'fptrunc') :
                              (signed(operand.kind) ? 'sitofp' : 'uitofp'))
            return Ok(self.output(`{conversion} {from_type} {operand.value} to {to_type}`))
        if floating(operand.kind):
            return Err(unsupported(node))
        if original == next:
            return Ok(operand.value)
        if original < next:
            let extension = signed(operand.kind) ? 'sext' : 'zext'
            return Ok(self.output(`{extension} {from_type} {operand.value} to {to_type}`))
        if signed_integer_literal(node) is None:
            return Err(unsupported(node))
        return Ok(self.output(`trunc {from_type} {operand.value} to {to_type}`))

    fn expression(self, node: Node) -> Result[Operand, CodegenError]:
        let kind = self.node_kind(node)
        if width(kind) == 0:
            return Err(unsupported(node))
        if node.kind == 'IntegerLiteral':
            let number = integer_literal(node.value)
            return number is int64 ? Ok(Operand { kind: kind, value: number.to_string() }) : Err(unsupported(node))
        if node.kind == 'StringLiteral':
            return Ok(self.literal_text(try decode_text(node.value)))
        if node.kind == 'StringTemplate':
            return self.template(node)
        if node.kind == 'FloatLiteral':
            let value = try float_constant(node.value, kind == 'float32')
            return Ok(Operand { kind: kind, value: value })
        if node.kind == 'BooleanLiteral':
            return Ok(Operand { kind: 'bool', value: node.value.lower() })
        if node.kind == 'Parenthesized':
            return self.expression(node.children.get(0))
        if node.kind == 'Identifier':
            let stored = self.values.get(node.value)
            if stored is not StorageSlot:
                return Err(unsupported(node))
            let loaded = self.output(`load {llvm_type(stored.kind)}, ptr {stored.address}`)
            return Ok(Operand { kind: stored.kind, value: loaded })
        if node.kind in ['CallExpression', 'ClassMemberAccess']:
            return self.call(node)
        if node.kind == 'CastExpression':
            return self.cast(node, kind)
        if node.kind == 'UnaryExpression' and node.token.kind in ['+', '-'] and floating(kind):
            let child = try self.expression(node.children.get(0))
            let result = node.token.kind == '-' ? self.output(`fneg {llvm_type(kind)} {child.value}`) : child.value
            return Ok(Operand { kind: kind, value: result })
        if node.kind == 'UnaryExpression' and node.token.kind in ['+', '-'] and signed(kind):
            let number = signed_integer_literal(node)
            if number is int64:
                return Ok(Operand { kind: kind, value: number.to_string() })
            let child = node.children.get(0)
            let value = try self.coerce(try self.expression(child), kind, child)
            let result = node.token.kind == '-' ? self.checked('ssub', kind, '0', value, node.token) : value
            return Ok(Operand { kind: kind, value: result })
        if node.kind == 'UnaryExpression' and node.token.kind == 'NOT' and kind == 'bool':
            let child = try self.condition(node.children.get(0))
            return Ok(Operand { kind: 'bool', value: self.output(`xor i1 {child}, true`) })
        if node.kind in ['BinaryExpression', 'LogicalExpression']:
            if kind == 'bool':
                let result = node.token.kind in ['AND', 'OR'] ? try self.logic(node) : try self.compare(node)
                return Ok(Operand { kind: 'bool', value: result })
            if floating(kind):
                return self.float_operation(node, kind)
            return self.integer_operation(node, kind)
        return Err(unsupported(node))

    fn cast(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let child = node.children.get(0)
        let operand = try self.expression(child)
        let source_ty = llvm_type(operand.kind)
        let target_ty = llvm_type(kind)
        if operand.kind == kind:
            return Ok(operand)
        let value = ''
        if kind == 'string':
            return self.format_text(operand, node)
        if operand.kind == 'string':
            return Err(unsupported(node))
        if kind == 'bool':
            let test = floating(operand.kind) ? 'fcmp one' : 'icmp ne'
            let zero = floating(operand.kind) ? '0.0' : '0'
            value := self.output(`{test} {source_ty} {operand.value}, {zero}`)
        else if floating(kind):
            value := try self.coerce(operand, kind, child)
        else if kind == 'char':
            return Err(unsupported(node))
        else if floating(operand.kind):
            value := try self.float_to_integer(operand, kind, node.token)
        else:
            if kind == 'byte' and signed(operand.kind):
                let below = self.output(`icmp slt {source_ty} {operand.value}, 0`)
                let invalid = below
                if width(operand.kind) > 8:
                    let above = self.output(`icmp sge {source_ty} {operand.value}, 256`)
                    invalid := self.output(`or i1 {below}, {above}`)
                self.guard(invalid, '.invalid_byte_cast', node.token)
            value := (width(operand.kind) > width(kind) ?
                self.output(`trunc {source_ty} {operand.value} to {target_ty}`) : try self.coerce(operand, kind, child))
        return Ok(Operand { kind: kind, value: value })

    fn float_to_integer(self, operand: Operand, kind: string, token: Token) -> Result[string, CodegenError]:
        let limits = match kind:
            'byte' => ('0', '256')
            'int8' => ('-128', '128')
            'int32' => ('-2147483648', '2147483648')
            _ => ('-9223372036854775808', '9223372036854775808')
        let (minimum, maximum) = limits
        let single_precision = operand.kind == 'float32'
        let low = try float_constant(minimum, single_precision)
        let high = try float_constant(maximum, single_precision)
        let ty = llvm_type(operand.kind)
        let below = self.output(`fcmp ult {ty} {operand.value}, {low}`)
        let above = self.output(`fcmp oge {ty} {operand.value}, {high}`)
        let invalid = self.output(`or i1 {below}, {above}`)
        self.guard(invalid, '.invalid_float_cast', token)
        let operation = kind == 'byte' ? 'fptoui' : 'fptosi'
        return Ok(self.output(`{operation} {ty} {operand.value} to {llvm_type(kind)}`))

    fn integer_operation(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let left = try self.coerce(try self.expression(lhs), kind, lhs)
        let right = try self.coerce(try self.expression(rhs), kind, rhs)
        if kind == 'string':
            return Err(unsupported(node))
        let ty = llvm_type(kind)
        let operator = node.token.kind
        if operator in ['+', '-', '*'] and signed(kind):
            let operation = operator == '+' ? 'sadd' : operator == '-' ? 'ssub' : 'smul'
            let checked = self.checked(operation, kind, left, right, node.token)
            return Ok(Operand { kind: kind, value: checked })
        if operator in ['//', '%'] and (signed(kind) or kind == 'byte'):
            let result = self.integer_division(node.token, kind, left, right)
            return Ok(Operand { kind: kind, value: result })
        if operator in ['<<', '>>']:
            let invalid = self.output(`icmp uge {ty} {right}, {width(kind)}`)
            self.guard(invalid, '.invalid_shift', node.token)
        let operation = match operator:
            '&' => 'and'
            '|' => 'or'
            '^' => 'xor'
            '<<' => 'shl'
            '>>' => 'lshr'
            _ => ''
        if operation == '':
            return Err(unsupported(node))
        let result = self.output(`{operation} {ty} {left}, {right}`)
        return Ok(Operand { kind: kind, value: result })

    fn integer_division(self, token: Token, kind: string, left: string, right: string) -> string:
        let ty = llvm_type(kind)
        let zero = self.output(`icmp eq {ty} {right}, 0`)
        self.guard(zero, '.zero_divisor', token)
        let remainder_only = token.kind == '%'
        if not signed(kind):
            let operation = remainder_only ? 'urem' : 'udiv'
            return self.output(`{operation} {ty} {left}, {right}`)
        let negative_one = self.output(`icmp eq {ty} {right}, -1`)
        if not remainder_only:
            let smallest = match kind:
                'int8' => '-128'
                'int32' => '-2147483648'
                _ => '-9223372036854775808'
            let at_limit = self.output(`icmp eq {ty} {left}, {smallest}`)
            let overflow = self.output(`and i1 {at_limit}, {negative_one}`)
            self.guard(overflow, '.integer_overflow', token)
        let divisor = self.output(`select i1 {negative_one}, {ty} 1, {ty} {right}`)
        let remainder = self.output(`srem {ty} {left}, {divisor}`)
        let nonzero = self.output(`icmp ne {ty} {remainder}, 0`)
        let signs = self.output(`xor {ty} {remainder}, {divisor}`)
        let opposite = self.output(`icmp slt {ty} {signs}, 0`)
        let changes = self.output(`and i1 {nonzero}, {opposite}`)
        if remainder_only:
            let adjustment = self.output(`select i1 {changes}, {ty} {divisor}, {ty} 0`)
            return self.output(`add {ty} {remainder}, {adjustment}`)
        let quotient = self.output(`sdiv {ty} {left}, {divisor}`)
        let negated = self.output(`sub {ty} 0, {quotient}`)
        let signed_quotient = self.output(`select i1 {negative_one}, {ty} {negated}, {ty} {quotient}`)
        let adjustment = self.output(`zext i1 {changes} to {ty}`)
        return self.output(`sub {ty} {signed_quotient}, {adjustment}`)

    fn float_operation(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let operation = match node.token.kind:
            '+' => 'fadd'
            '-' => 'fsub'
            '*' => 'fmul'
            '/' => 'fdiv'
            _ => ''
        if operation == '':
            return Err(unsupported(node))
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let left = try self.coerce(try self.expression(lhs), kind, lhs)
        let right = try self.coerce(try self.expression(rhs), kind, rhs)
        let result = self.output(`{operation} {llvm_type(kind)} {left}, {right}`)
        return Ok(Operand { kind: kind, value: result })

    fn logic(self, node: Node) -> Result[string, CodegenError]:
        let lhs = try self.condition(node.children.get(0))
        let label = self.next_label()
        let slot = `%logic{label}`
        self.allocations.append(`    {slot} = alloca i1`)
        self.lines.append(`    store i1 {lhs}, ptr {slot}`)
        let both = node.token.kind == 'AND'
        let yes = both ? `right{label}` : `join_logic{label}`
        let no = both ? `join_logic{label}` : `right{label}`
        self.lines.append(`    br i1 {lhs}, label %{yes}, label %{no}`)
        self.lines.append(`right{label}:`)
        let rhs = try self.condition(node.children.get(1))
        self.lines.append(`    store i1 {rhs}, ptr {slot}`)
        self.lines.append(`    br label %join_logic{label}`)
        self.lines.append(`join_logic{label}:`)
        return Ok(self.output(`load i1, ptr {slot}`))

    fn call(self, node: Node) -> Result[Operand, CodegenError]:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        let scope = self.scope
        let name = node.value
        let invocation = node
        if info is Annotation and info.reference_module != '' and not info.reference_module.starts_with('@'):
            scope := info.reference_module
            name := info.reference_name
        else if node.kind == 'ClassMemberAccess':
            return Err(unsupported(node))
        loop invocation.kind == 'ClassMemberAccess' and invocation.children.len() == 1:
            invocation := invocation.children.get(0)
        let target = self.signatures.get(qualified(scope, name))
        if target is not Signature or target.parameter_types.len() != invocation.children.len() or target.name == 'main':
            return Err(unsupported(node))
        let arguments: list[string] = []
        let temporaries: list[Operand] = []
        for index in 0..invocation.children.len():
            let part = invocation.children.get(index)
            let kind = target.parameter_types.get(index)
            let argument = try self.expression(part)
            let value = try self.coerce(argument, kind, part)
            arguments.append(`{llvm_type(kind)} {value}`)
            if argument.owned:
                temporaries.append(argument)
        let call = `call {llvm_type(target.return_type)} {symbol(scope, name)}({', '.join(arguments)})`
        let result = ''
        if target.return_type == 'none':
            self.lines.append(`    {call}`)
        else:
            result := self.output(call)
        for temporary in temporaries:
            self.release(temporary)
        return Ok(Operand { kind: target.return_type, value: result, owned: target.return_type == 'string' })

    fn condition(self, node: Node) -> Result[string, CodegenError]:
        let operand = try self.expression(node)
        return operand.kind == 'bool' ? Ok(operand.value) : Err(unsupported(node))

    fn compare(self, node: Node) -> Result[string, CodegenError]:
        let predicate = match node.token.kind:
            '==' => 'eq'
            '!=' => 'ne'
            '<' => 'lt'
            '<=' => 'le'
            '>' => 'gt'
            '>=' => 'ge'
            _ => ''
        if predicate == '':
            return Err(unsupported(node))
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let left = try self.expression(lhs)
        let right = try self.expression(rhs)
        if left.kind == 'string' and right.kind == 'string':
            let order = self.output(`call i32 @sigil_string_compare(ptr {left.value}, ptr {right.value})`)
            self.release(left)
            self.release(right)
            let relation = predicate in ['eq', 'ne'] ? predicate : `s{predicate}`
            return Ok(self.output(`icmp {relation} i32 {order}, 0`))
        if floating(left.kind) or floating(right.kind):
            let precision = left.kind == 'float64' or right.kind == 'float64' ? 'float64' : 'float32'
            let a = try self.coerce(left, precision, lhs)
            let b = try self.coerce(right, precision, rhs)
            let condition = predicate == 'ne' ? 'une' : `o{predicate}`
            return Ok(self.output(`fcmp {condition} {llvm_type(precision)} {a}, {b}`))
        let kind = width(left.kind) >= width(right.kind) ? left.kind : right.kind
        let relation = predicate in ['eq', 'ne'] ? predicate : `{signed(kind) ? 's' : 'u'}{predicate}`
        let a = try self.coerce(left, kind, lhs)
        let b = try self.coerce(right, kind, rhs)
        return Ok(self.output(`icmp {relation} {llvm_type(kind)} {a}, {b}`))

    fn retain(self, value: Operand) -> string:
        if value.kind == 'string' and not value.owned:
            self.lines.append(`    call void @sigil_string_retain(ptr {value.value})`)
        return value.value

    fn release(self, value: Operand) -> None:
        if value.kind == 'string' and value.owned:
            self.lines.append(`    call void @sigil_string_release(ptr {value.value})`)

    fn release_slot(self, slot: StorageSlot) -> None:
        let held = self.output(`load ptr, ptr {slot.address}`)
        self.release(Operand { kind: slot.kind, value: held, owned: true })

    fn unwind(self, start: int64) -> None:
        let index = self.managed_slots.len()
        loop index > start:
            index -= 1
            self.release_slot(self.managed_slots.get(index))

    fn bind(self, name: string, operand: Operand) -> None:
        let slot = `%local{self.next_label()}`
        let ty = llvm_type(operand.kind)
        self.allocations.append(`    {slot} = alloca {ty}`)
        let value = self.retain(operand)
        self.lines.append(`    store {ty} {value}, ptr {slot}`)
        let storage = StorageSlot { kind: operand.kind, address: slot }
        self.values.set(name, storage)
        if operand.kind == 'string':
            self.managed_slots.append(storage)

    fn block(self, nodes: list[Node], scoped: bool = true) -> Result[bool, CodegenError]:
        let before = self.values
        let start = self.managed_slots.len()
        if scoped:
            self.values := {}
            for name, slot in before:
                self.values.set(name, slot)
        let finished = false
        for node in nodes:
            if finished:
                break
            finished := try self.statement(node)
        if scoped:
            if not finished:
                self.unwind(start)
            loop self.managed_slots.len() > start:
                let _ = self.managed_slots.pop()
            self.values := before
        return Ok(finished)

    fn conditional(self, node: Node) -> Result[bool, CodegenError]:
        let group = self.next_label()
        let merge = `join{group}`
        let continues = false
        let ends_with_else = false
        for index in 0..node.children.len():
            let branch = node.children.get(index)
            let otherwise = branch.kind == 'ElseStatement'
            let more = index + 1 < node.children.len()
            let fallthrough = more ? `test{group}.{index + 1}` : merge
            ends_with_else := otherwise
            if not otherwise:
                let condition = try self.condition(branch.children.get(0))
                let entered = `branch{group}.{index}`
                self.lines.append(`    br i1 {condition}, label %{entered}, label %{fallthrough}`)
                self.lines.append(`{entered}:`)
            let statements = otherwise ? branch.children : branch.children.get(1).children
            if not (try self.block(statements)):
                self.lines.append(`    br label %{merge}`)
                continues := true
            if more:
                self.lines.append(`{fallthrough}:`)
        if not ends_with_else or continues:
            self.lines.append(`{merge}:`)
            return Ok(false)
        return Ok(true)

    fn loop_statement(self, node: Node) -> Result[bool, CodegenError]:
        let group = self.next_label()
        let condition = node.children.get(0).children
        let labels = LoopLabels { entry: `loop{group}`, exit: `exit{group}`, scope_start: self.managed_slots.len() }
        let body = `body{group}`
        self.lines.append(`    br label %{labels.entry}`)
        self.lines.append(`{labels.entry}:`)
        let decision = condition.len() == 0 ? 'true' : try self.condition(condition.get(0))
        self.lines.append(`    br i1 {decision}, label %{body}, label %{labels.exit}`)
        self.lines.append(`{body}:`)
        self.loops.append(labels)
        let finished = try self.block(node.children.get(1).children)
        let _ = self.loops.pop()
        if not finished:
            self.lines.append(`    br label %{labels.entry}`)
        self.lines.append(`{labels.exit}:`)
        return Ok(false)

    fn statement(self, node: Node) -> Result[bool, CodegenError]:
        if node.kind == 'ReturnStatement':
            if node.children.len() == 0:
                self.unwind(0)
                self.lines.append(self.entry ? '    ret i32 0' : '    ret void')
            else:
                let child = node.children.get(0)
                let operand = try self.expression(child)
                let converted = try self.coerce(operand, self.returns, child)
                let value = self.retain(Operand { kind: self.returns, value: converted, owned: operand.owned })
                self.unwind(0)
                self.lines.append(`    ret {llvm_type(self.returns)} {value}`)
            return Ok(true)
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration'] and node.children.len() > 0:
            let first = node.children.get(0)
            if first.kind == 'TypeAnnotation' and node.children.len() < 2:
                return Err(unsupported(node))
            let child = node.children.get(first.kind == 'TypeAnnotation' ? 1 : 0)
            let operand = try self.expression(child)
            let kind = self.node_kind(node)
            let value = try self.coerce(operand, kind, child)
            self.bind(node.value, Operand { kind: kind, value: value, owned: operand.owned })
            return Ok(false)
        if node.kind == 'ConditionalStatement':
            return self.conditional(node)
        if node.kind == 'LoopStatement':
            return self.loop_statement(node)
        if node.kind in ['BreakStatement', 'ContinueStatement'] and self.loops.len() > 0:
            let labels = self.loops.get(self.loops.len() - 1)
            let target = node.kind == 'BreakStatement' ? labels.exit : labels.entry
            self.unwind(labels.scope_start)
            self.lines.append(`    br label %{target}`)
            return Ok(true)
        if node.kind == 'AssignmentExpression' and node.children.get(0).kind == 'Identifier':
            let slot = self.values.get(node.children.get(0).value)
            if slot is not StorageSlot or node.token.kind not in ['=', ':=']:
                return Err(unsupported(node))
            let child = node.children.get(1)
            let operand = try self.expression(child)
            let converted = try self.coerce(operand, slot.kind, child)
            let value = self.retain(Operand { kind: slot.kind, value: converted, owned: operand.owned })
            if slot.kind == 'string':
                self.release_slot(slot)
            self.lines.append(`    store {llvm_type(slot.kind)} {value}, ptr {slot.address}`)
            return Ok(false)
        if node.kind == 'CallExpression' and node.value == 'print' and self.signatures.get(qualified(self.scope, 'print')) is None and self.kinds.get(key(node.kind, node.token, node.value)) is Annotation:
            if node.children.len() != 1:
                return Err(unsupported(node))
            let child = node.children.get(0)
            let operand = try self.expression(child)
            if operand.kind == 'string':
                self.lines.append(`    call void @sigil_print_string(ptr {operand.value})`)
                self.release(operand)
                return Ok(false)
            let suffix = match operand.kind:
                'bool' => 'bool'
                'char' => 'char'
                'int64' => 'i64'
                'float32' => 'f32'
                'float64' => 'f64'
                _ => 'i32'
            let kind = operand.kind == 'int64' or floating(operand.kind) ? operand.kind : 'int32'
            let value = try self.coerce(operand, kind, child)
            self.lines.append(`    call void @sigil_print_{suffix}({llvm_type(kind)} {value})`)
            return Ok(false)
        if node.kind in ['CallExpression', 'ClassMemberAccess']:
            self.release(try self.call(node))
            return Ok(false)
        return Err(unsupported(node))

    fn literal_text(self, text: string) -> Operand:
        let bytes = encoding.utf8(text)
        let name = `.text.{encoding.hex(bytes)}`
        self.constants.set(name, text)
        let value = self.output(`call ptr @sigil_string_new_static(ptr @{name}, i64 {bytes.len()}, i64 {text.len()})`)
        return Operand { kind: 'string', value: value, owned: true }

    fn format_text(self, operand: Operand, node: Node) -> Result[Operand, CodegenError]:
        if operand.kind == 'string':
            return Ok(operand)
        let suffix = match operand.kind:
            'bool' => 'format_bool'
            'char' => 'string_from_scalar'
            'int64' => 'format_i64'
            'float32' => 'format_f32'
            'float64' => 'format_f64'
            _ => 'format_i32'
        let kind = operand.kind == 'int64' or floating(operand.kind) ? operand.kind : 'int32'
        let value = try self.coerce(operand, kind, node)
        let text = self.output(`call ptr @sigil_{suffix}({llvm_type(kind)} {value})`)
        return Ok(Operand { kind: 'string', value: text, owned: true })

    fn template(self, node: Node) -> Result[Operand, CodegenError]:
        let count = node.children.len()
        if count == 0:
            return Ok(self.literal_text(''))
        let slot = `%pieces{self.next_label()}`
        self.allocations.append(`    {slot} = alloca [{count} x ptr]`)
        let held: list[Operand] = []
        for index in 0..count:
            let child = node.children.get(index)
            let operand = (child.kind == 'TemplateText' ? self.literal_text(child.value) :
                           try self.format_text(try self.expression(child), child))
            let value = self.retain(operand)
            held.append(Operand { kind: 'string', value: value, owned: true })
            let item = self.output(`getelementptr [{count} x ptr], ptr {slot}, i64 0, i64 {index}`)
            self.lines.append(`    store ptr {value}, ptr {item}`)
        let result = self.output(`call ptr @sigil_string_concat(ptr {slot}, i64 {count})`)
        for operand in held:
            self.release(operand)
        return Ok(Operand { kind: 'string', value: result, owned: true })

    pub fn lower(self, signature: Signature) -> Result[list[string], CodegenError]:
        self.entry := signature.name == 'main'
        self.returns := self.entry ? 'int32' : signature.return_type
        let parameters: list[string] = []
        for index in 0..signature.parameters.len():
            let name = `%p{index}`
            let kind = signature.parameter_types.get(index)
            parameters.append(`{llvm_type(kind)} {name}`)
            self.bind(signature.parameters.get(index).value, Operand { kind: kind, value: name })
        let returned = try self.block(signature.body, scoped=false)
        if not returned:
            if signature.return_type != 'none':
                return Err(CodegenError { message: `Native codegen cannot return from {signature.name}` })
            self.unwind(0)
            self.lines.append(self.entry ? '    ret i32 0' : '    ret void')
        let instructions = [`define {llvm_type(self.returns)} {symbol(self.scope, signature.name)}({', '.join(parameters)}) \{`, 'entry:']
        for allocation in self.allocations:
            instructions.append(allocation)
        for instruction in self.lines:
            instructions.append(instruction)
        instructions.append('}')
        return Ok(instructions)
fn global_text(name: string, value: string) -> string:
    let hex = encoding.hex(encoding.utf8(value))
    let bytes: list[string] = []
    let index: int64 = 0
    loop index < hex.len():
        bytes.append(''.join(['\\', hex.slice(index, index + 2)]))
        index += 2
    let length = hex.len() // 2 + 1
    bytes.append('\\00')
    let spelling = ''.join(bytes)
    return `@{name} = private unnamed_addr constant [{length} x i8] c"{spelling}"`

fn register_unit(unit: CompileUnit, functions: map[string, Signature], is_entry: bool) -> Result[None, CodegenError]:
    for signature in unit.analysis.signatures:
        if (signature.effects.len() != 0 or signature.blocking or signature.asynchronous or
            signature.generics.names.len() != 0 or signature.c_import_name != '' or
            (width(signature.return_type) == 0 and signature.return_type != 'none')):
            return Err(CodegenError { message: `Native codegen has no lowering for signature of {signature.name}` })
        if signature.name == 'main' and not is_entry:
            return Err(CodegenError { message: `Only the entry module can declare main: '{unit.filename}'` })
        for parameter in signature.parameter_types:
            if width(parameter) == 0:
                return Err(CodegenError { message: `Native codegen cannot lower parameter type {parameter}` })
        functions.set(qualified(unit.analysis.module_name, signature.name), signature)
    return Ok(None)

fn emit_unit(unit: CompileUnit, functions: map[string, Signature], constants: map[string, string],
             sections: list[string]) -> Result[None, CodegenError]:
    for parsed in unit.nodes:
        if parsed.kind in ['ImportStatement', 'ModuleDeclaration'] or parsed.kind == 'ExportDeclaration' and parsed.value == 'names':
            continue
        let node = parsed.kind == 'ExportDeclaration' ? parsed.children.get(0) : parsed
        if node.kind not in ['FunctionDeclaration', 'MainDeclaration']:
            return Err(unsupported(node))
        let signature = functions.get(qualified(unit.analysis.module_name, node.value))
        if signature is not Signature:
            return Err(unsupported(node))
        let lowered = try ScalarFunction(unit, functions, constants).lower(signature)
        for line in lowered:
            sections.append(line)
    return Ok(None)

export fn emit_scalar_ir(units: list[CompileUnit]) -> Result[string, CodegenError]:
    let functions: map[string, Signature] = {}
    let last = units.len() - 1
    for index in 0..units.len():
        try register_unit(units.get(index), functions, index == last)
    if last < 0 or functions.get(qualified(units.get(last).analysis.module_name, 'main')) is None:
        return Err(CodegenError { message: 'Native codegen requires a main function' })
    let sections = [global_text('.integer_overflow', 'integer overflow'),
                    global_text('.zero_divisor', 'division by zero'),
                    global_text('.invalid_shift', 'the shift count is negative, or not less than the number of bits'),
                    global_text('.invalid_byte_cast', 'the value does not fit byte'),
                    global_text('.invalid_float_cast', 'the float value does not fit the integer type'),
                    'declare void @sigil_trap_report(ptr, ptr, i64)', 'declare void @sigil_stop(i32)',
                    'declare void @sigil_print_i32(i32)', 'declare void @sigil_print_i64(i64)',
                    'declare void @sigil_print_bool(i32)', 'declare void @sigil_print_char(i32)',
                    'declare void @sigil_print_f32(float)', 'declare void @sigil_print_f64(double)',
                    'declare ptr @sigil_string_new_static(ptr, i64, i64)',
                    'declare void @sigil_print_string(ptr)', 'declare void @sigil_string_release(ptr)',
                    'declare void @sigil_string_retain(ptr)', 'declare ptr @sigil_string_concat(ptr, i64)',
                    'declare i32 @sigil_string_compare(ptr, ptr)', 'declare ptr @sigil_string_from_scalar(i32)',
                    'declare ptr @sigil_format_bool(i32)', 'declare ptr @sigil_format_i32(i32)',
                    'declare ptr @sigil_format_i64(i64)', 'declare ptr @sigil_format_f32(float)',
                    'declare ptr @sigil_format_f64(double)']
    let constants: map[string, string] = {}
    for operator in ['sadd', 'ssub', 'smul']:
        for ty in ['i8', 'i32', 'i64']:
            sections.append(`declare \{ {ty}, i1 \} @llvm.{operator}.with.overflow.{ty}({ty}, {ty})`)
    for unit in units:
        try emit_unit(unit, functions, constants, sections)
    for name, value in constants:
        sections.append(global_text(name, value))
    sections.append('')
    return Ok('\n'.join(sections))
