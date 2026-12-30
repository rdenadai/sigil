from purity_cells import AliasRoot
from purity_facts import Fact, Cause, before, not_effect
from purity_frames import Frame, Frames, LocalCall
from analyzer_scalars import minimum_integer_magnitude, refinement_storage
from analyzer_classes import ClassField, ClassLayout, ClassMethod
from analyzer_collections import collection_argument, map_needle_index, mutates_collection
from analyzer_effects import EffectOperations
from analyzer_purity import PurityFailure
from analyzer_records import CORE_COMPARABLE, CORE_EQUATABLE, CORE_HASHABLE, CORE_STRINGABLE, EnumLayout, FROM_JSON, JSON_MODULE, ModuleExports, RecordField, RecordLayout, RefinementLayout
from analyzer_symbols import MethodCallback, Annotation, Binding, GenericParameters, PureMethodUse, Signature
from analyzer_text import text_scalar
from lexer_core import Token
from parser_ast import Node

fn expression_key(kind: string, token: Token, value: string) -> string:
    return `{kind}:{token.line}:{token.column}:{token.end_column}:{value}`

fn impurity_at(node: Node, action: string) -> PurityFailure:
    return PurityFailure { token: node.token, description: action, reason: action, action: action }

record BorrowedParameter:
    token: Token
    name: string

export class PendingRead:
    pub signature: Signature
    pub owner: string
    pub previous: PurityFailure
    pub callback: Option[Token] = None
    pub callback_name: string = ''
    pub result: Option[PurityFailure] = None

    fn new(signature: Signature, owner: string, previous: PurityFailure):
        self.signature = signature
        self.owner = owner
        self.previous = previous
        self.result := previous

class ValueCall:
    pub frame: int64
    pub value: int64
    pub arguments: list[int64]
    pub site: Cause
    pub name: string
    pub result: int64 = -1
    pub promised: bool = false
    pub late: bool = false
    pub seen: set[string] = {}

    fn new(frame: int64, value: int64, arguments: list[int64], site: Cause, name: string):
        self.frame = frame
        self.value = value
        self.arguments = arguments
        self.site = site
        self.name = name

# A function of scalar values starts without mutable state from its caller. For structural
# inputs, only an unassigned local collection literal guarantees fresh storage. Its items can
# still alias inputs, so writes through projections of the collection are not proved here.
class LocalPurity:
    units: map[string, ModuleExports] = {}
    classes: map[string, ClassLayout] = {}
    annotations: map[string, map[string, Annotation]] = {}
    active: set[string] = {}
    checked: set[string] = {}
    allocated: set[string] = {}
    fresh_literals: set[string] = {}
    collection_aliases: map[string, string] = {}
    input_names: map[string, string] = {}
    owned_parameters: set[string] = {}
    assigned: set[string] = {}
    borrowed_inputs: bool = false
    borrowed_classes: bool = false
    allowed_effect: string = ''
    contract_mode: bool = false
    contract_routine: Option[Signature] = None
    contract_clause: string = ''
    active_defaults: set[string] = {}
    type_arguments: map[string, string] = {}
    frame_arguments: map[int64, list[string]] = {}
    method_mode: bool = false
    checking_pure_body: bool = false
    owns_receiver: bool = false
    local_callbacks: set[string] = {}
    fresh_instances: map[string, string] = {}
    variant_parts: map[string, tuple[string, string]] = {}
    constructor_owner: string = ''
    flow: Frames = Frames()
    value_calls: list[ValueCall] = []
    parameters: map[string, list[string]] = {}
    local_headers: map[string, Signature] = {}
    constructor_owners: map[int64, string] = {}
    flow_failed: bool = false
    checking_override: bool = false
    sequence_id: int64 = 0
    sites: map[string, Token] = {}
    contexts: map[string, int64] = {}
    names: map[int64, string] = {}
    collecting_writers: bool = false
    writers: map[string, Cause] = {}
    default_values: map[int64, map[string, int64]] = {}
    constants: set[string] = {}
    derived_calls: set[string] = {}
    caught: list[int64] = []
    handled: list[set[string]] = []
    handles: list[int64] = []
    literal_site: Option[Node] = None

    fn new(home: string, entry: ModuleExports, imports: map[string, ModuleExports]):
        self.units.set(home, entry)
        for name, unit in imports:
            self.units.set(name, unit)
        for unit in self.units.values():
            for name, layout in unit.class_catalog:
                self.classes.set(name, layout)

    fn index(self, unit: ModuleExports, module_name: string) -> map[string, Annotation]:
        let known = self.annotations.get(module_name)
        if known is map[string, Annotation]:
            return known
        let indexed: map[string, Annotation] = {}
        for annotation in unit.proof_annotations:
            let key = expression_key(annotation.kind, annotation.token, annotation.value)
            if annotation.reference_module != '' or annotation.binding_index >= 0 or indexed.get(key) is None:
                indexed.set(key, annotation)
        self.annotations.set(module_name, indexed)
        return indexed

    fn info(self, node: Node, module_name: string) -> Option[Annotation]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return None
        return self.index(unit, module_name).get(expression_key(node.kind, node.token, node.value))

    fn resolved_type(self, kind: string, module_name: string) -> string:
        let unit = self.units.get(module_name)
        return unit is ModuleExports and self.type_arguments.len() != 0 ? unit.layouts.substitute(kind, self.type_arguments) : kind

    fn kind(self, node: Node, module_name: string) -> string:
        let info = self.info(node, module_name)
        return info is Annotation ? self.resolved_type(info.inferred, module_name) : ''

    fn unit_enum(self, kind: string, unit: ModuleExports) -> bool:
        let enumeration = unit.layouts.enum_type(kind)
        if enumeration is not EnumLayout:
            return false
        for record_name in enumeration.records.values():
            let layout = unit.layouts.get(record_name)
            if layout is not RecordLayout or layout.fields.len() != 0:
                return false
        return true

    fn structural(self, kind: string, unit: ModuleExports, seen: set[string]) -> bool:
        if kind == 'none' or text_scalar(refinement_storage(kind)):
            return true
        if not seen.add(kind):
            return true
        let family = unit.layouts.base(kind)
        if self.contract_mode and family == 'Matrix' or self.unit_enum(kind, unit):
            return true
        let enumeration = unit.layouts.enum_type(kind)
        if enumeration is EnumLayout:
            return self.structural_enum(enumeration, kind, unit, seen)
        if unit.layouts.protocol_layout(kind) is RecordLayout:
            return false
        let layout = unit.layouts.get(kind)
        if layout is RecordLayout and not kind.contains('$'):
            let types = unit.layouts.bindings(layout, kind)
            for field in layout.fields:
                if not self.structural(unit.layouts.substitute(field.kind, types), unit, seen):
                    return false
            return true
        if family not in ['list', 'set', 'map', 'array', 'tuple', 'tuple...', 'Option', 'Result', 'Union', 'any', 'all']:
            return false
        let parts = unit.layouts.arguments(kind)
        for offset in 0..(family == 'array' ? 1 : parts.len()):
            if not self.structural(parts.get(offset), unit, seen):
                return false
        return true

    fn structural_enum(self, enumeration: EnumLayout, subject: string, unit: ModuleExports, seen: set[string]) -> bool:
        for variant in enumeration.variants:
            let arguments = unit.layouts.variant_arguments(enumeration, variant, subject)
            if arguments is None and subject.contains('$'):
                let result = enumeration.variant_results.get(variant, '')
                arguments := unit.layouts.variant_arguments(enumeration, variant, result)
            if arguments is None:
                continue
            let layout = unit.layouts.get(enumeration.records.get(variant, ''))
            if layout is not RecordLayout:
                return false
            let held = unit.layouts.apply_type(layout.name, arguments ?? [])
            let bindings = unit.layouts.bindings(layout, held)
            for field in layout.fields:
                if not self.structural(unit.layouts.substitute(field.kind, bindings), unit, seen):
                    return false
        return true

    fn imported_value(self, info: Annotation, node: Node, writing: bool) -> Option[PurityFailure]:
        let unit = self.units.get(info.reference_module)
        if unit is ModuleExports:
            let binding = unit.values.get(info.reference_name)
            if binding is Binding:
                return self.storage(binding, node, writing)
        return PurityFailure { token: node.token }

    fn module_change(self, nodes: list[Node], module_name: string, root: int64, aliases: set[int64]) -> int64:
        for node in nodes:
            if node.kind in ['VariableDeclaration', 'ConstantDeclaration'] and node.children.len() > 0:
                let source = node.children.get(node.children.len() - 1)
                if source.kind == 'Identifier':
                    let value = self.info(source, module_name)
                    let local_slot = self.info(node, module_name)
                    if (value is Annotation and local_slot is Annotation and local_slot.binding_index >= 0 and
                        (value.binding_index == root or aliases.contains(value.binding_index))):
                        aliases.add(local_slot.binding_index)
            else if node.kind == 'AssignmentExpression':
                let target = self.info(node.children.get(0), module_name)
                if target is Annotation:
                    if target.binding_index == root:
                        return node.token.line
                    let _ = aliases.remove(target.binding_index)
            else if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
                let selected = node.children.get(0)
                if selected.kind == 'CallExpression' and mutates_collection(selected.value):
                    let target = self.info(node, module_name)
                    if target is Annotation and (target.binding_index == root or aliases.contains(target.binding_index)):
                        return selected.token.line
            let nested = self.module_change(node.children, module_name, root, aliases)
            if nested != 0:
                return nested
        return 0

    fn module_change_note(self, unit: ModuleExports, binding: Binding) -> string:
        let root: int64 = -1
        for index in 0..unit.proof_bindings.len():
            let value = unit.proof_bindings.get(index)
            if value.scope == 'module' and value.name == binding.name:
                root := index
                break
        if root >= 0:
            for routine in unit.proof_functions.values():
                let line = self.module_change(routine.body, binding.module_name, root, {})
                if line > 0:
                    return `It changes at line {line}`
        return ''

    fn storage(self, binding: Binding, node: Node, writing: bool) -> Option[PurityFailure]:
        if binding.scope != 'module':
            return None
        let unit = self.units.get(binding.module_name)
        if writing:
            return impurity_at(node, `assigns the module variable '{binding.name}'`)
        if (unit is ModuleExports and unit.stable_list_lengths.contains(binding.name) and
            node.kind == 'ClassMemberAccess' and node.children.len() == 1 and
            node.children.get(0).kind == 'CallExpression' and node.children.get(0).value == 'len'):
            return None
        if binding.mutable or (unit is ModuleExports and unit.layouts.base(binding.type_name) == 'list' and
                               not unit.private_readonly_lists.contains(binding.name)):
            let action = `reads the module variable '{binding.name}'`
            let reason = `{action}, which can change`
            let note = unit is ModuleExports ? self.module_change_note(unit, binding) : ''
            if not binding.mutable and note == '':
                return PurityFailure { token: node.token }
            return PurityFailure { token: node.token, code: 'E0392', description: reason, action: action, reason: reason,
                                   note: note, copied: not binding.mutable }
        if text_scalar(refinement_storage(binding.type_name)) or unit is ModuleExports and unit.private_readonly_lists.contains(binding.name):
            return None
        return PurityFailure { token: node.token }

    fn binding(self, binding_index: int64, module_name: string) -> Option[Binding]:
        let unit = self.units.get(module_name)
        if unit is ModuleExports and binding_index >= 0:
            return unit.proof_bindings.get(binding_index)
        return None

    fn collect_local_storage(self, node: Node, module_name: string) -> None:
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration'] and node.children.len() != 0:
            let first = node.children.get(0)
            let info = self.info(node, module_name)
            let initializer: int64 = first.kind == 'TypeAnnotation' ? 1 : 0
            if info is Annotation and info.binding_index >= 0 and initializer < node.children.len():
                let value = node.children.get(initializer)
                let name = `{module_name}:{info.binding_index}`
                let collection_literal = value.kind in ['ListLiteral', 'MapLiteral', 'SetLiteral', 'ArrayLiteral']
                let instance = (value.kind == 'CallExpression' and self.classes.get(info.inferred) is ClassLayout and
                                self.fresh_instance(value, module_name, info.inferred, {}))
                if instance:
                    self.fresh_instances.set(name, info.inferred)
                if instance or collection_literal or (info.inferred.starts_with('list[') and self.fresh_list_source(value, module_name, {}, {})):
                    self.fresh_literals.add(name)
                else if value.kind == 'Identifier':
                    let original = self.info(value, module_name)
                    if original is Annotation and original.binding_index >= 0:
                        let source = `{module_name}:{original.binding_index}`
                        self.collection_aliases.set(name, source)
                        let initial = self.binding(original.binding_index, module_name)
                        if initial is Binding:
                            let parameter = initial.parameter ? initial.name : self.input_names.get(source, '')
                            if parameter != '':
                                self.input_names.set(name, parameter)
        else if node.kind == 'DestructuringAssignment':
            # An assigned local can now alias a borrowed collection.
            let pending = [node.children.get(1)]
            loop pending.len() != 0:
                let target = pending.pop()
                if target is Node:
                    let info = self.info(target, module_name)
                    if info is Annotation and info.binding_index >= 0:
                        self.assigned.add(`{module_name}:{info.binding_index}`)
                    for child in target.children:
                        pending.append(child)
        else if node.kind == 'AssignmentExpression':
            let target = node.children.get(0)
            if target.kind == 'Identifier':
                let info = self.info(target, module_name)
                if info is Annotation and info.binding_index >= 0:
                    self.assigned.add(`{module_name}:{info.binding_index}`)
        for child in node.children:
            self.collect_local_storage(child, module_name)

    # A factory is fresh only when every path constructs the returned
    # object and the remaining statements initialize its own fields.
    fn fresh_instance(self, node: Node, module_name: string, kind: string, seen: set[string]) -> bool:
        let info = self.info(node, module_name)
        if node.kind != 'CallExpression' or info is not Annotation or info.inferred != kind:
            return false
        if info.reference_module == '@new':
            return true
        if info.binding_index >= 0 or info.reference_module != module_name:
            return false
        let unit = self.units.get(module_name)
        if unit is not ModuleExports or not seen.add(info.reference_name):
            return false
        let factory = unit.proof_functions.get(info.reference_name)
        if factory is not Signature or factory.body.len() < 2:
            return false
        let temporary = factory.body.get(0)
        let last = factory.body.get(factory.body.len() - 1)
        if (temporary.kind != 'VariableDeclaration' or temporary.children.len() == 0 or last.kind != 'ReturnStatement' or
            last.children.len() != 1 or last.children.get(0).kind != 'Identifier' or last.children.get(0).value != temporary.value):
            return false
        for index in 1..factory.body.len() - 1:
            let statement = factory.body.get(index)
            if statement.kind != 'AssignmentExpression':
                return false
            let target = statement.children.get(0)
            if target.kind != 'ClassMemberAccess' or target.value != temporary.value:
                return false
        return self.fresh_instance(temporary.children.get(temporary.children.len() - 1), module_name, kind, seen)

    fn pattern_storage(self, token: Token, name: string) -> string:
        return `{token.line}:{token.column}:{name}`

    fn fresh_list_source(self, node: Node, module_name: string, patterns: set[string], visited: set[string]) -> bool:
        if node.kind == 'ListLiteral':
            return true
        let info = self.info(node, module_name)
        if node.kind == 'Identifier':
            if info is Annotation:
                let binding = self.binding(info.binding_index, module_name)
                if binding is Binding and binding.pattern_name:
                    return patterns.contains(self.pattern_storage(binding.token, binding.name))
            return false
        if node.kind == 'Parenthesized':
            return self.fresh_list_source(node.children.get(0), module_name, patterns, visited)
        if node.kind == 'MatchExpression':
            let fresh = self.fresh_list_source(node.children.get(0), module_name, patterns, visited)
            for index in 1..node.children.len():
                let arm = node.children.get(index)
                let pattern = arm.children.get(0)
                let available = patterns
                if fresh and pattern.kind == 'ResultPattern' and pattern.value == 'Ok':
                    let payload = pattern.children.get(0)
                    if payload.kind == 'IdentifierPattern':
                        available := patterns.clone()
                        available.add(self.pattern_storage(payload.token, payload.value))
                if not self.fresh_list_source(arm.children.get(arm.children.len() - 1), module_name, available, visited):
                    return false
            return true
        if node.kind == 'CallExpression' and node.value in ['Ok', 'Err'] and node.children.len() == 1:
            return node.value == 'Err' or self.fresh_list_source(node.children.get(0), module_name, patterns, visited)
        if info is not Annotation or node.kind not in ['CallExpression', 'ClassMemberAccess']:
            return false
        let address = info.reference_module == '' ? module_name : info.reference_module
        let name = info.reference_module == '' ? node.value : info.reference_name
        let unit = self.units.get(address)
        if info.binding_index >= 0 or unit is not ModuleExports:
            return false
        let signature = unit.proof_functions.get(name)
        if signature is not Signature:
            return false
        if signature.native_intrinsic in ['sigil_string_encode_utf8', 'sigil_encoding_from_hex', 'sigil_encoding_from_base64']:
            return true
        if signature.body.len() != 1:
            return false
        let body = signature.body.get(0)
        let key = `{address}:{name}`
        if body.kind != 'ReturnStatement' or body.children.len() != 1 or not visited.add(key):
            return false
        let result = self.fresh_list_source(body.children.get(0), address, {}, visited)
        let _ = visited.remove(key)
        return result

    fn local_collection(self, index: int64, module_name: string) -> bool:
        let name = `{module_name}:{index}`
        loop not self.assigned.contains(name):
            if self.fresh_literals.contains(name) or self.owned_parameters.contains(name):
                return true
            let original = self.collection_aliases.get(name)
            if original is not string:
                return false
            name := original
        return false

    pub fn prove(self, signature: Signature, module_name: string, owner: string, supplied: int64 = 0) -> Option[PurityFailure]:
        if signature.class_callable and owner == '':
            return PurityFailure { token: signature.token }
        self.method_mode := owner != ''
        self.borrowed_inputs := self.method_mode
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: signature.token }
        for kind in signature.parameter_types:
            if not text_scalar(kind) and kind != 'none':
                let pure_callable = unit.layouts.base(kind) == 'PureCallable'
                let interface_layout = unit.layouts.protocol_layout(kind)
                let method_only = interface_layout is RecordLayout and interface_layout.fields.len() == 0
                let reference = self.classes.get(unit.layouts.base(kind)) is ClassLayout
                let opaque = kind.starts_with('$')
                if not reference and not opaque and not pure_callable and not method_only and not self.structural(kind, unit, {}):
                    return PurityFailure { token: signature.token }
                self.borrowed_inputs := true
                self.borrowed_classes := self.borrowed_classes or reference or opaque
        # Discoveries in one branch can supply a new dynamic receiver to an earlier branch.
        # Repeat with the larger set until the call graph has no new allocation sites.
        loop true:
            let count = self.allocated.len()
            self.checked := {}
            let failure = self.routine(signature, module_name, owner, supplied=supplied)
            if failure is PurityFailure or self.allocated.len() == count:
                return failure
