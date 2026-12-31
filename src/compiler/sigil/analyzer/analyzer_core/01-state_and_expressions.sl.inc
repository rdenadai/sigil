import std.formats.encoding as encoding
import std.formats.regex as regex
from std.formats.regex import RegexError
from source_text import decode_source_text
from analyzer_records import WEAK_TYPE, RefinementLayout, record_static_name
from lexer_core import Token, scan, valid_numeric_suffix
from parser_ast import Node
from parser_core import Parser
from analyzer_classes import Construction, ClassDispatch, ClassField, ClassLayout, ClassMethod, StaticInitialization, StaticRoot, StaticTarget, class_modifier, eager_static_value, first_method_precondition, has_method_postcondition, mentions_array_type, merge_class_orders
from analyzer_text import text_method, text_scalar
from analyzer_text_literals import string_escape_problem, byte_literal_value, char_escape_problem, single_string_scalar
from analyzer_collections import SortArguments, collection_argument, map_needle_index, collection_get_fallback, junction_field_index, priority_queue_ranked, collection_method, collection_only_key, mutates_collection, sort_arguments
from analyzer_comptime_eval import CheckBudget, EvaluationTime, ConstantEvaluator, constant_site
from analyzer_comptime_worker import begin_evaluation, evaluation_stream, evaluation_timer, receive_evaluation, send_evaluation, trace_descriptor
from analyzer_comptime_math import ConstantProblem, ConstantValue, constant_binary, constant_cast, constant_text
from analyzer_blocking import BlockingEdge, BoundUse, CheckedMethodUse, ClassTextUse, FunctionReference, ProtocolPlacement, infer_blocking
from analyzer_effects import EffectOperations, HandlerCoverage, callable_effect_family, callable_effects, single_shot_clause
from analyzer_ffi import c_llvm_type, compiler_c_signature, is_c_callback, is_c_identifier, is_c_pointer, is_c_scalar, reserved_c_name, runtime_c_name
from analyzer_iterators import PIPELINE_ERROR_KIND, first_yield
from analyzer_flow import after_contracts, direct_tuple_plan, match_tuple_plan, discarded_expression, assignment_names, block_falls_through, leading_contracts, loop_contract_names, loop_break_names, loop_has_break, loop_never_exits, loop_repeated_names
from analyzer_purity import PurityFailure, prove_pure, purity_site
from analyzer_local_purity import PendingRead, changed_constants, contract_write, prove_contract_conditions, prove_method_callback, prove_local_purity, prove_operation_purity, resolve_module_reads
from analyzer_ownership import analyze_owned_body
from analyzer_pipes import lower_pipe_stage, replace_pipe_placeholder
from analyzer_matrix import MATRIX_ERROR_KIND, broadcast_shapes, literal_matrix_shape, matrix_context, matrix_conversion, matrix_element, matrix_integer_exact, matrix_is_elementwise, matrix_is_reduction, matrix_method_requirement, matrix_reduction_element
from analyzer_patterns import DestructuredLeaf, PatternBinding, PatternBindings, bare_wildcard, catch_payload_pattern, missing_patterns, covers_fixed_tuple, covers_match, irrefutable, names_missing_cases, rest_only, unreachable_variant, var_pattern, variant_name
from analyzer_records import CORE_COMPARABLE, CORE_CONTAINER, CORE_DEFAULT, CORE_EQUATABLE, CORE_HASHABLE, CORE_REVERSIBLE, CORE_ITERABLE, CORE_SIZED, CORE_STRINGABLE, FROM_JSON, JSON_MODULE, JSON_TYPE, TO_JSON, CloneProblem, EnumLayout, ModuleExports, OrderProblem, RecordField, RecordLayout, RecordLayouts, argument_rank, describe_record_type, record_argument_order, signed_integer_literal, contract_integer, contract_truth, gives_no_value, type_source
from analyzer_scalars import multiple_numeric_members, numeric_list_member, prefixed_component_bits, arithmetic_method, castable, compatible, finite_decimal, fitting_decimal, fits_int32, fits_integer, floating_type, integer_literal, integer_type, minimum_integer_magnitude, numeric_type, refinement_storage, type_name

from analyzer_standard_math import math_intrinsics

# Reserve a name after an invalid initializer without manufacturing a type.
# Unlike a missing name (-1), it shadows outer declarations until scope exit.
const FAILED_BINDING: int64 = -2
const SETTINGS_TYPE = 'sigil_module_3_std_6_system_8_settings___Settings'
const SETTINGS_MODULE = 'std.system.settings'
from analyzer_symbols import MethodCallback, ScalarConstant, AnalysisIssue, Annotation, Binding, CallPlacement, CallableDefaultCheck, CollectionCheck, CopyCall, PureMethodUse, LargeFloat, SpecializedCall, GenericParameters, LexicalScope, OpenVariant, ProtocolWitness, Signature

const REFINEMENT_ISSUE = '.refinement.Error'
const PROPERTY_DRAW = 'std.language.testing.Draw'
const PRIVATE_DRAW = '.test.Draw'

export fn module_initializer_kind(kind: string) -> bool:
    return kind in ['AssignmentExpression', 'CallExpression', 'ClassDeclaration', 'ClassMemberAccess',
                    'CoalesceExpression', 'ConstantDeclaration', 'Decorator', 'DestructuringAssignment',
                    'DestructuringDeclaration', 'EffectDeclaration', 'EnumDeclaration', 'ExportDeclaration',
                    'ExternDeclaration', 'ExternWrapper', 'FunctionDeclaration', 'ImportStatement', 'IndexedCall', 'ReceiverMember', 'AssertMatchesCall',
                    'LiteralDeclaration', 'MainDeclaration', 'ModuleDeclaration', 'OwnedDeclaration',
                    'ProtocolDeclaration', 'RecordDeclaration', 'RefinementDeclaration', 'SafeMemberExpression',
                    'TernaryExpression', 'TestDeclaration', 'TypeAliasDeclaration', 'UnaryExpression', 'UnsafeBlock',
                    'VariableDeclaration']

class ContractProofRequest:
    pub clause: Node
    pub subject: string
    pub routine: Option[Signature]

    fn new(clause: Node, subject: string, routine: Option[Signature]):
        self.routine = routine
        self.clause = clause
        self.subject = subject

class LemmaArgument:
    pub subject: string
    pub value: Node

    fn new(subject: string, value: Node):
        self.subject = subject
        self.value = value

class OmittedArgument:
    pub token: Token
    pub required: set[string]
    pub covered: list[HandlerCoverage] = []
    pub declared: list[string] = []
    pub enclosing: Option[set[string]] = None
    pub cleanup: bool = false
    pub caller: Option[Signature] = None
    pub callee: Option[Signature] = None

    fn new(token: Token, required: set[string]):
        self.token = token
        self.required = required

export class ScalarAnalysis:
    pub bindings: list[Binding] = []
    pub errors: list[AnalysisIssue] = []
    generated_positions: int64 = 0
    pub generated_functions: list[Node] = []
    open_results: list[AnalysisIssue] = []
    open_variants: list[OpenVariant] = []
    selected_pattern_types: map[string, string] = {}
    pub unsupported: Option[Token] = None
    module_names: map[string, int64] = {}
    local_names: map[string, int64] = {}
    narrowed: map[int64, string] = {}
    pub tests: map[string, int64] = {}
    pub signatures: list[Signature] = []
    pub protocol_witnesses: list[ProtocolWitness] = []
    pending_reads: list[PendingRead] = []
    pure_protocol_placements: list[ProtocolPlacement] = []
    pub records: RecordLayouts = RecordLayouts()
    pub classes: map[string, ClassLayout] = {}
    pub effect_catalog: map[string, EffectOperations] = {}
    effect_coverage: list[HandlerCoverage] = []
    propagating_computations: list[HandlerCoverage] = []
    asserting_pattern: Option[Token] = None
    blocking_calls: list[BlockingEdge] = []
    bound_checks: list[BoundUse] = []
    collection_checks: list[CollectionCheck] = []
    copy_calls: list[CopyCall] = []
    unpacked_numbers: Option[map[string, int64]] = None
    unpacked_prefix: map[string, int64] = {}
    checked_methods: list[CheckedMethodUse] = []
    class_text_uses: list[ClassTextUse] = []
    text_evaluations: map[string, string] = {}
    protocol_placements: list[ProtocolPlacement] = []
    function_references: list[FunctionReference] = []
    pure_callbacks: list[FunctionReference] = []
    method_callbacks: map[string, MethodCallback] = {}
    pure_bound_callbacks: list[MethodCallback] = []
    callable_initializers: map[int64, Signature] = {}
    blocking_sources: map[int64, list[FunctionReference]] = {}
    indirect_calls: map[int64, list[FunctionReference]] = {}
    pure_aliases: map[int64, Token] = {}
    callable_writes: map[int64, list[Signature]] = {}
    unresolved_writes: set[int64] = {}
    callback_labels: map[string, string] = {}
    c_callback_references: list[FunctionReference] = []
    callback_lambda: bool = false
    method_value_reads: map[string, string] = {}
    provided_names: map[string, bool] = {}
    # The object of a method read, which has its type already and must not be analyzed again.
    analyzed_subject: Option[Node] = None
    analyzed_kind: string = ''
    pub class_order: list[ClassLayout] = []
    current_class: string = ''
    constructor: bool = false
    unsafe_depth: int64 = 0
    finally_depth: int64 = 0
    finally_caught: bool = false
    try_scope_depth: int64 = 0
    before_instance: bool = false
    conditional_value_depth: int64 = 0
    recursive_calls: int64 = 0
    pipe_input: Option[Node] = None
    pipe_input_kind: string = ''
    lambda_depth: int64 = 0
    lambda_effects: list[string] = []
    receiver_aliases: set[int64] = {}
    receiver_values: set[int64] = {}
    current_signature: Option[Signature] = None
    initializer_dependencies: map[string, list[string]] = {}
    current_statement: Option[Node] = None
    lemma_arguments: list[LemmaArgument] = []
    pub erased_lemma_statements: set[string] = {}
    checking_default: bool = false
    collecting_effects: Option[set[string]] = None
    omitted_arguments: list[OmittedArgument] = []
    assigned_fields: set[string] = {}
    initialized_fields: set[string] = {}
    super_anchor: Option[Token] = None
    pub module_name: string = ''
    pub modules: map[string, ModuleExports] = {}
    pub exports: ModuleExports = ModuleExports()
    open_literals: map[string, string] = {}
    open_depth: int64 = 0
    inferred_options: list[int64] = []
    open_name: string = ''
    pub annotations: list[Annotation] = []
    pub comptime_values: map[string, ConstantValue] = {}
    pub numeric_expansions: map[string, Node] = {}
    numeric_literals: map[string, Node] = {}
    pub call_placements: list[CallPlacement] = []
    type_flows: map[string, set[string]] = {}
    growing_flows: list[tuple[string, string, Token, string]] = []
    pub specialized_calls: list[SpecializedCall] = []
    self_kind: string = ''
    statics: StaticInitialization = StaticInitialization()
    pub capture_types: bool = false
    capture_purity: bool = false
    pending_contracts: list[ContractProofRequest] = []
    check_recursion: bool = false
    contract_depth: int64 = 0
    direct_calls: map[string, map[string, Token]] = {}
    imported_values: map[string, Binding] = {}
    signature_phase: bool = false
    contract_constants: map[string, ConstantValue] = {}
    module_numbers: map[string, int64] = {}
    signature_constants: map[string, ConstantValue] = {}
    module_number_names: set[string] = {}
    imported_functions: map[string, Signature] = {}
    module_paths: map[string, string] = {}
    namespace_paths: set[string] = {}
    imported_types: set[string] = {}
    functions: map[string, int64] = {}
    local_functions: map[int64, Signature] = {}
    local_function_floor: int64 = -1
    local_generic_owner: string = ''
    finish_parameters: map[string, string] = {}
    protocol_nodes: map[string, Node] = {}
    protocol_stack: list[string] = []
    protocol_cycles: set[string] = {}
    defined_protocols: set[string] = {}
    c_records: set[string] = {}
    derived_names: map[string, list[Node]] = {}
    module_writes: map[string, set[string]] = {}
    written_locals: set[int64] = {}
    pending_callable_defaults: list[CallableDefaultCheck] = []
    scope: string = ''
    expected_return: string = ''
    handler_operation_result: string = ''
    handler_computation_result: string = ''
    handler_scope: string = ''
    handler_lambda_depth: int64 = 0
    handler_subject_depth: int64 = 0
    effect_subject_depth: int64 = 0
    empty_generics: GenericParameters = GenericParameters()
    active_generics: GenericParameters = GenericParameters()
    gadt_equalities: map[string, string] = {}
    parent_scopes: list[LexicalScope] = []
    loop_depth: int64 = 0
    known_integers: map[int64, int64] = {}
    matrix_shapes: map[string, list[int64]] = {}
    failed_integer_paths: list[map[int64, int64]] = []
    large_floats: map[string, LargeFloat] = {}
    signed_choice_sites: map[string, Token] = {}
    member_receivers: map[string, string] = {}
    distributed_calls: set[string] = {}
    ownership_iterators: set[string] = {}
    annotated_classes: map[string, Token] = {}
    failed_bounds: set[string] = {}

    fn skip(self, token: Token) -> None:
        if self.unsupported is None:
            self.unsupported := token

    fn written_callable_target(self, value: Node) -> Option[Signature]:
        # The function a written value names, so the callable keeps the defaults of the new one.
        if value.kind == 'Identifier':
            let position = self.functions.get(value.value, -1)
            if position >= 0:
                return self.signatures.get(position)
            return self.imported_functions.get(value.value)
        if value.kind == 'ClassMemberAccess' and value.children.len() == 1:
            let exported = self.modules.get(self.module_paths.get(value.value, ''))
            if exported is ModuleExports:
                return exported.functions.get(value.children.get(0).value)
        return None

    fn note_local_write(self, index: int64, value: Option[Node] = None) -> None:
        self.written_locals.add(index)
        if value is Node and self.blocking_sources.contains(index):
            self.remember_callable(index, value)
        if not self.callable_initializers.contains(index) and not self.callback_choices.contains(index):
            return
        if value is Node:
            let target = self.top_level_routine(value)
            if target is Signature and target.generics.names.len() == 0:
                let writes = self.callable_writes.get(index, [])
                writes.append(target)
                self.callable_writes.set(index, writes)
                return
        self.unresolved_writes.add(index)

    fn note_callable_default(self, token: Token, binding: int64, address: string, name: string) -> None:
        self.pending_callable_defaults.append(CallableDefaultCheck { token: token, binding: binding, address: address, name: name })

    pub fn has_imported_defaults(self) -> bool:
        for check in self.pending_callable_defaults:
            if check.binding < 0:
                return true
        return false

    pub fn report_stale_callable_defaults(self) -> None:
        # A write to a callable invalidates the defaults that a call leaves out.
        if self.module_name != '':
            for name in self.module_names.keys():
                let index = self.module_names.get(name, -1)
                if index >= 0 and self.written_locals.contains(index):
                    self.exports.written_values.add(name)
            let own = self.module_writes.get(self.module_name)
            if own is set[string]:
                for name in own:
                    self.exports.written_values.add(name)
        if self.errors.len() > 0:
            return
        if self.deferred_arities.len() > 0:
            for issue in self.deferred_arities:
                self.errors.append(issue)
            return
        for check in self.pending_callable_defaults:
            let stale = false
            if check.binding >= 0:
                stale := self.written_locals.contains(check.binding)
            else:
                let own = self.module_writes.get(check.address)
                if own is set[string] and own.contains(check.name):
                    stale := true
                let exported = self.modules.get(check.address)
                if exported is ModuleExports and exported.written_values.contains(check.name):
                    stale := true
            if stale:
                let site = Token { ...check.token, end_column: 0 }
                self.error(site, 'E0381', 'Omitted defaults on a mutable callable are not supported; provide the argument explicitly')

    fn note_module_write(self, address: string, name: string) -> None:
        # A write to a member of an imported module. A default that captured it is stale after this.
        let written: set[string] = {}
        let known = self.module_writes.get(address)
        if known is set[string]:
            written := known
        written.add(name)
        self.module_writes.set(address, written)
        # Sibling modules can read this export before or after a writer.
        let exported = self.modules.get(address)
        if exported is ModuleExports:
            exported.written_values.add(name)

    fn error(self, token: Token, code: string, message: string, note: string = '', help: string = '') -> None:
        if code in ['E0300', 'E0321'] and self.gadt_equalities.len() > 0:
            let (text, explanation) = self.arm_diagnostic(message, note)
            self.errors.append(AnalysisIssue { token: token, code: code, message: describe_record_type(text), note: explanation, help: help })
            return
        self.errors.append(AnalysisIssue { token: token, code: code, message: describe_record_type(message), note: note, help: help })

    fn lookup(self, name: string) -> int64:
        if self.scope != '' or self.parent_scopes.len() > 0:
            let local_index = self.local_names.get(name, -1)
            if local_index != -1:
                return local_index
        let depth = self.parent_scopes.len()
        loop depth > 0:
            depth -= 1
            let outer = self.parent_scopes.get(depth).names.get(name, -1)
            if outer != -1:
                return outer
        return self.module_names.get(name, -1)

    fn annotate(self, node: Node, inferred: string, reference_module: string = '', reference_name: string = '', binding_index: int64 = -1, variant: string = '', selects_member: bool = false) -> None:
        if node.kind == 'FloatLiteral' and self.large_floats.len() != 0 and floating_type(inferred):
            self.retype_large_float(node, inferred)
        if (self.capture_types or self.capture_purity) and inferred != '':
            self.annotations.append(Annotation { kind: node.kind, token: node.token, value: node.value,
                                                inferred: inferred, reference_module: reference_module, reference_name: reference_name,
                                                binding_index: binding_index, variant: variant, selects_member: selects_member })

    fn expression_type(self, node: Node, expected: string = '', explicit_place: bool = false) -> string:
        let input = self.pipe_input
        if input is Node and node.token == input.token and node.kind == input.kind and node.value == input.value:
            return self.place_pipe_input(node, expected)
        let analyzed = self.analyzed_subject
        if analyzed is Node and node.token == analyzed.token and node.kind == analyzed.kind and node.value == analyzed.value:
            self.analyzed_subject := None
            return self.analyzed_kind
        if node.kind == 'UnaryExpression' and node.token.kind == '-':
            self.sign_choice_arms(node)
        let conditional = self.constructor and node.kind in ['CoalesceExpression', 'LogicalExpression', 'TernaryExpression', 'MatchExpression']
        if conditional:
            self.conditional_value_depth += 1
        let joined = node.kind in ['TernaryExpression', 'MatchExpression', 'CoalesceExpression', 'ListLiteral', 'ArrayLiteral',
                                    'TupleLiteral', 'SetLiteral', 'MapLiteral', 'Parenthesized', 'RecordLiteral']
        if joined:
            self.open_depth += 1
        let inferred = self.infer_expression(node, expected)
        if joined:
            self.open_depth -= 1
        return self.finish_expression(node, expected, explicit_place, inferred, conditional)

    fn finish_expression(self, node: Node, expected: string, explicit_place: bool, result: string, conditional: bool) -> string:
        let inferred = result
        if self.is_open(inferred):
            self.open_literals.set(self.open_literal_site(node), inferred)
            if self.open_depth == 0:
                let partial = self.open_result_issue(node, inferred)
                if partial is AnalysisIssue:
                    self.errors.append(partial)
                    return ''
                let fitting: list[string] = []
                if self.records.base(expected) == 'Union':
                    for member in self.records.arguments(expected):
                        let closed = self.close_type(inferred, member)
                        if not self.is_open(closed) and self.records.accepts(member, closed):
                            fitting.append(self.records.shown(member, source_types=true))
                # An explicit, incompatible shape is a failed assignment,
                # not missing element evidence. Let the consuming place report it.
                if (explicit_place and expected != '' and self.records.base(expected) not in ['Union', 'Option'] and
                    node.kind in ['ListLiteral', 'ArrayLiteral', 'SetLiteral', 'MapLiteral'] and
                    self.records.base(inferred) != self.records.base(expected) and not self.records.accepts(expected, inferred)):
                    return inferred
                let name = explicit_place and expected != '' ? '' : self.open_name
                if not self.reject_open_literal(node, name, fitting):
                    self.skip(node.token)
                return ''
        if self.deferred_comptime and integer_type(inferred) and integer_type(expected) and self.pending_integer(node):
            inferred := expected
        if expected != '' and self.records.refinements.len() != 0:
            inferred := self.refinement_literal(node, expected, inferred)
        if conditional:
            self.conditional_value_depth -= 1
        self.annotate(node, inferred)
        return inferred

    fn infer_expression(self, node: Node, expected: string) -> string:
        # Keep the large dispatch frame off the stack for long operator chains.
        if node.kind == 'BinaryExpression' or node.kind == 'LogicalExpression':
            self.remember_error_code(node)
            return self.binary_type(node, expected)
        if node.kind in ['ReceiverMember', 'PipeExpression'] and node.children.get(0).kind == node.kind:
            return self.infer_chain(node, expected)
        if node.kind == 'CallExpression':
            if self.recursive_calls >= 192:
                self.error(node.token, 'E0415', 'Source nests too deeply',
                           help='Give a part of the expression a name, or move a part of the code to a function')
                return ''
            self.recursive_calls += 1
            let result = self.recursive_calls >= 32 ? self.infer_nested_calls(node, expected) : self.call_type(node, expected)
            self.recursive_calls -= 1
            return result
        return self.infer_nonbinary(node, expected)

    # Intermediate receivers and pipe inputs have no expected type. Complete
    # each one before dispatching the next stage, including its annotations.
    fn infer_chain(self, node: Node, expected: string) -> string:
        let pending: list[Node] = []
        let current = node
        loop current.children.get(0).kind == node.kind:
            pending.append(current)
            current := current.children.get(0)
        let errors = self.errors.len()
        let kind = self.expression_type(current)
        loop pending.len() > 0:
            let stage = pending.remove(pending.len() - 1)
            let hint = pending.len() == 0 ? expected : ''
            if node.kind == 'PipeExpression':
                kind := self.pipe_step(stage, hint, kind, errors)
            else:
                kind := self.receiver_step(stage, hint, kind)
            if pending.len() > 0:
                kind := self.finish_expression(stage, '', false, kind, false)
        return kind

    fn receiver_step(self, node: Node, expected: string, receiver: string) -> string:
        let member = node.children.get(1)
        let bound = self.bind_receiver_method(node, node.children.get(0), member, member.value, receiver, expected)
        if bound is string:
            return bound
        let layout = self.classes.get(self.records.base(receiver))
        if layout is ClassLayout:
            return self.class_member(node, layout, node.children.get(1), -1, receiver_kind=receiver, expected=expected)
        return receiver == '' ? '' : self.value_member(node, receiver, node.children.get(1), -1, expected)

    fn infer_nonbinary(self, node: Node, expected: string) -> string:
        if node.kind == 'ClassValueExpression':
            let kind = self.records.class_types.get(node.value, '')
            if kind != '':
                return self.records.apply_type('ClassValue', [kind])
            self.error(node.token, 'E0361', `Decorated class '{node.value}' is not declared`)
            return ''
        if node.kind == 'ClassDecoratorGuard':
            return self.expression_type(node.children.get(0), expected)
        if node.kind == 'DecoratorValue':
            if node.children.len() > 2:
                let missing_effect = node.children.get(2).value
                self.error(node.token, 'E0384', `The decorator does not declare that it takes a function with the effect '{missing_effect}'`,
                           help=''.join(['Add `& {', missing_effect, '}` to the type of its parameter, and to its result unless it handles the effect']))
                return ''
            if node.value != '':
                # A rejected promise does not invalidate the decorator's
                # callable type. Report it alongside other pure targets.
                self.impure_decorators.append(node)
            let target = self.annotation(node.children.get(0))
            let expression = node.children.get(1)
            if target == '':
                return ''
            # The last decorator expression receives the original routine.
            let at = node.children.get(0).token
            self.decorator_sites.set(`{at.line}:{at.column}`, expression.token)
            return self.check_decorator_signature(node, expression, target)
        if node.kind == 'TupleCallPart':
            return node.value
        if node.kind == 'DerivedDefaultValue':
            return node.value
        if node.kind == 'VerifiedRefinement':
            let actual = self.expression_type(node.children.get(0), refinement_storage(node.value))
            return actual == refinement_storage(node.value) ? node.value : ''
        if node.kind == 'ComptimeExpression':
            return self.comptime_expression(node)
        if node.kind == 'CustomNumericLiteral':
            return self.custom_numeric_type(node, node, false)
        if node.kind == 'NumericValuePlaceholder':
            self.errors.append(AnalysisIssue { token: node.token, code: 'E0371',
                                               message: '\'$value\' is only valid inside a literal declaration' })
            return ''
        if node.kind == 'IntegerLiteral':
            let value = integer_literal(node.value)
            if value is None:
                return self.large_integer_type(node, expected)
            return fits_int32(value ?? 0) ? 'int32' : 'int64'
        if node.kind == 'FloatLiteral':
            return self.float_literal_type(node, self.refinement_storage_hint(expected))
        if node.kind == 'ImplicitFloat':
            return 'float64'
        if node.kind == 'BooleanLiteral':
            return 'bool'
        if node.kind == 'ByteLiteral':
            if byte_literal_value(node.value) is int64:
                return 'byte'
            self.error(node.token, 'E0380', 'byte literal must decode to exactly one byte')
            return ''
        if node.kind == 'CharLiteral':
            let problem = char_escape_problem(node.value)
            if problem == '@unicode-name':
                self.skip(node.token)
                return ''
            if problem != '':
                self.error(node.token, 'E0380', problem)
                return ''
            return 'char'
        if node.kind == 'ComplexLiteral':
            let component = node.value.slice(0, node.value.len() - 1)
            if component.slice(0, min(component.len(), 2)).lower() in ['0x', '0o', '0b']:
                if prefixed_component_bits(component) is int64:
                    return 'complex'
            else if finite_decimal(component) or fitting_decimal(component, 'float64'):
                return 'complex'
            self.error(node.token, 'E0300', 'Complex literal component is out of range for float64')
            return ''
        if node.kind == 'StringLiteral':
            let problem = string_escape_problem(node.value)
            if problem != '':
                self.error(node.token, 'E0380', `string literal has an {problem}`)
                return ''
            return 'string'
        if node.kind == 'EllipsisLiteral':
            self.annotate(node, 'ellipsis')
            return 'ellipsis'
        if node.kind == 'NoneLiteral':
            return 'none'
        if node.kind == 'Parenthesized' and node.children.len() == 1:
            return self.expression_type(node.children.get(0), expected)
        if node.kind == 'PipeExpression':
            return self.pipe_type(node, expected)
        if node.kind == 'AssertMatchesCall':
            return self.assertion_pattern(node)
        if node.kind == 'CastExpression':
            return self.cast_expression(node)
        if node.kind == 'IndexedCall':
            return self.indexed_call(node, expected)
        if node.kind == 'RecordLiteral':
            return self.record_literal(node, expected)
        if node.kind == 'LambdaExpression':
            return self.lambda_type(node, expected)
        if node.kind == 'ClassMemberAccess' and node.children.len() >= 1:
            if node.children.len() == 2 and node.children.get(1).kind == 'TypeArguments' and (
                node.token.kind in ['ARRAY', 'LIST', 'TUPLE', 'SET', 'MAP'] or
                node.value == 'Option' or node.children.get(0).value == 'default' and
                (node.value in ['Matrix', 'Result'] or self.records.get(node.value) is RecordLayout)):
                return self.aggregate_static_member(node, expected)
            if self.before_instance and node.value in ['self', 'super']:
                self.error(node.token, 'E0361', `Undefined variable '{node.value}'`,
                           help=self.checking_static_initializer ? '' : 'The object does not exist yet: use a static method or the other parameters, or `self` in the body of `new`')
                return ''
            if node.value == 'super' and self.current_class != '':
                return self.super_method(node, expected)
            let receiver = self.lookup(node.value)
            let chained = self.chain_method_value(node, expected)
            if chained is string:
                return chained
            if receiver >= 0 and node.children.len() == 1:
                let declared = self.bindings.get(receiver).type_name
                let narrowed = self.narrowed.get(receiver, declared)
                let kind = self.gadt_kind(narrowed)
                let layout = self.classes.get(self.records.base(kind))
                let selected = node.children.get(0)
                if selected.kind == 'ClassMemberAccess' and selected.children.len() == 0:
                    let provided = self.provided_parameters(kind, selected.value, selected.token)
                    if provided is list[string]:
                        return self.bind_provided_method(node, Node('Identifier', node.value, node.token, []), selected,
                                                         `{node.value}.{selected.value}`, provided, expected)
                if kind == 'complex' and selected.kind != 'CallExpression':
                    self.error(node.token, 'E0362', `Type 'complex' has no members`)
                    return ''
                let result = (layout is ClassLayout ? self.class_member(node, layout, selected, receiver, receiver_kind=kind, expected=expected) :
                              kind == '' ? '' : self.value_member(node, kind, selected, receiver, expected))
                if narrowed != declared:
                    self.annotate(node, result, '@narrowed', binding_index=receiver, variant=kind)
                return result
            if receiver < 0 and node.children.len() == 1:
                let imported = self.imported_values.get(node.value)
                if imported is Binding:
                    self.annotate(Node('ImportedReceiver', node.value, node.token, []), imported.type_name, imported.module_name, imported.name)
                    let layout = self.classes.get(self.records.base(imported.type_name))
                    if layout is ClassLayout:
                        return self.class_member(node, layout, node.children.get(0), -1, receiver_kind=imported.type_name, expected=expected)
                    return self.value_member(node, imported.type_name, node.children.get(0), -1, expected)
            if receiver < 0 and node.children.len() == 1 and self.active_generics.names.contains(node.value):
                return self.generic_static_member(node, expected)
            if node.children.len() == 2 and node.children.get(1).kind == 'TypeArguments':
                if node.value == 'ptr' and self.builtin_pointer_name():
                    self.error(node.token, 'E0362', 'ptr[T] has no static members',
                               help='Write `ptr[T]()` for a null pointer and `pointer.is_null()` to test one')
                    return ''
                if receiver >= 0:
                    self.error(node.token, 'E0372', `Type arguments require a class, but '{node.value}' is not one`)
                    return ''
            if node.value == 'Self' and self.current_class != '' and node.children.len() == 1:
                let enclosing = self.classes.get(self.current_class)
                if enclosing is ClassLayout:
                    return self.class_member(node, enclosing, node.children.get(0), -1, on_class=true,
                                             receiver_kind=self.self_kind, expected=expected)
            let class_name = self.records.class_types.get(node.value, '')
            let layout = self.classes.get(class_name)
            if layout is ClassLayout:
                return self.class_namespace(node, node, layout, expected)
            if receiver < 0 and node.children.len() == 1:
                let refinement = self.records.named_refinement(node.value)
                if refinement is RefinementLayout:
                    return self.refinement_member(node, node.children.get(0), refinement, expected)
                if self.records.named_type(node.value):
                    let alias = match self.records.alias_type(node.value):
                        Ok(kind) => kind
                        Err(issue) => self.annotation_issue(issue)
                    let owner = self.classes.get(self.records.base(alias))
                    if owner is ClassLayout:
                        let access = Node(node.kind, node.value, node.token, [node.children.get(0), self.alias_arguments(node, alias)])
                        return self.class_namespace(node, access, owner, expected)
                    if self.records.has_primitive_static(alias):
                        return self.primitive_static_member(node, alias, expected)
                    if node.children.get(0).value == 'default' and self.records.get(alias) is RecordLayout:
                        let empty = Node('TypeArguments', '', node.token, [])
                        return self.aggregate_static_member(Node(node.kind, node.value, node.token, [node.children.get(0), empty]), expected)
                    if self.records.enum_type(alias) is EnumLayout:
                        let variant = self.enum_access(node, alias)
                        if variant is string:
                            return variant
                let record_layout = self.records.get(node.value)
                if record_layout is RecordLayout and record_layout.static_methods.get(node.children.get(0).value) is Signature:
                    return self.record_static_call(node, node.children.get(0), record_layout, expected)
                if record_layout is RecordLayout and node.children.get(0).value == 'default':
                    return self.missing_record_default(node.children.get(0), record_layout)
            let enumeration = self.enum_access(node, expected)
            if enumeration is not None:
                return enumeration ?? ''
            if node.children.len() == 1 and (self.module_paths.get(node.value) is not None or self.namespace_paths.contains(node.value)):
                return self.module_member(node, expected)
            let primitive = type_name(node.token.kind)
            if primitive != '' and node.children.len() == 1:
                return self.primitive_static_member(node, primitive, expected)
            if (receiver < 0 and self.records.builtin_function(node.value) and self.functions.get(node.value, -1) < 0 and
                    self.imported_functions.get(node.value) is None):
                self.error(node.token, 'E0362', `Type '{node.value}' has no members`)
                return ''
            if (receiver < 0 and self.functions.get(node.value, -1) < 0 and self.imported_functions.get(node.value) is None and
                    not self.records.builtin_function(node.value) and self.unresolved_name(node.value)):
                self.error(node.token, 'E0361', `Undefined variable '{node.value}'`)
                return ''
        if node.kind == 'ReceiverMember':
            let target = node.children.get(0)
            if target.kind == 'IndexExpression' and target.children.len() == 2:
                let root = target.children.get(0)
                if root.kind == 'Identifier' and root.value == 'ptr' and self.lookup('ptr') < 0:
                    self.error(root.token, 'E0362', 'ptr[T] has no static members',
                               help='Write `ptr[T]()` for a null pointer and `pointer.is_null()` to test one')
                    return ''
                let base = self.bracket_type(root)
                if base is Node and base.children.len() == 0 and self.lookup(root.value) < 0:
                    let owner = self.classes.get(self.records.class_types.get(base.value, ''))
                    let aggregate = node.children.get(1).value == 'default' and (
                        base.value in ['Option', 'Matrix'] or self.records.get(base.value) is RecordLayout)
                    if aggregate or owner is ClassLayout or self.records.enum_type(base.value) is not None:
                        let written = self.bracket_type(target.children.get(1))
                        if written is Node:
                            let types = Node('TypeArguments', '', base.token, [written])
                            let access = Node('ClassMemberAccess', base.value, base.token, [node.children.get(1), types])
                            if owner is ClassLayout:
                                return self.class_namespace(node, access, owner, expected)
                            if aggregate:
                                return self.aggregate_static_member(access, expected, origin=node)
                            return self.enum_access(access, expected, node) ?? ''
            let receiver = self.expression_type(node.children.get(0))
            return self.receiver_step(node, expected, receiver)
        if node.kind == 'Identifier' and node.children.len() == 1 and node.children.get(0).kind == 'TypeArguments':
            let binding = self.lookup(node.value)
            let routine = self.local_functions.get(binding)
            if routine is Signature:
                return self.local_function_reference(node, binding, routine)
            if binding >= 0 and self.records.junction(self.bindings.get(binding).type_name):
                self.error(node.token, 'E0372', 'Type arguments require a function')
                return ''
            if binding < 0 and node.value != 'main':
                let index = self.functions.get(node.value, -1)
                let candidate = index < 0 ? self.imported_functions.get(node.value) : self.signatures.get(index)
                if candidate is Signature and self.reject_worker_value(candidate, node):
                    return ''
                if candidate is Signature and candidate.c_import_name == '' and candidate.native_intrinsic == '':
                    return self.specialized_function_reference(node, candidate, node, expected=expected)
                if candidate is None and self.unresolved_name(node.value):
                    self.error(node.token, 'E0361', `Undefined variable '{node.value}'`)
                    return ''
        if node.kind == 'Identifier' and node.children.len() == 0:
            if self.before_instance and node.value == 'self':
                self.error(node.token, 'E0361', `Undefined variable 'self'`,
                           help=self.checking_static_initializer ? '' : 'The object does not exist yet: use a static method or the other parameters, or `self` in the body of `new`')
                return ''
            let binding = self.lookup(node.value)
            if binding == FAILED_BINDING:
                return ''
            if binding >= 0:
                let routine = self.local_functions.get(binding)
                if routine is Signature:
                    return self.local_function_reference(node, binding, routine)
                let original = self.bindings.get(binding).type_name
                let narrowed = self.narrowed.get(binding, original)
                let inferred = self.gadt_kind(narrowed)
                self.annotate(node, inferred, narrowed == original ? '' : '@narrowed', binding_index=binding)
                return inferred
            let imported = self.imported_values.get(node.value)
            if imported is Binding:
                self.annotate(node, imported.type_name, imported.module_name, imported.name)
                return imported.type_name
            let index = self.functions.get(node.value, -1)
            if self.records.class_types.get(node.value) is string or self.records.get(node.value) is RecordLayout or self.records.enum_type(node.value) is EnumLayout:
                let example = self.records.class_types.get(node.value) is string ? `{node.value}(...)` :
                              self.records.enum_type(node.value) is EnumLayout ? `{node.value}.Variant` : ''.join([node.value, ' { ... }'])
                let help = ''.join(['Write `', example, '` for a value, or `value is ', node.value, '` to test one'])
                self.error(node.token, 'E0300', `'{node.value}' names a type, not a value`, help=help)
                return ''
            if self.records.named_type(node.value):
                self.error(node.token, 'E0300', `'{node.value}' names a type, not a value`)
                return ''
            let candidate = index < 0 ? self.imported_functions.get(node.value) : self.signatures.get(index)
            if candidate is Signature and self.reject_worker_value(candidate, node):
                return ''
            if candidate is Signature and candidate.c_import_name != '':
                self.error(node.token, 'E0337', `C function '{candidate.c_import_name}' can only be called directly`,
                           help='Write a function that calls it in an unsafe: block, and use that function as the value')
                return ''
            if candidate is Signature and candidate.generics.names.len() == 0 and node.value != 'main':
                return self.named_function_value(node, candidate, expected)
            if candidate is Signature and candidate.generics.names.len() > 0:
                self.error(node.token, 'E0372', `Generic function '{node.value}' requires explicit specialization`)
                return ''
            if candidate is None and self.records.builtin_function(node.value):
                let help = ''.join(['Call `', node.value, '(...)`, or give a lambda that calls it'])
                self.error(node.token, 'E0371', `'{node.value}' can only be called: it is not a value`, help=help)
                return ''
            if candidate is None and self.unresolved_name(node.value):
                self.error(node.token, 'E0361', `Undefined variable '{node.value}'`)
                return ''
        if node.kind == 'ChainedComparisonExpression':
            return self.chained_comparison(node)
        if node.kind == 'UnaryExpression':
            let operand = node.children.get(0)
            if node.token.kind == '-' and operand.kind == 'CustomNumericLiteral':
                return self.custom_numeric_type(node, operand, true)
            let hint = self.refinement_storage_hint(expected)
            let real = self.floating_literal_target(hint)
            return self.unary_type(node, self.literal_arithmetic(node) and floating_type(real) ? real : '')
        if node.kind == 'RangeExpression':
            return self.range_type(node)
        if node.kind == 'StringTemplate':
            return self.string_template(node)
        if node.kind == 'JunctionLiteral':
            let payload = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : ''
            return self.junction_literal(node, self.records.junction(payload) ? payload : expected)
        if node.kind in ['ListLiteral', 'ArrayLiteral']:
            return self.sequence_type(node, self.collection_literal_hint(node, expected))
        if node.kind == 'TupleLiteral':
            return self.tuple_type(node, self.collection_literal_hint(node, expected))
        if node.kind == 'MatrixLiteral':
            return self.matrix_literal(node, expected)
        if node.kind == 'MapLiteral' or node.kind == 'SetLiteral':
            return self.hash_collection_type(node, self.collection_literal_hint(node, expected))
        if node.kind == 'IndexExpression':
            let receiver = node.children.get(0)
            let index = node.children.get(1)
            # A single named type argument parses as an index. Resolve the
            # callable before treating a name as a type, to preserve a[i].
            let written = self.bracket_type(index)
            if written is Node:
                let arguments = Node('TypeArguments', '', node.token, [written])
                if receiver.kind == 'Identifier' and receiver.children.len() == 0:
                    let binding = self.lookup(receiver.value)
                    let routine = self.local_functions.get(binding)
                    let reference = Node('Identifier', receiver.value, receiver.token, [arguments])
                    if routine is Signature and routine.generics.names.len() != 0:
                        return self.local_function_reference(reference, binding, routine, origin=node)
                    if binding < 0:
                        let position = self.functions.get(receiver.value, -1)
                        let candidate = position < 0 ? self.imported_functions.get(receiver.value) : self.signatures.get(position)
                        if candidate is Signature and candidate.generics.names.len() != 0 and candidate.native_intrinsic == '':
                            return self.specialized_function_reference(reference, candidate, node, expected=expected)
                if receiver.kind == 'ClassMemberAccess' and receiver.children.len() == 1:
                    let selected = self.module_specialization(receiver, arguments, node, expected)
                    if selected is string:
                        return selected
            let before_receiver = self.errors.len()
            let source = self.expression_type(receiver)
            if source == '' and self.errors.len() > before_receiver:
                let _ = self.expression_type(node.children.get(1))
                return ''
            if self.records.junction(source):
                let before_index = self.errors.len()
                let index = self.expression_type(node.children.get(1))
                if index == '' and self.errors.len() == before_index:
                    return ''
                if index == '' or not integer_type(index):
                    self.error(node.token, 'E0300', 'Junction index must be an integer')
                    return ''
                return source
            if self.records.base(source) in ['tuple', 'list', 'map', 'set', 'array']:
                self.error(node.token, 'E0381', 'Indexing is currently supported only for junctions')
                return ''
            self.skip(node.token)
            return ''
        if node.kind == 'CoalesceExpression':
            return self.coalesce_expression(node, expected)
        if node.kind == 'TryExpression':
            return self.try_expression(node, expected)
        if node.kind == 'AwaitExpression':
            return self.await_task(node)
        if node.kind == 'PerformExpression':
            return self.perform_effect(node)
        if node.kind == 'HandleExpression':
            return self.handle_effect(node, expected)
        if node.kind in ['ResumeExpression', 'AbortExpression']:
            return self.handler_action_type(node)
        if node.kind == 'SafeMemberExpression':
            return self.safe_member_expression(node, expected)
        if node.kind == 'TernaryExpression':
            return self.conditional_value(node, expected)
        if node.kind == 'MatchExpression' or node.kind == 'MatchStatement':
            return self.match_value(node, expected)
        if node.kind == 'TypeTest':
            return self.type_test(node, node.children.get(1))
        if node.kind == 'AssignmentExpression':
            return self.assignment(node)
        self.skip(node.token)
        return ''
