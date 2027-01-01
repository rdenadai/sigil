    fn is_order_requirement(self, layout: RecordLayout) -> bool:
        let method = layout.methods.get('compare')
        return (method is ClassMethod and not method.is_static and method.signature.parameter_types == ['$Self'] and
                method.signature.return_type == 'int32')

    pub fn has_primitive_static(self, kind: string) -> bool:
        return kind in ['bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']

    pub fn builtin_json_reader(self, kind: string) -> string:
        if kind == JSON_TYPE:
            return 'json_from_json'
        if kind in ['none', 'bool', 'byte', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']:
            return `{kind}_from_json`
        let shape = self.base(kind)
        if shape in ['list', 'Option'] or shape == 'map' and self.arguments(kind).get(0) == 'string':
            let family = shape == 'Option' ? 'option' : shape
            return `{family}_from_json`
        return self.fieldless_enum(kind) is EnumLayout ? 'enum_from_json' : ''

    pub fn fieldless_enum(self, kind: string) -> Option[EnumLayout]:
        let enumeration = self.enum_type(kind)
        if enumeration is not EnumLayout or enumeration.generics.names.len() != self.arguments(kind).len():
            return None
        for name in enumeration.variants:
            if not self.variant_viable(enumeration, name, kind):
                continue
            let member = self.get(enumeration.records.get(name, ''))
            if member is not RecordLayout or member.fields.len() != 0:
                return None
        return enumeration

    # Keep the source parameter together with the protocol and the slot.
    # Two parameters with the same bound can choose different witnesses.
    pub fn associated_member_type(self, receiver: string, bound: string, slot: string) -> string:
        let layout = self.protocol_layout(bound)
        let witness = self.class_layouts.get(self.base(receiver))
        if layout is RecordLayout and witness is ClassLayout:
            let fixed = self.bindings(layout, bound)
            for name in layout.associated_types:
                if fixed.get(`${name}`, '') == '.associated':
                    let _ = fixed.remove(`${name}`)
            let inferred: map[string, string] = {}
            self.infer_class_members(layout, witness, receiver, fixed, {}, inferred)
            let actual = inferred.get(`${slot}`)
            if actual is string:
                return actual
        return self.apply_type('$projection', [receiver, bound, slot])

    fn associated_conformance(self, actual: string, required: string, layout: RecordLayout,
                              active: GenericParameters, visited: set[string]) -> string:
        let substitutions = self.bindings(layout, required)
        let omitted: list[string] = []
        for name in layout.associated_types:
            if substitutions.get(`${name}`, '') == '.associated':
                omitted.append(name)
                let _ = substitutions.remove(`${name}`)
        let concrete = self.class_layouts.get(self.base(actual))
        let inferred: map[string, string] = {}
        # Only a class with no explicit associated bindings can infer them.
        if concrete is ClassLayout and omitted.len() == layout.associated_types.len():
            self.infer_class_members(layout, concrete, actual, substitutions, {}, inferred)
        for name in omitted:
            let kind = inferred.get(`${name}`)
            if kind is not string:
                return `Protocol '{layout.source_name}' requires explicit associated type binding '{name}'`
            substitutions.set(`${name}`, kind)
        let arguments: list[string] = []
        for name in layout.generics.names:
            arguments.append(substitutions.get(`${name}`, ''))
        # Recheck every requirement with the same substitution, so that
        # two implementations disagreeing on the same associated type fail.
        return self.conformance(actual, self.apply_type(layout.name, arguments), active, visited)

    # A default class representation needs no text from its type arguments.
    # Structural representations, however, render every stored element.
    fn stringable_value(self, kind: string, active: GenericParameters, seen: set[string]) -> bool:
        if kind.starts_with('$'):
            return self.covers(kind, 'Stringable', active) or self.covers(kind, CORE_STRINGABLE, active)
        if not seen.add(kind):
            return true
        if self.is_callable_kind(kind) or self.base(kind) in ['Task', 'Iterator', 'range']:
            return false
        let owner = self.root_method(kind, 'to_string')
        if owner is ClassLayout:
            let method = owner.methods.get('to_string')
            if method is not ClassMethod:
                return false
            let signature = method.signature
            return (not method.is_static and signature.parameter_types.len() == 0 and
                    signature.return_type == 'string' and not signature.asynchronous and not signature.blocking and
                    signature.effects.len() == 0 and signature.generics.names.len() == 0)
        if self.class_layouts.get(self.base(kind)) is ClassLayout:
            return true
        let enumeration = self.enum_type(kind)
        if enumeration is EnumLayout:
            for name in enumeration.variants:
                let applied = self.variant_storage(enumeration, name, kind)
                if applied == '':
                    continue
                let permitted = seen
                let result = enumeration.variant_results.get(name)
                if result is string and kind.contains('$') and self.variant_arguments(enumeration, name, kind) is None:
                    # A bound on Expr[T] with T = list[U] proves that list[U]
                    # has text in this arm. It says nothing about a class's U.
                    permitted := {}
                    for proof in seen:
                        let _ = permitted.add(proof)
                    let declared = self.arguments(kind)
                    let actual = self.arguments(result)
                    for index in 0..min(declared.len(), actual.len()):
                        let parameter = declared.get(index)
                        if self.covers(parameter, 'Stringable', active) or self.covers(parameter, CORE_STRINGABLE, active):
                            let _ = permitted.add(actual.get(index))
                if not self.stringable_value(applied, active, permitted):
                    return false
            return true
        let layout = self.get(kind)
        if layout is RecordLayout:
            let bindings = self.bindings(layout, kind)
            for field in layout.fields:
                if not self.stringable_value(self.substitute(field.kind, bindings), active, seen):
                    return false
            return true
        for part in self.arguments(kind):
            if not self.stringable_value(part, active, seen):
                return false
        return true

    fn builtin_sized(self, kind: string) -> bool:
        return refinement_storage(kind) == 'string' or self.base(kind) in ['list', 'set', 'map', 'array', 'tuple', 'tuple...', 'range', 'Matrix']

    # Structural protocols may combine methods supplied by the compiler.
    # A built-in that meets a bound still cannot be boxed as a protocol value.
    pub fn provides_instance_requirements(self, kind: string, layout: RecordLayout, active: GenericParameters) -> bool:
        if layout.methods.len() == 0:
            return false
        for method in layout.methods.values():
            let signature = method.signature
            if self.is_equality_requirement(method):
                if not self.equatable_value(kind) or signature.name == 'hash' and not self.hashable(kind, active, 0):
                    return false
                continue
            if signature.asynchronous or signature.generics.names.len() != 0:
                return false
            if method.is_static:
                if (self.has_primitive_static(kind) and signature.name == 'parse' and
                    signature.parameter_types == ['string'] and signature.parameters.get(0).value == 'text' and
                    signature.return_type == 'Result[$Self, string]'):
                    continue
                if ((self.has_primitive_static(kind) or kind == 'complex') and signature.name == 'default' and
                    signature.parameter_types.len() == 0 and signature.return_type == '$Self'):
                    continue
                if (self.has_primitive_static(kind) and kind not in ['bool', 'string'] and
                    signature.name in ['lowest', 'highest'] and signature.parameter_types.len() == 0 and signature.return_type == '$Self'):
                    continue
                return false
            if signature.parameter_types == ['$Self'] and signature.parameters.get(0).value == 'other':
                if signature.name == 'compare' and signature.return_type == 'int32' and self.orderable(kind, active):
                    continue
                if signature.return_type == '$Self' and numeric_type(kind):
                    if signature.name in ['add', 'subtract', 'multiply'] or signature.name == 'divide' and (floating_type(kind) or kind == 'complex'):
                        continue
            if signature.parameter_types.len() != 0:
                return false
            if signature.name == 'negate' and signature.return_type == '$Self' and numeric_type(kind) and kind != 'byte':
                continue
            if signature.name == 'to_string' and signature.return_type == 'string' and self.stringable_value(kind, active, {}):
                continue
            if signature.name == 'len' and signature.return_type == 'int64' and self.builtin_sized(kind):
                continue
            return false
        return true

    fn conformance(self, actual: string, required: string, active: GenericParameters, visited: set[string] = {},
                   notes: list[string] = []) -> string:
        if visited.contains(required):
            return ''
        visited.add(required)
        let protocol_name = self.base(required)
        if actual.slice(0, 1) == '$':
            if required == CORE_STRINGABLE and self.covers(actual, 'Stringable', active):
                return ''
            return self.covers(actual, required, active) ? '' : bound_failure(self.shown(actual, source_types=true), self.shown(protocol_name, source_types=true))
        if protocol_name.starts_with('.row.'):
            let row = self.protocol_layout(required)
            if row is RecordLayout:
                let problem = self.row_problem(actual, row, row.token)
                return problem is AnalysisIssue ? problem.message : ''
        if self.protocol_layout(actual) is not None:
            if required in [CORE_STRINGABLE, 'Stringable']:
                return ''
            let expected = self.protocol_layout(self.value_protocol_name(required))
            if expected is RecordLayout:
                for method in expected.methods.values():
                    for parameter in method.signature.parameter_types:
                        if parameter.contains('$Self'):
                            return bound_failure(self.shown(actual, source_types=true), self.shown(protocol_name, source_types=true))
            return self.extends_protocol(actual, required) ? '' : bound_failure(self.shown(actual, source_types=true), self.shown(protocol_name, source_types=true))
        let layout = self.get(actual)
        let required_layout = self.protocol_layout(required)
        if required_layout is RecordLayout and required_layout.associated_types.len() > 0 and self.arguments(required).contains('.associated'):
            return self.associated_conformance(actual, required, required_layout, active, visited)
        if self.is_callable_kind(actual):
            return bound_failure(self.shown(actual, source_types=true), self.shown(protocol_name, source_types=true))
        let object_layout = self.class_layouts.get(self.base(actual))
        let refined = self.refinements.get(actual)
        if protocol_name == CORE_DEFAULT and (self.base(actual) in ['array', 'tuple'] or
            layout is RecordLayout and layout.static_methods.get('default') is Signature):
            return self.aggregate_default(actual, active, {})
        if protocol_name == CORE_DEFAULT and (actual == 'complex' or self.has_primitive_static(actual) or refined is RefinementLayout and refined.has_default or
                actual == 'none' or self.base(actual) in ['Option', 'list', 'map', 'set']):
            return ''
        if protocol_name == CORE_PARSABLE and (self.has_primitive_static(actual) or self.refinements.get(actual) is not None):
            return ''
        if (self.has_primitive_static(actual) and required_layout is RecordLayout and required_layout.methods.len() == 1
            and required_layout.fields.len() == 0 and required_layout.associated_types.len() == 0):
            let parse = required_layout.methods.get('parse')
            if (parse is ClassMethod and parse.is_static and not parse.signature.asynchronous and
                parse.signature.parameter_types == ['string'] and parse.signature.return_type == 'Result[$Self, string]'):
                return ''
        if protocol_name == CORE_BOUNDED and self.has_primitive_static(actual) and actual not in ['bool', 'string']:
            return ''
        if (object_layout is not ClassLayout and required_layout is RecordLayout and
            protocol_name in [CORE_ITERABLE, CORE_REVERSIBLE, CORE_CONTAINER, CORE_INDEXABLE, CORE_COLLECTION, CORE_SEQUENCE]):
            let element = self.builtin_collection_bound(actual, protocol_name)
            if element != '' and self.arguments(required).get(0, '') == element:
                return ''
            return bound_failure(self.shown(actual, source_types=true), required_layout.source_name)
        if protocol_name == CORE_SIZED and self.builtin_sized(actual):
            return ''
        if protocol_name == TO_JSON and self.accepts(JSON_TYPE, actual):
            return ''
        if protocol_name in [FROM_JSON, TO_JSON]:
            let name = protocol_name == FROM_JSON ? 'from_json' : 'to_json'
            if layout is RecordLayout:
                let routine = layout.static_methods.get(name)
                if routine is Signature:
                    let failure = self.validate_bounds(routine.generics, self.bindings(layout, actual), active, routine.token)
                    return failure is AnalysisIssue ? failure.message : ''
            if self.builtin_json_reader(actual) != '':
                let shape = self.base(actual)
                if actual != JSON_TYPE and shape in ['list', 'map', 'Option']:
                    let element = self.arguments(actual).get(shape == 'map' ? 1 : 0)
                    return self.conformance(element, required, active, {})
                return ''
        if protocol_name == 'Cloneable' or protocol_name == 'sigil_module_3_std_8_language_4_core___Cloneable':
            if self.clone_problem(actual, active) is None:
                return ''
            if object_layout is ClassLayout and self.root_method(actual, 'clone') is None:
                return `Protocol 'Cloneable' requires method 'clone'`
            return bound_failure(self.shown(actual, source_types=true), 'Cloneable')
        if protocol_name in ['Stringable', CORE_STRINGABLE]:
            if self.stringable_value(actual, active, {}):
                return ''
            if object_layout is ClassLayout:
                return `Protocol 'Stringable' method 'to_string' has incompatible signature`
            if layout is RecordLayout:
                return `Record '{layout.source_name}' cannot conform to protocol 'Stringable' with methods`
            return bound_failure(self.shown(actual, source_types=true), 'Stringable')
        if required_layout is RecordLayout:
            if required_layout.parents.len() > 0:
                let bindings = self.bindings(required_layout, required)
                for parent in required_layout.parents:
                    let failure = self.conformance(actual, self.substitute(parent, bindings), active, visited, notes)
                    if failure != '':
                        return failure
            if protocol_name in [CORE_COLLECTION, CORE_SEQUENCE]:
                return ''
            if (object_layout is not ClassLayout and required_layout.fields.len() == 0 and
                required_layout.methods.len() == 1 and self.is_order_requirement(required_layout) and
                self.orderable(actual, active)):
                return ''
            if object_layout is ClassLayout:
                let fields = self.check_class_fields(object_layout, actual, required_layout, required, notes)
                return fields != '' ? fields : self.check_class_methods(object_layout, actual, required_layout, required)
            let has_methods = self.provides_instance_requirements(actual, required_layout, active)
            if layout is RecordLayout:
                if required_layout.methods.len() > 0 and not has_methods and not self.record_static_methods(layout, actual, required_layout, required):
                    return `Record '{layout.source_name}' cannot conform to protocol '{required_layout.source_name}' with methods`
                return self.check_fields(layout, actual, required_layout, required)
            if has_methods and required_layout.fields.len() == 0:
                return ''
            return bound_failure(self.shown(actual, source_types=true), required_layout.source_name)
        if protocol_name in ['Error', 'sigil_module_3_std_8_language_4_core___Error']:
            if object_layout is ClassLayout:
                let shape = RecordLayout('Error', object_layout.node.token, GenericParameters())
                shape.add(RecordField { name: 'message', kind: 'string', has_default: false })
                return self.check_class_fields(object_layout, actual, shape, 'Error', notes)
            if layout is RecordLayout:
                let core = self.protocol_layout('sigil_module_3_std_8_language_4_core___Error')
                if core is RecordLayout:
                    return self.check_fields(layout, actual, core, 'sigil_module_3_std_8_language_4_core___Error')
                let member = layout.field('message')
                if member is None:
                    return `Protocol 'Error' requires field 'message'`
                if member is RecordField and self.substitute(member.kind, self.bindings(layout, actual)) == 'string':
                    return ''
                return `Protocol 'Error' field 'message' has incompatible type`
            return bound_failure(self.shown(actual, source_types=true), self.shown(protocol_name, source_types=true))
        if object_layout is ClassLayout and protocol_name == 'Comparable':
            if self.orderable(actual, active):
                return ''
            return self.has_core_method(actual, 'compare') ? bound_failure(self.shown(actual, source_types=true), self.shown(protocol_name, source_types=true)) :
                   `Protocol 'Comparable' requires method 'compare'`
        let arithmetic = match protocol_name:
            'Addable' => 'add'
            'Subtractable' => 'subtract'
            'Multipliable' => 'multiply'
            'Divisible' => 'divide'
            'Negatable' => 'negate'
            _ => ''
        if arithmetic != '' and actual.starts_with('.refined.'):
            return self.conformance(refinement_storage(actual), required, active)
        if arithmetic != '' and object_layout is ClassLayout:
            let owner = self.root_method(actual, arithmetic)
            if owner is ClassLayout and owner.name == object_layout.name and self.has_core_method(actual, arithmetic):
                let implementation = owner.methods.get(arithmetic)
                if implementation is ClassMethod and not implementation.signature.blocking and not implementation.signature.asynchronous:
                    return self.derived_arithmetic_problem(actual, owner, implementation, active)
            if owner is ClassLayout and owner.name == object_layout.name:
                return `Protocol '{protocol_name}' method '{arithmetic}' has incompatible signature`
            return bound_failure(self.shown(actual, source_types=true), self.shown(protocol_name, source_types=true))
        if arithmetic != '' and layout is RecordLayout and self.record_arithmetic(actual, arithmetic) is Signature:
            let bindings = self.bindings(layout, actual)
            for field in layout.fields:
                let kind = self.substitute(field.kind, bindings)
                if kind == actual or self.value_conformance(kind, required, active) != '':
                    return `Field '{layout.source_name}.{field.name}': Values of type {self.shown(kind)} have no '{arithmetic}'`
            return ''
        if arithmetic not in ['', 'negate'] and self.base(actual) == 'Matrix':
            let element = self.arguments(actual).get(0)
            if arithmetic != 'divide' or floating_type(element) or element == 'complex':
                return ''
        if (protocol_name == 'Comparable' and
            (self.base(actual) in ['tuple', 'tuple...'] or layout is RecordLayout or self.enum_type(actual) is EnumLayout) and
            self.orderable(actual, active)):
            return ''
        if protocol_name == 'Equatable':
            return ''
        let accepts = match protocol_name:
            'Hashable' => self.hashable(actual, active, 0)
            'Comparable' => numeric_type(refinement_storage(actual)) and refinement_storage(actual) != 'complex' or refinement_storage(actual) in ['string', 'char']
            'Sized' => actual == 'string' or self.base(actual) in ['list', 'set', 'map', 'array', 'tuple', 'tuple...']
            'Addable' => numeric_type(actual)
            'Subtractable' => numeric_type(actual)
            'Multipliable' => numeric_type(actual)
            'Divisible' => floating_type(actual) or actual == 'complex'
            'Negatable' => numeric_type(actual) and actual != 'byte'
            _ => false
        if accepts:
            return ''
        if layout is RecordLayout:
            return `Record '{layout.source_name}' cannot conform to protocol '{protocol_name}' with methods`
        return bound_failure(self.shown(actual, source_types=true), self.shown(protocol_name, source_types=true))

    pub fn protocol_bindings(self, layout: RecordLayout, kind: string, receiver: string) -> map[string, string]:
        let bound: map[string, string] = {'$Self': receiver}
        for name, argument in self.bindings(layout, kind):
            bound.set(name, argument)
        return bound

    fn check_class_methods(self, layout: ClassLayout, actual: string, required_layout: RecordLayout, required: string) -> string:
        let expected = self.protocol_bindings(required_layout, required, actual)
        for name in required_layout.methods.keys():
            let requirement = required_layout.methods.get(name)
            if requirement is not ClassMethod:
                continue
            let owner_kind = ''
            let implementation: Option[ClassMethod] = None
            for ancestor in layout.order:
                let owner = self.class_layouts.get(ancestor)
                if owner is ClassLayout:
                    let member = owner.methods.get(name)
                    if member is ClassMethod:
                        implementation := member
                        owner_kind := self.class_as(actual, ancestor)
                        break
            if implementation is not ClassMethod:
                if name == 'to_string' and self.extends_protocol(required, CORE_STRINGABLE):
                    continue
                return `Protocol '{required_layout.source_name}' requires method '{name}'`
            if implementation.is_static != requirement.is_static:
                let dispatch = requirement.is_static ? 'static' : 'non-static'
                return `Protocol '{required_layout.source_name}' requires a {dispatch} method '{name}'`
            let wanted = requirement.signature
            let given = implementation.signature
            if given.blocking and not wanted.blocking:
                return `Protocol '{required_layout.source_name}' method '{name}' adds effects`
            for effect_name in given.effects:
                if not wanted.effects.contains(effect_name) and not (effect_name == 'Blocking' and wanted.blocking):
                    return `Protocol '{required_layout.source_name}' method '{name}' adds effects`
            let binding = self.class_bindings(owner_kind)
            let mismatch = `Protocol '{required_layout.source_name}' method '{name}' has incompatible signature`
            if wanted.parameters.len() != given.parameters.len() or given.generics.names.len() != 0:
                return mismatch
            for index in 0..wanted.parameters.len():
                let wanted_type = self.substitute(wanted.parameter_types.get(index), expected)
                let given_type = self.substitute(given.parameter_types.get(index), binding)
                let takes_base = wanted.parameter_types.get(index) == '$Self' and self.class_as(actual, self.base(given_type)) == given_type
                if (not self.same_extent_type(wanted_type, given_type) and not takes_base) or wanted.parameters.get(index).value != given.parameters.get(index).value:
                    return mismatch
            if self.substitute(wanted.return_type, expected) != self.substitute(given.return_type, binding):
                return mismatch
        return ''

    fn check_class_fields(self, layout: ClassLayout, actual: string, required_layout: RecordLayout, required: string,
                          notes: list[string]) -> string:
        let expected = self.bindings(required_layout, required)
        for field in required_layout.fields:
            let received = ''
            let mutable = false
            for ancestor in layout.order:
                let owner = self.class_layouts.get(ancestor)
                if owner is not ClassLayout:
                    continue
                let entry = owner.fields.get(field.name)
                if entry is ClassField:
                    received := self.substitute(entry.kind, self.class_bindings(self.class_as(actual, ancestor)))
                    mutable := not entry.constant
                    break
            if received == '':
                return `Protocol '{required_layout.source_name}' requires field '{field.name}'`
            if received != self.substitute(field.kind, expected):
                let declared = self.shown(field.kind, source_types=true)
                let found = self.shown(received, source_types=true)
                notes.append(`The protocol declares {declared} and '{layout.node.value}' has {found}`)
                return `Protocol '{required_layout.source_name}' field '{field.name}' has incompatible type`
            if field.mutable and not mutable:
                return `Protocol '{required_layout.source_name}' field '{field.name}' must be mutable`
        return ''

    fn check_fields(self, layout: RecordLayout, actual: string, required_layout: RecordLayout, required: string) -> string:
        let expected_types = self.bindings(required_layout, required)
        let actual_types = self.bindings(layout, actual)
        for field in required_layout.fields:
            let received = layout.field(field.name)
            if received is None:
                return `Protocol '{required_layout.source_name}' requires field '{field.name}'`
            if received is RecordField and self.substitute(received.kind, actual_types) != self.substitute(field.kind, expected_types):
                return `Protocol '{required_layout.source_name}' field '{field.name}' has incompatible type`
        return ''

    pub fn hashable(self, kind: string, active: GenericParameters, depth: int64, open_field: bool = false, visited: set[string] = {}) -> bool:
        if kind.starts_with('.refined.'):
            return self.hashable(refinement_storage(kind), active, depth, open_field, visited)
        if not visited.add(open_field ? `field:{kind}` : kind):
            return true
        if depth >= 32:
            return false
        if self.protocol_layout(kind) is RecordLayout:
            return true
        if kind.slice(0, 1) == '$':
            # A field of an open record has no concrete storage type yet.
            return open_field or self.covers(kind, CORE_HASHABLE, active)
        let shape = self.base(kind)
        if self.class_layouts.get(shape) is not None:
            if self.root_method(kind, 'equals') is None:
                return true
            if not self.has_core_method(kind, 'equals') or not self.has_core_method(kind, 'hash'):
                return false
            let owner = self.root_method(kind, 'hash')
            return owner is not ClassLayout or self.derived_hash_problem(kind, owner, active, depth, open_field) == ''
        if shape == 'range':
            return true
        if shape == 'array':
            return self.hashable(self.arguments(kind).get(0), active, depth + 1, open_field, visited)
        if shape in ['Option', 'Result', 'tuple', 'tuple...', 'Union']:
            for part in self.arguments(kind):
                if not self.hashable(part, active, depth + 1, open_field, visited):
                    return false
            return true
        let enumeration = self.enum_type(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                let layout = self.get(enumeration.records.get(variant, ''))
                if layout is RecordLayout:
                    let applied = self.variant_storage(enumeration, variant, kind)
                    if applied == '':
                        continue
                    let bound = self.bindings(layout, applied)
                    for entry in layout.fields:
                        if not self.hashable(self.substitute(entry.kind, bound), active, depth + 1, open_field, visited):
                            return false
            return true
        let layout = self.get(kind)
        if layout is RecordLayout:
            let bound = self.bindings(layout, kind)
            for entry in layout.fields:
                if not self.hashable(self.substitute(entry.kind, bound), active, depth + 1, true, visited):
                    return false
            return true
        return numeric_type(kind) or kind == 'string' or kind == 'bool' or kind == 'none' or kind == 'char'

    pub fn base(self, kind: string) -> string:
        if self.applications.len() == 0:
            return kind
        let shape = kind.starts_with('.refined.tuple%') ? refinement_storage(kind) : kind
        return match self.applications.get(shape):
            applied: AppliedRecord => applied.base
            None => kind

    pub fn junction(self, kind: string) -> bool:
        return self.base(kind) in ['any', 'all']

    pub fn takes_junction(self, target: string, actual: string) -> bool:
        return self.junction_parameter(target) or self.base(target) == 'Union' and self.accepts(target, actual)

    pub fn junction_parameter(self, kind: string) -> bool:
        let payload = kind
        loop self.base(payload) == 'Option':
            payload := self.arguments(payload).get(0)
        return self.junction(payload)

    pub fn contains_junction(self, kind: string) -> bool:
        if kind == JSON_TYPE:
            return false
        if self.junction(kind):
            return true
        for part in self.arguments(kind):
            if self.contains_junction(part):
                return true
        return false

    pub fn holds_task(self, kind: string, seen: set[string] = {}) -> bool:
        let family = self.base(kind)
        if family == 'Task':
            return true
        if seen.contains(kind) or self.is_callable_kind(kind):
            return false
        seen.add(kind)
        for part in self.arguments(kind):
            if self.holds_task(part, seen):
                return true
        let layout = self.get(kind)
        if layout is RecordLayout:
            let types = self.bindings(layout, kind)
            for field in layout.fields:
                if self.holds_task(self.substitute(field.kind, types), seen):
                    return true
        let enumeration = self.enum_type(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                let symbol = self.get(enumeration.records.get(variant, ''))
                if symbol is RecordLayout:
                    let applied = self.variant_storage(enumeration, variant, kind)
                    if applied == '':
                        continue
                    if self.holds_task(applied, seen):
                        return true
        return false

    pub fn junction_printable(self, kind: string) -> bool:
        let family = self.base(kind)
        if self.junction(kind) or family == 'tuple':
            for part in self.arguments(kind):
                if (family == 'tuple' and part == 'none') or not self.junction_printable(part):
                    return false
            return true
        return refinement_storage(kind) in ['none', 'bool', 'byte', 'char', 'complex', 'float32', 'float64', 'int8', 'int32', 'int64', 'string']

    # Prefer an existing payload. A structural conversion must identify
    # exactly one arm so that analysis and lowering agree on the tag.
    pub fn union_storage_member(self, source: string, target: string) -> string:
        let members = self.arguments(target)
        if members.contains(source):
            return source
        let found = ''
        for candidate in members:
            if self.junction_retype(source, candidate, lifted=false):
                if found != '':
                    return ''
                found := candidate
        return found

    pub fn junction_retype(self, kind: string, place: string, lifted: bool = true) -> bool:
        if (kind == place or refinement_storage(kind) == place or
            self.refinements.get(place) is RefinementLayout and self.accepts(place, kind)):
            return true
        if kind == JSON_TYPE or place == JSON_TYPE:
            return self.accepts(place, kind)
        if self.protocol_layout(place) is RecordLayout:
            return self.value_conformance(kind, place, GenericParameters()) == ''
        if self.class_ancestors.get(self.base(kind)) is not None and self.class_as(kind, self.base(place)) == place:
            return true
        if self.is_callable_kind(kind) and self.is_callable_kind(place):
            return self.accepts(place, kind)
        if numeric_type(kind) and numeric_type(place):
            return self.accepts(place, kind)
        let family = self.base(kind)
        if not lifted:
            let target = self.base(place)
            if family == 'Union':
                for member in self.arguments(kind):
                    if not self.junction_retype(member, place, lifted=false):
                        return false
                return true
            if target == 'Union':
                return self.union_storage_member(kind, place) != ''
            if target == 'Option' and family != 'Option':
                return kind == 'none' or self.junction_retype(kind, self.arguments(place).get(0), lifted=false)
            if target == 'tuple...' and family in ['tuple', 'tuple...']:
                let element = self.arguments(place).get(0)
                for part in self.arguments(kind):
                    if not self.junction_retype(part, element, lifted=false):
                        return false
                return true
        if self.junction(kind) and family == self.base(place):
            for part in self.arguments(kind):
                let supported = false
                for target in self.arguments(place):
                    if (part != 'none' or part == target) and self.junction_retype(part, target):
                        supported := true
                        break
                if not supported:
                    return false
            return true
        if family == self.base(place) and family in ['list', 'set', 'map', 'Option', 'Result', 'tuple', 'array', 'Iterator']:
            let source = self.arguments(kind)
            let dest = self.arguments(place)
            # Iterator adapters cannot construct a complex payload from a real scalar.
            if family == 'Iterator' and dest.get(0) == 'complex':
                return false
            if source.len() != dest.len():
                return false
            for index in 0..source.len():
                let actual = source.get(index)
                let target = dest.get(index)
                # Tuple slots and Result errors preserve witness identity in
                # lifted conversions. A fresh non-junction value may box them.
                if lifted and actual != target and (family == 'tuple' or family == 'Result' and index == 1):
                    let payload = target
                    loop self.base(payload) == 'Option':
                        payload := self.arguments(payload).get(0)
                    if self.protocol_layout(payload) is RecordLayout:
                        return false
                if not self.junction_retype(actual, target, lifted):
                    return false
            return true
        return kind == 'none' and self.base(place) == 'Option'

    pub fn arguments(self, kind: string) -> list[string]:
        let shape = kind.starts_with('.refined.tuple%') ? refinement_storage(kind) : kind
        return match self.applications.get(shape):
            applied: AppliedRecord => applied.arguments
            None => []

    # Bound inference and conformance must select exactly the same element.
    # A map iterates entries but tests keys. A string iterates characters but
    # tests substrings. Neither has a single Collection element type.
    pub fn builtin_collection_bound(self, kind: string, protocol_name: string) -> string:
        if self.base(kind) == 'tuple...' and self.contains_complex(kind):
            return ''
        if protocol_name == CORE_CONTAINER:
            return self.builtin_container_member(kind)
        if protocol_name not in [CORE_ITERABLE, CORE_REVERSIBLE, CORE_INDEXABLE, CORE_COLLECTION, CORE_SEQUENCE]:
            return ''
        let family = self.base(kind)
        let indexed = family in ['list', 'array', 'tuple...']
        if protocol_name in [CORE_INDEXABLE, CORE_SEQUENCE] and not indexed:
            return ''
        if protocol_name == CORE_REVERSIBLE and not indexed and family != 'range' and refinement_storage(kind) != 'string':
            return ''
        let element = self.builtin_iteration_member(kind)
        if protocol_name in [CORE_COLLECTION, CORE_SEQUENCE] and self.builtin_container_member(kind) != element:
            return ''
        return element

    pub fn builtin_iteration_member(self, kind: string) -> string:
        if refinement_storage(kind) == 'string':
            return 'char'
        let family = self.base(kind)
        if family == 'map':
            return self.apply_type('Entry', self.arguments(kind))
        return family in ['Iterator', 'list', 'set', 'array', 'range', 'tuple...'] ? self.arguments(kind).get(0) : ''

    pub fn builtin_container_member(self, kind: string) -> string:
        if refinement_storage(kind) == 'string':
            return 'string'
        let family = self.base(kind)
        if family not in ['list', 'set', 'array', 'tuple...', 'map']:
            return ''
        let element = self.arguments(kind).get(0)
        return family == 'map' or self.equatable_value(element) ? element : ''

    pub fn iteration_bound_element(self, kind: string, protocol_name: string, active: GenericParameters) -> string:
        if not kind.starts_with('$'):
            return self.iteration_requirement(kind, kind, protocol_name)
        let name = kind.slice(1, kind.len())
        for bound in active.bounds.get(name, []):
            let element = self.iteration_requirement(bound, kind, protocol_name)
            if element != '':
                return element
        return ''

    fn iteration_requirement(self, bound: string, receiver: string, required: string) -> string:
        let layout = self.protocol_layout(bound)
        if layout is not RecordLayout:
            return ''
        let applied = self.protocol_ancestor(bound, required, match_family=true)
        if applied != '':
            return self.arguments(applied).get(0, '')
        # Protocols may expose the same operation without extending a prelude protocol.
        let name = required == CORE_CONTAINER ? 'contains' : required == CORE_REVERSIBLE ? 'reversed' : 'iter'
        let method = layout.methods.get(name)
        if method is not ClassMethod or method.is_static:
            return ''
        let signature = method.signature
        if signature.asynchronous or signature.blocking or signature.effects.len() != 0 or signature.generics.names.len() != 0:
            return ''
        let bindings = self.protocol_bindings(layout, bound, receiver)
        let result = self.substitute(signature.return_type, bindings)
        if name == 'contains' and result == 'bool' and signature.parameter_types.len() == 1:
            return self.substitute(signature.parameter_types.get(0), bindings)
        if name != 'contains' and self.base(result) == 'Iterator' and signature.parameter_types.len() == 0:
            return self.arguments(result).get(0, '')
        return ''

    pub fn has_open_enum(self, kind: string) -> bool:
        if kind == JSON_TYPE:
            return false
        let arguments = self.arguments(kind)
        if self.enum_type(kind) is not None and arguments.contains('Unknown'):
            return true
        for argument in arguments:
            if self.has_open_enum(argument):
                return true
        return false

    pub fn growing_enum_field(self, kind: string, owner: EnumLayout) -> bool:
        if kind == JSON_TYPE:
            return false
        let arguments = self.arguments(kind)
        if self.base(kind) == owner.name and owner.generics.names.len() > 0:
            let bound: map[string, string] = {}
            for index in 0..arguments.len():
                bound.set(`${owner.generics.names.get(index)}`, arguments.get(index))
            if self.grows_recursively(owner.generics.names, bound):
                return true
        for argument in arguments:
            if self.growing_enum_field(argument, owner):
                return true
        return false

    pub fn has_complex_list(self, kind: string) -> bool:
        let shape = self.applications.get(kind)
        if shape is AppliedRecord:
            if shape.base in ['list', 'set', 'map', 'array']:
                for item in shape.arguments:
                    if self.contains_complex(item, {}):
                        return true
            if shape.base in ['Option', 'Result', 'tuple', 'Union']:
                for argument in shape.arguments:
                    if self.has_complex_list(argument):
                        return true
        return false
