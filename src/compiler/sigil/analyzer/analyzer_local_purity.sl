from analyzer_scalars import minimum_integer_magnitude, refinement_storage
from analyzer_classes import ClassLayout, ClassMethod
from analyzer_collections import mutates_collection
from analyzer_purity import PurityFailure
from analyzer_records import EnumLayout, FROM_JSON, JSON_MODULE, ModuleExports, RecordField, RecordLayout
from analyzer_symbols import Annotation, Binding, Signature
from analyzer_text import text_scalar
from lexer_core import Token
from parser_ast import Node

fn expression_key(kind: string, token: Token, value: string) -> string:
    return `{kind}:{token.line}:{token.column}:{token.end_column}:{value}`

fn impurity_at(node: Node, action: string) -> PurityFailure:
    return PurityFailure { token: node.token, description: action, reason: action, action: action }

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
    owned_parameters: set[string] = {}
    assigned: set[string] = {}
    borrowed_inputs: bool = false
    allowed_effect: string = ''
    contract_mode: bool = false
    type_arguments: map[string, string] = {}
    method_mode: bool = false
    constructor_owner: string = ''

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
        if unit.layouts.protocol_layout(kind) is RecordLayout:
            return false
        let layout = unit.layouts.get(kind)
        if layout is RecordLayout and not kind.contains('$'):
            let types = unit.layouts.bindings(layout, kind)
            for field in layout.fields:
                if not self.structural(unit.layouts.substitute(field.kind, types), unit, seen):
                    return false
            return true
        if family not in ['list', 'set', 'map', 'array', 'tuple', 'tuple...', 'Option', 'Result', 'Union']:
            return false
        let parts = unit.layouts.arguments(kind)
        for offset in 0..(family == 'array' ? 1 : parts.len()):
            if not self.structural(parts.get(offset), unit, seen):
                return false
        return true

    fn imported_value(self, info: Annotation, node: Node, writing: bool) -> Option[PurityFailure]:
        let unit = self.units.get(info.reference_module)
        if unit is ModuleExports:
            let binding = unit.values.get(info.reference_name)
            if binding is Binding:
                return self.storage(binding, node, writing)
        return PurityFailure { token: node.token }

    fn storage(self, binding: Binding, node: Node, writing: bool) -> Option[PurityFailure]:
        if binding.scope != 'module':
            return None
        if writing or binding.mutable:
            let verb = writing ? 'changes' : 'reads'
            return impurity_at(node, `{verb} the module variable '{binding.name}'`)
        let unit = self.units.get(binding.module_name)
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
                let collection_literal = value.kind in ['ListLiteral', 'MapLiteral', 'SetLiteral', 'ArrayLiteral']
                if collection_literal or (info.inferred.starts_with('list[') and self.fresh_list_source(value, module_name, {}, {})):
                    self.fresh_literals.add(`{module_name}:{info.binding_index}`)
        else if node.kind == 'AssignmentExpression':
            let target = node.children.get(0)
            if target.kind == 'Identifier':
                let info = self.info(target, module_name)
                if info is Annotation and info.binding_index >= 0:
                    self.assigned.add(`{module_name}:{info.binding_index}`)
        for child in node.children:
            self.collect_local_storage(child, module_name)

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
        return (self.fresh_literals.contains(name) or self.owned_parameters.contains(name)) and not self.assigned.contains(name)

    pub fn prove(self, signature: Signature, module_name: string, owner: string) -> Option[PurityFailure]:
        if signature.class_callable and owner == '':
            return PurityFailure { token: signature.token }
        self.method_mode := owner != ''
        self.borrowed_inputs := self.method_mode
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: signature.token }
        for kind in signature.parameter_types:
            if not text_scalar(kind) and kind != 'none':
                if not self.structural(kind, unit, {}):
                    return PurityFailure { token: signature.token }
                self.borrowed_inputs := true
        # Discoveries in one branch can supply a new dynamic receiver to an earlier branch.
        # Repeat with the larger set until the call graph has no new allocation sites.
        loop true:
            let count = self.allocated.len()
            self.checked := {}
            let failure = self.routine(signature, module_name, owner)
            if failure is PurityFailure or self.allocated.len() == count:
                return failure

    fn routine(self, signature: Signature, module_name: string, owner: string,
               types: map[string, string] = {}, owned: list[int64] = []) -> Option[PurityFailure]:
        let previous = self.type_arguments
        let caller_storage = self.owned_parameters
        self.type_arguments := types
        self.owned_parameters := {}
        for index in owned:
            let parameter = self.info(signature.parameters.get(index), module_name)
            if parameter is Annotation and parameter.binding_index >= 0:
                self.owned_parameters.add(`{module_name}:{parameter.binding_index}`)
        let result = self.check_routine(signature, module_name, owner, owned)
        self.owned_parameters := caller_storage
        self.type_arguments := previous
        return result

    fn check_routine(self, signature: Signature, module_name: string, owner: string, owned: list[int64]) -> Option[PurityFailure]:
        if signature.native_intrinsic != '':
            let unit = self.units.get(module_name)
            if signature.pure and unit is ModuleExports and self.structural(signature.return_type, unit, {}):
                return None
            return PurityFailure { token: signature.token }
        if (signature.asynchronous or signature.generator_element != '' or signature.blocking or signature.c_import_name != ''):
            return PurityFailure { token: signature.token }
        for requested in signature.effects:
            if requested != self.allowed_effect:
                if self.allowed_effect == '':
                    return PurityFailure { token: signature.token }
                return impurity_at(Node('FunctionDeclaration', signature.name, signature.token, []), 'can perform another effect')
        let key = `{module_name}:{owner}:{signature.name}`
        for index in owned:
            key := `{key}:owned={index}`
        if self.type_arguments.len() != 0:
            let names = self.type_arguments.keys()
            names.sort()
            for name in names:
                let resolved = self.type_arguments.get(name, '')
                key := `{key}:{name}={resolved}`
        if self.checked.contains(key) or not self.active.add(key):
            return None
        if self.borrowed_inputs:
            for statement in signature.body:
                self.collect_local_storage(statement, module_name)
        let previous_constructor = self.constructor_owner
        self.constructor_owner := signature.name == 'new' ? owner : ''
        # Check defaults in the callee's scope too, including calls that omit an argument.
        for param in signature.parameters:
            if param.children.len() > 1:
                let failure = self.node(param.children.get(1), module_name, owner)
                if failure is PurityFailure:
                    let _ = self.active.remove(key)
                    self.constructor_owner := previous_constructor
                    return failure
        let failure = self.sequence(signature.body, module_name, owner)
        self.constructor_owner := previous_constructor
        let _ = self.active.remove(key)
        if failure is None:
            self.checked.add(key)
        return failure

    fn sequence(self, nodes: list[Node], module_name: string, owner: string) -> Option[PurityFailure]:
        for node in nodes:
            let failure = self.node(node, module_name, owner)
            if failure is PurityFailure:
                return failure
        return None

    fn through_call(self, signature: Signature, module_name: string, owner: string, site: Node,
                    types: map[string, string] = {}, owned: list[int64] = []) -> Option[PurityFailure]:
        let failure = self.routine(signature, module_name, owner, types, owned)
        if failure is not PurityFailure:
            return None
        if failure.description == '':
            return failure
        let action = `calls '{signature.name}'`
        let note = `'{signature.name}' {failure.action} at line {failure.token.line}`
        let steps = failure.note == '' ? note : ''.join([note, '; ', failure.note])
        return PurityFailure { token: site.token, description: `{action}, which {failure.reason}`,
                               action: action, reason: failure.reason, note: steps }

    fn constructor(self, layout: ClassLayout, site: Node, module_name: string, kind: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: site.token }
        let previous = self.type_arguments
        self.allocated.add(layout.name)
        for ancestor in layout.order:
            let part = self.classes.get(ancestor)
            if part is not ClassLayout:
                self.type_arguments := previous
                return PurityFailure { token: site.token }
            let projected = unit.layouts.class_as(kind, ancestor)
            let types = unit.layouts.class_bindings(projected)
            self.type_arguments := types
            for field in part.fields.values():
                if field.initialized:
                    let start = field.node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
                    let failure = self.node(field.node.children.get(start), part.module_name, part.name)
                    if failure is PurityFailure:
                        self.type_arguments := previous
                        return failure
            let method = part.methods.get('new')
            if method is ClassMethod:
                let failure = self.through_call(method.signature, part.module_name, part.name, site, types)
                if failure is PurityFailure:
                    self.type_arguments := previous
                    return failure
        self.type_arguments := previous
        return None

    fn dispatch(self, site: Node, info: Annotation, module_name: string) -> Option[PurityFailure]:
        let declared = self.classes.get(info.reference_name)
        let method_name = info.reference_module == '@method-fallback' ? 'get_or' : site.value
        if declared is not ClassLayout:
            return PurityFailure { token: site.token }
        if (self.method_mode or self.contract_mode) and info.reference_module != '@super':
            let method = declared.methods.get(method_name)
            if method is ClassMethod and method.signature.pure:
                # Every override must keep the base's promise of purity.
                return None
            return PurityFailure { token: site.token }
        if info.reference_module == '@super':
            let method = declared.methods.get(site.value)
            if method is ClassMethod:
                return self.through_call(method.signature, declared.module_name, declared.name, site)
            return PurityFailure { token: site.token }
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: site.token }
        let receiver = self.resolved_type(info.variant, module_name)
        let base = unit.layouts.base(receiver)
        if self.classes.get(base) is None:
            return PurityFailure { token: site.token }
        let targets: set[string] = {}
        let rejected: Option[PurityFailure] = None
        for concrete in self.classes.values():
            if not self.allocated.contains(concrete.name) or not concrete.order.contains(base):
                continue
            for name in concrete.order:
                let target = self.classes.get(name)
                if target is not ClassLayout:
                    return PurityFailure { token: site.token }
                let method = target.methods.get(method_name)
                if method is not ClassMethod:
                    continue
                if method.is_static or method.is_abstract or method.derived != '':
                    return PurityFailure { token: site.token }
                if targets.add(target.name):
                    let source = concrete.name == base ? receiver : concrete.self_kind
                    let target_kind = unit.layouts.class_as(source, target.name)
                    let types = unit.layouts.class_bindings(target_kind)
                    let failure = self.through_call(method.signature, target.module_name, target.name, site, types)
                    if failure is PurityFailure and rejected is None:
                        rejected := failure
                break
        # With several possible implementations this proof cannot attribute an effect to one call.
        return rejected is not None and targets.len() > 1 ? PurityFailure { token: site.token } : rejected

    fn owned_arguments(self, invocation: Node, signature: Signature, module_name: string) -> list[int64]:
        let owned: list[int64] = []
        let unit = self.units.get(module_name)
        if not self.borrowed_inputs or unit is not ModuleExports:
            return owned
        let count = self.argument_count(invocation)
        for offset in 0..count:
            let argument = invocation.children.get(offset)
            let position = offset
            if argument.kind == 'NamedArgument':
                position := -1
                for index in 0..signature.parameters.len():
                    if signature.parameters.get(index).value == argument.value:
                        position := index
                        break
                argument := argument.children.get(0)
            let kind = self.kind(argument, module_name)
            if position < 0 or position >= signature.parameters.len() or unit.layouts.base(kind) != 'list':
                continue
            let source = self.info(argument, module_name)
            let from_local = argument.kind == 'Identifier' and source is Annotation and self.local_collection(source.binding_index, module_name)
            if (from_local or argument.kind == 'ListLiteral') and text_scalar(unit.layouts.arguments(kind).get(0)):
                owned.append(position)
        owned.sort()
        return owned

    fn argument_count(self, invocation: Node) -> int64:
        let count = invocation.children.len()
        if count == 0:
            return 0
        let written = invocation.children.get(count - 1)
        return count - (invocation.kind == 'IndexedCall' or written.kind == 'TypeArguments' ? 1 : 0)

    fn function_call(self, site: Node, invocation: Node, signature: Signature, caller: string, target: string) -> Option[PurityFailure]:
        let types: map[string, string] = {}
        if signature.generics.names.len() != 0:
            let source = self.units.get(caller)
            let destination = self.units.get(target)
            if source is not ModuleExports or destination is not ModuleExports:
                return PurityFailure { token: site.token }
            for specialization in source.proof_specializations:
                let at_site = specialization.kind == site.kind and specialization.token == site.token and specialization.value == site.value
                let at_call = (specialization.kind == invocation.kind and specialization.token == invocation.token and
                               specialization.value == invocation.value)
                if not at_site and not at_call:
                    continue
                let bindings = specialization.bindings
                for index in 0..(bindings.len() // 2):
                    let key = bindings.get(2 * index)
                    let kind = self.resolved_type(bindings.get(2 * index + 1), caller)
                    destination.layouts.import_type(kind, source.layouts)
                    types.set(`${key}`, kind)
                break
            if types.len() == 0:
                return PurityFailure { token: site.token }
        return self.through_call(signature, target, '', site, types, owned=self.owned_arguments(invocation, signature, caller))

    fn bound_static(self, site: Node, invocation: Node, info: Annotation, module_name: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: site.token }
        let kind = self.resolved_type(info.variant, module_name)
        let leaf = self.info(invocation, module_name)
        if leaf is Annotation and leaf.reference_name == FROM_JSON:
            let reader = unit.layouts.builtin_json_reader(kind)
            let library = self.units.get(JSON_MODULE)
            if reader != '' and library is ModuleExports:
                let routine = library.proof_functions.get(reader)
                if routine is Signature:
                    let types: map[string, string] = {}
                    if routine.generics.names.len() != 0:
                        let family = unit.layouts.base(kind)
                        let element = family in ['list', 'map', 'Option'] ? unit.layouts.arguments(kind).get(family == 'map' ? 1 : 0) : kind
                        library.layouts.import_type(element, unit.layouts)
                        types.set(`${routine.generics.names.get(0)}`, element)
                    return self.through_call(routine, JSON_MODULE, '', site, types)
        let record_layout = unit.layouts.get(kind)
        if record_layout is RecordLayout:
            let callee = record_layout.static_methods.get(invocation.value)
            if callee is Signature:
                let types = unit.layouts.bindings(record_layout, kind)
                return self.through_call(callee, callee.module_name, '', site, types)
        return PurityFailure { token: site.token }

    fn call(self, site: Node, invocation: Node, module_name: string, owner: string) -> Option[PurityFailure]:
        let count = self.argument_count(invocation)
        for index in 0..count:
            let failure = self.node(invocation.children.get(index), module_name, owner)
            if failure is PurityFailure:
                return failure
        let info = self.info(site, module_name)
        if info is not Annotation:
            return PurityFailure { token: site.token }
        let address = info.reference_module
        if address == '@bound-static':
            return self.bound_static(site, invocation, info, module_name)
        if address == '@new':
            let layout = self.classes.get(info.reference_name)
            if layout is ClassLayout:
                return self.constructor(layout, site, module_name, self.resolved_type(info.inferred, module_name))
            return PurityFailure { token: site.token }
        if address == '@static-receiver':
            let member = self.info(invocation, module_name)
            if member is Annotation and member.reference_module == '@method':
                let layout = self.classes.get(member.reference_name)
                if layout is ClassLayout:
                    let method = layout.methods.get(invocation.value)
                    if method is ClassMethod and method.is_static:
                        return self.through_call(method.signature, layout.module_name, layout.name, site)
            return PurityFailure { token: site.token }
        if address != '' and not address.starts_with('@'):
            if (self.allowed_effect == 'std.language.testing.Draw' and address == 'std.language.testing' and
                info.reference_name in ['list_of', 'one_of', 'frequency']):
                # The predefined combinators only draw and call the generator arguments proved above.
                return None
            let unit = self.units.get(address)
            if unit is ModuleExports:
                let callee = unit.proof_functions.get(info.reference_name)
                if callee is Signature:
                    return self.function_call(site, invocation, callee, module_name, address)
            return PurityFailure { token: site.token }
        if address == '@primitive-static':
            return None
        if address == '@alias-cast':
            return self.cast_arguments(invocation, module_name)
        if address != '' and address != '@builtin-spread' or info.binding_index >= 0:
            return PurityFailure { token: site.token }
        if invocation.value == 'super' and owner != '':
            # The enclosing constructor proves all initializers and constructors in the MRO.
            return None
        let unit = self.units.get(module_name)
        if unit is ModuleExports:
            let callee = unit.proof_functions.get(invocation.value)
            if callee is Signature:
                return self.function_call(site, invocation, callee, module_name, module_name)
        if invocation.value == 'print':
            return impurity_at(invocation, 'prints')
        if invocation.value in ['Ok', 'Err', 'len', 'range', 'abs', 'min', 'max']:
            return None
        return PurityFailure { token: site.token }

    fn collection(self, member: Node, receiver: string, module_name: string) -> bool:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return false
        let family = unit.layouts.base(receiver)
        if family not in ['list', 'array', 'map', 'set']:
            return false
        if member.value in ['len', 'clear', 'keys', 'values']:
            return true
        if family in ['list', 'array'] and member.value in ['get', 'set', 'append', 'insert', 'pop', 'remove']:
            return true
        if member.value in ['set', 'get', 'add', 'remove', 'contains']:
            # Key hashing and equality must not call user-defined methods.
            return self.structural(unit.layouts.arguments(receiver).get(0), unit, {})
        return false

    fn selector(self, node: Node, module_name: string, owner: string, writing: bool,
                receiver: string = '', owned_collection: bool = false) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is ModuleExports and node.kind == 'ClassMemberAccess':
            let layout = unit.layouts.get(receiver)
            if layout is RecordLayout:
                let field = layout.field(node.value)
                if field is RecordField:
                    if node.children.len() == 0:
                        return writing ? PurityFailure { token: node.token } : None
                    let kind = unit.layouts.substitute(field.kind, unit.layouts.bindings(layout, receiver))
                    return self.selector(node.children.get(0), module_name, owner, writing, kind)
        let info = self.info(node, module_name)
        if info is not Annotation:
            return PurityFailure { token: node.token }
        if node.kind == 'CallExpression':
            if writing:
                return PurityFailure { token: node.token }
            let failure = self.sequence(node.children, module_name, owner)
            if failure is PurityFailure:
                return failure
            if info.reference_module in ['@method', '@method-fallback', '@super']:
                return self.dispatch(node, info, module_name)
            if info.reference_module == '@collection':
                if self.borrowed_inputs and not owned_collection and mutates_collection(node.value):
                    return PurityFailure { token: node.token }
                if self.collection(node, self.resolved_type(info.reference_name, module_name), module_name):
                    return None
            if info.reference_module == '@text-member':
                return None
            if (self.contract_mode and info.reference_module == '@matrix-member' and
                node.value in ['rank', 'size', 'dtype', 'shape', 'get', 'to_flat_list', 'convert', 'all', 'any']):
                return None
            return PurityFailure { token: node.token }
        if info.reference_module == '@entry-field' and not writing:
            return node.children.len() == 0 ? None : self.selector(node.children.get(0), module_name, owner, false, info.inferred)
        if node.kind != 'ClassMemberAccess' or node.children.len() > 1 or info.reference_module != '':
            return PurityFailure { token: node.token }
        return node.children.len() == 0 ? None : self.selector(node.children.get(0), module_name, owner, writing, info.inferred)

    fn member(self, node: Node, module_name: string, owner: string, writing: bool = false) -> Option[PurityFailure]:
        let info = self.info(node, module_name)
        if info is not Annotation:
            return PurityFailure { token: node.token }
        if not writing and info.variant != '':
            let unit = self.units.get(module_name)
            if unit is ModuleExports and self.unit_enum(info.inferred, unit):
                return None
        if writing and self.method_mode:
            let owns_self = (owner != '' and owner == self.constructor_owner and node.kind == 'ClassMemberAccess'
                and node.value == 'self' and node.children.len() == 1 and node.children.get(0).children.len() == 0)
            if not owns_self:
                return PurityFailure { token: node.token }
        if node.kind == 'ReceiverMember':
            let receiver = node.children.get(0)
            let failure = self.node(receiver, module_name, owner)
            if failure is PurityFailure:
                return failure
            let source = self.info(receiver, module_name)
            let owned = receiver.kind == 'Identifier' and source is Annotation and self.local_collection(source.binding_index, module_name)
            return self.selector(node.children.get(1), module_name, owner, writing, self.kind(receiver, module_name), owned)
        if info.reference_module != '' and not info.reference_module.starts_with('@') or info.reference_module in ['@new', '@static-receiver', '@primitive-static', '@bound-static']:
            let leaf = node.children.get(0)
            loop leaf.kind == 'ClassMemberAccess' and leaf.children.len() == 1:
                leaf := leaf.children.get(0)
            if leaf.kind in ['CallExpression', 'IndexedCall'] and not writing:
                return self.call(node, leaf, module_name, owner)
            return self.imported_value(info, node, writing)
        if node.value == 'super' and owner != '' and not writing:
            return self.selector(node.children.get(0), module_name, owner, false)
        if info.reference_module.starts_with('@static'):
            return PurityFailure { token: node.token }
        let subject = self.binding(info.binding_index, module_name)
        if subject is not Binding:
            return PurityFailure { token: node.token }
        let failure = self.storage(subject, node, writing)
        return failure is PurityFailure ? failure : self.selector(node.children.get(0), module_name, owner, writing,
            self.resolved_type(subject.type_name, module_name), self.local_collection(info.binding_index, module_name))

    fn identifier(self, node: Node, module_name: string, writing: bool) -> Option[PurityFailure]:
        let info = self.info(node, module_name)
        if info is Annotation:
            let binding = self.binding(info.binding_index, module_name)
            if binding is Binding:
                return self.storage(binding, node, writing)
            if info.reference_module != '' and not info.reference_module.starts_with('@'):
                if self.allowed_effect != '' and not writing and info.inferred.starts_with('fn:'):
                    let unit = self.units.get(info.reference_module)
                    if unit is ModuleExports:
                        let routine = unit.proof_functions.get(info.reference_name)
                        if routine is Signature:
                            return self.through_call(routine, info.reference_module, '', node)
                return self.imported_value(info, node, writing)
        return PurityFailure { token: node.token }

    fn cast_arguments(self, node: Node, module_name: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: node.token }
        for child in node.children:
            if not self.structural(self.kind(child, module_name), unit, {}):
                return PurityFailure { token: node.token }
        return None

    fn comparison(self, node: Node, module_name: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: node.token }
        let token = node.token.kind
        if token in ['IS', 'AND', 'OR']:
            return None
        if token == 'IN' or node.value == 'not in':
            let container = self.kind(node.children.get(1), module_name)
            if container == 'string':
                return None
            let parts = unit.layouts.arguments(container)
            return parts.len() > 0 and self.structural(parts.get(0), unit, {}) ? None : PurityFailure { token: node.token }
        for operand in node.children:
            if not self.structural(self.kind(operand, module_name), unit, {}):
                return PurityFailure { token: node.token }
        return None

    fn for_loop(self, node: Node, module_name: string, owner: string) -> Option[PurityFailure]:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            return PurityFailure { token: node.token }
        let iterable = node.children.get(1)
        let builtin_families = ['range', 'list', 'array', 'map', 'set', 'string']
        if unit.layouts.base(self.kind(iterable, module_name)) in builtin_families:
            return self.sequence(node.children, module_name, owner)
        # A fresh iterator over one of these collections advances only its own cursor.
        if iterable.kind != 'CallExpression' or iterable.value != 'iter' or iterable.children.len() != 1:
            return PurityFailure { token: node.token }
        let info = self.info(iterable, module_name)
        if (info is not Annotation or info.reference_module != '' or info.binding_index >= 0 or
            unit.proof_functions.get('iter') is not None):
            return PurityFailure { token: node.token }
        let source = iterable.children.get(0)
        if unit.layouts.base(self.kind(source, module_name)) not in builtin_families:
            return PurityFailure { token: node.token }
        for index in 1..node.children.len():
            let part = index == 1 ? source : node.children.get(index)
            let failure = self.node(part, module_name, owner)
            if failure is PurityFailure:
                return failure
        return None

    fn node(self, node: Node, module_name: string, owner: string) -> Option[PurityFailure]:
        if node.kind == 'UnaryExpression' and node.token.kind == '-':
            let argument = node.children.get(0)
            if argument.kind == 'IntegerLiteral' and minimum_integer_magnitude(argument.value):
                return None
        if node.kind == 'PerformExpression' and self.allowed_effect != '':
            let operation = self.info(node, module_name)
            if operation is not Annotation or operation.reference_name != self.allowed_effect:
                return impurity_at(node, 'can perform another effect')
            for index in 0..(node.children.len() - 1):
                let failure = self.node(node.children.get(index), module_name, owner)
                if failure is PurityFailure:
                    return failure
            return None
        if node.kind == 'Identifier':
            return self.identifier(node, module_name, false)
        if node.kind in ['ReceiverMember', 'ClassMemberAccess']:
            return self.member(node, module_name, owner)
        if node.kind in ['CallExpression', 'IndexedCall']:
            return self.call(node, node, module_name, owner)
        if node.kind in ['TypeAnnotation', 'TypeArguments', 'SourceEnd', 'ForBindings']:
            return None
        if self.contract_mode and node.kind == 'MatrixLiteral':
            for child in node.children:
                if child.kind != 'MatrixShape':
                    let failure = self.node(child, module_name, owner)
                    if failure is PurityFailure:
                        return failure
            return None
        if node.kind == 'ContractClause' and node.value in ['requires', 'ensures', 'invariant', 'decreases']:
            return self.node(node.children.get(0), module_name, owner)
        if node.kind == 'AssignmentExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
            let target = node.children.get(0)
            if (self.method_mode and owner != self.constructor_owner and target.kind == 'ClassMemberAccess'
                and target.value == 'self' and target.children.len() == 1 and target.children.get(0).children.len() == 0):
                let field = target.children.get(0).value
                return PurityFailure { token: node.token, description: 'changes `self`', code: 'E0391',
                                       note: `The function assigns the field '{field}'` }
            let failure = target.kind == 'Identifier' ? self.identifier(target, module_name, true) :
                self.member(target, module_name, owner, true)
            if failure is PurityFailure or node.children.len() == 1:
                return failure
            return self.node(node.children.get(1), module_name, owner)
        if node.kind == 'VerifiedRefinement':
            return self.node(node.children.get(0), module_name, owner)
        if node.kind == 'ChainedComparisonExpression':
            let unit = self.units.get(module_name)
            if unit is not ModuleExports:
                return PurityFailure { token: node.token }
            let operands = node.children.get(1).children
            for operand in operands:
                if not self.structural(self.kind(operand, module_name), unit, {}):
                    return PurityFailure { token: operand.token }
            return self.sequence(operands, module_name, owner)
        if node.kind in ['BinaryExpression', 'LogicalExpression']:
            let annotation = self.info(node, module_name)
            if annotation is Annotation and annotation.reference_module == '@type-test':
                return self.node(node.children.get(0), module_name, owner)
            if annotation is Annotation and annotation.reference_module == '@class-membership':
                let failure = self.sequence(node.children, module_name, owner)
                if failure is PurityFailure:
                    return failure
                let call = Node('CallExpression', 'contains', node.token, [])
                return self.dispatch(call, annotation, module_name)
            let failure = self.comparison(node, module_name)
            if failure is PurityFailure:
                return failure
        else if node.kind in ['CastExpression', 'UnaryExpression']:
            # Formatting, casts and unary arithmetic can dispatch on the operand's type.
            let failure = self.cast_arguments(node, module_name)
            if failure is PurityFailure:
                return failure
        else if node.kind == 'StringTemplate':
            let unit = self.units.get(module_name)
            if unit is not ModuleExports:
                return PurityFailure { token: node.token }
            for part in node.children:
                if part.kind != 'TemplateText' and not self.structural(self.kind(part, module_name), unit, {}):
                    return PurityFailure { token: part.token }
        else if node.kind == 'ForStatement':
            return self.for_loop(node, module_name, owner)
        else if node.kind == 'SpreadExpression':
            let source = node.children.get(0)
            let unit = self.units.get(module_name)
            if unit is ModuleExports and unit.layouts.base(self.kind(source, module_name)) in ['list', 'array', 'tuple', 'tuple...']:
                return self.node(source, module_name, owner)
            return PurityFailure { token: node.token }
        else if node.kind == 'MapLiteral' or node.kind == 'SetLiteral':
            # An empty collection does not call key equality or hashing.
            if node.children.len() == 0:
                return None
            let unit = self.units.get(module_name)
            if unit is not ModuleExports:
                return PurityFailure { token: node.token }
            let kind = self.kind(node, module_name)
            let key = unit.layouts.arguments(kind).get(0)
            if not self.structural(key, unit, {}):
                return PurityFailure { token: node.token }
        else if node.kind not in [
            'VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement', 'UnaryExpression', 'Parenthesized',
            'TernaryExpression', 'Condition', 'IfStatement', 'ElseIfStatement', 'ElseStatement', 'ConditionalStatement', 'Block',
            'IntegerLiteral', 'FloatLiteral', 'ComplexLiteral', 'CharLiteral', 'ByteLiteral', 'StringLiteral',
            'BooleanLiteral', 'NoneLiteral', 'AssertStatement', 'LoopStatement', 'LoopCondition', 'BreakStatement',
            'ContinueStatement', 'MatchExpression', 'MatchStatement', 'MatchArm', 'ResultPattern', 'IdentifierPattern',
            'WildcardPattern', 'BindingPattern', 'TypePattern', 'BareStructPattern', 'OrPattern', 'TypeTest', 'RecordLiteral',
            'NamedArgument', 'ListLiteral',
            'ArrayLiteral', 'TupleLiteral', 'TemplateText', 'MapEntry', 'RangeExpression', 'TryExpression',
            'CoalesceExpression']:
            return PurityFailure { token: node.token }
        return self.sequence(node.children, module_name, owner)

export fn prove_local_purity(signature: Signature, module_name: string, unit: ModuleExports,
                             imports: map[string, ModuleExports], allowed_effect: string = '', owner: string = '') -> Option[PurityFailure]:
    let proof = LocalPurity(module_name, unit, imports)
    proof.allowed_effect := allowed_effect
    return proof.prove(signature, module_name, owner)

fn contract_write(node: Node) -> Option[PurityFailure]:
    if node.kind == 'AssignmentExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
        return impurity_at(node, 'assigns a value')
    for child in node.children:
        let found = contract_write(child)
        if found is PurityFailure:
            return found
    return None

export fn prove_contract_conditions(conditions: list[Node], module_name: string, unit: ModuleExports,
                                    imports: map[string, ModuleExports]) -> list[Option[PurityFailure]]:
    let proof = LocalPurity(module_name, unit, imports)
    proof.borrowed_inputs := true
    proof.contract_mode := true
    let failures: list[Option[PurityFailure]] = []
    for condition in conditions:
        let written = contract_write(condition)
        failures.append(written is PurityFailure ? written : proof.node(condition, module_name, ''))
    return failures
