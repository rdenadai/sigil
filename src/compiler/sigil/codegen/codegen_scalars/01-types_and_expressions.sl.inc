from analyzer_text import text_method
from analyzer_comptime_eval import constant_site
from analyzer_comptime_math import ConstantValue
import std.files.path as path
import std.formats.encoding as encoding
import std.formats.regex as regex
from analyzer_classes import ClassField, ClassLayout, ClassMethod, has_method_postcondition
from analyzer_collections import SortArguments, collection_argument, map_needle_index, collection_get_fallback, junction_field_index, priority_queue_ranked, sort_arguments
from analyzer_effects import EffectOperations, callable_effects, last_resumes, single_shot_clause
from analyzer_patterns import catch_payload_pattern
from analyzer_ffi import is_c_pointer
from analyzer_flow import after_contracts, direct_tuple_plan, match_tuple_plan, discarded_expression, leading_contracts, loop_contract_names, loop_never_exits
from analyzer_iterators import PIPELINE_ERROR_KIND, first_yield
from analyzer_pipes import lower_pipe_stage, replace_pipe_placeholder
from analyzer_scalars import multiple_numeric_members, numeric_list_member, arithmetic_method, compatible, integer_literal, minimum_integer_magnitude, refinement_storage
from analyzer_records import CORE_PARSABLE, CORE_STRINGABLE, EnumLayout, FROM_JSON, JSON_MODULE, JSON_TYPE, RecordField, RefinementLayout, TO_JSON, WEAK_TYPE, record_static_name, signed_integer_literal
from analyzer_symbols import Annotation, GenericParameters, ProtocolWitness, Signature, SpecializedCall
from codegen_defaults import DefaultExpression, default_uses_try
from source_unit import CompileUnit, arithmetic_proof_site
from codegen_test_entry import test_case_name, test_dispatch
from codegen_property_cases import property_wrapper
from codegen_types import function_symbol
from codegen_errors import CodegenError, UNNAMED_FUNCTION_HINT, unsupported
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
# sigil_string in containers_internal.h, shared by literals and loop reads.
const STRING_HEADER = '{ ptr, i64, i64, i64, i8 }'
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
    pub prefix: string

    fn new(pattern: Node, source: Operand, prefix: string):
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
    pub discarded_result: string = ''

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
    pub stage_clauses: list[Node] = []
    pub stage_captures: list[string] = []
    pub live_captures: list[string] = []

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

# A point where a resumable function leaves: a perform, or a call that runs in
# the child frame that `child` holds.
class ResumableState:
    pub slots: list[StorageSlot]
    pub callee: string = ''
    pub child: string = ''

    fn new(slots: list[StorageSlot], callee: string = '', child: string = ''):
        self.slots = slots
        self.callee := callee
        self.child := child

fn short_circuit(node: Node) -> bool:
    return node.kind == 'LogicalExpression' and node.token.value in ['and', 'or']

fn contains_loop(nodes: list[Node]) -> bool:
    for node in nodes:
        if node.kind in ['ForStatement', 'LoopStatement'] or contains_loop(node.children):
            return true
    return false

fn contains_handle(node: Node) -> bool:
    if node.kind == 'HandleExpression':
        return true
    for child in node.children:
        if contains_handle(child):
            return true
    return false

fn spill_slot(name: string) -> string:
    return `%spill.{name.replace('%', '')}`

# The type of an instruction that yields a number or a flag, or nothing.
fn scalar_result(instruction: string) -> string:
    let words = instruction.split(' ')
    let operation = words.get(0)
    if operation in ['icmp', 'fcmp']:
        return 'i1'
    let found = ''
    if operation in ['sext', 'zext', 'trunc', 'sitofp', 'uitofp', 'fptosi', 'fptoui', 'fpext', 'fptrunc', 'ptrtoint',
                     'bitcast']:
        found := words.get(words.len() - 1)
    else if operation == 'load':
        found := words.get(1).replace(',', '')
    else if operation in ['add', 'sub', 'mul', 'sdiv', 'udiv', 'srem', 'urem', 'and', 'or', 'xor', 'shl', 'ashr',
                          'lshr', 'fadd', 'fsub', 'fmul', 'fdiv', 'frem', 'fneg', 'call']:
        for index in 1..words.len():
            if words.get(index) not in ['nsw', 'nuw', 'exact', 'fast']:
                found := words.get(index)
                break
    else if operation == 'extractvalue':
        for kind in ['i8', 'i16', 'i32', 'i64']:
            if instruction.starts_with(`extractvalue \{ {kind}, i1 \} `):
                found := instruction.ends_with(', 0') ? kind : 'i1'
    return found in ['i1', 'i8', 'i16', 'i32', 'i64', 'i128', 'float', 'double'] ? found : ''

fn local_names(line: string) -> list[string]:
    let names: list[string] = []
    let parts = line.split('%')
    for index in 1..parts.len():
        let name = parts.get(index)
        for mark in [',', ' ', ')', ']', '}']:
            name := name.split(mark).get(0)
        names.append(`%{name}`)
    return names

fn replace_local(line: string, name: string, value: string) -> string:
    let parts = line.split('%')
    let result = parts.get(0)
    for index in 1..parts.len():
        let part = parts.get(index)
        let first = part
        for mark in [',', ' ', ')', ']', '}']:
            first := first.split(mark).get(0)
        if `%{first}` != name:
            result := `{result}%{part}`
            continue
        let rest = part.split(first)
        let tail = rest.get(1)
        for position in 2..rest.len():
            tail := `{tail}{first}{rest.get(position)}`
        result := `{result}{value}{tail}`
    return result

fn reached_blocks(successors: list[list[int64]], entries: list[int64], without: int64) -> set[int64]:
    let reached: set[int64] = {}
    let pending: list[int64] = entries.clone()
    loop pending.len() != 0:
        let block = pending.remove(pending.len() - 1)
        if block != without and block not in reached:
            reached.add(block)
            for next in successors.get(block):
                pending.append(next)
    return reached

# A value that its statement computed before a request.
class HeldOperand:
    pub node: Node
    pub slot: string
    pub operand: Operand
    pub used: bool = false

    fn new(node: Node, slot: string, operand: Operand):
        self.node = node
        self.slot = slot
        self.operand = operand

# A local function that a parameter of a frame routine is known to hold.
class BoundCallable:
    pub declared: LocalCallable
    pub captures: LocalCaptures
    # The local functions among what it captured, by name.
    pub inner: map[string, BoundCallable]

    fn new(declared: LocalCallable, captures: LocalCaptures, inner: map[string, BoundCallable]):
        self.declared = declared
        self.captures = captures
        self.inner = inner

# A method value that a write can give: the thunk of its value, the method
# that the thunk calls, and the receiver type.
class WrittenMethod:
    pub receiver: string
    pub method: string
    pub thunk: string
    pub target: string

    fn new(receiver: string, method: string, thunk: string, target: string):
        self.receiver = receiver
        self.method = method
        self.thunk = thunk
        self.target = target

# The functions that the writes of one value can give it.
class WrittenCallables:
    pub closures: list[BoundCallable]
    pub named: list[Signature]
    pub methods: list[WrittenMethod]

    fn new(closures: list[BoundCallable], named: list[Signature], methods: list[WrittenMethod]):
        self.closures = closures
        self.named = named
        self.methods = methods

    fn add_closure(self, held: BoundCallable) -> None:
        for known in self.closures:
            if known.declared.label == held.declared.label:
                return
        self.closures.append(held)

    fn add_method(self, method: WrittenMethod) -> None:
        for known in self.methods:
            if known.thunk == method.thunk and known.target == method.target:
                return
        self.methods.append(method)

# A method value that was made in a frame: the local that keeps its receiver.
record BoundMethod:
    receiver: string
    method: string

class ResumableFrames:
    # By routine label and parameter name.
    pub bound: map[string, map[string, WrittenCallables]] = {}
    pub keys: list[string] = []
    pub effects: set[string] = {}
    pub unframed: bool = false
    pub operations: list[Signature] = []
    pub states: list[ResumableState] = []
    pub emitted: set[string] = {}
    pub root: string = ''
    # The named functions that a value of a suspending type can be.
    pub targets: list[Signature] = []
    pub callables: set[string] = {}
    # The local functions whose calls can suspend.
    pub closures: set[string] = {}
    pub blocked: bool = false
    pub decorated: bool = false
    pub direct: bool = false

    fn new():
        self.keys := []


    # The same operations, for the states of one more function.
    fn nested(self) -> ResumableFrames:
        let other = ResumableFrames()
        other.keys := self.keys
        other.effects := self.effects
        other.operations := self.operations
        other.emitted := self.emitted
        other.root := self.root
        other.targets := self.targets
        other.callables := self.callables
        other.closures := self.closures
        other.bound := self.bound
        other.blocked := self.blocked
        other.decorated := self.decorated
        return other

class IndirectComputation:
    pub routine: Signature
    pub subject: Node

    fn new(routine: Signature, subject: Node):
        self.routine = routine
        self.subject = subject

class ResumableShape:
    pub type_name: string
    pub size: string
    pub fields: map[string, int64]

    fn new(type_name: string, size: string, fields: map[string, int64]):
        self.type_name = type_name
        self.size = size
        self.fields = fields

    fn addresses(self, frame: string) -> list[string]:
        let lines: list[string] = []
        for name, index in self.fields:
            lines.append(`    {name} = getelementptr inbounds {self.type_name}, ptr {frame}, i32 0, i32 {index}`)
        return lines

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
    tail_label: string = ''
    tail_proved: set[int64] = {}
    tail_checks: bool = false
    # The function has a second entry for the calls of which the checks at entry are proven.
    proven_entry: bool = false
    # Set while a loop's measure is computed to compare it: the proofs of that place are its own.
    trap_copy: string = ''
    tail_sites: list[Node] = []
    tail_arguments: map[int64, list[string]] = {}
    tail_returns: map[int64, string] = {}
    effect_returns: bool = false
    effect_clause_output: Option[EffectClauseOutput] = None
    effect_resumption: Option[EffectResumption] = None
    resumable: Option[ResumableFrames] = None
    staged_abort: string = ''
    feedback_tail: Option[Node] = None
    consuming_resumes: set[string] = {}
    # The code after a request that a lowering split off. A `finally` around it
    # can be written apart from the statements, where frames do not see it.
    split_remainder: bool = false
    replaced_call: Option[Token] = None
    forwarded_value: Option[Operand] = None
    replaced_perform: Option[Token] = None
    performed_value: string = ''
    effect_catch_kind: string = ''
    values: map[string, StorageSlot] = {}
    local_callables: map[string, LocalCallable] = {}
    # What a parameter of a frame routine can hold, when it is not one known function.
    written_callables: map[string, WrittenCallables] = {}
    # The slot of each local function by name, also after its block ended.
    declared_closures: map[string, StorageSlot] = {}
    # What each local function captured, by its label.
    closure_captures: map[string, LocalCaptures] = {}
    closure_inner: map[string, map[string, BoundCallable]] = {}
    # By the storage address of the value.
    method_values: map[string, BoundMethod] = {}
    effect_lambdas: map[string, Signature] = {}
    effect_receivers: map[string, string] = {}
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
                # The Python bridge records the storage conversion as a
                # second annotation. Native declarations already call
                # convert, so preserve the producer's actual item type.
                if annotation.reference_module == '@iterator-conversion' and self.kinds.get(id) is not None:
                    continue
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

    # A callback (including hash or equals inside a collection operation)
    # can replace a module binding before its current value is consumed.
    # Keep the selected payload alive, leaving lvalue loads borrowed.
    fn read_expression_slot(self, stored: StorageSlot, narrowed: string) -> Operand:
        let value = self.load_slot(stored, narrowed)
        if stored.address.starts_with('@.sigil_global_') and self.needs_storage(value.kind):
            return Operand { ...value, value: self.retain(value), owned: true }
        return value

    fn load_slot(self, stored: StorageSlot, narrowed: string) -> Operand:
        let ty = self.layouts.payload_type(stored.kind)
        let loaded = self.output(`load {ty}, ptr {stored.address}`)
        let original = Operand { kind: stored.kind, value: loaded }
        let source = original
        # A sequence of presence tests can expose several nested payloads
        # before the final union tag or protocol witness is selected.
        loop narrowed != '' and source.kind != narrowed:
            let member = self.union_payload(source, narrowed)
            if member.kind != source.kind:
                return member
            let payload = option_part(source.kind)
            if payload == '':
                if (self.layouts.protocol_layout(source.kind) is LoweredProtocol and
                    (self.layouts.record_layout(narrowed) is LoweredRecord or self.layouts.object_layout(narrowed) is LoweredClass)):
                    return self.protocol_unbox(source, narrowed)
                return original
            let value = self.output(`extractvalue {self.layouts.payload_type(source.kind)} {source.value}, 1`)
            source := Operand { kind: payload, value: value }
        return source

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
        if operand.kind.contains('.refined.') and self.unit.analysis.records.widens_refined_record(target, operand.kind):
            return self.widen_refined_record(operand, target, node)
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
        if family == 'range' and self.layouts.reference_family(operand.kind) == 'range':
            if target != 'range[int64]' and operand.kind != 'range[int64]':
                return Ok(Operand { ...operand, kind: target })
            return Ok(self.materialize_range(self.range_operand_bounds(operand), target))
        if family in ['map', 'list', 'array', 'set', 'iterator', 'tuple'] and self.layouts.reference_family(operand.kind) == family:
            return self.retype_container(operand, target, family, node)
        if target.contains('[') and self.unit.analysis.records.base(operand.kind) == self.unit.analysis.records.base(target):
            let source_layout = self.layouts.record_layout(operand.kind)
            let destination = self.layouts.record_layout(target)
            if source_layout is LoweredRecord and destination is LoweredRecord:
                let parts: list[string] = []
                let fields: list[string] = []
                for field in source_layout.fields:
                    parts.append(field.kind)
                for field in destination.fields:
                    fields.append(field.kind)
                return self.convert_product(operand, target, parts, fields, node)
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
        if source_class is LoweredClass and (target == 'object' or source_class.source.order.contains(target)):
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
            # The analyzer proved that this constant fits the destination.
            # Evaluate at source width and check the round trip before storage.
            if (node.kind not in ['Identifier', 'UnaryExpression', 'BinaryExpression', 'ComptimeExpression'] or
                not signed(target) or not signed(operand.kind)):
                return Err(unsupported(node))
            let narrowed = self.output(`trunc {from_type} {operand.value} to {to_type}`)
            let restored = self.output(`sext {to_type} {narrowed} to {from_type}`)
            self.guard(self.output(`icmp ne {from_type} {restored}, {operand.value}`), '.integer_overflow', node.token)
            return Ok(narrowed)
        return Ok(self.output(`trunc {from_type} {operand.value} to {to_type}`))
