from analyzer_comptime_eval import constant_site
from analyzer_comptime_math import ConstantValue
import std.files.path as path
import std.formats.encoding as encoding
from analyzer_classes import ClassField, ClassLayout, ClassMethod, has_method_postcondition
from analyzer_collections import SortArguments, collection_argument, collection_get_fallback, priority_queue_ranked, sort_arguments
from analyzer_effects import EffectOperations, callable_effects, single_shot_clause
from analyzer_ffi import is_c_pointer
from analyzer_flow import after_contracts, leading_contracts, loop_never_exits
from analyzer_iterators import PIPELINE_ERROR_KIND
from analyzer_pipes import replace_pipe_placeholder
from analyzer_scalars import compatible, integer_literal, minimum_integer_magnitude, refinement_storage
from analyzer_records import CORE_BOUNDED, CORE_DEFAULT, CORE_PARSABLE, EnumLayout, FROM_JSON, JSON_MODULE, JSON_TYPE, RecordField, RefinementLayout, TO_JSON, WEAK_TYPE, record_static_name, signed_integer_literal
from analyzer_symbols import Annotation, GenericParameters, ProtocolWitness, Signature, SpecializedCall
from codegen_defaults import DefaultExpression, default_uses_try
from source_unit import CompileUnit
from codegen_test_entry import test_case_name, test_dispatch
from codegen_property_cases import property_wrapper
from codegen_types import function_symbol
from codegen_errors import CodegenError, unsupported
from codegen_list_access import list_access_ir, list_access_name
from codegen_literals import decode_text, float_constant
from analyzer_text_literals import byte_literal_value
from codegen_objects import CLASS_EQUALITY_ROOT_SLOT, CLASS_EQUALS_SLOT, CLASS_HASH_SLOT, CLASS_NAME_SLOT, CLASS_SNAPSHOT_SLOT, CLASS_TEXT_SLOT, LoweredClass, class_symbol, class_type
from codegen_protocols import ERROR_PROTOCOL, LoweredProtocol, PROTOCOL_EQUALITY_TAG_SLOT, PROTOCOL_HASH_SLOT, PROTOCOL_VALUE, protocol_box_table, protocol_return_kind, protocol_tag, protocol_witness_name
from codegen_records import LoweredRecord, record_type
from codegen_types import FunctionSpecialization, LoweredTypes, MethodDispatch, MethodDispatchTarget, array_parts, c_callback_parts, c_parameter_type, c_return_type, c_variadic_type, floating, iterator_element, list_element, map_parts, option_part, scalar, set_element, sum_parts, tagged_parts, task_result, tuple_parts, union_parts, width
from codegen_types import CALLABLE_VALUE, COMPLEX_VALUE, callable_kind, callable_parts, element_operations, fixed_tuple_kind, matrix_element_kind, variadic_tuple_element
from lexer_core import Token
from parser_ast import Node

const EFFECT_HANDLER = '{ ptr, ptr, ptr, ptr }'
const MATRIX_HEADER = '{ i64, i64, i64, i8, i8, ptr, [0 x i64] }'

fn signed(kind: string) -> bool:
    return refinement_storage(kind) in ['int8', 'int32', 'int64']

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

class LocalCallable:
    pub signature: Signature
    pub label: string

    fn new(signature: Signature, label: string):
        self.signature = signature
        self.label = label

record StorageSlot:
    kind: string
    address: string

record LocalCaptures:
    names: list[string]
    slots: list[StorageSlot]
    values: list[Operand]
    shape: string

record LocalRequest:
    binding: int64
    call: SpecializedCall

record LocalContext:
    binding: int64
    arguments: list[string]
    substitutions: map[string, string]

class LocalVariant:
    pub binding: string
    pub kind: string
    pub routine: LocalCallable
    pub substitutions: map[string, string]

    fn new(binding: string, kind: string, routine: LocalCallable, substitutions: map[string, string]):
        self.binding = binding
        self.kind = kind
        self.routine = routine
        self.substitutions = substitutions

fn qualified(scope: string, name: string) -> string:
    return `{scope}:{name}`

fn symbol(scope: string, name: string) -> string:
    return function_symbol(scope, name)

fn key(kind: string, token: Token, value: string) -> string:
    return `{kind}:{token.line}:{token.column}:{token.end_column}:{value}`

record LoopLabels:
    entry: string
    exit: string
    scope_start: int64

class LoopContract:
    pub clause: Node
    pub previous: string

    fn new(clause: Node, previous: string):
        self.clause = clause
        self.previous = previous

record RangeBounds:
    start: string
    stop: string
    stride: string
    forward: string
    inclusive: string

record ControlExit:
    payload: Operand
    label: string = ''
    address: string = ''
    scope_start: int64 = 0
    try_depth: int64 = 0
    loop_depth: int64 = 0
    task_cancelled: bool = false

class TryFrame:
    pub variables: map[string, StorageSlot]
    pub cleanup: list[Node]
    pub scope_start: int64
    pub loop_depth: int64
    pub kind: string = ''
    pub dispatch: string = ''
    pub address: string = ''

    fn new(variables: map[string, StorageSlot], cleanup: list[Node], scope_start: int64, loop_depth: int64):
        self.variables = variables
        self.cleanup = cleanup
        self.scope_start = scope_start
        self.loop_depth = loop_depth

record ConstructorParameter:
    owner: string
    name: string
    kind: string

record EffectExit:
    key: string
    label: string
    scope_start: int64
    try_depth: int64
    loop_depth: int64

record EffectClauseOutput:
    operation_kind: string
    computation_kind: string
    result_slot: string
    key: string

class ConstructorChain:
    pub order: list[string]
    pub visited: set[string] = {}
    pub arguments: map[string, Operand] = {}
    pub position: int64 = 0

    fn new(order: list[string]):
        self.order = order
        self.visited.add(order.get(0))

class ScalarFunction:
    lines: list[string] = []
    allocations: list[string] = []
    managed_slots: list[StorageSlot] = []
    constants: map[string, string]
    loops: list[LoopLabels] = []
    try_frames: list[TryFrame] = []
    pending_exits: list[ControlExit] = []
    effect_exits: list[EffectExit] = []
    effect_handlers: string = 'null'
    effect_signal: string = 'null'
    postconditions: list[Node] = []
    postcondition_values: map[string, StorageSlot] = {}
    inherited_postconditions: list[string] = []
    original_method_parameters: list[StorageSlot] = []
    measure_group: string = ''
    current_measure: string = ''
    effect_returns: bool = false
    effect_clause_output: Option[EffectClauseOutput] = None
    values: map[string, StorageSlot] = {}
    local_callables: map[string, LocalCallable] = {}
    global_slots: map[string, StorageSlot]
    returns: string = ''
    generator_kind: string = ''
    constructing: bool = false
    constructor_chain: Option[ConstructorChain] = None
    constructor_exit: string = ''
    constructor_scope: int64 = 0
    entry: bool = false
    kinds: map[string, Annotation] = {}
    comptime_slots: map[string, ConstantValue] = {}
    specializations: map[string, SpecializedCall] = {}
    substitutions: map[string, string] = {}
    specialized_label: string = ''
    contract_caller: string = 'null'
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
        let indexed = layouts.annotation_indices.get(self.scope)
        if indexed is map[string, Annotation]:
            self.kinds := indexed
        else:
            # All functions from a module read the same annotations.
            for annotation in unit.analysis.annotations:
                let id = key(annotation.kind, annotation.token, annotation.value)
                if annotation.reference_module != '' or annotation.selects_member or self.kinds.get(id) is None:
                    self.kinds.set(id, annotation)
            layouts.annotation_indices.set(self.scope, self.kinds)
        let specialized = layouts.specialization_indices.get(self.scope)
        if specialized is map[string, SpecializedCall]:
            self.specializations := specialized
        else:
            for call in unit.analysis.specialized_calls:
                self.specializations.set(key(call.kind, call.token, call.value), call)
            layouts.specialization_indices.set(self.scope, self.specializations)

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
        return info is Annotation ? self.resolve_kind(info.inferred) : ''

    fn resolve_kind(self, kind: string) -> string:
        return self.substitutions.len() == 0 ? kind : self.unit.analysis.records.substitute(kind, self.substitutions)

    fn local_or_global(self, name: string) -> Option[StorageSlot]:
        let lexical = self.values.get(name)
        return lexical is StorageSlot ? lexical : self.global_slots.get(qualified(self.scope, name))

    fn referenced_global(self, node: Node) -> Option[StorageSlot]:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is Annotation and info.reference_module != '' and not info.reference_module.starts_with('@'):
            return self.global_slots.get(qualified(info.reference_module, info.reference_name))
        if info is Annotation and info.reference_module in ['@static-field', '@static-chain', '@static-target']:
            let owner = self.unit.analysis.classes.get(info.reference_name)
            if owner is ClassLayout:
                let name = static_field_name(owner.name, info.variant)
                return self.global_slots.get(qualified(owner.module_name, name))
        return None

    fn load_slot(self, stored: StorageSlot, narrowed: string) -> Operand:
        let ty = self.layouts.payload_type(stored.kind)
        let loaded = self.output(`load {ty}, ptr {stored.address}`)
        let source = self.union_payload(Operand { kind: stored.kind, value: loaded }, narrowed)
        if source.kind != stored.kind:
            return source
        if narrowed != '' and option_part(stored.kind) == narrowed:
            let value = self.output(`extractvalue {ty} {loaded}, 1`)
            return Operand { kind: narrowed, value: value }
        if (narrowed != stored.kind and self.layouts.protocols.get(stored.kind) is LoweredProtocol and
            (self.layouts.record_layout(narrowed) is LoweredRecord or self.layouts.object_layout(narrowed) is LoweredClass)):
            return self.protocol_unbox(Operand { kind: stored.kind, value: loaded }, narrowed)
        return Operand { kind: stored.kind, value: loaded }

    fn convert(self, operand: Operand, target: string, node: Node) -> Result[Operand, CodegenError]:
        if operand.kind == target:
            return Ok(target == 'none' ? Operand { kind: target, value: '0' } : operand)
        if (operand.kind.starts_with('.refined.') and
            (target == refinement_storage(operand.kind) or
             target.starts_with('.refined.') and self.unit.analysis.records.accepts(target, operand.kind))):
            return Ok(Operand { ...operand, kind: target })
        if callable_kind(operand.kind) and callable_kind(target):
            return Ok(Operand { ...operand, kind: target })
        if (not target.starts_with('.refined.') and fixed_tuple_kind(operand.kind) and fixed_tuple_kind(target) and
            tuple_parts(operand.kind) == tuple_parts(target)):
            return Ok(Operand { ...operand, kind: target })
        if operand.kind.starts_with('Union['):
            return self.convert_union(operand, target, node)
        if target.starts_with('Union['):
            return self.inject_union(operand, target, node)
        if matrix_element_kind(target) != '' and scalar(operand.kind):
            let annotation = self.kinds.get(key(node.kind, node.token, node.value))
            if annotation is Annotation and annotation.reference_module == '@matrix-scalar':
                return self.matrix_from_scalar(operand, target, node)
        let protocol_layout = self.layouts.protocols.get(target)
        if protocol_layout is LoweredProtocol:
            return self.convert_protocol(operand, target, protocol_layout, node)
        if option_part(target) != '':
            return self.convert_option(operand, target, node)
        if variadic_tuple_element(target) != '' and operand.kind.starts_with('tuple['):
            return self.widen_fixed_tuple(operand, target, node)
        let family = self.layouts.reference_family(target)
        if family in ['map', 'list', 'array', 'set', 'iterator'] and self.layouts.reference_family(operand.kind) == family:
            return self.retype_container(operand, target, family, node)
        let value = try self.coerce(operand, target, node)
        return Ok(Operand { kind: target, value: value, owned: operand.owned })

    fn coerce(self, operand: Operand, target: string, node: Node) -> Result[string, CodegenError]:
        if operand.kind == target:
            return Ok(operand.value)
        if target.starts_with('.refined.'):
            if self.unit.analysis.records.accepts(target, operand.kind):
                return Ok(operand.value)
            return Err(unsupported(node))
        if operand.kind.starts_with('.refined.'):
            return self.coerce(Operand { ...operand, kind: refinement_storage(operand.kind) }, target, node)
        if target == 'complex':
            let real = try self.coerce(operand, 'float64', node)
            return Ok(self.pack_complex(real, '0.0'))
        let source_class = self.layouts.object_layout(operand.kind)
        if source_class is LoweredClass and source_class.source.order.contains(target):
            return Ok(operand.value)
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
        if node.kind == 'DerivedDefaultValue':
            return self.default_operand(self.resolve_kind(node.value), node)
        if node.kind == 'BooleanLiteral':
            let kind = self.node_kind(node)
            let value = Operand { kind: 'bool', value: node.value.lower() }
            if kind.starts_with('.refined.'):
                return self.cast_refinement_literal(node, kind)
            return Ok(value)
        if node.kind == 'NoneLiteral':
            return Ok(Operand { kind: 'none', value: '0' })
        if node.kind == 'VerifiedRefinement':
            let value = try self.expression(node.children.get(0))
            return Ok(Operand { ...value, kind: node.value })
        if node.kind == 'ComptimeExpression':
            let stored = self.unit.analysis.comptime_values.get(constant_site(node))
            if stored is not ConstantValue:
                return Err(unsupported(node))
            let value = try self.comptime_operand(node, stored)
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '@check-refinement-literal':
                return self.check_refined_operand(node, self.node_kind(node), value)
            if info is Annotation and info.reference_module == '@primitive-refinement':
                return Ok(Operand { ...value, kind: self.node_kind(node) })
            return Ok(value)
        if node.kind == 'EmbeddedComptime':
            let stored = self.comptime_slots.remove(node.value)
            return stored is ConstantValue ? self.comptime_operand(node, stored) : Err(unsupported(node))
        if node.kind == 'UnaryExpression' and node.token.kind == '-':
            let child = node.children.get(0)
            if child.kind == 'IntegerLiteral' and minimum_integer_magnitude(child.value):
                return Ok(Operand { kind: 'int64', value: '-9223372036854775808' })
        let kind = self.node_kind(node)
        if node.kind == 'TryExpression':
            return self.try_result(node)
        if node.kind == 'AwaitExpression':
            return self.await_task(node)
        if node.kind == 'PipeExpression':
            return self.pipe_expression(node)
        if node.kind == 'HandleExpression':
            return self.handle_effect(node, kind)
        if node.kind == 'PerformExpression':
            return self.perform_effect(node)
        if node.kind == 'ImplicitFloat':
            return Ok(Operand { kind: 'float64', value: '0.0' })
        if kind != 'none' and not self.layouts.available(kind):
            return Err(unsupported(node))
        if node.value == 'super':
            if node.kind == 'CallExpression':
                return self.super_constructor_call(node)
            if node.kind == 'ClassMemberAccess':
                return self.super_method_call(node)
        let object_call = self.kinds.get(key(node.kind, node.token, node.value))
        if object_call is Annotation and object_call.reference_module == '@static-method-value':
            return self.static_method_value(node, object_call, kind)
        if object_call is Annotation and object_call.reference_module == '@local-function-reference':
            let slot = self.local_callable_slot(node, object_call)
            if slot is StorageSlot:
                return Ok(self.load_slot(slot, kind))
            return Err(unsupported(node))
        if object_call is Annotation and object_call.reference_module in ['@ffi-callback', '@ffi-callback-lambda']:
            return self.c_callback(node, kind, object_call)
        if object_call is Annotation and object_call.reference_module == '@assert-comparison':
            return self.assert_value_comparison(node, object_call.reference_name)
        if node.kind == 'AssertMatchesCall':
            return self.assert_matches(node)
        if object_call is Annotation and object_call.reference_module in ['@new', '@static-receiver', '@bound-static', '@priority-queue']:
            return self.object_call(node, object_call)
        if object_call is Annotation and object_call.reference_module == '@primitive-method-value':
            return self.primitive_method_value(node, object_call.reference_name, kind)
        if object_call is Annotation and object_call.reference_module in ['@primitive-refinement', '@check-refinement-literal']:
            return self.cast_refinement_literal(node, kind)
        if object_call is Annotation and object_call.reference_module == '@refinement-literal':
            return Ok(Operand { kind: kind, value: object_call.reference_name })
        if object_call is Annotation and object_call.reference_module == '@check-refinement-number':
            let value = Operand { kind: refinement_storage(kind), value: object_call.reference_name }
            return self.check_refined_operand(node, kind, value)
        if object_call is Annotation and object_call.reference_module in ['@refinement-real', '@check-refinement-real']:
            let storage = refinement_storage(kind)
            let decimal = float_constant(object_call.reference_name)
            let real = storage == 'float32' ? self.output(`fptrunc double {decimal} to float`) : decimal
            if object_call.reference_module == '@refinement-real':
                return Ok(Operand { kind: kind, value: real })
            return self.check_refined_operand(node, kind, Operand { kind: storage, value: real })
        if object_call is Annotation and object_call.reference_module == '@refinement-cast':
            return self.cast_refinement(node, kind)
        if object_call is Annotation and object_call.reference_module == '@primitive-static':
            return self.primitive_static_value(node, object_call.reference_name, kind)
        if object_call is Annotation and object_call.reference_module == '@class-arithmetic':
            let start = self.managed_slots.len()
            let receiver = self.hold_argument(try self.expression(node.children.get(0)))
            let arguments: list[Operand] = []
            if node.children.len() == 2:
                arguments.append(self.hold_argument(try self.expression(node.children.get(1))))
            let result = try self.lower_core_arithmetic(receiver, object_call.reference_name, arguments, node)
            self.release_temporaries(start)
            return Ok(result)
        if node.kind in ['IntegerLiteral', 'ByteLiteral']:
            let number = node.kind == 'ByteLiteral' ? byte_literal_value(node.value) : integer_literal(node.value)
            if number is not int64:
                return Err(unsupported(node))
            let value = floating(kind) ? self.output(`sitofp i64 {number} to {self.layouts.llvm_type(kind)}`) : number.to_string()
            return Ok(Operand { kind: kind, value: value })
        if node.kind == 'StringLiteral' and kind != 'char':
            return Ok(self.literal_text(try decode_text(node.value)))
        if node.kind == 'CharLiteral' or node.kind == 'StringLiteral' and kind == 'char':
            let codepoint = int32(char(try decode_text(node.value)))
            return Ok(Operand { kind: 'char', value: codepoint.to_string() })
        if node.kind == 'StringTemplate':
            return self.template(node)
        if node.kind == 'FloatLiteral':
            let decimal = float_constant(node.value)
            # Match the reference compiler's double rounding through float64.
            let value = kind == 'float32' ? self.output(`fptrunc double {decimal} to float`) : decimal
            return Ok(Operand { kind: kind, value: value })
        if node.kind == 'ComplexLiteral':
            let imag = float_constant(node.value.slice(0, node.value.len() - 1))
            return Ok(Operand { kind: 'complex', value: self.pack_complex('0.0', imag) })
        if node.kind == 'Parenthesized':
            return self.expression(node.children.get(0))
        if node.kind == 'TernaryExpression':
            return self.ternary(node, kind)
        if node.kind == 'MatchExpression':
            return self.emit_match(node, kind)
        if node.kind == 'CoalesceExpression':
            return self.coalesce(node, kind)
        if node.kind == 'SafeMemberExpression':
            return self.safe_member(node, kind)
        if node.kind == 'ChainedComparisonExpression':
            return self.compare_chain(node)
        if node.kind == 'AssignmentExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
            let target = node.children.get(0)
            let slot = self.assignment_slot(target)
            if slot is StorageSlot:
                let stored = try self.update_slot(node, slot)
                return Ok(Operand { ...stored, value: self.retain(stored), owned: self.needs_storage(stored.kind) })
            return self.assign_object_field(node)
        if node.kind == 'LambdaExpression':
            return self.lambda_value(node, kind)
        if kind.starts_with('fn:') and node.kind in ['Identifier', 'ClassMemberAccess'] and self.local_or_global(node.value) is None:
            return self.named_callable(node, kind)
        if node.kind == 'Identifier':
            let lexical = self.local_or_global(node.value)
            let stored = lexical is StorageSlot ? lexical : self.referenced_global(node)
            if stored is not StorageSlot:
                return Err(unsupported(node))
            return Ok(self.load_slot(stored, kind))
        if node.kind == 'RecordLiteral':
            if object_call is Annotation and object_call.variant != '' and self.layouts.enums.get(kind) is EnumLayout:
                return self.enum_record_expression(node, kind, object_call.variant)
            return self.record_expression(node, kind)
        if kind.starts_with('range[') and self.inline_range(node):
            return self.range_value(node, kind)
        if node.kind == 'ListLiteral':
            return self.list_literal(node, kind)
        if node.kind == 'ArrayLiteral':
            return self.array_literal(node, kind)
        if node.kind == 'MatrixLiteral':
            return self.matrix_literal(node, kind)
        if node.kind in ['MapLiteral', 'SetLiteral']:
            return self.hashed_literal(node, kind)
        if node.kind == 'TupleLiteral':
            if variadic_tuple_element(kind) != '':
                return self.variadic_tuple_literal(node, kind)
            if fixed_tuple_kind(kind):
                return self.tuple_literal(node, kind)
        if node.kind == 'CallExpression' and node.value == 'len' and node.children.len() == 1:
            let call_info = self.kinds.get(key(node.kind, node.token, node.value))
            if call_info is Annotation and call_info.reference_module in ['', '@length-method']:
                return self.lower_builtin_length(node, method=call_info.reference_module == '@length-method')
        if node.kind == 'CallExpression' and node.value in ['iter', 'reversed', 'next', 'take', 'skip', 'to_list']:
            if (object_call is Annotation and object_call.reference_module == '' and
                self.signatures.get(qualified(self.scope, node.value)) is None and self.local_or_global(node.value) is None):
                return self.iterator_builtin(node, kind)
        if node.kind == 'CallExpression' and node.value in ['transform', 'filter', 'reduce', 'each']:
            if (object_call is Annotation and object_call.reference_module in ['', '@builtin-spread'] and
                self.signatures.get(qualified(self.scope, node.value)) is None and self.local_or_global(node.value) is None):
                let arguments = self.iterator_arguments(node)
                if node.value in ['reduce', 'each']:
                    return self.iterator_terminal(node, kind, arguments)
                return self.iterator_callback(node, kind, arguments)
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
                let located = self.load_slot(imported, kind)
                if object_call is Annotation and object_call.reference_module == '@static-chain':
                    let selector = self.static_selector(node)
                    if selector is not Node:
                        return Err(unsupported(node))
                    return self.member_access(located, selector, node.token)
                return Ok(located)
            let stored = self.local_or_global(node.value)
            if stored is StorageSlot:
                let info = self.kinds.get(key(node.kind, node.token, node.value))
                let receiver = info is Annotation and info.reference_module == '@narrowed' ? self.resolve_kind(info.variant) : stored.kind
                if self.layouts.available(receiver):
                    return self.member_access(self.load_slot(stored, receiver), node.children.get(0), node.token)
        if node.kind == 'ReceiverMember':
            let receiver = try self.expression(node.children.get(0))
            return self.member_access(receiver, node.children.get(1), node.token)
        if node.kind == 'CallExpression' and node.value in ['Ok', 'Err'] and kind.starts_with('Result['):
            return self.result_expression(node, kind)
        if node.kind in ['CallExpression', 'IndexedCall', 'ClassMemberAccess']:
            return self.call(node)
        if node.kind == 'CastExpression':
            return self.cast(node, kind)
        if node.kind == 'UnaryExpression' and kind == 'complex' and node.token.kind in ['+', '-']:
            return self.complex_unary(node)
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
        if node.kind == 'UnaryExpression' and node.token.kind == '~' and signed(kind):
            let child = node.children.get(0)
            let value = try self.coerce(try self.expression(child), kind, child)
            let ty = self.layouts.llvm_type(kind)
            return Ok(Operand { kind: kind, value: self.output(`xor {ty} {value}, -1`) })
        if node.kind == 'UnaryExpression' and node.token.kind == 'NOT' and kind == 'bool':
            let child = try self.condition(node.children.get(0))
            return Ok(Operand { kind: 'bool', value: self.output(`xor i1 {child}, true`) })
        if node.token.kind == 'IS' and kind == 'bool':
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '@type-test':
                return self.emit_type_test(node, self.resolve_kind(info.reference_name))
            return self.identity(node)
        if node.token.kind == 'IN' or node.value == 'not in':
            return self.membership(node)
        if node.kind in ['BinaryExpression', 'LogicalExpression']:
            if kind == 'bool':
                let result = node.token.kind in ['AND', 'OR'] ? try self.logic(node) : try self.compare(node)
                return Ok(Operand { kind: 'bool', value: result })
            if floating(kind):
                return self.float_operation(node, kind, node.token.kind)
            if kind == 'complex':
                let left = node.children.get(0)
                let right = node.children.get(1)
                let a = try self.coerce(try self.expression(left), kind, left)
                let b = try self.coerce(try self.expression(right), kind, right)
                return self.complex_binary(node, node.token.kind, a, b)
            if matrix_element_kind(kind) != '':
                return self.matrix_binary(node, kind)
            return self.integer_operation(node, kind, node.token.kind)
        return Err(unsupported(node))

    fn member_access(self, receiver: Operand, member: Node, token: Token) -> Result[Operand, CodegenError]:
        let method_value = self.kinds.get(key(member.kind, member.token, member.value))
        if method_value is Annotation and method_value.reference_module == '@bound-method-value':
            return self.bound_method_value(receiver, member, self.resolve_kind(method_value.inferred))
        if method_value is Annotation and method_value.reference_module == '@bound-builtin-method-value':
            return self.bound_builtin_method_value(receiver, member, self.resolve_kind(method_value.inferred))
        if member.kind == 'CallExpression' and member.value == 'to_string':
            let info = self.kinds.get(key(member.kind, member.token, member.value))
            if info is Annotation and info.reference_module == '@provided-text':
                return self.format_text(receiver, member)
        if member.kind == 'CallExpression' and member.value in ['clone', 'compare', 'equals', 'hash']:
            let info = self.kinds.get(key(member.kind, member.token, member.value))
            if info is Annotation:
                if info.reference_module == '@provided-clone':
                    return self.copy_value(receiver, member)
                if info.reference_module == '@provided-compare':
                    return self.provided_compare(receiver, member)
                if info.reference_module == '@provided-equals':
                    return self.provided_equals(receiver, member)
                if info.reference_module == '@provided-hash':
                    return self.provided_hash(receiver, member)
                if (info.reference_module == '@bound-equality' and self.layouts.object_layout(receiver.kind) is None and
                    self.layouts.protocols.get(receiver.kind) is None):
                    return member.value == 'hash' ? self.provided_hash(receiver, member) : self.provided_equals(receiver, member)
        if method_value is Annotation and method_value.reference_module == '@json-value':
            return self.lower_json_encoder(receiver, member)
        if (method_value is Annotation and method_value.reference_module == '@bound-method' and
            method_value.reference_name == TO_JSON and self.layouts.object_layout(receiver.kind) is None and
            self.layouts.protocols.get(receiver.kind) is None):
            return self.lower_json_encoder(receiver, member)
        let receiver_class = self.layouts.object_layout(receiver.kind)
        if receiver_class is LoweredClass:
            return self.object_member(receiver, member, token, receiver_class)
        if is_c_pointer(receiver.kind):
            return self.pointer_access(receiver, member)
        let protocol_layout = self.layouts.protocols.get(receiver.kind)
        if protocol_layout is LoweredProtocol:
            return self.protocol_member(receiver, protocol_layout, member, token)
        let family = self.layouts.reference_family(receiver.kind)
        if family == 'matrix':
            return self.matrix_member(receiver, member, token)
        if family in ['list', 'array']:
            return self.sequence_member(receiver, member, token, family)
        if self.layouts.reference_family(receiver.kind) in ['map', 'set']:
            return self.hashed_member(receiver, member, token)
        if receiver.kind.starts_with('Entry[') and member.kind == 'ClassMemberAccess':
            let index = member.value == 'key' ? 0 : (member.value == 'value' ? 1 : -1)
            if index >= 0:
                return self.aggregate_member(receiver, member, token, index, tuple_parts(receiver.kind).get(index))
        if scalar(receiver.kind):
            return self.lower_text_member(Operand { ...receiver, kind: refinement_storage(receiver.kind) }, member, token)
        let layout = self.layouts.record_layout(receiver.kind)
        if layout is not LoweredRecord or member.kind != 'ClassMemberAccess':
            return Err(unsupported(member))
        let index = layout.field_index(member.value)
        if index < 0:
            return Err(unsupported(member))
        return self.aggregate_member(receiver, member, token, index, layout.fields.get(index).kind)

    fn aggregate_member(self, receiver: Operand, member: Node, token: Token, index: int64, kind: string) -> Result[Operand, CodegenError]:
        let value = self.output(`extractvalue {self.layouts.llvm_type(receiver.kind)} {receiver.value}, {index}`)
        let extracted = Operand { kind: kind, value: value }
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

    fn cast(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        if kind == 'complex':
            return self.complex_cast(node)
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
        let low = float_constant(minimum)
        let high = float_constant(maximum)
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
        return self.integer_binary(node, kind, operator, left, right)

    fn integer_binary(self, node: Node, kind: string, operator: string, left: string, right: string) -> Result[Operand, CodegenError]:
        if kind == 'string':
            return Err(unsupported(node))
        let ty = self.layouts.llvm_type(kind)
        if operator in ['+', '-', '*'] and signed(kind):
            let operation = operator == '+' ? 'sadd' : operator == '-' ? 'ssub' : 'smul'
            let checked = self.checked(operation, kind, left, right, node.token)
            return Ok(Operand { kind: kind, value: checked })
        if operator in ['/', '//', '%'] and (signed(kind) or kind == 'byte'):
            let divisor = signed_integer_literal(node.children.get(1)) ?? 0
            let shift = power_of_two_shift(divisor)
            let bits = width(kind) - int64(signed(kind) ? 1 : 0)
            if operator != '/' and shift >= 0 and shift < bits:
                # A positive power of two rounds the quotient down even for negative inputs.
                let operation = kind == 'byte' ? 'lshr' : 'ashr'
                let lowered = (operator == '%' ? self.output(`and {ty} {left}, {divisor - 1}`) :
                               self.output(`{operation} {ty} {left}, {shift}`))
                return Ok(Operand { kind: kind, value: lowered })
            let result = self.integer_division(node.token, kind, left, right, operator)
            return Ok(Operand { kind: kind, value: result })
        if operator == '**' and signed(kind):
            return Ok(Operand { kind: kind, value: self.integer_power(node.token, kind, left, right) })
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

    fn integer_division(self, token: Token, kind: string, left: string, right: string, operator: string) -> string:
        let ty = self.layouts.llvm_type(kind)
        let remainder_only = operator == '%'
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
        if operator == '/':
            let quotient = self.output(`sdiv {ty} {left}, {divisor}`)
            let negated = self.output(`sub {ty} 0, {left}`)
            return self.output(`select i1 {negative_one}, {ty} {negated}, {ty} {quotient}`)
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
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let left = try self.coerce(try self.expression(lhs), kind, lhs)
        let right = try self.coerce(try self.expression(rhs), kind, rhs)
        return self.float_binary(node, kind, spelling, left, right)

    fn float_binary(self, node: Node, kind: string, spelling: string, left: string, right: string) -> Result[Operand, CodegenError]:
        let ty = self.layouts.llvm_type(kind)
        if spelling == '**':
            let suffix = kind == 'float32' ? 'f32' : 'f64'
            let callee = `llvm.pow.{suffix}`
            self.native_declarations.set(callee, `declare {ty} @{callee}({ty}, {ty})`)
            return Ok(Operand { kind: kind, value: self.output(`call {ty} @{callee}({ty} {left}, {ty} {right})`) })
        let operation = match spelling:
            '+' => 'fadd'
            '-' => 'fsub'
            '*' => 'fmul'
            '/' => 'fdiv'
            _ => ''
        if operation == '':
            return Err(unsupported(node))
        let result = self.output(`{operation} {ty} {left}, {right}`)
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
        if node.kind == 'CallExpression' or (node.kind == 'IndexedCall' and info is Annotation and info.reference_module == '@local-function'):
            let slot = self.local_callable_slot(node, info)
            if slot is StorageSlot:
                let kind = info is Annotation and info.reference_module == '@narrowed-callable' ? self.resolve_kind(info.reference_name) : slot.kind
                if callable_kind(kind):
                    return self.call_value(node, slot, kind)
            if info is Annotation and info.reference_module == '@local-function':
                return Err(unsupported(node))
        if info is Annotation and info.reference_module == '@provided-clone':
            return self.copy_value(try self.expression(node.children.get(0)), node)
        if info is Annotation and info.reference_module == '@provided-hash':
            return self.provided_hash(try self.expression(node.children.get(0)), node)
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
        let declared = self.signatures.get(qualified(scope, name))
        if (node.kind == 'CallExpression' and name == 'print' and declared is None and
            self.local_or_global(name) is None and info is Annotation and info.reference_module == ''):
            return self.print_value(node)
        if (node.kind == 'CallExpression' and name in ['abs', 'min', 'max'] and declared is None and
            self.local_or_global(name) is None and info is Annotation and info.reference_module in ['', '@builtin-spread']):
            return self.numeric_builtin(node)
        if declared is not Signature or declared.name == 'main':
            return Err(unsupported(node))
        let target = declared
        let bindings: map[string, string] = {}
        let callee = declared.c_import_name == '' ? symbol(scope, name) : `@{declared.c_import_name}`
        if declared.generics.names.len() != 0:
            let specialized = try self.specialize_function(declared, invocation, self.node_kind(node), callee)
            target := specialized.signature
            callee := specialized.label
            bindings := specialized.bindings
            if target.native_intrinsic == '':
                self.layouts.register_specialization(specialized)
        if target.native_intrinsic in ['sigil_list_held_once', 'sigil_item_held_once', 'sigil_object_held_once']:
            return self.unique_collection_value(target.native_intrinsic, invocation)
        let arguments: list[string] = []
        let c_text: list[string] = []
        let foreign = target.c_import_name != ''
        let start = self.managed_slots.len()
        let values = try self.call_arguments(invocation, target, scope, callee, bindings=bindings)
        if target.native_intrinsic != '':
            let result = try self.native_call(target, values, node)
            self.release_temporaries(start)
            return Ok(result)
        let effectful = user_effects(target)
        if effectful:
            if self.effect_signal == 'null':
                return Err(unsupported(node))
            arguments.append(`ptr {self.effect_handlers}`)
            arguments.append(`ptr {self.effect_signal}`)
        if target.measure_group != '':
            let previous = target.measure_group == self.measure_group and self.current_measure != '' ? self.current_measure : '-1'
            arguments.append(`i64 {previous}`)
        for argument in values:
            let value = argument.value
            if foreign and argument.kind == 'string':
                value := self.output(`call ptr @sigil_ffi_cstring(ptr {value})`)
                c_text.append(value)
            let ty = foreign ? c_parameter_type(argument.kind) : self.layouts.payload_type(argument.kind)
            arguments.append(`{ty} {value}`)
        if self.has_precondition(target) or target.measure_group != '':
            self.mark_contract_call(node)
        if scope == 'std.numbers.matrix' and self.scope != scope:
            self.matrix_call_position(node.token)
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
        if effectful:
            try self.check_effect_abort()
        let returned = Operand { kind: target.return_type, value: result, owned: self.needs_storage(target.return_type) }
        if scope in ['std.numbers.linalg', 'std.numbers.series']:
            return self.numeric_call_member(returned, self.node_kind(node), node)
        return Ok(returned)

    fn condition(self, node: Node) -> Result[string, CodegenError]:
        let operand = try self.expression(node)
        return refinement_storage(operand.kind) == 'bool' ? Ok(operand.value) : Err(unsupported(node))

    fn emit_type_test(self, node: Node, selected: string) -> Result[Operand, CodegenError]:
        let subject = try self.expression(node.children.get(0))
        let parts = sum_parts(subject.kind)
        let present = ''
        if self.layouts.protocols.get(subject.kind) is LoweredProtocol:
            present := self.protocol_matches(subject, selected)
        else if self.union_kind(subject.kind) != '':
            present := self.union_matches(subject, selected)
        else if parts.len() == 1 and parts.get(0) == selected:
            present := self.output(`extractvalue {self.layouts.llvm_type(subject.kind)} {subject.value}, 0`)
        else:
            return Err(unsupported(node))
        self.release(subject)
        let matches = node.value == 'is not' ? self.output(`xor i1 {present}, true`) : present
        return Ok(Operand { kind: 'bool', value: matches })

    fn compare(self, node: Node) -> Result[string, CodegenError]:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let start = self.managed_slots.len()
        let left = self.hold_argument(try self.expression(lhs))
        let right = self.hold_argument(try self.expression(rhs))
        let value = try self.compare_values(node, lhs, left, rhs, right)
        self.release_temporaries(start)
        return Ok(value)

    fn compare_values(self, operator: Node, lhs: Node, left: Operand, rhs: Node, right: Operand) -> Result[string, CodegenError]:
        let predicate = match operator.token.kind:
            '==' => 'eq'
            '!=' => 'ne'
            '<' => 'lt'
            '<=' => 'le'
            '>' => 'gt'
            '>=' => 'ge'
            _ => ''
        if predicate == '':
            return Err(unsupported(operator))
        if left.kind == 'none' and right.kind == 'none' and predicate in ['eq', 'ne']:
            return Ok(predicate == 'eq' ? 'true' : 'false')
        if (left.kind == 'complex' and width(right.kind) != 0 or right.kind == 'complex' and width(left.kind) != 0 or
            left.kind == 'complex' and right.kind == 'complex'):
            if predicate not in ['eq', 'ne']:
                return Err(unsupported(operator))
            let a = try self.coerce(left, 'complex', lhs)
            let b = try self.coerce(right, 'complex', rhs)
            let same = self.equal_complexes(a, b)
            return Ok(predicate == 'eq' ? same : self.output(`xor i1 {same}, true`))
        let family = self.layouts.reference_family(left.kind)
        let aggregate = (fixed_tuple_kind(left.kind) or tagged_parts(left.kind).len() != 0 or
            self.layouts.record_layout(left.kind) is LoweredRecord or self.layouts.protocols.get(left.kind) is LoweredProtocol)
        if left.kind == right.kind and (family in ['class', 'enum', 'list', 'tuple', 'array', 'map', 'set', 'matrix'] or
            aggregate or left.kind.starts_with('range[')):
            if predicate not in ['eq', 'ne']:
                if family in ['class', 'tuple'] or fixed_tuple_kind(left.kind):
                    let order = try self.derived_order(left, right, operator)
                    return Ok(self.output(`icmp s{predicate} i32 {order}, 0`))
                return Err(unsupported(operator))
            let same = self.equal_values(left.kind, left.value, right.value)
            return Ok(predicate == 'eq' ? same : self.output(`xor i1 {same}, true`))
        if predicate in ['eq', 'ne'] and left.kind != right.kind:
            let left_tagged = left.kind.starts_with('Union[') or option_part(left.kind) != ''
            let right_tagged = right.kind.starts_with('Union[') or option_part(right.kind) != ''
            let left_wide = left_tagged and self.unit.analysis.records.accepts(left.kind, right.kind)
            let right_wide = right_tagged and self.unit.analysis.records.accepts(right.kind, left.kind)
            if left_wide or right_wide:
                let wide = left_wide ? left : right
                let other = left_wide ? right : left
                let mapped = try self.convert(other, wide.kind, left_wide ? rhs : lhs)
                let same = self.equal_values(wide.kind, wide.value, mapped.value)
                self.release(mapped)
                return Ok(predicate == 'eq' ? same : self.output(`xor i1 {same}, true`))
        if refinement_storage(left.kind) == 'string' and refinement_storage(right.kind) == 'string':
            let order = self.output(`call i32 @sigil_string_compare(ptr {left.value}, ptr {right.value})`)
            let relation = predicate in ['eq', 'ne'] ? predicate : `s{predicate}`
            return Ok(self.output(`icmp {relation} i32 {order}, 0`))
        if self.needs_storage(left.kind) or self.needs_storage(right.kind):
            return Err(unsupported(operator))
        if floating(left.kind) or floating(right.kind):
            let precision = refinement_storage(left.kind) == 'float64' or refinement_storage(right.kind) == 'float64' ? 'float64' : 'float32'
            let a = try self.coerce(left, precision, lhs)
            let b = try self.coerce(right, precision, rhs)
            let condition = predicate == 'ne' ? 'une' : `o{predicate}`
            return Ok(self.output(`fcmp {condition} {self.layouts.llvm_type(precision)} {a}, {b}`))
        let kind = refinement_storage(width(left.kind) >= width(right.kind) ? left.kind : right.kind)
        let relation = predicate in ['eq', 'ne'] ? predicate : `{signed(kind) ? 's' : 'u'}{predicate}`
        let a = try self.coerce(left, kind, lhs)
        let b = try self.coerce(right, kind, rhs)
        return Ok(self.output(`icmp {relation} {self.layouts.llvm_type(kind)} {a}, {b}`))
