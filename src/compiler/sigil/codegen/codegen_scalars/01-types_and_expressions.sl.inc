from analyzer_comptime_eval import constant_site
from analyzer_comptime_math import ConstantValue
import std.files.path as path
import std.formats.encoding as encoding
import std.formats.regex as regex
from analyzer_classes import ClassField, ClassLayout, ClassMethod, has_method_postcondition
from analyzer_collections import SortArguments, collection_argument, collection_get_fallback, junction_field_index, priority_queue_ranked, sort_arguments
from analyzer_effects import EffectOperations, callable_effects, last_resumes, single_shot_clause
from analyzer_ffi import is_c_pointer
from analyzer_flow import after_contracts, leading_contracts, loop_never_exits
from analyzer_iterators import PIPELINE_ERROR_KIND
from analyzer_pipes import replace_pipe_placeholder
from analyzer_scalars import arithmetic_method, compatible, integer_literal, minimum_integer_magnitude, refinement_storage
from analyzer_records import CORE_BOUNDED, CORE_DEFAULT, CORE_PARSABLE, CORE_STRINGABLE, EnumLayout, FROM_JSON, JSON_MODULE, JSON_TYPE, RecordField, RefinementLayout, TO_JSON, WEAK_TYPE, record_static_name, signed_integer_literal
from analyzer_symbols import Annotation, GenericParameters, ProtocolWitness, Signature, SpecializedCall
from codegen_defaults import DefaultExpression, default_uses_try
from source_unit import CompileUnit, arithmetic_proof_site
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
from codegen_types import CALLABLE_VALUE, COMPLEX_VALUE, callable_kind, callable_parts, element_operations, fixed_tuple_kind, junction_kind, junction_parts, matrix_element_kind, variadic_tuple_element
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
    task_scope_depth: int64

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
    task_scope_depth: int64 = 0
    task_cancelled: bool = false

class TryFrame:
    pub variables: map[string, StorageSlot]
    pub cleanup: list[Node]
    pub scope_start: int64
    pub loop_depth: int64
    pub task_scope_depth: int64
    pub kind: string = ''
    pub dispatch: string = ''
    pub address: string = ''

    fn new(variables: map[string, StorageSlot], cleanup: list[Node], scope_start: int64,
           loop_depth: int64, task_scope_depth: int64):
        self.variables = variables
        self.cleanup = cleanup
        self.scope_start = scope_start
        self.loop_depth = loop_depth
        self.task_scope_depth = task_scope_depth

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
    task_scope_depth: int64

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

class ListRestBinding:
    pub pattern: Node
    pub source: Operand
    pub prefix: int64

    fn new(pattern: Node, source: Operand, prefix: int64):
        self.pattern = pattern
        self.source = source
        self.prefix = prefix

record EffectResumption:
    callback: string
    argument: string
    returned: string
    handlers: string
    signal: string
    original_used: string
    frame: string

class EffectForward:
    pub routine: Signature
    pub invocation: Node
    pub returned: Node
    pub prefix: list[Node]

    fn new(routine: Signature, invocation: Node, returned: Node, prefix: list[Node]):
        self.routine = routine
        self.invocation = invocation
        self.returned = returned
        self.prefix = prefix

class RecursiveAccumulator:
    pub routine: Signature
    pub condition: Node
    pub recurses_when_true: bool
    pub recursive: Node
    pub addition: Node
    pub request: Node
    pub cleanup: list[Node] = []

    fn new(routine: Signature, condition: Node, recurses_when_true: bool, recursive: Node, addition: Node, request: Node):
        self.routine = routine
        self.condition = condition
        self.recurses_when_true = recurses_when_true
        self.recursive = recursive
        self.addition = addition
        self.request = request

class EffectAppendStage:
    pub statement: Node
    pub request: Node

    fn new(statement: Node, request: Node):
        self.statement = statement
        self.request = request

class EffectSuspension:
    pub computation: Signature
    pub operation: Signature
    pub request: Node
    pub cleanup: list[Node]
    pub prefix: list[Node]
    pub bindings: list[Node]
    pub outer_prefix_count: int64
    pub remainder: list[Node]
    pub frame_kinds: list[string]
    pub forwarding: Option[EffectForward]
    pub prefix_performs: bool
    pub closure: Option[StorageSlot]
    pub capture_tail_call: bool
    pub accumulator: Option[RecursiveAccumulator]
    pub stages: list[EffectAppendStage] = []

    fn new(computation: Signature, operation: Signature, request: Node, cleanup: list[Node],
           prefix: list[Node], bindings: list[Node], outer_prefix_count: int64, remainder: list[Node], frame_kinds: list[string],
           forwarding: Option[EffectForward], prefix_performs: bool = false, closure: Option[StorageSlot] = None,
           capture_tail_call: bool = false, accumulator: Option[RecursiveAccumulator] = None):
        self.computation = computation
        self.operation = operation
        self.request = request
        self.cleanup = cleanup
        self.prefix = prefix
        self.bindings = bindings
        self.outer_prefix_count = outer_prefix_count
        self.remainder = remainder
        self.frame_kinds = frame_kinds
        self.forwarding = forwarding
        self.prefix_performs = prefix_performs
        self.closure = closure
        self.capture_tail_call = capture_tail_call
        self.accumulator = accumulator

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
    effect_resumption: Option[EffectResumption] = None
    consuming_resumes: set[string] = {}
    replaced_call: Option[Token] = None
    forwarded_value: Option[Operand] = None
    replaced_perform: Option[Token] = None
    performed_value: string = ''
    effect_catch_kind: string = ''
    values: map[string, StorageSlot] = {}
    local_callables: map[string, LocalCallable] = {}
    effect_lambdas: map[string, Signature] = {}
    effect_factory_bindings: set[string] = {}
    source_body: Option[list[Node]] = None
    global_slots: map[string, StorageSlot]
    returns: string = ''
    generator_kind: string = ''
    constructing: bool = false
    constructor_chain: Option[ConstructorChain] = None
    in_task_body: bool = false
    task_scopes: list[string] = []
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
        if self.source_label not in self.constants:
            self.constants.set(self.source_label, self.diagnostic_filename(unit.filename))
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
        if (narrowed != stored.kind and self.layouts.protocol_layout(stored.kind) is LoweredProtocol and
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
        if target == 'bool' and junction_kind(operand.kind):
            return self.collapse_junction(operand, node)
        if junction_kind(operand.kind) and junction_kind(target):
            return self.retype_junction(operand, target, node)
        if callable_kind(operand.kind) and callable_kind(target):
            return Ok(Operand { ...operand, kind: target })
        if not target.starts_with('.refined.') and fixed_tuple_kind(operand.kind) and fixed_tuple_kind(target):
            if tuple_parts(operand.kind) == tuple_parts(target):
                return Ok(Operand { ...operand, kind: target })
            return self.convert_fixed_tuple(operand, target, node)
        if operand.kind.starts_with('Union['):
            return self.convert_union(operand, target, node)
        if target.starts_with('Union['):
            return self.inject_union(operand, target, node)
        if matrix_element_kind(target) != '' and scalar(operand.kind):
            let annotation = self.kinds.get(key(node.kind, node.token, node.value))
            if annotation is Annotation and annotation.reference_module == '@matrix-scalar':
                return self.matrix_from_scalar(operand, target, node)
        let protocol_layout = self.layouts.protocol_layout(target)
        if protocol_layout is LoweredProtocol:
            return self.convert_protocol(operand, target, protocol_layout, node)
        if option_part(target) != '':
            return self.convert_option(operand, target, node)
        if target.starts_with('Result[') and operand.kind.starts_with('Result['):
            return self.convert_result(operand, target, node)
        if variadic_tuple_element(target) != '' and operand.kind.starts_with('tuple['):
            return self.widen_fixed_tuple(operand, target, node)
        let family = self.layouts.reference_family(target)
        if family in ['map', 'list', 'array', 'set', 'iterator', 'tuple'] and self.layouts.reference_family(operand.kind) == family:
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
            # The analyzer also accepts a constant arithmetic expression whose
            # result fits the target. Evaluate at its original width first.
            if node.kind != 'BinaryExpression' or not signed(target) or not signed(operand.kind):
                return Err(unsupported(node))
            let narrowed = self.output(`trunc {from_type} {operand.value} to {to_type}`)
            let restored = self.output(`sext {to_type} {narrowed} to {from_type}`)
            self.guard(self.output(`icmp ne {from_type} {restored}, {operand.value}`), '.integer_overflow', node.token)
            return Ok(narrowed)
        return Ok(self.output(`trunc {from_type} {operand.value} to {to_type}`))

    fn expression(self, node: Node) -> Result[Operand, CodegenError]:
        if node.kind == 'CallExpression' and self.replaced_call == node.token:
            let value = self.forwarded_value
            if value is Operand:
                return Ok(value)
        if node.kind == 'DecoratorValue':
            let kind = self.node_kind(node)
            if kind.starts_with('fn:'):
                let reference = self.kinds.get(key(node.kind, node.token, node.value))
                if reference is Annotation and reference.reference_name != '':
                    return self.named_callable(node, kind)
            return self.expression(node.children.get(1))
        if node.kind == 'ClassValueExpression':
            return Ok(self.class_value(self.node_kind(node)))
        if node.kind == 'ClassDecoratorGuard':
            let actual = try self.expression(node.children.get(0))
            let expected = self.class_value(self.node_kind(node))
            let different = self.output(`icmp ne ptr {actual.value}, {expected.value}`)
            self.check_decorator_value(different, node, 'class_decorator_identity', 'a class decorator must return the same class')
            return Ok(actual)
        if (node.kind == 'CustomNumericLiteral' or node.kind == 'UnaryExpression' and node.token.kind == '-' and
            node.children.get(0).kind == 'CustomNumericLiteral'):
            let expanded = self.unit.analysis.numeric_expansions.get(constant_site(node))
            if expanded is Node:
                let conversion = expanded.children.get(0)
                let value = try self.expression(conversion)
                return self.convert(value, self.node_kind(node), conversion)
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
        if node.kind == 'ResumeExpression':
            return self.resume_effect_stage(node)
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
        if object_call is Annotation and object_call.reference_module == '@junction-number' and object_call.reference_name != '':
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
        if object_call is Annotation and object_call.reference_module == '@alias-cast':
            return self.cast(node, kind)
        if object_call is Annotation and object_call.reference_module == '@primitive-static':
            return self.primitive_static_value(node, object_call.reference_name, kind)
        if object_call is Annotation and object_call.reference_module == '@array-default':
            return self.default_array(kind, node)
        if object_call is Annotation and (object_call.reference_module in ['@class-arithmetic', '@record-arithmetic'] or
            object_call.reference_module == '@generic-arithmetic' and
            (self.layouts.object_layout(kind) is LoweredClass or self.layouts.record_layout(kind) is LoweredRecord)):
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
            if object_call is Annotation and object_call.variant != '' and self.layouts.enum_layout(kind) is EnumLayout:
                return self.enum_record_expression(node, kind, object_call.variant)
            return self.record_expression(node, kind)
        if kind.starts_with('range[') and self.inline_range(node):
            return self.range_value(node, kind)
        if node.kind == 'JunctionLiteral':
            return self.junction_literal(node, kind)
        if node.kind == 'IndexExpression' and junction_kind(kind):
            return self.junction_index(node)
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
        if node.kind == 'CallExpression' and node.value == 'len' and node.children.len() > 0:
            let call_info = self.kinds.get(key(node.kind, node.token, node.value))
            if call_info is Annotation and call_info.reference_module == '@bound-length':
                let target = self.node_kind(node.children.get(0))
                let method = self.layouts.object_layout(target) is LoweredClass or self.layouts.protocol_layout(target) is LoweredProtocol
                return self.lower_builtin_length(node, method)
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
            if object_call is Annotation and object_call.reference_module == '' and object_call.variant != '' and self.layouts.enum_layout(kind) is EnumLayout:
                return Ok(Operand { kind: kind, value: enum_constant(kind, object_call.variant) })
            if object_call is Annotation and object_call.reference_module == '@enum-projection':
                let member = node.children.get(0)
                loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
                    let projection = self.kinds.get(key(member.kind, member.token, member.value))
                    if projection is Annotation and projection.reference_module == '@enum-receiver':
                        let receiver = self.resolve_kind(projection.inferred)
                        if self.layouts.enum_layout(receiver) is EnumLayout:
                            return self.member_access(Operand { kind: receiver, value: enum_constant(receiver, projection.variant) },
                                                      member.children.get(0), node.token)
                        break
                    member := member.children.get(0)
                return Err(unsupported(node))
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
                if receiver == 'none' or self.layouts.available(receiver):
                    if receiver.starts_with('map[') and self.local_counter_update(node, receiver):
                        return self.increment_counter(self.load_slot(stored, receiver), node)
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
        if node.kind == 'UnaryExpression' and junction_kind(kind):
            let value = try self.expression(node.children.get(0))
            return self.distribute_unary(node, value, kind)
        if node.kind == 'UnaryExpression' and node.token.kind in ['+', '-'] and signed(kind):
            let number = signed_integer_literal(node)
            if number is int64:
                return Ok(Operand { kind: kind, value: number.to_string() })
            let child = node.children.get(0)
            let value = try self.coerce(try self.expression(child), kind, child)
            if (node.token.kind == '-' and self.substitutions.len() == 0 and
                self.unit.verified_arithmetic.contains(arithmetic_proof_site(node.token, kind, 'negate'))):
                let result = self.output(`sub {self.layouts.llvm_type(kind)} 0, {value}`)
                return Ok(Operand { kind: kind, value: result })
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
            if junction_kind(kind):
                return self.junction_binary(node, kind)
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
