    pub fn contains_complex(self, kind: string, seen: set[string] = {}) -> bool:
        if kind == JSON_TYPE:
            return false
        if kind == 'complex':
            return true
        if seen.contains(kind) or self.specialization_grows(kind):
            return false
        let shape = self.base(kind)
        if shape in ['list', 'array', 'Option', 'Result', 'Union', 'tuple', 'tuple...', 'Entry']:
            for argument in self.arguments(kind):
                if self.contains_complex(argument, seen):
                    return true
        let layout = self.get(kind)
        if layout is RecordLayout:
            seen.add(kind)
            let bound = self.bindings(layout, kind)
            for field in layout.fields:
                if self.contains_complex(self.substitute(field.kind, bound), seen):
                    return true
        return false

    pub fn specialization_grows(self, kind: string) -> bool:
        let shape = self.applications.get(kind)
        return shape is AppliedRecord and (shape.depth > MAX_SPECIALIZATION_DEPTH or shape.parts > MAX_SPECIALIZATION_PARTS)

    pub fn union_type(self, parts: list[string]) -> string:
        let members: list[string] = []
        let seen: set[string] = {}
        for part in parts:
            let nested = self.base(part) == 'Union' ? self.arguments(part) : [part]
            for member in nested:
                if not seen.contains(member):
                    seen.add(member)
                    members.append(member)
        members.sort()
        return self.apply_type('Union', members)

    pub fn union_issue(self, kind: string, token: Token) -> Option[AnalysisIssue]:
        let refinement = self.refinement_union_issue(kind, token)
        if refinement is AnalysisIssue:
            return refinement
        let parts = self.arguments(kind)
        if parts.contains('none'):
            return AnalysisIssue { token: token, code: 'E0300', message: `Union cannot include None: {kind}`,
                                   help: 'Use Option[...] for a value that may be absent' }
        let classes: list[string] = []
        for part in parts:
            if self.class_ancestors.get(self.base(part)) is not None:
                for earlier in classes:
                    let descends = self.class_as(part, self.base(earlier)) == earlier
                    let ascends = self.class_as(earlier, self.base(part)) == part
                    if descends or ascends:
                        let base = self.shown(descends ? earlier : part, source_types=true)
                        let derived = self.shown(descends ? part : earlier, source_types=true)
                        let display = self.shown(kind, source_types=true)
                        return AnalysisIssue { token: token, code: 'E0325',
                            message: `{display} has class members related by inheritance`,
                            note: `{derived} extends {base}; a {derived} held as {base} would be stored as {base}`,
                            help: `Use {base} alone, or members that are not related by inheritance` }
                classes.append(part)
            else if (self.contains_class(part) or self.protocol_layout(part) is not None or self.is_callable_kind(part)
                     or self.base(part) in ['array', 'Iterator', 'ptr', 'range', 'Result', 'any', 'all']):
                return AnalysisIssue { token: token, code: '', message: '' }
        return None

    pub fn apply_type(self, name: string, arguments: list[string]) -> string:
        if arguments.len() == 0 and name != 'tuple':
            return name
        let json = name == 'Option' and arguments.len() == 1 and arguments.get(0) == JSON_PAYLOAD
        let kind = json ? JSON_TYPE : `{name}[{', '.join(arguments)}]`
        if self.applications.get(kind) is None:
            let depth: int64 = 1
            let parts: int64 = 1
            for argument in arguments:
                let inner = self.applications.get(argument)
                if inner is AppliedRecord:
                    depth := max(depth, inner.depth + 1)
                    parts := min(MAX_SPECIALIZATION_PARTS + 1, parts + inner.parts)
                else:
                    parts := min(MAX_SPECIALIZATION_PARTS + 1, parts + 1)
            self.applications.set(kind, AppliedRecord(name, arguments, depth, parts))
        return kind

    pub fn value_conformance(self, actual: string, interface_layout: string, active: GenericParameters) -> string:
        if self.protocol_layout(actual) is not None and self.extends_protocol(actual, interface_layout):
            return ''
        return self.conformance(actual, interface_layout, active)

    pub fn error_conformance(self, actual: string) -> string:
        let builtin = 'sigil_module_3_std_8_language_4_core___Error'
        if actual == builtin:
            return ''
        let required = self.protocol_layout(builtin) is RecordLayout ? builtin : 'Error'
        return self.conformance(actual, required, GenericParameters())

    pub fn contains_class(self, kind: string) -> bool:
        if kind == JSON_TYPE:
            return false
        if self.class_ancestors.get(self.base(kind)) is not None:
            return true
        for argument in self.arguments(kind):
            if self.contains_class(argument):
                return true
        return false

    pub fn persistent_collection(self, kind: string) -> bool:
        let layout = self.class_layouts.get(self.base(kind))
        return (layout is ClassLayout and layout.module_name == 'std.data.collections' and
                layout.node.value in ['PersistentMap', 'PersistentSet', 'PersistentVector', 'MapNode', 'Node'])

    pub fn unsupported_record_class(self, kind: string) -> string:
        if kind == JSON_TYPE:
            return ''
        if self.class_ancestors.get(self.base(kind)) is not None and not self.persistent_collection(kind):
            return kind
        for part in self.arguments(kind):
            let unsupported = self.unsupported_record_class(part)
            if unsupported != '':
                return unsupported
        return ''

    pub fn immutable_collection_contents(self, kind: string) -> bool:
        if kind in ['bool', 'byte', 'char', 'complex', 'float32', 'float64', 'int8', 'int32', 'int64', 'none', 'string']:
            return true
        if not self.persistent_collection(kind) and self.base(kind) not in ['tuple', 'Entry', 'Option', 'Result', 'Union', 'range']:
            return false
        for part in self.arguments(kind):
            if not self.immutable_collection_contents(part):
                return false
        return true

    pub fn unhashable_part(self, kind: string, seen: set[string] = {}) -> string:
        if seen.contains(kind):
            return ''
        seen.add(kind)
        let family = self.base(kind)
        if family == 'Iterator':
            return kind
        if family in ['map', 'set', 'list', 'Task'] or self.is_callable_kind(kind):
            return kind
        if family in ['array', 'tuple', 'tuple...', 'Entry', 'Option', 'Result', 'Union']:
            for argument in self.arguments(kind):
                let failure = self.unhashable_part(argument, seen)
                if failure != '':
                    return failure
        let layout = self.get(kind)
        if layout is RecordLayout:
            let bindings = self.bindings(layout, kind)
            for field in layout.fields:
                let failure = self.unhashable_part(self.substitute(field.kind, bindings), seen)
                if failure != '':
                    return failure
        let enumeration = self.enum_type(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                let symbol = self.get(enumeration.records.get(variant, ''))
                if symbol is RecordLayout:
                    let applied = self.apply_type(symbol.name, self.arguments(kind))
                    let failure = self.unhashable_part(applied, seen)
                    if failure != '':
                        return failure
        return ''

    pub fn root_method(self, kind: string, name: string) -> Option[ClassLayout]:
        let object_layout = self.class_layouts.get(self.base(kind))
        if object_layout is ClassLayout:
            let rank = object_layout.order.len()
            loop rank > 0:
                rank -= 1
                let layout = self.class_layouts.get(object_layout.order.get(rank))
                if layout is ClassLayout and layout.methods.get(name) is not None:
                    return layout
        return None

    pub fn has_core_method(self, kind: string, name: string, allow_user_effects: bool = false) -> bool:
        let owner = self.root_method(kind, name)
        if owner is not ClassLayout:
            return false
        let method = owner.methods.get(name)
        if method is not ClassMethod or method.is_static:
            return false
        let signature = method.signature
        if signature.generics.names.len() != 0 or (signature.effects.len() != 0 and not allow_user_effects):
            return false
        for parameter in signature.parameters:
            if parameter.children.len() > 1:
                return false
        let returns = match name:
            'equals' => 'bool'
            'hash' => 'int64'
            'compare' => 'int32'
            'to_string' => 'string'
            'clone' or 'add' or 'subtract' or 'multiply' or 'divide' or 'negate' => owner.self_kind
            _ => ''
        let expected = name in ['equals', 'compare', 'add', 'subtract', 'multiply', 'divide'] ? [owner.self_kind] : []
        return signature.return_type == returns and signature.parameter_types == expected

    fn class_key_problem(self, kind: string, token: Token, use: string, visited: set[string]) -> Option[AnalysisIssue]:
        let identity = self.base(kind)
        if visited.contains(kind):
            return None
        visited.add(kind)
        let layout = self.class_layouts.get(identity)
        if layout is ClassLayout:
            if self.root_method(kind, 'equals') is None:
                return None
            let message = `{use} type '{self.shown(kind, source_types=true)}' is not hashable`
            let name = layout.node.value
            let wrong = ' does not have the signature that the built-in operation calls'
            if not self.has_core_method(kind, 'equals'):
                return AnalysisIssue { token: token, code: 'E0305', message: message, note: `'{name}.equals'{wrong}`,
                    help: 'Declare it as `fn equals(self, other: Self) -> bool`' }
            if not self.has_core_method(kind, 'hash'):
                let note = self.root_method(kind, 'hash') is None ?
                    `'{name}' has 'equals' and no 'hash': a set would lose equal objects with different hashes` :
                    `'{name}.hash'{wrong}`
                return AnalysisIssue { token: token, code: 'E0305', message: message, note: note,
                    help: 'Declare `fn hash(self) -> int64`, equal for equal objects' }
            let hash_owner = self.root_method(kind, 'hash')
            if hash_owner is ClassLayout:
                let problem = self.derived_hash_problem(kind, hash_owner, GenericParameters())
                if problem != '':
                    return AnalysisIssue { token: token, code: 'E0305', message: message, note: problem }
        else if identity in ['array', 'tuple', 'Entry', 'Option', 'Result', 'Union']:
            for argument in self.arguments(kind):
                let issue = self.class_key_problem(argument, token, use, visited)
                if issue is AnalysisIssue:
                    return issue
        return None

    pub fn orderable(self, kind: string, active: GenericParameters, depth: int64 = 0) -> bool:
        return self.order_problem(kind, active, depth) is None

    pub fn order_problem(self, kind: string, active: GenericParameters, depth: int64 = 0) -> Option[OrderProblem]:
        if kind.starts_with('.refined.'):
            return self.order_problem(refinement_storage(kind), active, depth)
        if depth >= 64:
            return OrderProblem {}
        if self.base(kind) in ['tuple', 'tuple...', 'Entry']:
            for part in self.arguments(kind):
                let problem = self.order_problem(part, active, depth + 1)
                if problem is OrderProblem:
                    return problem
            return None
        if kind != 'complex' and (numeric_type(refinement_storage(kind)) or refinement_storage(kind) in ['string', 'char'] or self.covers(kind, 'Comparable', active)):
            return None
        if kind.starts_with('$'):
            let name = self.shown(kind)
            return OrderProblem { note: `'{name}' can be a type without an order`, help: `Declare it as [{name}: Comparable]` }
        if not self.has_core_method(kind, 'compare'):
            let layout = self.class_layouts.get(self.base(kind))
            if layout is ClassLayout:
                let name = layout.node.value
                let owner = self.root_method(kind, 'compare')
                let missing = owner is not ClassLayout
                let note = missing ? `'{name}' has no method 'compare'` :
                           `'{name}.compare' does not have the signature that the built-in operation calls`
                if owner is ClassLayout:
                    let method = owner.methods.get('compare')
                    if method is ClassMethod and method.signature.effects.len() != 0:
                        let effects = ', '.join(method.signature.effects)
                        note := `'{name}.compare' performs {effects}, and the runtime calls it where no handler can run`
                let suffix = missing ? ` in '{name}'` : ', or compare with a method of another name'
                return OrderProblem { note: note, help: ''.join(['Declare `fn compare(self, other: Self) -> int32`', suffix]) }
            if self.protocol_layout(kind) is not None:
                let shown = self.shown(kind, source_types=true)
                return OrderProblem { note: `Two values of '{shown}' can have different types, which have no order together`,
                                      help: 'Use a type parameter with a bound, whose values have one type' }
            if self.contains(kind) or self.enum_type(kind) is not None:
                let shown = self.shown(self.base(kind), source_types=true)
                return OrderProblem { help: ''.join(['Write `@derive(Comparable)` before ', `'{shown}'`]) }
            return OrderProblem {}
        let owner = self.root_method(kind, 'compare')
        if owner is ClassLayout:
            let method = owner.methods.get('compare')
            if method is ClassMethod and method.derived == 'Comparable':
                for field in self.projected_derived_fields(kind, owner):
                    let problem = self.order_problem(field.kind, active, depth + 1)
                    if problem is OrderProblem:
                        let shown = self.shown(field.kind, source_types=true)
                        let reason = problem.note == '' ? `Values of type {shown} have no order` : problem.note
                        return OrderProblem { note: `Field '{field.owner}.{field.name}': {reason}`, help: problem.help }
        return None

    pub fn merges_key_values(self, target: string, source: string) -> bool:
        if target == source:
            return false
        if (target == 'float32' and source in ['int32', 'int64']) or (target == 'float64' and source == 'int64'):
            return true
        if self.base(target) == 'Option' and self.base(source) != 'Option':
            return self.merges_key_values(self.arguments(target).get(0), source)
        let wanted = self.arguments(target)
        let given = self.arguments(source)
        if self.base(target) == self.base(source) and wanted.len() == given.len():
            for part in 0..wanted.len():
                if self.merges_key_values(wanted.get(part), given.get(part)):
                    return true
        return false

    pub fn merges_collection_keys(self, target: string, source: string) -> bool:
        if target == source:
            return false
        let family = self.base(target)
        if family == 'Option' and self.base(source) != 'Option':
            return self.merges_collection_keys(self.arguments(target).get(0), source)
        let wanted = self.arguments(target)
        let given = self.arguments(source)
        if family != self.base(source) or wanted.len() != given.len():
            return false
        if family in ['map', 'set'] and self.merges_key_values(wanted.get(0), given.get(0)):
            return true
        if family in ['map', 'set', 'Option', 'Result', 'list', 'tuple', 'array']:
            for part in 0..wanted.len():
                if self.merges_collection_keys(wanted.get(part), given.get(part)):
                    return true
        return false

    pub fn frozen_class_cycle(self, kind: string, frozen: bool = false, path: set[string] = {}, done: set[string] = {}, depth: int64 = 0) -> string:
        let family = self.base(kind)
        let layout = self.class_layouts.get(family)
        if layout is ClassLayout:
            let key = `{frozen}:{kind}`
            if depth >= 64:
                return layout.node.value
            if path.contains(key):
                return frozen ? layout.node.value : ''
            if done.contains(key):
                return ''
            path.add(key)
            for name in layout.order:
                let owner = self.class_layouts.get(name)
                if owner is ClassLayout:
                    let bindings = self.class_bindings(self.class_as(kind, name))
                    for field_name in owner.fields.keys():
                        let field = owner.fields.get(field_name)
                        if field is ClassField:
                            let cycle = self.frozen_class_cycle(self.substitute(field.kind, bindings), frozen, path, done, depth + 1)
                            if cycle != '':
                                return cycle
            let _ = path.remove(key)
            done.add(key)
        else if family in ['tuple', 'map', 'set', 'list', 'array', 'Option', 'Result']:
            let immutable = frozen or family == 'tuple'
            for part in self.arguments(kind):
                let cycle = self.frozen_class_cycle(part, immutable, path, done, depth + 1)
                if cycle != '':
                    return cycle
        return ''

    pub fn c_memory_kind(self, kind: string) -> bool:
        if is_c_scalar(kind) or is_c_pointer(kind):
            return true
        let layout = self.get(kind)
        return layout is RecordLayout and layout.c_layout

    pub fn stores_c_pointer(self, kind: string, seen: set[string] = {}) -> bool:
        if kind == JSON_TYPE:
            return false
        if is_c_pointer(kind):
            return true
        let layout = self.get(kind)
        if layout is RecordLayout and layout.c_layout:
            if not seen.add(kind):
                return false
            for field in layout.fields:
                if self.stores_c_pointer(field.kind, seen):
                    return true
        let family = self.base(kind)
        if family in ['list', 'set', 'array', 'map', 'Option', 'Result', 'tuple', 'Entry', 'any', 'all', 'Union', 'Iterator', 'Task'] or self.contains(kind) or self.class_layouts.get(family) is not None or self.enum_type(kind) is not None:
            for argument in self.arguments(kind):
                if self.stores_c_pointer(argument, seen):
                    return true
        return false

    pub fn collection_key_issue(self, kind: string, token: Token) -> Option[AnalysisIssue]:
        if kind == JSON_TYPE:
            return None
        let family = self.base(kind)
        if family in ['map', 'set']:
            let key = self.arguments(kind).get(0)
            let use = family == 'map' ? 'Map key' : 'Set element'
            let issue = self.hash_issue(key, token, use)
            if issue is AnalysisIssue:
                return issue
        for argument in self.arguments(kind):
            let issue = self.collection_key_issue(argument, token)
            if issue is not None:
                return issue
        return None

    pub fn hash_issue(self, kind: string, token: Token, use: string) -> Option[AnalysisIssue]:
        let key_problem = self.class_key_problem(kind, token, use, {})
        if key_problem is AnalysisIssue:
            return key_problem
        let failure = self.holds_task(kind) ? kind : self.unhashable_part(kind)
        if failure == '':
            return None
        let help = use == 'Hashed value' and self.base(failure) in ['list', 'set'] ? 'Use a tuple, which cannot change' : ''
        return AnalysisIssue { token: token, code: 'E0305', message: `{use} type '{self.shown(failure)}' is not hashable`, help: help }

    pub fn class_bindings(self, kind: string) -> map[string, string]:
        let bindings: map[string, string] = {}
        let generics = self.class_generics.get(self.base(kind))
        if generics is GenericParameters:
            let args = self.arguments(kind)
            for index in 0..args.len():
                bindings.set(`${generics.names.get(index)}`, args.get(index))
        return bindings

    pub fn class_as(self, kind: string, ancestor: string) -> string:
        let base = self.base(kind)
        if base == ancestor:
            return kind
        if not self.class_ancestors.get(base, []).contains(ancestor):
            return ''
        let bindings = self.class_bindings(kind)
        for parent in self.class_bases.get(base, []):
            let projected = self.class_as(self.substitute(parent, bindings), ancestor)
            if projected != '':
                return projected
        return ''

    pub fn is_callable_kind(self, kind: string) -> bool:
        let family = self.base(kind)
        return (family in ['Callable', 'PureCallable', 'Lambda'] or family.starts_with('fn:') or
                family.starts_with('Callable!'))

    fn same_callable_type(self, left: string, right: string) -> bool:
        if left == right:
            return true
        if not (self.is_callable_kind(left) and self.is_callable_kind(right)):
            return false
        if self.base(left) == 'PureCallable' and self.base(right) != 'PureCallable':
            return false
        let accepted = callable_effects(left)
        for required in callable_effects(right):
            if not accepted.contains(required):
                return false
        let a = self.arguments(left)
        let b = self.arguments(right)
        if a.len() != b.len():
            return false
        for index in 0..a.len():
            if not self.same_callable_type(a.get(index), b.get(index)):
                return false
        return true

    pub fn contains_callable(self, kind: string) -> bool:
        if kind == JSON_TYPE:
            return false
        if self.is_callable_kind(kind):
            return true
        for item in self.arguments(kind):
            if self.contains_callable(item):
                return true
        return false

    pub fn shown(self, kind: string, source_types: bool = false) -> string:
        if kind == JSON_TYPE:
            return 'Json'
        if kind.starts_with('.refined.'):
            let named = self.refinements.get(kind)
            if named is RefinementLayout:
                return named.source_name
        let name = self.union_aliases.get(kind)
        if name is string:
            return name
        let shape = self.applications.get(kind)
        if shape is not AppliedRecord:
            if source_types:
                let object_layout = self.class_layouts.get(kind)
                if object_layout is ClassLayout:
                    return object_layout.node.value
                let record_layout = self.get(kind)
                if record_layout is RecordLayout:
                    return record_layout.source_name
                let interface_layout = self.protocol_layout(kind)
                if interface_layout is RecordLayout:
                    return interface_layout.source_name
                let enumeration = self.enum_type(kind)
                if enumeration is EnumLayout:
                    return enumeration.source_name
            return describe_record_type(kind)
        if shape.base in ['Callable', 'PureCallable'] or shape.base.starts_with('Callable!'):
            return 'callable'
        if shape.base == 'Lambda':
            return '<lambda>'
        if shape.base.starts_with('fn:'):
            return shape.base.slice(3, shape.base.find('!') ?? shape.base.len())
        if shape.base == 'tuple...':
            return `tuple[{self.shown(shape.arguments.get(0), source_types)}, ...]`
        let parts: list[string] = []
        for argument in shape.arguments:
            parts.append(self.shown(argument, source_types))
        let base = source_types ? self.shown(shape.base, true) : shape.base
        return `{base}[{', '.join(parts)}]`

    pub fn accepts(self, target: string, actual: string) -> bool:
        if compatible(target, actual):
            return true
        if target.starts_with('.refined.'):
            let parent = self.refinements.get(actual)
            return parent is RefinementLayout and parent.parent != '' and self.accepts(target, parent.parent)
        if actual.starts_with('.refined.') and compatible(target, refinement_storage(actual)):
            return true
        if self.class_ancestors.get(self.base(actual)) is not None and self.class_as(actual, self.base(target)) == target:
            return true
        if target == 'sigil_module_3_std_8_language_4_core___Error':
            return self.error_conformance(actual) == ''
        if self.is_callable_kind(target) and self.is_callable_kind(actual):
            return self.same_callable_type(target, actual)
        if self.applications.len() == 0:
            return false
        let wanted = self.applications.get(target)
        let given = self.applications.get(actual)
        if wanted is AppliedRecord and wanted.base == 'tuple...' and given is AppliedRecord and given.base in ['tuple', 'tuple...', 'Entry']:
            if given.arguments.len() == 0:
                return false
            let element = wanted.arguments.get(0)
            for kind in given.arguments:
                if not self.accepts(element, kind):
                    return false
            return true
        if (wanted is AppliedRecord and given is AppliedRecord and wanted.base in ['tuple', 'Entry'] and
            given.base in ['tuple', 'Entry'] and wanted.arguments.len() == given.arguments.len()):
            for index in 0..wanted.arguments.len():
                if not self.accepts(wanted.arguments.get(index), given.arguments.get(index)):
                    return false
            return true
        if self.junction(actual) and target == 'bool':
            for kind in self.arguments(actual):
                if not self.accepts('bool', kind):
                    return false
            return true
        if self.junction(target) and self.base(target) == self.base(actual):
            for kind in self.arguments(actual):
                let assignable = false
                for accepted in self.arguments(target):
                    if self.accepts(accepted, kind):
                        assignable := true
                        break
                if not assignable:
                    return false
            return true
        if self.base(actual) == 'Union':
            for member in self.arguments(actual):
                if not self.accepts(target, member):
                    return false
            return true
        if self.base(target) == 'Union':
            for member in self.arguments(target):
                if self.accepts(member, actual):
                    return true
            return false
        if wanted is AppliedRecord:
            if wanted.base == 'Option':
                if actual == 'none':
                    return true
                let payload = wanted.arguments.get(0)
                if given is AppliedRecord and given.base == 'Option':
                    let actual_payload = given.arguments.get(0)
                    if self.junction(payload) and self.junction(actual_payload) and payload != actual_payload:
                        return false
                    return self.accepts(payload, actual_payload)
                return self.accepts(payload, actual)
            if given is AppliedRecord and given.base == wanted.base:
                if (wanted.base in ['list', 'array', 'set', 'map'] and
                    (target.contains('.refined.') or actual.contains('.refined.'))):
                    return false
                if wanted.base == 'range':
                    return self.accepts(wanted.arguments.get(0), given.arguments.get(0))
                if wanted.base == 'array':
                    return wanted.arguments.get(1) == given.arguments.get(1) and self.accepts(wanted.arguments.get(0), given.arguments.get(0))
                if wanted.base == 'Iterator':
                    return (wanted.arguments == given.arguments or
                            (wanted.arguments.get(0) != 'complex' and self.accepts(wanted.arguments.get(0), given.arguments.get(0))))
                if wanted.base in ['list', 'set']:
                    return self.accepts(wanted.arguments.get(0), given.arguments.get(0))
                if wanted.base in ['Result', 'map']:
                    return self.accepts(wanted.arguments.get(0), given.arguments.get(0)) and self.accepts(wanted.arguments.get(1), given.arguments.get(1))
        return false

    pub fn annotation(self, node: Node, parameters: list[string] = [], aliases: map[string, string] = {},
                      self_type: string = '') -> Result[string, AnalysisIssue]:
        if node.kind == 'TypeAnnotation':
            let name = node.value
            if node.children.len() == 0:
                if name == 'SELF_TYPE' and self_type != '':
                    return Ok(self_type)
                let source_name = name == 'SELF_TYPE' ? 'Self' : name
                let parameter = aliases.get(source_name, source_name)
                if parameters.contains(parameter):
                    return Ok(`${parameter}`)
                if name == 'SELF_TYPE':
                    return Err(AnalysisIssue { token: node.token, code: 'E0371', message: `'Self' is only valid inside a class` })
                let primitive = name == 'NONE' ? 'none' : type_name(name)
                if primitive != '':
                    return Ok(primitive)
            if self.named_type(name):
                if node.children.len() != 0:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `'{name}' is not a generic type` })
                return self.alias_type(name)
            if name == 'UNION' and node.children.len() != 0:
                let members: list[string] = []
                for child in node.children:
                    members.append(try self.annotation(child, parameters, aliases, self_type))
                let kind = self.union_type(members)
                let issue = self.union_issue(kind, node.token)
                return issue is AnalysisIssue ? Err(issue) : Ok(kind)
            if node.children.len() == 0 and self.resolving_names.len() != 0 and builtin_protocol(name):
                return Ok(name)
            let protocol_name = self.value_protocol_name(name)
            let interface_layout = self.protocol_layout(protocol_name)
            if interface_layout is RecordLayout and interface_layout.name == protocol_name:
                let arity = interface_layout.generics.names.len()
                if node.children.len() != arity:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {arity} argument(s), got {node.children.len()}` })
                let arguments: list[string] = []
                for argument in node.children:
                    if argument.kind == 'TypeNamedArgument':
                        return Err(AnalysisIssue { token: argument.token, code: '', message: '' })
                    arguments.append(try self.annotation(argument, parameters, aliases, self_type))
                return Ok(self.apply_type(protocol_name, arguments))
            let object_type = self.class_types.get(name)
            if object_type is string:
                for argument in node.children:
                    if argument.kind == 'TypeNamedArgument':
                        return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic class '{name}' does not accept associated type bindings` })
                let generics = self.class_generics.get(object_type)
                let arity = generics is GenericParameters ? generics.names.len() : int64(0)
                if node.children.len() != arity:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {arity} argument(s), got {node.children.len()}` })
                let arguments: list[string] = []
                for argument in node.children:
                    arguments.append(try self.annotation(argument, parameters, aliases, self_type))
                return Ok(self.apply_type(object_type, arguments))
            if name == 'CALLABLE' and node.children.len() != 0:
                let end = node.children.len()
                let effects = node.children.get(end - 1)
                let pure_callback = effects.kind == 'EffectList' and effects.value == 'explicit' and effects.children.len() == 0
                let required: list[string] = []
                if effects.kind == 'EffectList':
                    for entry in effects.children:
                        let name = self.effect_names.get(entry.value)
                        if name is not string:
                            return Err(AnalysisIssue { token: entry.token, code: 'E0361', message: `Unknown effect '{entry.value}'` })
                        if not required.contains(name):
                            required.append(name)
                    end -= 1
                if end == 0:
                    return Err(AnalysisIssue { token: node.token, code: '', message: '' })
                let kinds: list[string] = []
                for index in 0..end:
                    kinds.append(try self.annotation(node.children.get(index), parameters, aliases, self_type))
                return Ok(self.apply_type(callable_effect_family(pure_callback ? 'PureCallable' : 'Callable', required), kinds))
            if name in ['ANY', 'ALL'] and node.children.len() > 0:
                let members: list[string] = []
                for child in node.children:
                    members.append(try self.annotation(child, parameters, aliases, self_type))
                return Ok(self.apply_type(name.lower(), members))
            if name == 'ARRAY' and node.children.len() == 2:
                let element = try self.annotation(node.children.get(0), parameters, aliases, self_type)
                let shape = node.children.get(1)
                let expression = shape.children.get(0)
                let value = shape.value == '' ? signed_integer_literal(expression) : int64(shape.value)
                if value is None:
                    return Err(AnalysisIssue { token: expression.token, code: '', message: '' })
                let length = value ?? -1
                if length < 0:
                    return Err(AnalysisIssue { token: node.token, code: 'E0380', message: 'Array length must be a non-negative compile-time integer' })
                return Ok(self.apply_type('array', [element, string(length)]))
            if name == 'TUPLE' and node.children.len() == 0:
                let tick = '`'
                return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Type 'tuple' needs type arguments, as in {tick}tuple[int32, string]{tick}` })
            if name == 'TUPLE':
                if node.children.len() == 2 and node.children.get(1).value == 'ELLIPSIS':
                    let element = try self.annotation(node.children.get(0), parameters, aliases, self_type)
                    return Ok(self.apply_type('tuple...', [element]))
                for argument in node.children:
                    if argument.value == 'ELLIPSIS':
                        return Err(AnalysisIssue { token: node.token, code: 'E0372', message: 'Tuple ellipsis must be the final type argument' })
            if (name in ['LIST', 'SET'] and node.children.len() == 1 or
                    name == 'MAP' and node.children.len() == 2 or name == 'TUPLE'):
                let elements: list[string] = []
                for child in node.children:
                    if name == 'TUPLE' and child.kind == 'EmptyTypeArguments':
                        continue
                    elements.append(try self.annotation(child, parameters, aliases, self_type))
                return Ok(self.apply_type(name.lower(), elements))
            if name == 'cstring' and node.children.len() == 0 and not self.contains(name):
                return Ok('cstring')
            if name == 'ptr' and not self.contains(name):
                if node.children.len() != 1:
                    let action = node.children.len() == 0 ? 'requires a' : 'expects one'
                    return Err(AnalysisIssue { token: node.token, code: 'E0333', message: `ptr {action} target type: ptr[T]` })
                let pointee = try self.annotation(node.children.get(0), parameters, aliases, self_type)
                return Ok(self.apply_type('ptr', [pointee]))
            if name == 'Matrix' and self.class_types.get(name) is None and not self.contains(name):
                if node.children.len() > 1:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Matrix expects one element type, got {node.children.len()}` })
                let element = node.children.len() == 0 ? 'float64' : try self.annotation(node.children.get(0), parameters, aliases, self_type)
                if not element.starts_with('$') and element not in ['bool', 'int8', 'int32', 'int64', 'float32', 'float64']:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `A matrix holds bool, int8, int32, int64, float32 or float64, not {element}` })
                return Ok(self.apply_type('Matrix', [element]))
            if name == 'Iterator' and node.children.len() == 1:
                let kind = try self.annotation(node.children.get(0), parameters, aliases, self_type)
                return Ok(self.apply_type('Iterator', [kind]))
            if node.children.len() == 2 and (name == 'Entry' or name.lower() == 'entry'):
                let key = try self.annotation(node.children.get(0), parameters, aliases, self_type)
                let value = try self.annotation(node.children.get(1), parameters, aliases, self_type)
                return Ok(self.apply_type('Entry', [key, value]))
            if name == 'range' and node.children.len() == 1:
                let kind = try self.annotation(node.children.get(0), parameters, aliases, self_type)
                if kind not in ['int8', 'int32', 'int64', 'byte']:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: 'Range values require integer bounds' })
                return Ok(self.apply_type('range', [kind]))
            if name == 'Task' and not self.contains(name):
                let arguments: list[string] = []
                for child in node.children:
                    if child.kind == 'EffectList':
                        if child.children.len() != 0:
                            return Err(AnalysisIssue { token: node.token, code: 'E0374', message: 'Task types cannot carry effects' })
                    else:
                        arguments.append(try self.annotation(child, parameters, aliases, self_type))
                if arguments.len() == 0:
                    return Err(AnalysisIssue { token: node.token, code: 'E0374', message: 'Task requires a result type: Task[T]' })
                if arguments.len() != 1:
                    return Err(AnalysisIssue { token: node.token, code: 'E0374', message: `Task expects 1 type argument, got {arguments.len()}` })
                return Ok(self.apply_type('Task', arguments))
            if name == 'Error' and node.children.len() == 0 and not self.contains(name) and self.protocol_layout(name) is None:
                return Ok('sigil_module_3_std_8_language_4_core___Error')
            if name == 'PipelineError' and node.children.len() == 0 and not self.contains(name) and self.contains('sigil_module_3_std_8_language_4_core___PipelineError'):
                return Ok('sigil_module_3_std_8_language_4_core___PipelineError')
            if (name == 'Option' or name == 'Result') and not self.contains(name):
                let arity: int64 = name == 'Option' ? 1 : 2
                let count = node.children.len()
                if count == 0:
                    let example = name == 'Option' ? 'Option[int32]' : 'Result[int32, string]'
                    let tick = '`'
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Type '{name}' needs type arguments, as in {tick}{example}{tick}` })
                if count != arity:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {arity} argument(s), got {count}` })
                let arguments: list[string] = []
                for argument in node.children:
                    arguments.append(try self.annotation(argument, parameters, aliases, self_type))
                return Ok(self.apply_type(name, arguments))
            let enumeration = self.enum_type(name)
            if enumeration is EnumLayout:
                let arity = enumeration.generics.names.len()
                let supplied = node.children.len()
                if supplied != arity:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {arity} argument(s), got {supplied}` })
                let arguments: list[string] = []
                for argument in node.children:
                    arguments.append(try self.annotation(argument, parameters, aliases, self_type))
                return Ok(self.apply_type(enumeration.name, arguments))
            let layout = self.get(name)
            if layout is RecordLayout:
                if self.owner_of_variant(layout.name) is not None:
                    return Err(AnalysisIssue { token: node.token, code: 'E0300', message: `'{layout.source_name}' is a variant, not a type` })
                for argument in node.children:
                    if argument.kind == 'TypeNamedArgument':
                        let written = type_source(argument)
                        return Err(AnalysisIssue { token: argument.token, code: 'E0372', message: `Type argument '{written}' has a name, but only the associated types of a protocol have names` })
                let required = layout.generics.names.len()
                let supplied = node.children.len()
                if required != supplied:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {required} argument(s), got {supplied}` })
                let kinds: list[string] = []
                for argument in node.children:
                    kinds.append(try self.annotation(argument, parameters, aliases, self_type))
                return Ok(self.apply_type(layout.name, kinds))
        return Err(AnalysisIssue { token: node.token, code: '', message: '' })

    pub fn bindings(self, layout: RecordLayout, kind: string, concrete_only: bool = false) -> map[string, string]:
        if layout.generics.names.len() == 0:
            return self.empty_bindings
        let bound: map[string, string] = {}
        let arguments = self.arguments(refinement_storage(kind))
        for index in 0..arguments.len():
            let argument = arguments.get(index)
            if not concrete_only or not argument.contains('$'):
                bound.set(`${layout.generics.names.get(index)}`, argument)
        return bound

    pub fn substitute(self, template: string, bindings: map[string, string]) -> string:
        if template == JSON_TYPE:
            return template
        let direct = bindings.get(template)
        if direct is not None:
            return direct ?? template
        let composite = self.applications.get(template)
        if composite is AppliedRecord:
            let arguments: list[string] = []
            for part in composite.arguments:
                arguments.append(self.substitute(part, bindings))
            return self.apply_type(composite.base, arguments)
        return template

    pub fn infer(self, template: string, actual: string, fixed: map[string, string], found: map[string, string]) -> string:
        if template == JSON_TYPE:
            return ''
        if template.slice(0, 1) == '$':
            if fixed.get(template) is not None:
                return ''
            let previous = found.get(template, '')
            if previous != '' and previous != actual:
                return `Conflicting inference for type parameter '{template.slice(1, template.len())}': {previous} and {actual}`
            found.set(template, actual)
            return ''
        let written = self.applications.get(template)
        let obtained = self.applications.get(actual)
        if written is AppliedRecord and written.base == 'tuple...' and obtained is AppliedRecord and obtained.base in ['tuple', 'tuple...', 'Entry']:
            for kind in obtained.arguments:
                let mismatch = self.infer(written.arguments.get(0), kind, fixed, found)
                if mismatch != '':
                    return mismatch
            return ''
        if (written is AppliedRecord and obtained is AppliedRecord and written.arguments.len() == obtained.arguments.len() and
                (written.base == obtained.base or written.base in ['tuple', 'Entry'] and obtained.base in ['tuple', 'Entry'] or
                 self.is_callable_kind(template) and self.is_callable_kind(actual))):
            for index in 0..written.arguments.len():
                let mismatch = self.infer(written.arguments.get(index), obtained.arguments.get(index), fixed, found)
                if mismatch != '':
                    return mismatch
        return ''

    pub fn grows_recursively(self, names: list[string], substitutions: map[string, string]) -> bool:
        for parameter in names:
            let key = `${parameter}`
            if self.expands(key, substitutions.get(key, ''), substitutions, {}, false):
                return true
        return false

    fn expands(self, start: string, kind: string, substitutions: map[string, string], path: set[string], nested: bool) -> bool:
        if kind == JSON_TYPE:
            return false
        if kind == start:
            return nested
        if path.contains(kind):
            return false
        let related = substitutions.get(kind)
        if related is not None:
            path.add(kind)
            let grows = self.expands(start, related ?? '', substitutions, path, nested)
            let _ = path.remove(kind)
            return grows
        let shape = self.applications.get(kind)
        if shape is AppliedRecord:
            for argument in shape.arguments:
                if self.expands(start, argument, substitutions, path, true):
                    return true
        return false

    pub fn cycle(self, kind: string, path: set[string]) -> string:
        let name = self.base(kind)
        if path.contains(kind) or self.specialization_grows(kind):
            return name
        if self.finite.contains(kind):
            return ''
        if name == 'list' or name == 'Option' or name == 'Result':
            for entry in self.arguments(kind):
                let recursive = self.cycle(entry, path)
                if recursive != '':
                    return recursive
            return ''
        let found = self.get(name)
        return match found:
            layout: RecordLayout => self.visit(layout, kind, path)
            None => ''

    fn visit(self, layout: RecordLayout, kind: string, path: set[string]) -> string:
        path.add(kind)
        let bindings = self.bindings(layout, kind)
        for entry in layout.fields:
            let nested = self.substitute(entry.kind, bindings)
            let recursive = self.cycle(nested, path)
            if recursive != '':
                return recursive
        let _ = path.remove(kind)
        self.finite.add(kind)
        return ''
