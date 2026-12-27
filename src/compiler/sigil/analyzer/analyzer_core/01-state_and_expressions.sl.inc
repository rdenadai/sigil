import std.formats.regex as regex
from std.formats.regex import RegexError
from source_text import decode_source_text
from analyzer_records import WEAK_TYPE, RefinementLayout, record_static_name
from lexer_core import Token, scan
from parser_ast import Node
from parser_core import Parser
from analyzer_classes import ClassDispatch, ClassField, ClassLayout, ClassMethod, StaticInitialization, StaticRoot, StaticTarget, class_modifier, eager_static_value, first_method_precondition, has_method_postcondition, mentions_array_type, merge_class_orders
from analyzer_text import text_method, text_scalar
from analyzer_text_literals import string_escape_problem, byte_literal_value, char_escape_problem, single_string_scalar
from analyzer_collections import SortArguments, collection_argument, collection_get_fallback, priority_queue_ranked, collection_method, collection_only_key, mutates_collection, sort_arguments
from analyzer_comptime_eval import ConstantEvaluator, constant_site
from analyzer_comptime_math import ConstantProblem, ConstantValue, constant_binary, constant_cast, constant_text
from analyzer_blocking import BlockingEdge, BoundUse, CheckedMethodUse, ClassTextUse, FunctionReference, ProtocolPlacement, infer_blocking
from analyzer_effects import EffectOperations, HandlerCoverage, callable_effect_family, callable_effects, single_shot_clause
from analyzer_ffi import c_llvm_type, compiler_c_signature, is_c_callback, is_c_identifier, is_c_pointer, is_c_scalar, reserved_c_name, runtime_c_name
from analyzer_iterators import PIPELINE_ERROR_KIND, first_yield
from analyzer_flow import after_contracts, block_falls_through, leading_contracts, loop_break_names, loop_has_break, loop_never_exits, loop_repeated_names
from analyzer_purity import PurityFailure, prove_pure, purity_site
from analyzer_local_purity import prove_contract_conditions, prove_local_purity
from analyzer_ownership import analyze_owned_body
from analyzer_pipes import replace_pipe_placeholder
from analyzer_matrix import MATRIX_ERROR_KIND, broadcast_shapes, literal_matrix_shape, matrix_context, matrix_conversion, matrix_element, matrix_integer_exact, matrix_is_elementwise, matrix_is_reduction, matrix_method_requirement, matrix_reduction_element
from analyzer_patterns import DestructuredLeaf, PatternBinding, PatternBindings, bare_wildcard, combined_variant_fields, covers_fixed_tuple, covers_match, irrefutable, names_missing_cases, rest_only, unreachable_variant, var_pattern, variant_name
from analyzer_records import CORE_DEFAULT, CORE_EQUATABLE, CORE_HASHABLE, FROM_JSON, JSON_MODULE, JSON_TYPE, TO_JSON, CloneProblem, EnumLayout, ModuleExports, OrderProblem, RecordField, RecordLayout, RecordLayouts, argument_rank, describe_record_type, record_argument_order, signed_integer_literal, type_source
from analyzer_scalars import castable, compatible, finite_decimal, fitting_decimal, fits_int32, fits_integer, floating_type, integer_literal, integer_type, minimum_integer_magnitude, numeric_type, refinement_storage, type_name

from analyzer_standard_math import math_intrinsics
from analyzer_symbols import AnalysisIssue, Annotation, Binding, CallPlacement, CollectionCheck, LargeFloat, SpecializedCall, GenericParameters, LexicalScope, OpenVariant, ProtocolWitness, Signature

const REFINEMENT_ISSUE = '.refinement.Error'
const PROPERTY_DRAW = 'std.language.testing.Draw'
const PRIVATE_DRAW = '.test.Draw'

class ContractProofRequest:
    pub clause: Node
    pub subject: string

    fn new(clause: Node, subject: string):
        self.clause = clause
        self.subject = subject

export class ScalarAnalysis:
    pub bindings: list[Binding] = []
    pub errors: list[AnalysisIssue] = []
    generated_positions: int64 = 0
    pub generated_functions: list[Node] = []
    open_results: list[AnalysisIssue] = []
    open_variants: list[OpenVariant] = []
    pub unsupported: Option[Token] = None
    module_names: map[string, int64] = {}
    local_names: map[string, int64] = {}
    narrowed: map[int64, string] = {}
    pub tests: map[string, int64] = {}
    pub signatures: list[Signature] = []
    pub protocol_witnesses: list[ProtocolWitness] = []
    pub records: RecordLayouts = RecordLayouts()
    pub classes: map[string, ClassLayout] = {}
    pub effect_catalog: map[string, EffectOperations] = {}
    effect_coverage: list[HandlerCoverage] = []
    asserting_pattern: bool = false
    blocking_calls: list[BlockingEdge] = []
    bound_checks: list[BoundUse] = []
    collection_checks: list[CollectionCheck] = []
    checked_methods: list[CheckedMethodUse] = []
    class_text_uses: list[ClassTextUse] = []
    text_evaluations: map[string, string] = {}
    protocol_placements: list[ProtocolPlacement] = []
    function_references: list[FunctionReference] = []
    c_callback_references: list[FunctionReference] = []
    callback_lambda: bool = false
    method_value_reads: map[string, string] = {}
    pub class_order: list[ClassLayout] = []
    current_class: string = ''
    constructor: bool = false
    unsafe_depth: int64 = 0
    finally_depth: int64 = 0
    try_scope_depth: int64 = 0
    before_instance: bool = false
    conditional_value_depth: int64 = 0
    pipe_input: Option[Node] = None
    pipe_input_kind: string = ''
    lambda_depth: int64 = 0
    lambda_effects: list[string] = []
    receiver_aliases: set[int64] = {}
    receiver_values: set[int64] = {}
    current_signature: Option[Signature] = None
    checking_default: bool = false
    assigned_fields: set[string] = {}
    initialized_fields: set[string] = {}
    super_anchor: Option[Token] = None
    pub module_name: string = ''
    pub modules: map[string, ModuleExports] = {}
    pub exports: ModuleExports = ModuleExports()
    pub annotations: list[Annotation] = []
    pub comptime_values: map[string, ConstantValue] = {}
    pub call_placements: list[CallPlacement] = []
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
    scope: string = ''
    expected_return: string = ''
    handler_operation_result: string = ''
    handler_computation_result: string = ''
    empty_generics: GenericParameters = GenericParameters()
    active_generics: GenericParameters = GenericParameters()
    parent_scopes: list[LexicalScope] = []
    loop_depth: int64 = 0
    known_integers: map[int64, int64] = {}
    large_floats: map[string, LargeFloat] = {}
    class_memberships: set[string] = {}
    annotated_classes: map[string, Token] = {}

    fn skip(self, token: Token) -> None:
        if self.unsupported is None:
            self.unsupported := token

    fn error(self, token: Token, code: string, message: string, note: string = '', help: string = '') -> None:
        self.errors.append(AnalysisIssue { token: token, code: code, message: describe_record_type(message), note: note, help: help })

    fn lookup(self, name: string) -> int64:
        if self.scope != '' or self.parent_scopes.len() > 0:
            let local_index = self.local_names.get(name, -1)
            if local_index >= 0:
                return local_index
        let depth = self.parent_scopes.len()
        loop depth > 0:
            depth -= 1
            let outer = self.parent_scopes.get(depth).names.get(name, -1)
            if outer >= 0:
                return outer
        return self.module_names.get(name, -1)

    fn annotate(self, node: Node, inferred: string, reference_module: string = '', reference_name: string = '', binding_index: int64 = -1, variant: string = '', selects_member: bool = false) -> None:
        if node.kind == 'FloatLiteral' and self.large_floats.len() != 0 and floating_type(inferred):
            self.retype_large_float(node, inferred)
        if (self.capture_types or self.capture_purity) and inferred != '':
            self.annotations.append(Annotation { kind: node.kind, token: node.token, value: node.value,
                                                inferred: inferred, reference_module: reference_module, reference_name: reference_name,
                                                binding_index: binding_index, variant: variant, selects_member: selects_member })

    fn expression_type(self, node: Node, expected: string = '') -> string:
        let input = self.pipe_input
        if input is Node and node.token == input.token and node.kind == input.kind and node.value == input.value:
            return self.pipe_input_kind
        let conditional = self.constructor and node.kind in ['CoalesceExpression', 'LogicalExpression', 'TernaryExpression', 'MatchExpression']
        if conditional:
            self.conditional_value_depth += 1
        let inferred = self.infer_expression(node, expected)
        if expected != '' and self.records.refinements.len() != 0:
            inferred := self.refinement_literal(node, expected, inferred)
        if conditional:
            self.conditional_value_depth -= 1
        self.annotate(node, inferred)
        return inferred

    fn infer_expression(self, node: Node, expected: string) -> string:
        if node.kind == 'DerivedDefaultValue':
            let problem = self.derived_default_problem(node.value, {})
            if problem != '':
                self.error(node.token, 'E0410', problem)
                return ''
            return node.value
        if node.kind == 'VerifiedRefinement':
            let actual = self.expression_type(node.children.get(0), refinement_storage(node.value))
            return actual == refinement_storage(node.value) ? node.value : ''
        if node.kind == 'ComptimeExpression':
            return self.comptime_expression(node, self.refinement_storage_hint(expected))
        if node.kind == 'IntegerLiteral':
            let value = integer_literal(node.value)
            if value is None:
                self.skip(node.token)
                return ''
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
                self.skip(node.token)
                return ''
            if finite_decimal(component) or fitting_decimal(component, 'float64'):
                return 'complex'
            self.error(node.token, 'E0300', 'Complex literal component is out of range for float64')
            return ''
        if node.kind == 'StringLiteral':
            let problem = string_escape_problem(node.value)
            if problem != '':
                self.error(node.token, 'E0380', `string literal has an {problem}`)
                return ''
            return 'string'
        if node.kind == 'NoneLiteral':
            return 'none'
        if node.kind == 'Parenthesized' and node.children.len() == 1:
            return self.expression_type(node.children.get(0), expected)
        if node.kind == 'PipeExpression':
            return self.pipe_type(node, expected)
        if node.kind == 'CallExpression':
            return self.call_type(node, expected)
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
            if self.before_instance and node.value in ['self', 'super']:
                self.error(node.token, 'E0361', `Undefined variable '{node.value}'`)
                return ''
            if node.value == 'super' and self.current_class != '':
                return self.super_method(node, expected)
            let receiver = self.lookup(node.value)
            if receiver >= 0 and node.children.len() == 1:
                let declared = self.bindings.get(receiver).type_name
                let kind = self.narrowed.get(receiver, declared)
                let layout = self.classes.get(self.records.base(kind))
                let selected = node.children.get(0)
                let result = (layout is ClassLayout ? self.class_member(node, layout, selected, receiver, receiver_kind=kind, expected=expected) :
                              kind == '' ? '' : self.value_member(node, kind, selected, receiver, expected))
                if kind != declared:
                    self.annotate(node, result, '@narrowed', binding_index=receiver, variant=kind)
                return result
            if receiver < 0 and node.children.len() == 1 and self.active_generics.names.contains(node.value):
                return self.generic_static_member(node, expected)
            let class_name = self.records.class_types.get(node.value, '')
            let layout = self.classes.get(class_name)
            if layout is ClassLayout:
                return self.class_namespace(node, node, layout, expected)
            if receiver < 0 and node.children.len() == 1:
                let refinement = self.records.named_refinement(node.value)
                if refinement is RefinementLayout:
                    return self.refinement_member(node, node.children.get(0), refinement, expected)
                let record_layout = self.records.get(node.value)
                if record_layout is RecordLayout and record_layout.static_methods.get(node.children.get(0).value) is Signature:
                    return self.record_static_call(node, node.children.get(0), record_layout, expected)
            let enumeration = self.enum_access(node, expected)
            if enumeration is not None:
                return enumeration ?? ''
            if node.children.len() == 1 and (self.module_paths.get(node.value) is not None or self.namespace_paths.contains(node.value)):
                return self.module_member(node, expected)
            let primitive = type_name(node.token.kind)
            if primitive != '' and primitive != 'complex' and node.children.len() == 1:
                return self.primitive_static_member(node, primitive, expected)
        if node.kind == 'ReceiverMember':
            let receiver = self.expression_type(node.children.get(0))
            let layout = self.classes.get(self.records.base(receiver))
            if layout is ClassLayout:
                return self.class_member(node, layout, node.children.get(1), -1, receiver_kind=receiver, expected=expected)
            return receiver == '' ? '' : self.value_member(node, receiver, node.children.get(1), -1, expected)
        if node.kind == 'Identifier' and node.children.len() == 1 and node.children.get(0).kind == 'TypeArguments':
            let binding = self.lookup(node.value)
            let routine = self.local_functions.get(binding)
            if routine is Signature:
                return self.local_function_reference(node, binding, routine)
        if node.kind == 'Identifier' and node.children.len() == 0:
            if self.before_instance and node.value == 'self':
                self.error(node.token, 'E0361', `Undefined variable 'self'`)
                return ''
            if self.constructor and node.value == 'self' and self.constructor_missing().len() != 0:
                self.skip(node.token)
            let binding = self.lookup(node.value)
            if binding >= 0:
                let routine = self.local_functions.get(binding)
                if routine is Signature:
                    return self.local_function_reference(node, binding, routine)
                let original = self.bindings.get(binding).type_name
                let inferred = self.narrowed.get(binding, original)
                self.annotate(node, inferred, inferred == original ? '' : '@narrowed', binding_index=binding)
                return inferred
            let imported = self.imported_values.get(node.value)
            if imported is Binding:
                self.annotate(node, imported.type_name, imported.module_name, imported.name)
                return imported.type_name
            let index = self.functions.get(node.value, -1)
            if self.records.named_type(node.value):
                self.error(node.token, 'E0300', `'{node.value}' names a type, not a value`)
                return ''
            let candidate = index < 0 ? self.imported_functions.get(node.value) : self.signatures.get(index)
            if candidate is Signature and candidate.c_import_name != '':
                self.error(node.token, 'E0337', `C function '{candidate.c_import_name}' can only be called directly`,
                           help='Write a function that calls it in an unsafe: block, and use that function as the value')
                return ''
            if candidate is Signature and candidate.generics.names.len() == 0 and node.value != 'main':
                return self.named_function_value(node, candidate)
        if node.kind == 'BinaryExpression' or node.kind == 'LogicalExpression':
            return self.binary_type(node, expected)
        if node.kind == 'ChainedComparisonExpression':
            return self.chained_comparison(node)
        if node.kind == 'UnaryExpression':
            let hint = self.refinement_storage_hint(expected)
            return self.unary_type(node, hint in ['@wide-float', 'float64'] and self.literal_arithmetic(node) ? '@wide-float' : '')
        if node.kind == 'RangeExpression':
            return self.range_type(node)
        if node.kind == 'StringTemplate':
            return self.string_template(node)
        if node.kind == 'JunctionLiteral':
            return self.junction_literal(node, expected)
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
            if receiver.kind == 'Identifier' and receiver.children.len() == 0 and index.kind == 'Identifier' and index.children.len() == 0:
                let binding = self.lookup(receiver.value)
                let routine = self.local_functions.get(binding)
                if routine is Signature and routine.generics.names.len() != 0:
                    let written = Node('TypeAnnotation', index.value, index.token, [])
                    let arguments = Node('TypeArguments', '', node.token, [written])
                    let reference = Node('Identifier', receiver.value, receiver.token, [arguments])
                    return self.local_function_reference(reference, binding, routine, origin=node)
            let source = self.expression_type(receiver)
            if self.records.junction(source):
                let index = self.expression_type(node.children.get(1))
                if index == '':
                    return ''
                if not integer_type(index):
                    self.error(node.token, 'E0300', 'Junction index must be an integer')
                    return ''
                return source
            if self.records.base(source) in ['tuple', 'list', 'map', 'set', 'array']:
                self.error(node.token, 'E0381', 'Indexing is currently supported only for junctions')
                return ''
            self.skip(node.token)
            return ''
        if node.kind == 'CoalesceExpression':
            return self.coalesce_expression(node)
        if node.kind == 'TryExpression':
            return self.try_expression(node, expected)
        if node.kind == 'AwaitExpression':
            return self.await_task(node)
        if node.kind == 'PerformExpression':
            return self.perform_effect(node)
        if node.kind == 'HandleExpression':
            return self.handle_effect(node, expected)
        if node.kind in ['ResumeExpression', 'AbortExpression']:
            let verb = node.kind == 'ResumeExpression' ? 'resume' : 'abort'
            self.error(node.token, 'E0375', `{verb} requires a handler clause`)
            return ''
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

    fn lambda_capture_problem(self, body: Node, parameters: list[Node]) -> string:
        if self.lookup('self') < 0 or self.current_class == '':
            return ''
        let shadowed: set[string] = {}
        for parameter in parameters:
            shadowed.add(parameter.value)
        let pending = [body]
        loop pending.len() > 0:
            let child = pending.pop()
            if child is Node:
                if child.kind in ['Identifier', 'ClassMemberAccess', 'CallExpression'] and not shadowed.contains(child.value):
                    let index = self.lookup(child.value)
                    if child.value in ['self', 'super'] or self.receiver_aliases.contains(index):
                        return 'Lambdas cannot capture self because this creates an uncollectable cycle'
                    if self.receiver_values.contains(index):
                        let kind = self.bindings.get(index).type_name
                        let display = self.records.is_callable_kind(kind) ? 'callable' : self.records.shown(kind)
                        return `Lambdas cannot capture '{child.value}', a '{display}' taken from self: it can hold self, which creates an uncollectable cycle`
                    if self.constructor and index >= 0:
                        let capture = self.bindings.get(index)
                        if (capture.scope != 'module' and self.records.base(capture.type_name) != WEAK_TYPE and
                            self.can_hold_receiver(capture.type_name)):
                            return `Lambdas in a constructor cannot capture '{child.value}' because it can hold self`
                for nested in child.children:
                    pending.append(nested)
        return ''

    fn track_receiver_alias(self, destination: int64, kind: string, initializer: Node) -> None:
        if self.current_class == '':
            return
        let origin = initializer.kind in ['Identifier', 'ClassMemberAccess'] ? self.lookup(initializer.value) : -1
        let receiver = origin >= 0 and (initializer.value == 'self' or self.receiver_aliases.contains(origin))
        let same_receiver = receiver and initializer.kind == 'Identifier'
        let owns_receiver = (receiver or self.receiver_values.contains(origin)) and self.can_hold_receiver(kind)
        let _ = self.receiver_aliases.remove(destination)
        let _ = self.receiver_values.remove(destination)
        if same_receiver:
            self.receiver_aliases.add(destination)
        if owns_receiver:
            self.receiver_values.add(destination)

    fn can_hold_receiver(self, kind: string) -> bool:
        let pending = [kind]
        let seen: set[string] = {}
        loop pending.len() > 0:
            let current = pending.pop() ?? ''
            if seen.contains(current):
                continue
            seen.add(current)
            let base = self.records.base(current)
            if (base in ['Iterator', 'Task'] or current.starts_with('$') or self.records.is_callable_kind(current) or
                self.records.protocol_layout(current) is not None):
                return true
            let layout = self.classes.get(base)
            if layout is ClassLayout:
                for candidate in self.classes.values():
                    if not candidate.order.contains(layout.name):
                        continue
                    if candidate.order.contains(self.current_class) or self.records.class_as(self.self_kind, candidate.name) != '':
                        return true
                    let applied = candidate.name == layout.name ? current : candidate.self_kind
                    for owner_name in candidate.order:
                        let owner = self.classes.get(owner_name)
                        if owner is ClassLayout:
                            for field in owner.fields.values():
                                pending.append(self.projected_field(applied, owner, field))
            let stored = self.records.get(current)
            if stored is RecordLayout:
                let bindings = self.records.bindings(stored, current)
                for field in stored.fields:
                    pending.append(self.records.substitute(field.kind, bindings))
            for part in self.records.arguments(current):
                pending.append(part)
        return false

    fn lambda_type(self, node: Node, expected: string) -> string:
        let parts = node.children
        let params = parts.get(0)
        let returns = parts.get(1).children
        let body = parts.get(2).children
        let effects = parts.get(4)
        if (parts.get(3).children.len() != 0 or params.value != '' or effects.value != '' and effects.children.len() == 0 or
                body.len() != 1 or self.constructor and effects.children.len() != 0):
            self.skip(node.token)
            return ''
        let required = self.declared_effects(effects)
        if required is not list[string]:
            return ''
        let capture_problem = self.lambda_capture_problem(body.get(0), params.children)
        if capture_problem != '':
            self.error(node.token, 'E0381', capture_problem)
            return ''
        let target = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : expected
        let contextual = self.records.is_callable_kind(target) ? self.records.arguments(target) : []
        let types: list[string] = []
        for index in 0..params.children.len():
            let param = params.children.get(index)
            if param.children.len() != 1:
                self.skip(param.token)
                return ''
            let type_node = param.children.get(0)
            let kind = ''
            if type_node.kind == 'Unannotated':
                if index + 1 >= contextual.len():
                    self.error(node.token, 'E0373', `Cannot infer the type of parameter '{param.value}'`)
                    return ''
                kind := contextual.get(index)
                if kind.starts_with('$') and not self.active_generics.names.contains(kind.slice(1, kind.len())):
                    self.skip(node.token)
                    return ''
            else:
                kind := self.annotation(type_node)
                if kind == '':
                    return ''
            types.append(kind)
        let result = returns.len() != 0 ? self.annotation(returns.get(0)) : contextual.len() != 0 ? contextual.get(contextual.len() - 1) : ''
        if returns.len() != 0 and result == '':
            return ''
        if result.starts_with('$') and not self.active_generics.names.contains(result.slice(1, result.len())):
            result := ''
        let enclosing_effects = self.lambda_effects
        let enclosing_handlers = self.effect_coverage
        let enclosing_finally = self.finally_depth
        self.enter_scope()
        self.lambda_depth += 1
        self.lambda_effects := required
        self.effect_coverage := []
        self.finally_depth := 0
        let scope = self.scope
        self.scope := `{scope}.lambda`
        for index in 0..params.children.len():
            let param = params.children.get(index)
            let kind = types.get(index)
            if self.local_names.get(param.value, -1) >= 0:
                self.error(node.token, 'E0360', `Parameter '{param.value}' already declared`)
            self.local_names.set(param.value, self.bindings.len())
            self.bindings.append(Binding { name: param.value, type_name: kind, mutable: true, parameter: true,
                                           scope: self.scope, token: param.token })
        let value = body.get(0)
        let inferred = self.expression_type(value, result)
        self.scope := scope
        self.lambda_depth -= 1
        self.lambda_effects := enclosing_effects
        self.effect_coverage := enclosing_handlers
        self.finally_depth := enclosing_finally
        self.leave_scope()
        if inferred == '':
            return ''
        if result != '' and result != 'none' and not self.can_store(result, inferred, value):
            self.error(value.token, 'E0300', `Cannot return {self.records.shown(inferred)} from lambda returning {self.records.shown(result)}`)
            return ''
        types.append(result == '' ? inferred : result)
        let family = required.len() == 0 ? 'Lambda' : callable_effect_family('Callable', required)
        return self.records.apply_type(family, types)

    fn named_function_value(self, node: Node, candidate: Signature) -> string:
        self.function_references.append(FunctionReference(candidate, node.token))
        let types = candidate.parameter_types.clone()
        types.append(candidate.return_type)
        let family = callable_effect_family(`fn:{candidate.name}`, candidate.effects)
        let kind = self.records.apply_type(family, types)
        self.annotate(node, kind, candidate.module_name, candidate.name)
        return kind

    fn callable_value(self, node: Node, index: int64, kind: string, narrowed: bool) -> string:
        let result = self.check_callable_arguments(node, kind)
        let route = narrowed ? '@narrowed-callable' : ''
        self.annotate(node, result, route, narrowed ? kind : '', binding_index=index)
        return result

    fn check_callable_arguments(self, node: Node, kind: string) -> string:
        for requested in callable_effects(kind):
            if self.finally_depth != 0:
                self.error(node.token, 'E0375', 'finally cannot suspend')
                return ''
            if not self.require_effect(requested, node.token):
                return ''
        let types = self.records.arguments(kind)
        let count = types.len() - 1
        let result = types.get(count)
        if node.children.len() < count:
            self.skip(node.token)
            return ''
        if node.children.len() > count:
            self.error(node.token, 'E0306', `'{node.value}' expects {count} arguments, got {node.children.len()}`)
            return ''
        for position in 0..count:
            let argument = node.children.get(position)
            if argument.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']:
                self.skip(argument.token)
                return ''
            let wanted = types.get(position)
            let actual = self.expression_type(argument, wanted)
            if self.records.base(result) == 'Task' and self.records.junction(actual) and not self.records.junction(wanted) and wanted != 'bool':
                return self.junction_task_error(node.token)
            if actual != '' and not self.can_store(wanted, actual, argument):
                self.error(argument.token, 'E0307', `Argument {position + 1} expects {wanted}, got {actual}`)
        return result

    fn cast_expression(self, node: Node) -> string:
        let target = type_name(node.value)
        if target == '':
            self.skip(node.token)
            return ''
        for operand in node.children:
            let source = self.expression_type(operand, target in ['float64', 'complex'] ? '@wide-float' : '')
            if source == '':
                return ''
            if target == 'string':
                self.remember_text_evaluation(node, source)
            if target == 'string' and source.contains('$'):
                self.defer_text_cast(source)
                continue
            if target == 'complex' and source == 'complex':
                self.error(node.token, 'E0300', 'Cannot use complex as a complex component')
                return ''
            if target == 'string' and source == 'cstring' and not self.records.contains(source):
                continue
            if target == 'string' and self.class_text_operand(operand, source):
                continue
            if target == 'string' and self.composite_text_kind(source):
                let shown = self.records.shown(source, source_types=true)
                if not self.check_composite_text(source, node.token, 'E0300', `Cannot cast {shown} to string`, {}):
                    return ''
                continue
            if not castable(source, target):
                if target == 'string' or target == 'bool':
                    if source != 'complex' and source != 'none' and self.records.base(source) != source:
                        self.skip(node.token)
                        return ''
                self.error(node.token, 'E0300', `Cannot cast {source} to {target}`)
                return ''
        return target

    fn integer_constant(self, node: Node) -> Option[int64]:
        if node.kind == 'ComptimeExpression':
            let known = self.comptime_values.get(constant_site(node))
            return known is ConstantValue and integer_type(known.kind) ? known.number : None
        if node.kind == 'IntegerLiteral':
            return integer_literal(node.value)
        if node.kind == 'Identifier':
            let index = self.lookup(node.value)
            if index < 0:
                return None
            let constant = self.bindings.get(index).integer_value
            return constant is not None ? constant : self.known_integers.get(index)
        if node.kind == 'UnaryExpression' and (node.token.kind == '-' or node.token.kind == '+'):
            let operand = node.children.get(0)
            if node.token.kind == '-' and operand.kind == 'IntegerLiteral' and minimum_integer_magnitude(operand.value):
                return int64.lowest()
            let inner = self.integer_constant(operand)
            if node.token.kind == '-' and inner is int64 and inner == int64.lowest():
                return None
            return node.token.kind == '+' or inner is None ? inner : -(inner ?? 0)
        if node.kind == 'BinaryExpression':
            let lhs = self.integer_constant(node.children.get(0))
            let rhs = self.integer_constant(node.children.get(1))
            let a = lhs ?? 0
            let b = rhs ?? 0
            if lhs is None or rhs is None or not fits_int32(a) or not fits_int32(b):
                return None
            return match node.token.kind:
                '+' => a + b
                '-' => a - b
                '*' => a * b
                '//' => b == 0 ? None : a // b
                '%' => b == 0 ? None : a % b
                _ => None
        return None

    fn fixed_integer(self, node: Node) -> bool:
        if node.kind == 'Identifier':
            let index = self.lookup(node.value)
            return index >= 0 and not self.bindings.get(index).mutable
        for child in node.children:
            if not self.fixed_integer(child):
                return false
        return true

    fn can_store(self, target: string, actual: string, value: Node, placement: Option[Token] = None) -> bool:
        let concrete = actual != 'none' and self.records.base(actual) != 'Option'
        let needed = concrete and self.records.base(target) == 'Option' ? self.records.arguments(target).get(0) : target
        let interface_layout = self.records.protocol_layout(needed)
        if interface_layout is RecordLayout and interface_layout.name == self.records.base(needed):
            if needed != actual:
                self.place_protocol(value, actual, needed, interface_layout, placement ?? value.token)
            return true
        if (self.records.base(needed) == 'PureCallable' and
            (self.records.base(actual).starts_with('fn:') or self.records.base(actual) == 'Lambda') and
            self.records.arguments(needed) == self.records.arguments(actual)):
            # This callable still needs a contextual purity proof before it can occupy this slot.
            self.skip(value.token)
            return true
        if self.records.accepts(target, actual):
            if target != actual and self.records.base(target) == 'tuple...' and self.records.base(actual) in ['tuple', 'tuple...']:
                self.annotate(value, target, '@storage-conversion', actual)
            return true
        if (target == 'int8' and (actual == 'int32' or actual == 'int64') or target == 'int32' and actual == 'int64') and self.fixed_integer(value):
            let number = self.integer_constant(value)
            return number is not None and fits_integer(target, number ?? 0)
        return false

    fn place_protocol(self, node: Node, concrete: string, target: string, interface_layout: RecordLayout, anchor: Token, checked: bool = false) -> None:
        if self.records.protocol_layout(concrete) is not None:
            let failure = self.records.value_conformance(concrete, target, self.active_generics)
            if failure != '':
                self.error(anchor, 'E0305', failure)
            return
        if concrete.contains('$'):
            self.skip(node.token)
            return
        for method in interface_layout.methods.values():
            if (method.is_static or method.signature.pure or method.signature.asynchronous and
                (method.signature.return_type.contains('$Self') or method.signature.parameter_types.contains('$Self'))):
                self.skip(node.token)
                return
        if not checked:
            let failure = self.protocol_value_issue(concrete, target, self.active_generics, anchor)
            if failure is AnalysisIssue:
                let _ = self.annotation_issue(failure)
                return
            self.protocol_placements.append(ProtocolPlacement(concrete, target, self.active_generics, anchor))
        let witness = ProtocolWitness { concrete: concrete, requirement: target }
        if self.protocol_witnesses.contains(witness):
            return
        self.protocol_witnesses.append(witness)
        let bindings = self.records.bindings(interface_layout, target)
        for parent in interface_layout.parents:
            let requirement = self.records.substitute(parent, bindings)
            let layout = self.records.protocol_layout(requirement)
            if layout is RecordLayout:
                self.place_protocol(node, concrete, requirement, layout, anchor, checked=true)

    fn fits_narrow_literal(self, kind: string, node: Node, anchor: Option[Token] = None) -> bool:
        if kind != 'int8' and kind != 'int32':
            return true
        let value = signed_integer_literal(node)
        if value is None or fits_integer(kind, value ?? 0):
            return true
        self.error(anchor ?? node.token, 'E0380', `Value {value ?? 0} out of range for {kind}`)
        return false

    fn unary_type(self, node: Node, expected: string = '') -> string:
        let child = node.children.get(0)
        if node.token.kind == '-' and child.kind == 'IntegerLiteral' and minimum_integer_magnitude(child.value):
            return 'int64'
        if node.token.kind in ['++', '--']:
            let operand = node.children.get(0)
            let target = self.static_target(operand)
            if target is StaticTarget:
                return self.static_assignment(node, operand, target)
            if operand.kind == 'Identifier':
                return self.postfix_scalar(node, operand)
        let kind = refinement_storage(self.expression_type(node.children.get(0), expected))
        if kind == '':
            return ''
        if node.token.kind == '-' and self.records.has_core_method(kind, 'negate', allow_user_effects=true):
            let owner = self.records.root_method(kind, 'negate')
            if owner is ClassLayout:
                let method = owner.methods.get('negate')
                if method is ClassMethod:
                    if not self.require_call_effects(method.signature.effects, node.token):
                        return ''
                    self.track_blocking_call(node, method.signature)
                    let returns = self.member_signature(kind, owner, method).return_type
                    self.annotate(node, returns, '@class-arithmetic', 'negate')
                    return returns
        return self.unary_result(node, kind, 0)

    fn postfix_scalar(self, node: Node, operand: Node) -> string:
        let index = self.lookup(operand.value)
        if index < 0:
            self.skip(operand.token)
            return ''
        if self.captured_local(index):
            self.error(operand.token, 'E0366', `Cannot assign to captured variable '{operand.value}'`)
            return ''
        let binding = self.bindings.get(index)
        let kind = binding.type_name
        if kind.starts_with('.refined.'):
            return self.refinement_assignment_error(kind, node.token)
        if not binding.mutable or kind == 'complex' or not numeric_type(kind):
            self.skip(node.token)
            return ''
        self.annotate(operand, kind, binding_index=index)
        let old = self.known_integers.get(index)
        if old is not None and fits_int32(old ?? 0):
            let result = (old ?? 0) + (node.token.kind == '++' ? int64(1) : int64(-1))
            self.known_integers.set(index, result)
        else:
            let _ = self.known_integers.remove(index)
        return kind

    fn unary_result(self, node: Node, kind: string, depth: int64) -> string:
        if self.records.junction(kind):
            if depth >= 32 or node.token.kind in ['++', '--', '+']:
                self.skip(node.token)
                return ''
            let results: list[string] = []
            for member in self.records.arguments(kind):
                let result = self.unary_result(node, member, depth + 1)
                if result == '':
                    return ''
                results.append(result)
            return self.records.apply_type(self.records.base(kind), results)
        if node.token.kind == 'NOT':
            if kind != 'bool':
                self.error(node.token, 'E0300', `Unary 'not' requires bool`)
                return ''
            return 'bool'
        if node.token.kind == '~':
            if kind == 'byte' or not integer_type(kind):
                self.error(node.token, 'E0300', `Unary '~' requires integer operand`)
                return ''
            return kind
        if node.token.kind == '+' and numeric_type(kind):
            return kind
        if node.token.kind == '-' and kind == 'byte':
            self.error(node.token, 'E0300', `Unary '-' requires signed numeric operand`)
            return ''
        if node.token.kind == '-' and (numeric_type(kind) or self.records.covers(kind, 'Negatable', self.active_generics)):
            return kind
        if node.token.kind == '-' and kind.slice(0, 1) == '$':
            self.error(node.token, 'E0300', `Unary operator requires numeric operand, got {kind}`)
            return ''
        self.skip(node.token)
        return ''

    fn optional_comparison_hint(self, kind: string, operand: Node) -> string:
        let family = self.records.base(kind)
        if (family == 'list' and operand.kind == 'ListLiteral' or family == 'array' and operand.kind == 'ArrayLiteral'):
            let element = self.records.arguments(kind).get(0)
            if numeric_type(element) and element not in ['byte', 'complex']:
                for value in operand.children:
                    if signed_integer_literal(value) is None and not (floating_type(element) and value.kind == 'FloatLiteral'):
                        return ''
                return kind
        if self.records.base(kind) == 'Result' and operand.kind == 'CallExpression' and operand.value in ['Ok', 'Err']:
            return kind
        if self.records.base(kind) != 'Option':
            return ''
        let payload = self.records.arguments(kind).get(0)
        if payload == 'int8' and operand.kind == 'JunctionLiteral':
            return '@call:int8'
        if self.records.base(payload) == 'Result' and operand.kind == 'CallExpression' and operand.value in ['Ok', 'Err']:
            return payload
        return ''

    fn supports_comparing_tasks(self, kind: string, token: Token) -> bool:
        let signature = self.current_signature
        if signature is Signature and kind.contains('$') and not signature.comparison_uses.contains(kind):
            signature.comparison_uses.append(kind)
        if self.records.holds_task(kind):
            self.error(token, 'E0300', 'Task values have no ==')
            return false
        return true

    fn membership_type(self, node: Node, needle: Node, container: Node) -> string:
        let actual = ''
        let hint = ''
        if container.kind == 'ListLiteral' and container.children.len() == 0:
            actual := self.expression_type(needle)
            if actual == '':
                return ''
            hint := self.records.apply_type('list', [actual])
        let held = self.expression_type(container, hint)
        if held == '':
            return ''
        let family = self.records.base(held)
        if family == 'tuple':
            return self.tuple_membership_type(node, needle, container, held)
        let element = held == 'string' ? 'string' : family in ['list', 'set', 'map', 'range', 'array', 'tuple...'] ? self.records.arguments(held).get(0) : ''
        if element == '':
            return self.class_membership_type(node, needle, held)
        if actual == '':
            actual := self.expression_type(needle, element)
        if actual == '':
            return ''
        if family == 'map' or family == 'set':
            if not self.check_key_conversion(element, actual, needle):
                return ''
        if not self.supports_comparing_tasks(actual, node.token) or not self.supports_comparing_tasks(element, node.token):
            return ''
        if not self.require_equality(actual, node.token) or not self.require_equality(element, node.token):
            return ''
        let integer_range = family == 'range' and integer_type(actual)
        if not integer_range and not self.can_store(element, actual, needle):
            if numeric_type(actual) and family in ['list', 'set', 'array'] and actual not in ['byte', 'complex']:
                let shape = family == 'array' ? [actual, self.records.arguments(held).get(1)] : [actual]
                let target = self.records.apply_type(family, shape)
                if self.can_place_numeric_literals(target, held, container):
                    return self.place_numeric_literals(target, held, container) ? 'bool' : ''
            self.error(node.token, 'E0300', `Cannot check membership of {actual} in {held}`)
            return ''
        return 'bool'

    fn tuple_membership_type(self, node: Node, needle: Node, container: Node, held: string) -> string:
        let actual = self.expression_type(needle)
        if actual == '' or not self.supports_comparing_tasks(actual, node.token) or not self.supports_comparing_tasks(held, node.token):
            return ''
        let positions: list[string] = []
        let fields = self.records.arguments(held)
        if container.kind == 'TupleLiteral' and fields.len() != 0:
            let wanted: list[string] = []
            let fits = numeric_type(actual) and actual not in ['byte', 'complex']
            for value in container.children:
                wanted.append(actual)
                if integer_type(actual):
                    let number = signed_integer_literal(value)
                    fits := fits and (number is None or fits_integer(actual, number ?? 0))
            let target = self.records.apply_type('tuple', wanted)
            let contextual = fits and self.can_place_numeric_literals(target, held, container)
            if contextual and not self.place_numeric_literals(target, held, container):
                return ''
            for index in 0..fields.len():
                if contextual or self.records.accepts(fields.get(index), actual):
                    positions.append(index.to_string())
        if positions.len() == 0:
            self.error(node.token, 'E0300', `Cannot check membership of {actual} in {held}`)
            return ''
        self.annotate(node, 'bool', '@tuple-membership', ','.join(positions))
        return 'bool'
