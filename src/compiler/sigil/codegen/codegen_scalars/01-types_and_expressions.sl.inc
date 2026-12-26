import std.formats.encoding as encoding
from analyzer_classes import ClassField, ClassLayout, ClassMethod
from analyzer_collections import SortArguments, collection_argument, sort_arguments
from analyzer_ffi import is_c_pointer
from analyzer_scalars import integer_literal
from analyzer_records import EnumLayout, signed_integer_literal
from analyzer_symbols import Annotation, Signature
from codegen_unit import CompileUnit
from codegen_errors import CodegenError, unsupported
from codegen_list_access import list_access_ir, list_access_name
from codegen_literals import decode_text, float_constant
from codegen_objects import LoweredClass, class_symbol, class_type
from codegen_records import LoweredRecord, record_layouts, record_type
from codegen_types import LoweredTypes, c_parameter_type, c_return_type, c_variadic_type, floating, iterator_element, list_element, map_parts, scalar, set_element, sum_parts, task_result, tuple_parts, width
from lexer_core import Token
from parser_ast import Node

fn signed(kind: string) -> bool:
    return kind in ['int8', 'int32', 'int64']

fn power_of_two_shift(value: int64) -> int64:
    if value < 1 or (value & (value - 1)) != 0:
        return -1
    let shift: int64 = 0
    let remaining = value
    loop remaining > 1:
        remaining := remaining >> 1
        shift += 1
    return shift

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
    global_slots: map[string, StorageSlot]
    returns: string = ''
    constructing: bool = false
    entry: bool = false
    kinds: map[string, Annotation] = {}
    layouts: LoweredTypes
    scope: string = ''
    source_label: string = ''
    unit: CompileUnit
    signatures: map[string, Signature]
    element_types: set[string]
    native_declarations: map[string, string]
    cursor: int64 = 0

    fn new(unit: CompileUnit, signatures: map[string, Signature], constants: map[string, string],
           layouts: LoweredTypes, element_types: set[string], native_declarations: map[string, string],
           global_slots: map[string, StorageSlot]):
        self.layouts = layouts
        self.scope := unit.analysis.module_name
        self.source_label := `.source.{encoding.hex(encoding.utf8(unit.filename))}`
        self.signatures = signatures
        self.constants = constants
        self.element_types = element_types
        self.native_declarations = native_declarations
        self.global_slots = global_slots
        self.unit = unit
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
        let ty = self.layouts.llvm_type(kind)
        let pair_type = `\{ {ty}, i1 \}`
        let pair = self.output(`call {pair_type} @llvm.{operation}.with.overflow.{ty}({ty} {left}, {ty} {right})`)
        let value = self.output(`extractvalue {pair_type} {pair}, 0`)
        let overflow = self.output(`extractvalue {pair_type} {pair}, 1`)
        self.guard(overflow, '.integer_overflow', token)
        return value

    fn guard(self, predicate: string, reason: string, token: Token) -> None:
        let label = self.next_label()
        self.lines.append(`    br i1 {predicate}, label %trap{label}, label %continue{label}`)
        self.lines.append(`trap{label}:`)
        self.trap(reason, token)
        self.lines.append(`continue{label}:`)

    fn trap(self, reason: string, token: Token) -> None:
        let place = (token.line << 32) | token.column
        self.lines.append(`    call void @sigil_trap_report(ptr @{reason}, ptr @{self.source_label}, i64 {place})`)
        self.lines.append('    call void @sigil_stop(i32 -2)')
        self.lines.append('    unreachable')

    fn node_kind(self, node: Node) -> string:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        return info is Annotation ? info.inferred : ''

    fn local_or_global(self, name: string) -> Option[StorageSlot]:
        let lexical = self.values.get(name)
        return lexical is StorageSlot ? lexical : self.global_slots.get(qualified(self.scope, name))

    fn referenced_global(self, node: Node) -> Option[StorageSlot]:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is Annotation and info.reference_module != '' and not info.reference_module.starts_with('@'):
            return self.global_slots.get(qualified(info.reference_module, info.reference_name))
        return None

    fn load_slot(self, stored: StorageSlot, narrowed: string) -> Operand:
        let ty = self.layouts.llvm_type(stored.kind)
        let loaded = self.output(`load {ty}, ptr {stored.address}`)
        if narrowed != stored.kind and stored.kind == `Option[{narrowed}]`:
            let value = self.output(`extractvalue {ty} {loaded}, 1`)
            return Operand { kind: narrowed, value: value }
        return Operand { kind: stored.kind, value: loaded }

    fn coerce(self, operand: Operand, target: string, node: Node) -> Result[string, CodegenError]:
        if operand.kind == target:
            return Ok(operand.value)
        let source_class = self.layouts.objects.get(operand.kind)
        if source_class is LoweredClass and source_class.source.order.contains(target):
            return Ok(operand.value)
        if target.starts_with('Option['):
            if operand.kind == 'none':
                return Ok('zeroinitializer')
            let inner = sum_parts(target).get(0)
            let value = try self.coerce(operand, inner, node)
            let ty = self.layouts.llvm_type(target)
            let tagged = self.output(`insertvalue {ty} zeroinitializer, i1 true, 0`)
            return Ok(self.output(`insertvalue {ty} {tagged}, {self.layouts.payload_type(inner)} {value}, 1`))
        if operand.kind == 'string' or target == 'string':
            return Err(unsupported(node))
        let original = width(operand.kind)
        let next = width(target)
        if original == 0 or next == 0:
            return Err(unsupported(node))
        let from_type = self.layouts.llvm_type(operand.kind)
        let to_type = self.layouts.llvm_type(target)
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
        if node.kind == 'NoneLiteral':
            return Ok(Operand { kind: 'none', value: '0' })
        if node.kind == 'TryExpression':
            return self.try_result(node)
        if node.kind == 'AwaitExpression':
            return self.await_task(node)
        if kind != 'none' and not self.layouts.available(kind):
            return Err(unsupported(node))
        let object_call = self.kinds.get(key(node.kind, node.token, node.value))
        if object_call is Annotation and object_call.reference_module in ['@new', '@static-receiver']:
            return self.object_call(node, object_call)
        if node.kind == 'IntegerLiteral':
            let number = integer_literal(node.value)
            if number is not int64:
                return Err(unsupported(node))
            let value = floating(kind) ? self.output(`sitofp i64 {number} to {self.layouts.llvm_type(kind)}`) : number.to_string()
            return Ok(Operand { kind: kind, value: value })
        if node.kind == 'StringLiteral':
            return Ok(self.literal_text(try decode_text(node.value)))
        if node.kind == 'CharLiteral':
            let codepoint = int32(char(try decode_text(node.value)))
            return Ok(Operand { kind: 'char', value: codepoint.to_string() })
        if node.kind == 'StringTemplate':
            return self.template(node)
        if node.kind == 'FloatLiteral':
            let value = try float_constant(node.value, kind == 'float32')
            return Ok(Operand { kind: kind, value: value })
        if node.kind == 'BooleanLiteral':
            return Ok(Operand { kind: 'bool', value: node.value.lower() })
        if node.kind == 'Parenthesized':
            return self.expression(node.children.get(0))
        if node.kind == 'TernaryExpression':
            return self.ternary(node, kind)
        if node.kind == 'MatchExpression':
            return self.emit_match(node, kind)
        if node.kind == 'CoalesceExpression':
            return self.coalesce(node, kind)
        if node.kind == 'AssignmentExpression' and node.children.get(0).kind == 'Identifier':
            let stored = try self.assign_identifier(node)
            return Ok(Operand { ...stored, value: self.retain(stored), owned: self.needs_storage(stored.kind) })
        if node.kind == 'AssignmentExpression':
            return self.assign_object_field(node)
        if node.kind == 'Identifier':
            let lexical = self.local_or_global(node.value)
            let stored = lexical is StorageSlot ? lexical : self.referenced_global(node)
            if stored is not StorageSlot:
                return Err(unsupported(node))
            return Ok(self.load_slot(stored, kind))
        if node.kind == 'RecordLiteral':
            return self.record_expression(node, kind)
        if node.kind == 'ListLiteral':
            return self.list_literal(node, kind)
        if node.kind in ['MapLiteral', 'SetLiteral']:
            return self.hashed_literal(node, kind)
        if node.kind == 'TupleLiteral' and kind.starts_with('tuple['):
            return self.tuple_literal(node, kind)
        if node.kind == 'CallExpression' and node.value == 'len' and node.children.len() == 1:
            let call_info = self.kinds.get(key(node.kind, node.token, node.value))
            let argument = node.children.get(0)
            let argument_kind = self.node_kind(argument)
            if call_info is Annotation and call_info.reference_module == '' and self.layouts.reference_family(argument_kind) in ['list', 'map', 'set']:
                let receiver = try self.expression(argument)
                let count = self.collection_length(receiver)
                self.release(receiver)
                return Ok(Operand { kind: 'int64', value: count })
        if node.kind in ['CallExpression', 'IndexedCall'] and is_c_pointer(kind):
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '@c-pointer-constructor':
                if node.children.len() == 1:
                    return Ok(Operand { kind: kind, value: 'null' })
                let converted = try self.expression(node.children.get(0))
                return Ok(Operand { kind: kind, value: converted.value })
        if node.kind == 'ClassMemberAccess':
            if object_call is Annotation and object_call.reference_module == '' and object_call.variant != '' and self.layouts.enums.get(kind) is EnumLayout:
                return Ok(Operand { kind: kind, value: enum_constant(kind, object_call.variant) })
            let imported = self.referenced_global(node)
            if imported is StorageSlot:
                let value = self.output(`load {self.layouts.llvm_type(imported.kind)}, ptr {imported.address}`)
                return Ok(Operand { kind: imported.kind, value: value })
            let stored = self.local_or_global(node.value)
            if stored is StorageSlot:
                let info = self.kinds.get(key(node.kind, node.token, node.value))
                let receiver = info is Annotation and info.reference_module == '@narrowed' ? info.variant : stored.kind
                if self.layouts.available(receiver):
                    return self.member_access(self.load_slot(stored, receiver), node.children.get(0), node.token)
        if node.kind == 'ReceiverMember':
            let receiver = try self.expression(node.children.get(0))
            return self.member_access(receiver, node.children.get(1), node.token)
        if node.kind == 'CallExpression' and node.value in ['Ok', 'Err'] and kind.starts_with('Result['):
            return self.result_expression(node, kind)
        if node.kind in ['CallExpression', 'ClassMemberAccess']:
            return self.call(node)
        if node.kind == 'CastExpression':
            return self.cast(node, kind)
        if node.kind == 'UnaryExpression' and node.token.kind in ['+', '-'] and floating(kind):
            let child = try self.expression(node.children.get(0))
            let result = node.token.kind == '-' ? self.output(`fneg {self.layouts.llvm_type(kind)} {child.value}`) : child.value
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
        if node.token.kind == 'IS' and kind == 'bool':
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '@type-test':
                return self.option_type_test(node, info.reference_name)
            return self.identity(node)
        if node.kind in ['BinaryExpression', 'LogicalExpression']:
            if kind == 'bool':
                let result = node.token.kind in ['AND', 'OR'] ? try self.logic(node) : try self.compare(node)
                return Ok(Operand { kind: 'bool', value: result })
            if floating(kind):
                return self.float_operation(node, kind, node.token.kind)
            return self.integer_operation(node, kind, node.token.kind)
        return Err(unsupported(node))

    fn record_expression(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let layout = self.layouts.records.get(kind)
        if layout is not LoweredRecord or layout.fields.len() != node.children.len():
            return Err(unsupported(node))
        let aggregate = 'zeroinitializer'
        let ty = self.layouts.llvm_type(kind)
        let temporary = self.hold_temporary(Operand { kind: kind, value: aggregate, owned: true })
        for part in node.children:
            let index = layout.field_index(part.value)
            if index < 0 or part.kind != 'NamedArgument':
                return Err(unsupported(part))
            let child = part.children.get(0)
            let field = layout.fields.get(index).kind
            let operand = try self.expression(child)
            let adjusted = try self.coerce(operand, field, child)
            let value = self.snapshot(Operand { kind: field, value: adjusted, owned: operand.owned })
            aggregate := self.output(`insertvalue {ty} {aggregate}, {self.layouts.llvm_type(field)} {value}, {index}`)
            self.lines.append(`    store {ty} {aggregate}, ptr {temporary}`)
        let _ = self.managed_slots.pop()
        return Ok(Operand { kind: kind, value: aggregate, owned: true })

    fn member_access(self, receiver: Operand, member: Node, token: Token) -> Result[Operand, CodegenError]:
        let receiver_class = self.layouts.objects.get(receiver.kind)
        if receiver_class is LoweredClass:
            return self.object_member(receiver, member, token, receiver_class)
        if is_c_pointer(receiver.kind):
            return self.pointer_access(receiver, member)
        if list_element(receiver.kind) != '':
            return self.list_member(receiver, member, token)
        if self.layouts.reference_family(receiver.kind) in ['map', 'set']:
            return self.hashed_member(receiver, member, token)
        if scalar(receiver.kind):
            return self.lower_text_member(receiver, member, token)
        let layout = self.layouts.records.get(receiver.kind)
        if layout is not LoweredRecord or member.kind != 'ClassMemberAccess':
            return Err(unsupported(member))
        let index = layout.field_index(member.value)
        if index < 0:
            return Err(unsupported(member))
        let field = layout.fields.get(index)
        let value = self.output(`extractvalue {self.layouts.llvm_type(receiver.kind)} {receiver.value}, {index}`)
        let extracted = Operand { kind: field.kind, value: value }
        if receiver.owned:
            let _ = self.retain(extracted)
            self.release(receiver)
        let operand = Operand { ...extracted, owned: receiver.owned }
        return member.children.len() == 0 ? Ok(operand) : self.member_access(operand, member.children.get(0), token)

    fn pointer_access(self, address: Operand, member: Node) -> Result[Operand, CodegenError]:
        if member.kind != 'CallExpression':
            return Err(unsupported(member))
        if member.value == 'is_null':
            let result = self.output(`icmp eq ptr {address.value}, null`)
            return Ok(Operand { kind: 'bool', value: result })
        let kind = address.kind.slice(4, address.kind.len() - 1)
        let ty = self.layouts.llvm_type(kind)
        if member.value == 'read':
            let result = self.output(`load {ty}, ptr {address.value}`)
            return Ok(Operand { kind: kind, value: result })
        let child = member.children.get(0)
        let operand = try self.expression(child)
        if member.value == 'offset':
            let count = try self.coerce(operand, 'int64', child)
            let result = self.output(`getelementptr {ty}, ptr {address.value}, i64 {count}`)
            return Ok(Operand { kind: address.kind, value: result })
        if member.value == 'write':
            let value = try self.coerce(operand, kind, child)
            self.lines.append(`    store {ty} {value}, ptr {address.value}`)
            return Ok(Operand { kind: 'none', value: '' })
        return Err(unsupported(member))

    fn pack_result(self, kind: string, value: string, success: bool) -> string:
        let parts = sum_parts(kind)
        let ty = self.layouts.llvm_type(kind)
        let index: int64 = success ? 0 : 1
        let tagged = success ? self.output(`insertvalue {ty} zeroinitializer, i8 1, 0`) : 'zeroinitializer'
        return self.output(`insertvalue {ty} {tagged}, {self.layouts.payload_type(parts.get(index))} {value}, {index + 1}`)

    fn result_expression(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        if node.children.len() != 1:
            return Err(unsupported(node))
        let success = node.value == 'Ok'
        let part = sum_parts(kind).get(success ? 0 : 1)
        let child = node.children.get(0)
        let operand = try self.expression(child)
        let stored = try self.coerce(operand, part, child)
        let value = self.retain(Operand { kind: part, value: stored, owned: operand.owned })
        return Ok(Operand { kind: kind, value: self.pack_result(kind, value, success), owned: true })

    fn try_result(self, node: Node) -> Result[Operand, CodegenError]:
        let child = node.children.get(0)
        let operand = try self.expression(child)
        let found = sum_parts(operand.kind)
        let wanted = sum_parts(self.returns)
        if found.len() != 2 or wanted.len() != 2 or found.get(1) != wanted.get(1) or self.entry:
            return Err(unsupported(node))
        let ty = self.layouts.llvm_type(operand.kind)
        let label = self.next_label()
        let tag = self.output(`extractvalue {ty} {operand.value}, 0`)
        let ok = self.output(`icmp ne i8 {tag}, 0`)
        self.lines.append(`    br i1 {ok}, label %try_ok{label}, label %try_err{label}`)
        self.lines.append(`try_err{label}:`)
        let failed = self.output(`extractvalue {ty} {operand.value}, 2`)
        let error = self.retain(Operand { kind: found.get(1), value: failed, owned: operand.owned })
        let returned = self.pack_result(self.returns, error, success=false)
        self.unwind(0)
        self.lines.append(`    ret {self.layouts.llvm_type(self.returns)} {returned}`)
        self.lines.append(`try_ok{label}:`)
        let success = self.output(`extractvalue {ty} {operand.value}, 1`)
        return Ok(Operand { kind: found.get(0), value: success, owned: operand.owned })

    fn store_choice(self, slot: string, kind: string, operand: Operand, node: Node, join_label: string) -> Result[None, CodegenError]:
        let converted = try self.coerce(operand, kind, node)
        let held = self.retain(Operand { kind: kind, value: converted, owned: operand.owned })
        self.lines.append(`    store {self.layouts.llvm_type(kind)} {held}, ptr {slot}`)
        self.lines.append(`    br label %{join_label}`)
        return Ok(None)

    fn ternary(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let condition = try self.condition(node.children.get(0))
        let label = self.next_label()
        let slot = `%choice{label}`
        let join_label = `choice_join{label}`
        let ty = self.layouts.llvm_type(kind)
        self.allocations.append(`    {slot} = alloca {ty}`)
        self.lines.append(`    br i1 {condition}, label %choice_yes{label}, label %choice_no{label}`)
        self.lines.append(`choice_yes{label}:`)
        let yes = node.children.get(1)
        try self.store_choice(slot, kind, try self.expression(yes), yes, join_label)
        self.lines.append(`choice_no{label}:`)
        let no = node.children.get(2)
        try self.store_choice(slot, kind, try self.expression(no), no, join_label)
        self.lines.append(`{join_label}:`)
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`), owned: true })

    fn coalesce(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let left = node.children.get(0)
        let right = node.children.get(1)
        let option = try self.expression(left)
        let parts = sum_parts(option.kind)
        if parts.len() != 1:
            return Err(unsupported(node))
        let label = self.next_label()
        let slot = `%coalesced{label}`
        let join_label = `coalesce_join{label}`
        let ty = self.layouts.llvm_type(kind)
        let option_type = self.layouts.llvm_type(option.kind)
        self.allocations.append(`    {slot} = alloca {ty}`)
        let tag = self.output(`extractvalue {option_type} {option.value}, 0`)
        self.lines.append(`    br i1 {tag}, label %some{label}, label %none{label}`)
        self.lines.append(`some{label}:`)
        let payload = self.output(`extractvalue {option_type} {option.value}, 1`)
        try self.store_choice(slot, kind, Operand { kind: parts.get(0), value: payload, owned: option.owned }, left, join_label)
        self.lines.append(`none{label}:`)
        self.release(option)
        try self.store_choice(slot, kind, try self.expression(right), right, join_label)
        self.lines.append(`{join_label}:`)
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`), owned: true })

    fn cast(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let child = node.children.get(0)
        let operand = try self.expression(child)
        let source_ty = self.layouts.llvm_type(operand.kind)
        let target_ty = self.layouts.llvm_type(kind)
        if operand.kind == kind:
            return Ok(operand)
        if operand.kind == 'cstring' and kind == 'string':
            let text = self.output(`call ptr @sigil_ffi_string(ptr {operand.value})`)
            return Ok(Operand { kind: 'string', value: text, owned: true })
        let value = ''
        if kind == 'string':
            return self.format_text(operand, node)
        if operand.kind == 'string':
            return self.cast_text(operand, kind, node)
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

    fn cast_text(self, operand: Operand, kind: string, node: Node) -> Result[Operand, CodegenError]:
        if kind == 'char':
            let result = self.entry_slot('i32')
            let valid = self.output(`call i8 @sigil_string_to_scalar(ptr {operand.value}, ptr {result})`)
            self.release(operand)
            self.guard(self.output(`icmp eq i8 {valid}, 0`), '.invalid_string_char', node.token)
            return Ok(Operand { kind: kind, value: self.output(`load i32, ptr {result}`) })
        let parser = match kind:
            'int8' or 'byte' or 'int32' => 'i32'
            'int64' => 'i64'
            'float32' => 'f32'
            'float64' => 'f64'
            'bool' => 'bool'
            _ => ''
        if parser == '':
            return Err(unsupported(node))
        let narrow = kind in ['byte', 'int8']
        let ty = narrow or kind == 'bool' ? 'i32' : self.layouts.llvm_type(kind)
        let place = (node.token.line << 32) | node.token.column
        let parsed = self.output(`call {ty} @sigil_parse_{parser}_value(ptr {operand.value}, ptr @{self.source_label}, i64 {place})`)
        self.release(operand)
        let value = parsed
        if kind == 'bool':
            value := self.output(`icmp ne i32 {parsed}, 0`)
        else if narrow:
            let below = self.output(`icmp slt i32 {parsed}, {kind == 'byte' ? '0' : '-128'}`)
            let above = self.output(`icmp sge i32 {parsed}, {kind == 'byte' ? '256' : '128'}`)
            self.guard(self.output(`or i1 {below}, {above}`), '.invalid_int_cast', node.token)
            value := self.output(`trunc i32 {parsed} to i8`)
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
        let ty = self.layouts.llvm_type(operand.kind)
        let below = self.output(`fcmp ult {ty} {operand.value}, {low}`)
        let above = self.output(`fcmp oge {ty} {operand.value}, {high}`)
        let invalid = self.output(`or i1 {below}, {above}`)
        self.guard(invalid, '.invalid_float_cast', token)
        let operation = kind == 'byte' ? 'fptoui' : 'fptosi'
        return Ok(self.output(`{operation} {ty} {operand.value} to {self.layouts.llvm_type(kind)}`))

    fn integer_operation(self, node: Node, kind: string, operator: string) -> Result[Operand, CodegenError]:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let left = try self.coerce(try self.expression(lhs), kind, lhs)
        let right = try self.coerce(try self.expression(rhs), kind, rhs)
        if kind == 'string':
            return Err(unsupported(node))
        let ty = self.layouts.llvm_type(kind)
        if operator in ['+', '-', '*'] and signed(kind):
            let operation = operator == '+' ? 'sadd' : operator == '-' ? 'ssub' : 'smul'
            let checked = self.checked(operation, kind, left, right, node.token)
            return Ok(Operand { kind: kind, value: checked })
        if operator in ['//', '%'] and (signed(kind) or kind == 'byte'):
            let divisor = signed_integer_literal(rhs) ?? 0
            let shift = power_of_two_shift(divisor)
            let bits = width(kind) - int64(signed(kind) ? 1 : 0)
            if shift >= 0 and shift < bits:
                # A positive power of two rounds the quotient down even for negative inputs.
                let operation = kind == 'byte' ? 'lshr' : 'ashr'
                let lowered = (operator == '%' ? self.output(`and {ty} {left}, {divisor - 1}`) :
                               self.output(`{operation} {ty} {left}, {shift}`))
                return Ok(Operand { kind: kind, value: lowered })
            let result = self.integer_division(node.token, kind, left, right, remainder_only=operator == '%')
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

    fn integer_division(self, token: Token, kind: string, left: string, right: string, remainder_only: bool) -> string:
        let ty = self.layouts.llvm_type(kind)
        let zero = self.output(`icmp eq {ty} {right}, 0`)
        self.guard(zero, '.zero_divisor', token)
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

    fn float_operation(self, node: Node, kind: string, spelling: string) -> Result[Operand, CodegenError]:
        let operation = match spelling:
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
        let result = self.output(`{operation} {self.layouts.llvm_type(kind)} {left}, {right}`)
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
        if info is Annotation and info.reference_module == '@task-builtin':
            return self.task_builtin(node, info.reference_name)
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
        if target is not Signature or target.name == 'main':
            return Err(unsupported(node))
        let fixed = target.parameter_types.len()
        let supplied = invocation.children.len()
        if supplied < fixed or supplied > fixed and not target.c_variadic:
            return Err(unsupported(node))
        let arguments: list[string] = []
        let values: list[Operand] = []
        let c_text: list[string] = []
        let foreign = target.c_import_name != ''
        let start = self.managed_slots.len()
        for index in 0..supplied:
            let part = invocation.children.get(index)
            let argument = try self.expression(part)
            let kind = index < fixed ? target.parameter_types.get(index) : argument.kind
            let value = try self.coerce(argument, kind, part)
            if (foreign or argument.owned) and self.needs_storage(argument.kind):
                let _ = self.hold_temporary(Operand { kind: argument.kind, value: self.retain(argument), owned: true })
            values.append(Operand { kind: kind, value: value })
        if target.native_intrinsic != '':
            let result = try self.native_call(target, values, node)
            self.release_temporaries(start)
            return Ok(result)
        for argument in values:
            let value = argument.value
            if foreign and argument.kind == 'string':
                value := self.output(`call ptr @sigil_ffi_cstring(ptr {value})`)
                c_text.append(value)
            let ty = foreign ? c_parameter_type(argument.kind) : self.layouts.llvm_type(argument.kind)
            arguments.append(`{ty} {value}`)
        let callee = foreign ? `@{target.c_import_name}` : symbol(scope, name)
        let result_type = foreign ? c_return_type(target.return_type) : self.layouts.llvm_type(target.return_type)
        let function_type = target.c_variadic ? ` {c_variadic_type(target.parameter_types)}` : ''
        let call = `call {result_type}{function_type} {callee}({', '.join(arguments)})`
        let result = ''
        if target.return_type == 'none':
            self.lines.append(`    {call}`)
        else:
            result := self.output(call)
        for temporary in c_text:
            self.lines.append(`    call void @free(ptr {temporary})`)
        self.release_temporaries(start)
        return Ok(Operand { kind: target.return_type, value: result, owned: self.needs_storage(target.return_type) })

    fn condition(self, node: Node) -> Result[string, CodegenError]:
        let operand = try self.expression(node)
        return operand.kind == 'bool' ? Ok(operand.value) : Err(unsupported(node))

    fn option_type_test(self, node: Node, selected: string) -> Result[Operand, CodegenError]:
        let subject = try self.expression(node.children.get(0))
        let parts = sum_parts(subject.kind)
        if parts.len() != 1 or parts.get(0) != selected:
            return Err(unsupported(node))
        let present = self.output(`extractvalue {self.layouts.llvm_type(subject.kind)} {subject.value}, 0`)
        self.release(subject)
        let matches = node.value == 'is not' ? self.output(`xor i1 {present}, true`) : present
        return Ok(Operand { kind: 'bool', value: matches })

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
        let held = self.needs_storage(left.kind)
        if held:
            left := Operand { ...left, value: self.retain(left), owned: true }
            let _ = self.hold_temporary(left)
        let right = try self.expression(rhs)
        if held:
            let _ = self.managed_slots.pop()
        if self.layouts.records.get(left.kind) is LoweredRecord or self.layouts.records.get(right.kind) is LoweredRecord:
            return Err(unsupported(node))
        let family = self.layouts.reference_family(left.kind)
        let aggregate = left.kind.starts_with('tuple[') or sum_parts(left.kind).len() != 0
        if left.kind == right.kind and (family in ['class', 'enum', 'list', 'map', 'set'] or aggregate):
            if predicate not in ['eq', 'ne']:
                return Err(unsupported(node))
            let same = self.equal_values(left.kind, left.value, right.value)
            self.release(left)
            self.release(right)
            return Ok(predicate == 'eq' ? same : self.output(`xor i1 {same}, true`))
        if left.kind == 'string' and right.kind == 'string':
            let order = self.output(`call i32 @sigil_string_compare(ptr {left.value}, ptr {right.value})`)
            self.release(left)
            self.release(right)
            let relation = predicate in ['eq', 'ne'] ? predicate : `s{predicate}`
            return Ok(self.output(`icmp {relation} i32 {order}, 0`))
        if self.needs_storage(left.kind) or self.needs_storage(right.kind):
            return Err(unsupported(node))
        if floating(left.kind) or floating(right.kind):
            let precision = left.kind == 'float64' or right.kind == 'float64' ? 'float64' : 'float32'
            let a = try self.coerce(left, precision, lhs)
            let b = try self.coerce(right, precision, rhs)
            let condition = predicate == 'ne' ? 'une' : `o{predicate}`
            return Ok(self.output(`fcmp {condition} {self.layouts.llvm_type(precision)} {a}, {b}`))
        let kind = width(left.kind) >= width(right.kind) ? left.kind : right.kind
        let relation = predicate in ['eq', 'ne'] ? predicate : `{signed(kind) ? 's' : 'u'}{predicate}`
        let a = try self.coerce(left, kind, lhs)
        let b = try self.coerce(right, kind, rhs)
        return Ok(self.output(`icmp {relation} {self.layouts.llvm_type(kind)} {a}, {b}`))
