from analyzer_comptime_worker import pop_frame, push_frame, traced_failure
from analyzer_matrix import literal_matrix_shape, matrix_context
import std.numbers.linalg as linalg
import std.numbers.matrix as matrix
from analyzer_standard_math import math_intrinsics
from std.formats.binary import Reader, Writer
import std.files.digest as digest
import std.chrono.time as comptime_clock
import std.numbers.math as math
import std.formats.encoding as encoding
import std.formats.regex as regex
from std.formats.regex import Match, Regex, RegexError
from analyzer_effects import single_shot_clause
from analyzer_pipes import lower_pipe_stage, replace_pipe_placeholder
from analyzer_classes import ClassLayout, ClassMethod
from analyzer_comptime_math import ConstantProblem, ConstantValue, boolean_value, constant_binary, constant_cast, constant_failure, constant_text, constant_unary, floating_value, string_value
from analyzer_literal_bits import bit_literal, literal_expression, literal_integer, literal_target
from analyzer_scalars import arithmetic_method, fits_int32, fits_integer, fitting_decimal, floating_type, integer_literal, integer_type, minimum_integer_magnitude, refinement_storage, type_name
from analyzer_symbols import ScalarConstant, Binding, GenericParameters, Signature
from analyzer_records import EnumLayout, JSON_MODULE, JSON_TYPE, ModuleExports, RecordField, RecordLayout, RecordLayouts, RefinementLayout
from analyzer_text import text_method, text_scalar
from analyzer_text_literals import byte_literal_value
from source_text import decode_source_text
from lexer_core import Token
from parser_ast import Node

const MAX_DEPTH: int64 = 128
const SPECULATIVE_STEPS: int64 = 50000

# POSIX clock() counts processor time in millionths of a second. Keep
# parsing, scheduling delays and code generation outside the module budget.
extern 'C' fn clock() -> int64

fn processor_ticks() -> int64:
    unsafe:
        return clock()

export class EvaluationTime:
    pub remaining: int64 = 10000000


export fn constant_site(node: Node) -> string:
    return `{node.token.line}:{node.token.column}`

fn unknown_value(name: string) -> ConstantProblem:
    return ConstantProblem { message: `the value of '{name}' is not known at compile time` }

fn unsupported(node: Node) -> ConstantProblem:
    return ConstantProblem { message: `comptime evaluation does not support {node.kind} yet` }

fn step_limit() -> ConstantProblem:
    return ConstantProblem { code: 'E0409', message: 'comptime evaluation exceeded its step or recursion limit' }

fn effectful() -> ConstantProblem:
    return ConstantProblem { code: 'E0406', message: 'this comptime expression can perform an effect' }

class NarrowedConstant:
    pub original: ConstantValue
    pub payload: ConstantValue

    fn new(original: ConstantValue, payload: ConstantValue):
        self.original = original
        self.payload = payload

class ConstantScope:
    pub values: map[string, ConstantValue]
    parent: Option[ConstantScope]
    pub narrowed: map[string, NarrowedConstant] = {}
    pub writable: bool
    pub method_class: string = ''
    pub constructing: bool = false
    pub types: map[string, string] = {}

    fn new(values: map[string, ConstantValue], parent: Option[ConstantScope] = None, writable: bool = true):
        self.values = values
        self.parent = parent
        self.writable = writable
        if parent is ConstantScope:
            self.types := parent.types

    pub fn owner(self, name: string) -> Option[ConstantScope]:
        if self.values.contains(name):
            return self
        let outer = self.parent
        return outer is ConstantScope ? outer.owner(name) : None

    pub fn value(self, name: string) -> Option[ConstantValue]:
        let current = self.values.get(name)
        if current is ConstantValue:
            return current
        let outer = self.parent
        if outer is not ConstantScope:
            return None
        let value = outer.value(name)
        let narrowed = self.narrowed.get(name)
        if narrowed is NarrowedConstant and value is ConstantValue and narrowed.original is value:
            return narrowed.payload
        return value

class ConstantControl:
    pub restart: Option[ConstantScope] = None
    pub kind: string
    pub value: Option[ConstantValue]

    fn new(kind: string = '', value: Option[ConstantValue] = None):
        self.kind = kind
        self.value = value

record ConstantRange:
    first: int64
    last: int64
    step: int64
    kind: string
    inclusive: bool

# Keep captures local to one evaluation. A ConstantValue holds only the
# index, so a recursive local function never owns its own environment.
class ConstantClosure:
    pub signature: Signature
    pub scope: Option[ConstantScope]
    pub address: string

    fn new(signature: Signature, scope: Option[ConstantScope], address: string):
        self.signature = signature
        self.scope = scope
        self.address = address

# A check shares a single time budget across all sites and imports.
export class CheckBudget:
    pub warm: bool = false
    pub checking: bool = false
    pub cached: map[string, ConstantValue] = {}
    started: Option[comptime_clock.Instant] = None

    pub fn expired(self) -> bool:
        if not self.checking:
            return false
        let mark = self.started
        if mark is comptime_clock.Instant:
            return mark.elapsed().nanoseconds() >= 2000000000
        self.started := comptime_clock.monotonic()
        return false

class ConstantHandler:
    pub clauses: map[string, Node] = {}
    pub effects: set[string] = {}
    pub scope: ConstantScope
    pub address: string
    pub aborted: Option[ConstantValue] = None

    fn new(scope: ConstantScope, address: string):
        self.scope = scope
        self.address = address

export class ConstantEvaluator:
    handlers: list[ConstantHandler] = []
    tail_function: Option[Signature] = None
    tail_entries: int64 = 0
    tail_started: comptime_clock.Instant = comptime_clock.monotonic()
    pub check_budget: Option[CheckBudget] = None
    pub cpu_budget: Option[EvaluationTime] = None
    cpu_start: int64 = 0
    next_sample: int64 = 1024
    functions: map[string, Signature]
    globals: map[string, ConstantValue]
    records: RecordLayouts
    math_aliases: set[string]
    encoding_aliases: set[string]
    home_layouts: Option[RecordLayouts] = None
    comptime_home: string = ''
    pub home_filename: string = ''
    comptime_module: string = ''
    modules: map[string, ModuleExports] = {}
    home_imports: map[string, Signature] = {}
    home_paths: map[string, string] = {}
    pub home_numeric_expansions: map[string, Node] = {}
    pub home_safe_member_types: map[string, string] = {}
    module_globals: map[string, ConstantScope] = {}
    steps: int64 = 0
    pub trace_fd: int32 = -1
    trace_offsets: list[int64] = [0]
    call_trace: list[string] = []
    propagated_result: Option[ConstantValue] = None
    object_classes: map[string, ClassLayout] = {}
    closures: list[ConstantClosure] = []

    fn new(functions: map[string, Signature], globals: map[string, ConstantValue], records: RecordLayouts,
           math_aliases: set[string], encoding_aliases: set[string] = {}):
        self.functions = functions
        self.globals = globals
        self.records = records
        self.home_layouts := records
        self.math_aliases = math_aliases
        self.encoding_aliases = encoding_aliases

    pub fn expression(self, node: Node, locals: map[string, ConstantValue], hint: string = '') -> Result[ConstantValue, ConstantProblem]:
        let cpu = self.cpu_budget
        if cpu is EvaluationTime:
            self.cpu_start := processor_ticks()
        let result = self.evaluate(node, ConstantScope(locals, writable=false), 0, hint)
        if cpu is EvaluationTime:
            let elapsed = processor_ticks() - self.cpu_start
            if self.cpu_start < 0 or elapsed < 0 or elapsed >= cpu.remaining:
                cpu.remaining := 0
                let note = match result:
                    Err(problem) => problem.note
                    Ok(_) => ''
                return Err(ConstantProblem { code: 'E0409', note: note,
                    message: 'the evaluation takes longer than 10 seconds of processor time' })
            cpu.remaining -= elapsed
        return match result:
            Err(problem) if problem.code == '@return-result' => Err(ConstantProblem { message: problem.message })
            _ => result

    fn exhausted(self, depth: int64 = 0) -> bool:
        let cpu = self.cpu_budget
        if cpu is not EvaluationTime:
            return depth > MAX_DEPTH or self.steps > SPECULATIVE_STEPS
        if self.steps < self.next_sample:
            return false
        self.next_sample := self.steps + 1024
        return self.expired_tail_budget()

    fn expired_tail_budget(self) -> bool:
        let cpu = self.cpu_budget
        if cpu is EvaluationTime:
            let elapsed = processor_ticks() - self.cpu_start
            return self.cpu_start < 0 or elapsed < 0 or elapsed >= cpu.remaining
        let budget = self.check_budget
        if budget is CheckBudget:
            return budget.expired()
        return self.tail_started.elapsed() > comptime_clock.seconds(10.0)

    fn evaluate(self, node: Node, locals: ConstantScope, depth: int64, hint: string = '') -> Result[ConstantValue, ConstantProblem]:
        self.steps += 1
        let budget = self.check_budget
        if budget is CheckBudget and self.steps % 128 == 1 and budget.expired():
            return Err(step_limit())
        if self.exhausted(depth):
            return Err(step_limit())
        if (node.kind == 'CustomNumericLiteral' or node.kind == 'UnaryExpression' and node.token.kind == '-' and
            node.children.get(0).kind == 'CustomNumericLiteral'):
            let expanded = self.numeric_expansion(node)
            if expanded is Node:
                let value = try self.evaluate(expanded.children.get(0), locals, depth + 1, expanded.value)
                return constant_cast(expanded.value, value)
        let width = hint != '' and literal_expression(node) ? literal_target(self.records, hint) : ''
        # Arithmetic alone already runs in int32.
        if width in ['byte', 'int8', 'int64'] or width == 'int32' and bit_literal(node):
            return match literal_integer(node, width):
                Ok(number) => fits_integer(width, number) ? Ok(ConstantValue(width, number)) : Err(constant_failure(`Value {number} out of range for {width}`))
                Err(problem) => Err(constant_failure(problem))
        if node.kind == 'MatrixLiteral':
            return self.matrix_constant(node, locals, depth + 1, hint)
        if node.kind == 'IntegerLiteral':
            let value = integer_literal(node.value)
            if value is int64:
                return Ok(ConstantValue(fits_int32(value) ? 'int32' : 'int64', value))
            return Err(constant_failure('integer literal is out of range'))
        if node.kind in ['StringLiteral', 'TemplateText', 'CharLiteral']:
            return self.string_literal(node, hint)
        if node.kind == 'ByteLiteral':
            let number = byte_literal_value(node.value)
            return number is int64 ? Ok(ConstantValue('byte', number)) : Err(unsupported(node))
        if node.kind == 'NoneLiteral':
            return Ok(ConstantValue('none'))
        if node.kind == 'StringTemplate':
            return self.string_template(node, locals, depth + 1)
        if node.kind == 'JunctionLiteral':
            let items: list[ConstantValue] = []
            let types = self.records.junction(hint) ? self.records.arguments(hint) : []
            let element = types.len() == 1 ? types.get(0) : ''
            for child in node.children:
                let item = try self.evaluate(child, locals, depth + 1, element)
                items.append(element == '' ? item : try self.coerce_constant(element, item, depth + 1))
            return Ok(self.constant_junction(node.value.lower(), items, hint))
        if node.kind in ['ListLiteral', 'ArrayLiteral', 'TupleLiteral']:
            return self.sequence_literal(node, locals, depth + 1, hint)
        if node.kind in ['MapLiteral', 'SetLiteral']:
            return self.hashed_literal(node, locals, depth + 1, hint)
        if node.kind == 'PipeExpression':
            return self.constant_pipe(node, locals, depth + 1, hint)
        if node.kind == 'RecordLiteral':
            return self.record_literal(node, locals, depth + 1, hint)
        if node.kind == 'IndexExpression':
            return self.sequence_item(node, locals, depth + 1)
        if node.kind == 'FloatLiteral':
            return self.float_literal(node, hint)
        if node.kind == 'BooleanLiteral':
            return Ok(boolean_value(node.value.lower() == 'true'))
        if node.kind == 'LambdaExpression':
            return self.local_callable(node, locals, hint)
        if node.kind == 'Identifier':
            let value = locals.value(node.value)
            if value is ConstantValue:
                return Ok(value)
            let routine = self.constant_module_function(node.value, self.comptime_module)
            if routine is Signature:
                return self.remember_callable(routine, None, self.defining_module(routine, self.comptime_module), hint)
            return Err(unknown_value(node.value))
        if node.kind == 'AssertStatement':
            if (try self.evaluate(node.children.get(0), locals, depth + 1)).number == 0:
                return Err(constant_failure('assertion failed'))
            return Ok(ConstantValue('none'))
        if node.kind in ['Parenthesized', 'ComptimeExpression']:
            return self.evaluate(node.children.get(0), locals, depth + 1, hint)
        if node.kind == 'UnaryExpression':
            let child = node.children.get(0)
            if node.token.kind in ['++', '--']:
                let before = try self.evaluate(child, locals, depth + 1)
                let operator = node.token.kind == '++' ? '+=' : '-='
                let token = Token { ...node.token, kind: operator, value: operator }
                let one = Node('IntegerLiteral', '1', node.token, [])
                try self.assign_local(Node('AssignmentExpression', operator, token, [child, one]), locals, depth + 1)
                return Ok(before)
            if node.token.kind == '-' and child.kind == 'IntegerLiteral' and minimum_integer_magnitude(child.value):
                return Ok(ConstantValue('int64', int64.lowest()))
            let value = try self.evaluate(child, locals, depth + 1, hint)
            return self.constant_unary_members(node, value, depth + 1)
        if node.kind == 'ChainedComparisonExpression':
            # Evaluate a shared middle operand once and stop at the first false pair.
            let operators = node.children.get(0).children
            let operands = node.children.get(1).children
            let previous = try self.evaluate(operands.get(0), locals, depth + 1)
            for index in 0..operators.len():
                let current = try self.evaluate(operands.get(index + 1), locals, depth + 1)
                let comparison = try constant_binary(operators.get(index).token.value, previous, current)
                if comparison.number == 0:
                    return Ok(boolean_value(false))
                previous := current
            return Ok(boolean_value(true))
        if node.kind in ['BinaryExpression', 'LogicalExpression']:
            return self.binary_expression(node, locals, depth + 1, hint)
        if node.kind == 'TernaryExpression':
            let condition = try self.evaluate(node.children.get(0), locals, depth + 1)
            let truth = condition.number != 0
            let branch = ConstantScope({}, locals)
            self.narrow_constant_condition(node.children.get(0), locals, branch, truth)
            return self.evaluate(node.children.get(truth ? 1 : 2), branch, depth + 1, hint)
        if node.kind in ['MatchExpression', 'MatchStatement']:
            return self.evaluate_match(node, locals, depth + 1, hint)
        if node.kind == 'TryExpression':
            return self.constant_try(node, locals, depth + 1)
        if node.kind == 'TypeTest':
            return self.constant_type_test(node, locals, depth + 1)
        if node.kind == 'SafeMemberExpression':
            return self.constant_safe_member(node, locals, depth + 1, hint)
        if node.kind == 'CoalesceExpression':
            let value = try self.evaluate(node.children.get(0), locals, depth + 1)
            if self.constant_absent(value):
                return self.evaluate(node.children.get(1), locals, depth + 1, hint)
            return Ok(self.records.base(value.kind) == 'Option' ? value.items.get(0) : value)
        if node.kind == 'CastExpression':
            let kind = type_name(node.value)
            let source = try self.evaluate(node.children.get(0), locals, depth + 1, kind)
            return constant_cast(kind, source)
        if node.kind in ['CallExpression', 'IndexedCall']:
            if node.kind == 'CallExpression' and node.value == 'super':
                return self.constant_super(node, locals, depth + 1)
            let global_function = self.constant_module_function(node.value, self.comptime_module)
            if node.kind == 'CallExpression' and locals.owner(node.value) is None and global_function is None:
                if self.records.named_type(node.value):
                    let target = match self.records.alias_type(node.value):
                        Ok(kind) => kind
                        Err(_) => ''
                    if self.constant_alias_cast(node, target):
                        let source = try self.evaluate(node.children.get(0), locals, depth + 1, target)
                        return constant_cast(target, source)
                let layout = self.constant_class(node.value)
                if layout is ClassLayout:
                    return self.constant_constructor(node, layout, locals, depth + 1)
            if (node.kind == 'CallExpression' and node.value in ['Ok', 'Err'] and node.children.len() == 1 and
                global_function is None):
                return self.result_literal(node, locals, depth + 1, hint)
            return self.function_call(node, locals, depth + 1)
        if node.kind in ['ClassMemberAccess', 'ReceiverMember']:
            return self.member_expression(node, locals, depth + 1, hint)
        if node.kind == 'HandleExpression':
            return self.evaluate_handle(node, locals, depth, hint)
        if node.kind == 'PerformExpression':
            return self.evaluate_operation(node, locals, depth, hint)
        if node.kind == 'AwaitExpression':
            return Err(effectful())
        return Err(unsupported(node))
