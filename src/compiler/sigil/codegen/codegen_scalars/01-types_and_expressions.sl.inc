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
from codegen_property_cases import property_wrapper, add_shape
from codegen_types import function_symbol
from codegen_errors import CodegenError, UNNAMED_FUNCTION_HINT, unsupported
from coverage_sites import CoveragePlan, Decision, FileSites, site_key
from codegen_list_access import list_access_ir, list_access_name
from codegen_literals import decode_text, float_constant
from analyzer_text_literals import byte_literal_value
from codegen_objects import CLASS_EQUALITY_ROOT_SLOT, CLASS_EQUALS_SLOT, CLASS_HASH_SLOT, CLASS_NAME_SLOT, CLASS_SNAPSHOT_SLOT, CLASS_TEXT_SLOT, LoweredClass, class_symbol, class_type
from codegen_protocols import ERROR_PROTOCOL, LoweredProtocol, PROTOCOL_EQUALITY_TAG_SLOT, PROTOCOL_HASH_SLOT, PROTOCOL_VALUE, protocol_box_table, protocol_return_kind, protocol_tag, protocol_witness_name
from codegen_records import LoweredRecord, record_type
from codegen_types import FunctionSpecialization, LoweredTypes, MethodDispatch, MethodDispatchTarget, array_parts, c_callback_parts, c_parameter_type, c_return_type, c_variadic_type, floating, iterator_element, list_element, map_parts, option_part, scalar, set_element, sum_parts, tagged_parts, task_result, tuple_parts, union_parts, width
from codegen_types import CALLABLE_VALUE, COMPLEX_VALUE, CapturedValues, FunctionValue, PendingDispatch, callable_kind, callable_parts, element_operations, fixed_tuple_kind, junction_kind, junction_parts, matrix_element_kind, variadic_tuple_element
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
    # In a test binary, what a `finally` registered for a failed assertion.
    pub registered: string = ''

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
