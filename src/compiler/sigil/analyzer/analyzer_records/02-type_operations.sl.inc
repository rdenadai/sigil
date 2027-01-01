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
                # A direct complex union member is stored inline, unlike a nested complex payload.
                if not (shape == 'Union' and argument == 'complex') and self.contains_complex(argument, seen):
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
        for member in members:
            if member.contains('.refined.'):
                members := self.order_refined_members(members)
                break
        return self.apply_type('Union', members)

    # UnionType sorts by the canonical name of each member. The native
    # storage prefix of a refinement is not part of its declared name,
    # including when it occurs inside a collection.
    fn union_order_key(self, kind: string) -> string:
        if not kind.contains('.refined.'):
            return kind
        let layout = self.refinements.get(kind)
        if layout is RefinementLayout:
            return layout.canonical
        let key = kind
        for part in self.arguments(kind):
            if part.contains('.refined.'):
                key := key.replace(part, self.union_order_key(part))
        return key

    fn order_refined_members(self, members: list[string]) -> list[string]:
        let index: map[string, string] = {}
        for member in members:
            let key = self.union_order_key(member)
            if index.contains(key):
                return members
            index.set(key, member)
        let keys = index.keys()
        keys.sort()
        let ordered: list[string] = []
        for key in keys:
            ordered.append(index.get(key, ''))
        return ordered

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
            else if self.protocol_layout(part) is not None or part.starts_with('.row.'):
                let row = part.starts_with('.row.')
                let category = row ? 'row type' : 'protocol'
                let hidden = row ? 'row' : 'protocol'
                let display = self.shown(kind, source_types=true)
                let member = self.shown(part, source_types=true)
                return AnalysisIssue { token: token, code: row ? 'E0312' : 'E0300',
                    message: `{display} has {category} member {member}`,
                    note: `A union tags each member by its concrete type, and a {hidden} value hides it`,
                    help: 'Use the record or class types themselves as union members' }
            else if self.is_callable_kind(part) or self.base(part) in ['array', 'ClassValue', 'Iterator', 'ptr', 'range', 'Result', 'any', 'all']:
                let display = self.shown(kind, source_types=true)
                let member = self.shown(part, source_types=true)
                return AnalysisIssue { token: token, code: 'E0300',
                    message: `{display} cannot hold a member of type {member}`,
                    note: 'A union holds scalars, strings, collections, maps, tuples, records, classes, Option values and Tasks',
                    help: `Keep the value of type {member} in its own variable, field or collection` }
            else if self.contains_class(part) and self.base(part) not in ['Option', 'list', 'map', 'set', 'tuple', 'tuple...'] and not self.junction_parameter(part):
                return AnalysisIssue { token: token, code: '', message: '' }
        return None

    pub fn contained_union_issue(self, kind: string, token: Token) -> Option[AnalysisIssue]:
        if not kind.contains('Union[') or kind == JSON_TYPE:
            return None
        if self.base(kind) == 'Union':
            let issue = self.union_issue(kind, token)
            if issue is AnalysisIssue:
                return issue
        for child in self.arguments(kind):
            let issue = self.contained_union_issue(child, token)
            if issue is AnalysisIssue:
                return issue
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

    pub fn value_conformance(self, actual: string, interface_layout: string, active: GenericParameters,
                             notes: list[string] = []) -> string:
        if self.protocol_layout(actual) is not None and self.extends_protocol(actual, interface_layout):
            return ''
        return self.conformance(actual, interface_layout, active, notes=notes)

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

    pub fn standard_value_class(self, kind: string) -> bool:
        let layout = self.class_layouts.get(self.base(kind))
        if layout is not ClassLayout:
            return false
        return ((layout.module_name == 'std.chrono.date' and layout.node.value == 'Date') or
                (layout.module_name == 'std.system.settings' and layout.node.value == 'Secret') or
                (layout.module_name == 'std.language.weak' and layout.node.value == 'Weak'))

    # Check unions after applying a record's arguments too. A type
    # parameter may be stored in a union even when a particular choice
    # for it has no representation there.
    pub fn record_unions_supported(self, kind: string, seen: set[string]) -> bool:
        if kind == JSON_TYPE or self.specialization_grows(kind) or not seen.add(kind):
            return true
        let family = self.base(kind)
        if family == 'Union':
            for member in self.arguments(kind):
                if member.starts_with('$') or numeric_type(member) or member in ['bool', 'string', 'char']:
                    continue
                if self.base(member) in ['map', 'Matrix', 'list', 'set', 'tuple', 'tuple...', 'Option']:
                    continue
                if self.enum_type(member) is EnumLayout or self.get(member) is RecordLayout or self.persistent_collection(member):
                    continue
                return false
        else if family in ['array', 'list', 'set', 'map', 'Option', 'Result', 'range', 'tuple', 'tuple...'] or self.persistent_collection(kind):
            for part in self.arguments(kind):
                if not self.record_unions_supported(part, seen):
                    return false
        else if family != kind:
            let layout = self.get(kind)
            if layout is RecordLayout:
                let mapping = self.bindings(layout, kind)
                for field in layout.fields:
                    if not self.record_unions_supported(self.substitute(field.kind, mapping), seen):
                        return false
        return true

    pub fn unsupported_record_class(self, kind: string) -> string:
        # A junction stores a managed handle rather than the inline class ABI.
        if kind == JSON_TYPE or self.standard_value_class(kind) or self.junction(kind):
            return ''
        if self.class_ancestors.get(self.base(kind)) is not None and not self.persistent_collection(kind):
            return kind
        # A record has no layout for a value that carries its code: a function or a protocol.
        if self.is_callable_kind(kind) or (self.get(kind) is None and self.protocol_layout(kind) is RecordLayout):
            return kind
        for part in self.arguments(kind):
            let unsupported = self.unsupported_record_class(part)
            if unsupported != '':
                return unsupported
        return ''

    pub fn immutable_collection_contents(self, kind: string) -> bool:
        if kind in ['bool', 'byte', 'char', 'complex', 'float32', 'float64', 'int8', 'int32', 'int64', 'none', 'string'] or self.standard_value_class(kind):
            return true
        # These values already snapshot their fields at construction.
        let family = self.base(kind)
        if family in ['tuple', 'tuple...', 'Entry', 'range'] or self.get(kind) is RecordLayout:
            return true
        if not self.persistent_collection(kind) and family not in ['Option', 'Result', 'Union']:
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
        if family == 'Iterator' or self.native_handles.contains(family):
            return kind
        if family in ['map', 'set', 'list', 'Task', 'Matrix'] or self.is_callable_kind(kind):
            return kind
        if self.persistent_collection(kind) or family in ['array', 'tuple', 'tuple...', 'Entry', 'Option', 'Result', 'Union', 'any', 'all']:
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
                    let applied = self.variant_storage(enumeration, variant, kind)
                    if applied == '':
                        continue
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

    pub fn record_arithmetic(self, kind: string, name: string) -> Option[Signature]:
        let layout = self.get(kind)
        return layout is RecordLayout ? layout.static_methods.get(name) : None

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
        if self.persistent_collection(kind):
            for argument in self.arguments(kind):
                let issue = self.class_key_problem(argument, token, use, visited)
                if issue is AnalysisIssue:
                    return issue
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

    pub fn order_problem(self, kind: string, active: GenericParameters, depth: int64 = 0, visited: set[string] = {}) -> Option[OrderProblem]:
        if kind.starts_with('.refined.'):
            return self.order_problem(refinement_storage(kind), active, depth, visited)
        if not visited.add(kind):
            return None
        if depth >= 64:
            return OrderProblem {}
        let enumeration = self.enum_type(kind)
        if enumeration is EnumLayout and enumeration.ordered_by_fields:
            for variant in enumeration.variants:
                let fields = self.get(enumeration.records.get(variant, ''))
                if fields is RecordLayout:
                    let applied = self.variant_storage(enumeration, variant, kind)
                    if applied == '':
                        continue
                    let problem = self.order_record_fields(fields, applied, active, depth + 1, visited)
                    if problem is OrderProblem:
                        return problem
            return None
        let record_layout = self.get(kind)
        if record_layout is RecordLayout and record_layout.ordered_by_fields:
            return self.order_record_fields(record_layout, kind, active, depth + 1, visited)
        if self.base(kind) in ['tuple', 'tuple...', 'Entry']:
            for part in self.arguments(kind):
                let problem = self.order_problem(part, active, depth + 1, visited)
                if problem is OrderProblem:
                    return problem
            return None
        if kind != 'complex' and (numeric_type(refinement_storage(kind)) or refinement_storage(kind) in ['string', 'char'] or self.covers(kind, 'Comparable', active)):
            return None
        if kind.starts_with('$'):
            let name = self.shown(kind)
            return OrderProblem { note: `'{name}' can be a type without an order`, help: self.core_bound_visible('Comparable') ? `Declare it as [{name}: Comparable]` : '' }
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
                        let names: list[string] = []
                        for identity in method.signature.effects:
                            let parts = identity.split('.')
                            names.append(parts.get(parts.len() - 1))
                        let effects = ', '.join(names)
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
                    let problem = self.order_problem(field.kind, active, depth + 1, visited)
                    if problem is OrderProblem:
                        let shown = self.shown(field.kind, source_types=true)
                        let reason = problem.note == '' ? `Values of type {shown} have no order` : problem.note
                        return OrderProblem { note: `Field '{field.owner}.{field.name}': {reason}`, help: problem.help }
        return None

    fn order_record_fields(self, layout: RecordLayout, kind: string, active: GenericParameters, depth: int64, visited: set[string]) -> Option[OrderProblem]:
        let bindings = self.bindings(layout, kind)
        for field in layout.fields:
            let part = self.substitute(field.kind, bindings)
            let problem = self.order_problem(part, active, depth, visited)
            if problem is OrderProblem:
                let reason = problem.note == '' ? `Values of type {self.shown(part, source_types=true)} have no order` : problem.note
                let labels = layout.source_name.split('.')
                let name = labels.get(labels.len() - 1)
                return OrderProblem { note: `Field '{name}.{field.name}': {reason}`, help: problem.help }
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
        # Json is a closed recursive union over scalars, lists and maps.
        # It cannot contain a user class and expanding it never terminates.
        if kind == JSON_TYPE:
            return ''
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
            if self.persistent_collection(kind):
                # Persistent nodes only reference older versions. Their type
                # arguments still have to admit a finite snapshot.
                for part in self.arguments(kind):
                    let cycle = self.frozen_class_cycle(part, frozen, path, done, depth + 1)
                    if cycle != '':
                        return cycle
                let _ = path.remove(key)
                done.add(key)
                return ''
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
        else if family in ['tuple', 'tuple...', 'map', 'set', 'list', 'array', 'Option', 'Result', 'Iterator', 'Union']:
            # Both tuple representations freeze their members. Containers
            # preserve the enclosing snapshot state across every alternative.
            let immutable = frozen or family in ['tuple', 'tuple...']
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
        let help = self.base(failure) in ['list', 'set'] ? 'Use a tuple, which cannot change' : ''
        let subject = self.native_handles.contains(self.base(failure)) ? kind : failure
        let shown = self.shown(subject, source_types=true)
        return AnalysisIssue { token: token, code: 'E0305', message: `{use} type '{shown}' is not hashable`, help: help }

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
