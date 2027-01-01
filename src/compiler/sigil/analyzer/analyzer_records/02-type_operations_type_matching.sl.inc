    pub fn is_callable_kind(self, kind: string) -> bool:
        let family = self.base(kind)
        return (family in ['Callable', 'PureCallable', 'Lambda'] or family.starts_with('fn:') or
                family.starts_with('Callable!'))

    # Only an unresolved array dimension can match an arbitrary extent.
    # Preserve nominal identity and every other type argument.
    pub fn same_extent_type(self, left: string, right: string) -> bool:
        if left == right:
            return true
        if (not left.contains('?') and not right.contains('?')) or self.base(left) != self.base(right):
            return false
        let first = self.arguments(left)
        let second = self.arguments(right)
        if first.len() == 0 or first.len() != second.len():
            return false
        for i in 0..first.len():
            if i == 1 and self.base(left) == 'array' and (first.get(i) == '?' or second.get(i) == '?'):
                continue
            if not self.same_extent_type(first.get(i), second.get(i)):
                return false
        return true

    pub fn same_callable_type(self, left: string, right: string, nested: bool = false) -> bool:
        if self.same_extent_type(left, right):
            return true
        if not (self.is_callable_kind(left) and self.is_callable_kind(right)):
            return false
        if self.base(left) == 'PureCallable' and self.base(right) != 'PureCallable':
            return false
        if nested and self.base(right) == 'PureCallable' and self.base(left) != 'PureCallable':
            return false
        # A nonblocking function can fill a blocking slot. User effects
        # define the handler interface and nested signatures are invariant.
        let accepted = callable_effects(left)
        let provided = callable_effects(right)
        for required in provided:
            if not accepted.contains(required):
                return false
        for effect_name in accepted:
            if (nested or effect_name != 'Blocking') and not provided.contains(effect_name):
                return false
        let a = self.arguments(left)
        let b = self.arguments(right)
        if a.len() != b.len():
            return false
        for index in 0..a.len():
            if not self.same_callable_type(a.get(index), b.get(index), nested=true):
                return false
        return true

    # Mutable containers can acquire a new member through either alias.
    # Dropping a promise here would let an impure value reach the pure alias.
    pub fn forgets_promise(self, target: string, actual: string) -> bool:
        let family = self.base(target)
        if family not in ['list', 'set', 'map', 'array'] or family != self.base(actual):
            return false
        let position: int64 = family == 'map' ? 1 : 0
        let expected = self.arguments(target).get(position)
        let stored = self.arguments(actual).get(position)
        return self.is_callable_kind(expected) and self.base(expected) != 'PureCallable' and self.base(stored) == 'PureCallable'

    pub fn without_promise(self, kind: string) -> string:
        let family = self.base(kind)
        if family == 'PureCallable':
            return self.apply_type('Callable', self.arguments(kind))
        if family not in ['Option', 'Result', 'tuple', 'tuple...', 'Union']:
            return kind
        let parts: list[string] = []
        for part in self.arguments(kind):
            parts.append(self.without_promise(part))
        return self.apply_type(family, parts)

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
        if kind.starts_with('.row.'):
            let row = self.protocol_layout(kind)
            if row is RecordLayout:
                return row.source_name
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
                if self.native_handles.contains(kind):
                    return kind.split('___').pop() ?? kind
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
        if shape.base == 'PureCallable':
            return 'callable & {}'
        if shape.base.starts_with('Callable!'):
            let names: list[string] = []
            for effect_name in callable_effects(kind):
                let parts = effect_name.split('.')
                names.append(parts.get(parts.len() - 1))
            names.sort()
            return ''.join(['callable & {', ', '.join(names), '}'])
        if shape.base == 'Callable':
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
        # Display unions by source names, independently of private
        # module symbols, row identifiers and runtime tag order.
        # Refined members are already ordered by canonical name, before
        # rendering the local alias (including a nested collection item).
        if source_types and shape.base == 'Union' and not kind.contains('.refined.'):
            parts.sort()
        let base = source_types ? self.shown(shape.base, true) : shape.base
        return `{base}[{', '.join(parts)}]`

    pub fn accepts(self, target: string, actual: string) -> bool:
        if target == 'object' and self.class_layouts.get(self.base(actual)) is ClassLayout:
            return true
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
        # Container conversions visit each element, including a child
        # protocol whose parent has a different witness table.
        if self.protocol_layout(actual) is RecordLayout and self.protocol_layout(target) is RecordLayout:
            return self.extends_protocol(actual, target)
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
                    (target.contains('.refined.') or actual.contains('.refined.') or self.forgets_promise(target, actual))):
                    return false
                if actual.contains('.refined.') and self.widens_refined_record(target, actual):
                    return true
                if (wanted.arguments.len() == given.arguments.len() and self.get(target) is RecordLayout and
                    not actual.contains('.refined.') and not target.contains('.refined.')):
                    # Generic records are values. Class type arguments, in
                    # contrast, must still satisfy the nominal check above.
                    for index in 0..wanted.arguments.len():
                        if not self.accepts(wanted.arguments.get(index), given.arguments.get(index)):
                            return false
                    return true
                if wanted.base == 'range':
                    return self.accepts(wanted.arguments.get(0), given.arguments.get(0))
                if wanted.base == 'array':
                    let length = wanted.arguments.get(1)
                    let actual_length = given.arguments.get(1)
                    return (length == '?' or actual_length == '?' or length == actual_length) and self.accepts(wanted.arguments.get(0), given.arguments.get(0))
                if wanted.base == 'Iterator':
                    return (wanted.arguments == given.arguments or
                            (wanted.arguments.get(0) != 'complex' and self.accepts(wanted.arguments.get(0), given.arguments.get(0))))
                if wanted.base in ['list', 'set']:
                    return self.accepts(wanted.arguments.get(0), given.arguments.get(0))
                if wanted.base in ['Result', 'map']:
                    return self.accepts(wanted.arguments.get(0), given.arguments.get(0)) and self.accepts(wanted.arguments.get(1), given.arguments.get(1))
        return false

    fn associated_application(self, node: Node, layout: RecordLayout, parameters: list[string],
                              aliases: map[string, string], self_type: string, depth: int64 = 0) -> Result[string, AnalysisIssue]:
        let arguments: list[string] = []
        let associated: map[string, string] = {}
        for argument in node.children:
            if argument.kind != 'TypeNamedArgument':
                arguments.append(try self.annotation(argument, parameters, aliases, self_type, depth + 1))
                continue
            let name = argument.value
            if associated.get(name) is not None:
                return Err(AnalysisIssue { token: node.token, code: 'E0360', message: `Duplicate associated type binding '{name}'` })
            if not layout.associated_types.contains(name):
                return Err(AnalysisIssue { token: node.token, code: 'E0362', message: `Unknown associated type '{name}' on protocol '{layout.source_name}'` })
            associated.set(name, try self.annotation(argument.children.get(0), parameters, aliases, self_type, depth + 1))
        let arity = layout.generics.names.len() - layout.associated_types.len()
        if arguments.len() != arity:
            return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{node.value}' expects {arity} argument(s), got {arguments.len()}` })
        for name in layout.associated_types:
            # An omitted associated type is resolved per implementation, not at
            # the declaration site where the concrete class is still unknown.
            arguments.append(associated.get(name, '.associated'))
        return Ok(self.apply_type(layout.name, arguments))

    fn named_argument_issue(self, argument: Node) -> AnalysisIssue:
        let written = type_source(argument)
        return AnalysisIssue { token: argument.token, code: 'E0372',
            message: `Type argument '{written}' has a name, but only the associated types of a protocol have names`,
            help: `Write '{type_source(argument.children.get(0))}'` }

    # Unwrap ordinary one-argument applications only after resolving the
    # constructor. Associated arguments and special forms keep their checks.
    fn unary_application(self, node: Node) -> string:
        if node.kind != 'TypeAnnotation' or node.children.len() != 1 or node.children.get(0).kind != 'TypeAnnotation':
            return ''
        let name = node.value
        if name == 'option' or name == 'iterator':
            name := name == 'option' ? 'Option' : 'Iterator'
        if self.named_type(name) or name.lower() == 'classvalue':
            return ''
        let protocol_name = self.value_protocol_name(name)
        let interface_layout = self.protocol_layout(protocol_name)
        if interface_layout is RecordLayout and interface_layout.name == protocol_name:
            if interface_layout.associated_types.len() != 0 or interface_layout.generics.names.len() != 1:
                return ''
            return protocol_name
        let object_type = self.class_types.get(name)
        if object_type is string:
            let generics = self.class_generics.get(object_type)
            return generics is GenericParameters and generics.names.len() == 1 ? object_type : ''
        if name == 'TUPLE' and node.children.get(0).value == 'ELLIPSIS':
            return ''
        if name in ['LIST', 'SET', 'TUPLE']:
            return name.lower()
        if name == 'Iterator' or (name in ['Option', 'ptr'] and not self.contains(name)):
            return name
        if name in ['Range', 'range']:
            return 'range'
        if name == 'Matrix' and not self.contains(name):
            return 'Matrix'
        if name in ['Task', 'Result']:
            return ''
        let enumeration = self.enum_type(name)
        if enumeration is EnumLayout:
            return enumeration.generics.names.len() == 1 ? enumeration.name : ''
        let layout = self.get(name)
        if layout is RecordLayout and layout.generics.names.len() == 1 and self.owner_of_variant(layout.name) is None:
            return layout.name
        return ''

    fn wrap_annotation(self, name: string, kind: string, token: Token) -> Result[string, AnalysisIssue]:
        if name == 'Matrix' and not kind.starts_with('$') and kind not in ['bool', 'byte', 'int8', 'int32', 'int64', 'float32', 'float64']:
            return Err(AnalysisIssue { token: token, code: 'E0372', message: `A matrix holds bool, byte, int8, int32, int64, float32 or float64, not {kind}` })
        if name == 'range' and kind not in ['int8', 'int32', 'int64', 'byte']:
            return Err(AnalysisIssue { token: token, code: 'E0372', message: 'Range values require integer bounds' })
        if name == 'set' and self.base(kind) in ['set', 'list']:
            let issue = self.hash_issue(kind, token, 'Set element')
            if issue is AnalysisIssue:
                return Err(issue)
        return Ok(self.apply_type(name, [kind]))

    pub fn annotation(self, node: Node, parameters: list[string] = [], aliases: map[string, string] = {},
                      self_type: string = '', depth: int64 = 0) -> Result[string, AnalysisIssue]:
        if node.kind == 'ResolvedArgument':
            return Ok(node.value)
        if depth >= 32 and node.kind == 'TypeAnnotation' and node.children.len() != 0:
            return self.deep_annotation(node, parameters, aliases, self_type)

        # A long sequence of type constructors can be well within the
        # parser's depth limit and still exhaust the native call stack.
        if node.children.len() == 1 and node.children.get(0).children.len() == 1:
            let wrappers: list[tuple[string, Token]] = []
            let part = node
            loop:
                let constructor = self.unary_application(part)
                if constructor == '':
                    break
                wrappers.append((constructor, part.token))
                part := part.children.get(0)
            if wrappers.len() != 0:
                let kind = try self.annotation(part, parameters, aliases, self_type, depth + 1)
                let index = wrappers.len()
                loop index > 0:
                    index -= 1
                    let (constructor, token) = wrappers.get(index)
                    kind := try self.wrap_annotation(constructor, kind, token)
                return Ok(kind)
        if node.kind == 'TypeNamedArgument':
            return Err(self.named_argument_issue(node))
        if node.kind == 'TypeAnnotation':
            let name = node.value
            # Only protocols bind associated types by name. Diagnose the
            # first named argument before counting positional arguments.
            for argument in node.children:
                if argument.kind == 'TypeNamedArgument':
                    let owner = self.protocol_layout(self.value_protocol_name(name))
                    if owner is not RecordLayout:
                        if self.class_types.get(name) is string:
                            return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic class '{name}' does not accept associated type bindings` })
                        return Err(self.named_argument_issue(argument))
                    break
            if name in ['option', 'result', 'iterator']:
                name := name == 'option' ? 'Option' : name == 'iterator' ? 'Iterator' : 'Result'
            if name.lower() == 'classvalue':
                if node.children.len() != 1:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: 'ClassValue expects one class type argument' })
                # Inside ClassValue only ordinary class arguments are in scope.
                let inner = node.children.get(0)
                if inner.value.lower() == 'classvalue':
                    loop inner.children.len() == 1 and inner.children.get(0).value.lower() == 'classvalue':
                        inner := inner.children.get(0)
                    return Err(self.unresolved_type(inner))
                let instance = try self.annotation(inner, parameters, aliases, self_type, depth + 1)
                if not instance.starts_with('$') and self.class_ancestors.get(self.base(instance)) is None:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: 'ClassValue expects a class type' })
                return Ok(self.apply_type('ClassValue', [instance]))
            if name == '<row>':
                return self.row_type(node, parameters, aliases, self_type, depth)
            if node.children.len() == 0:
                if name == 'SELF_TYPE' and self_type != '':
                    return Ok(self_type)
                let source_name = name == 'SELF_TYPE' ? 'Self' : name
                let parameter = aliases.get(source_name, source_name)
                if parameters.contains(parameter):
                    return Ok(`${parameter}`)
                if name == 'SELF_TYPE':
                    return Err(AnalysisIssue { token: node.token, code: 'E0371', message: `'Self' is only valid inside a class` })
                let primitive = name == 'NONE' ? 'none' : name == 'ELLIPSIS' ? 'ellipsis' : type_name(name)
                if primitive != '':
                    return Ok(primitive)
            if self.named_type(name):
                let resolved = self.resolved_names.get(name, '')
                let arity = self.native_handle_arities.get(resolved, 0)
                if arity != 0:
                    if node.children.len() != arity:
                        return Err(AnalysisIssue { token: node.token, code: 'E0372',
                                                   message: `Generic type '{name}' expects {arity} argument(s), got {node.children.len()}` })
                    let arguments: list[string] = []
                    for argument in node.children:
                        arguments.append(try self.annotation(argument, parameters, aliases, self_type, depth + 1))
                    return Ok(self.apply_type(resolved, arguments))
                if node.children.len() != 0:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `'{name}' is not a generic type` })
                return self.alias_type(name)
            if name == 'UNION' and node.children.len() != 0:
                let members: list[string] = []
                for child in node.children:
                    members.append(try self.annotation(child, parameters, aliases, self_type, depth + 1))
                let kind = self.union_type(members)
                let issue = self.union_issue(kind, node.token)
                return issue is AnalysisIssue ? Err(AnalysisIssue { ...issue, rejected_union: kind }) : Ok(kind)
            if node.children.len() == 0 and self.resolving_names.len() != 0 and builtin_protocol(name):
                return Ok(name)
            let protocol_name = self.value_protocol_name(name)
            let interface_layout = self.protocol_layout(protocol_name)
            if interface_layout is RecordLayout and interface_layout.name == protocol_name:
                if interface_layout.associated_types.len() != 0:
                    return self.associated_application(node, interface_layout, parameters, aliases, self_type, depth)
                let arity = interface_layout.generics.names.len()
                if node.children.len() != arity:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {arity} argument(s), got {node.children.len()}` })
                let arguments: list[string] = []
                for argument in node.children:
                    if argument.kind == 'TypeNamedArgument':
                        return Err(AnalysisIssue { token: argument.token, code: '', message: '' })
                    arguments.append(try self.annotation(argument, parameters, aliases, self_type, depth + 1))
                return Ok(self.apply_type(protocol_name, arguments))
            let object_type = self.class_types.get(name)
            if object_type is string:
                for argument in node.children:
                    if argument.kind == 'TypeNamedArgument':
                        return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic class '{name}' does not accept associated type bindings` })
                let generics = self.class_generics.get(object_type)
                let arity = generics is GenericParameters ? generics.names.len() : int64(0)
                # The parser attaches a trailing, implicit effect list to Task.
                # User-defined classes with that name have ordinary arguments.
                let last = node.children.len() - 1
                if name == 'Task' and last >= 0 and node.children.get(last).kind == 'EffectList' and node.children.get(last).children.len() == 0:
                    let args: list[string] = []
                    for index in 0..last:
                        args.append(try self.annotation(node.children.get(index), parameters, aliases, self_type, depth + 1))
                    if last != arity:
                        return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {arity} argument(s), got {last}` })
                    return Ok(self.apply_type(object_type, args))
                if node.children.len() != arity:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {arity} argument(s), got {node.children.len()}` })
                let arguments: list[string] = []
                for argument in node.children:
                    arguments.append(try self.annotation(argument, parameters, aliases, self_type, depth + 1))
                return Ok(self.apply_type(object_type, arguments))
            if name == 'CALLABLE' and node.children.len() != 0:
                let end = node.children.len()
                let effects = node.children.get(end - 1)
                let pure_callback = effects.kind == 'EffectList' and effects.value == 'explicit' and effects.children.len() == 0
                let required: list[string] = []
                if effects.kind == 'EffectList':
                    for entry in effects.children:
                        let name = entry.value == 'Blocking' ? 'Blocking' : self.effect_names.get(entry.value)
                        if name is not string:
                            return Err(AnalysisIssue { token: effects.token, code: 'E0361', message: `Unknown effect '{entry.value}'` })
                        if not required.contains(name):
                            required.append(name)
                    end -= 1
                if end == 0:
                    return Err(AnalysisIssue { token: node.token, code: '', message: '' })
                let kinds: list[string] = []
                for index in 0..end:
                    kinds.append(try self.annotation(node.children.get(index), parameters, aliases, self_type, depth + 1))
                return Ok(self.apply_type(callable_effect_family(pure_callback ? 'PureCallable' : 'Callable', required), kinds))
            if name in ['ANY', 'ALL'] and node.children.len() > 0:
                let members: list[string] = []
                for child in node.children:
                    members.append(try self.annotation(child, parameters, aliases, self_type, depth + 1))
                return Ok(self.apply_type(name.lower(), members))
            if name == 'ARRAY' and node.children.len() == 2:
                let element = try self.annotation(node.children.get(0), parameters, aliases, self_type, depth + 1)
                let shape = node.children.get(1)
                let expression = shape.children.get(0)
                if shape.value == '?':
                    return Ok(self.apply_type('array', [element, '?']))
                let value = shape.value == '' ? signed_integer_literal(expression) : int64(shape.value)
                if value is None:
                    return Err(AnalysisIssue { token: expression.token, code: '', message: '' })
                let length = value ?? -1
                if length < 0:
                    return Err(AnalysisIssue { token: node.token, code: 'E0380', message: 'Array length must be a non-negative compile-time integer' })
                return Ok(self.apply_type('array', [element, string(length)]))
            if node.children.len() == 0 and name in ['LIST', 'SET', 'MAP', 'TUPLE', 'ARRAY', 'CALLABLE']:
                return Err(self.unresolved_type(node))
            if name == 'TUPLE':
                if node.children.len() == 2 and node.children.get(1).value == 'ELLIPSIS':
                    let element = try self.annotation(node.children.get(0), parameters, aliases, self_type, depth + 1)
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
                    elements.append(try self.annotation(child, parameters, aliases, self_type, depth + 1))
                return Ok(self.apply_type(name.lower(), elements))
            if name == 'cstring' and node.children.len() == 0 and not self.contains(name):
                return Ok('cstring')
            if name == 'ptr' and not self.contains(name):
                if node.children.len() != 1:
                    let action = node.children.len() == 0 ? 'requires a' : 'expects one'
                    return Err(AnalysisIssue { token: node.token, code: 'E0333', message: `ptr {action} target type: ptr[T]` })
                let pointee = try self.annotation(node.children.get(0), parameters, aliases, self_type, depth + 1)
                return Ok(self.apply_type('ptr', [pointee]))
            if name == 'Matrix' and self.class_types.get(name) is None and not self.contains(name):
                if node.children.len() > 1:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Matrix expects one element type, got {node.children.len()}` })
                let element = node.children.len() == 0 ? 'float64' : try self.annotation(node.children.get(0), parameters, aliases, self_type, depth + 1)
                return self.wrap_annotation('Matrix', element, node.token)
            if name in ['Iterator', 'iterator'] and node.children.len() == 1:
                let kind = try self.annotation(node.children.get(0), parameters, aliases, self_type, depth + 1)
                return Ok(self.apply_type('Iterator', [kind]))
            if node.children.len() == 2 and (name == 'Entry' or name.lower() == 'entry'):
                let key = try self.annotation(node.children.get(0), parameters, aliases, self_type, depth + 1)
                let value = try self.annotation(node.children.get(1), parameters, aliases, self_type, depth + 1)
                return Ok(self.apply_type('Entry', [key, value]))
            if name in ['Range', 'range'] and node.children.len() == 1:
                let kind = try self.annotation(node.children.get(0), parameters, aliases, self_type, depth + 1)
                return self.wrap_annotation('range', kind, node.token)
            if name == 'Task' and not self.contains(name) and self.enum_type(name) is None:
                let arguments: list[string] = []
                for child in node.children:
                    if child.kind == 'EffectList':
                        if child.children.len() != 0:
                            return Err(AnalysisIssue { token: node.token, code: 'E0374', message: 'Task types cannot carry effects',
                                                       help: 'Handle the effects inside the async function body' })
                    else:
                        arguments.append(try self.annotation(child, parameters, aliases, self_type, depth + 1))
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
                    arguments.append(try self.annotation(argument, parameters, aliases, self_type, depth + 1))
                return Ok(self.apply_type(name, arguments))
            let enumeration = self.enum_type(name)
            if enumeration is EnumLayout:
                let arity = enumeration.generics.names.len()
                let supplied = node.children.len()
                if supplied != arity:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {arity} argument(s), got {supplied}` })
                let arguments: list[string] = []
                for argument in node.children:
                    arguments.append(try self.annotation(argument, parameters, aliases, self_type, depth + 1))
                return Ok(self.apply_type(enumeration.name, arguments))
            let layout = self.get(name)
            if layout is RecordLayout:
                let owner = self.owner_of_variant(layout.name)
                if owner is EnumLayout:
                    let advice = ''.join(['Use the type `', owner.source_name, '`, and `match` to select a variant'])
                    return Err(AnalysisIssue { token: node.token, code: 'E0300',
                                               message: `'{layout.source_name}' is a variant, not a type`, help: advice })
                let required = layout.generics.names.len()
                let supplied = node.children.len()
                if required != supplied:
                    return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {required} argument(s), got {supplied}` })
                let kinds: list[string] = []
                for argument in node.children:
                    kinds.append(try self.annotation(argument, parameters, aliases, self_type, depth + 1))
                return Ok(self.apply_type(layout.name, kinds))
            if node.token.kind == 'IDENTIFIER' or name in ['LIST', 'MAP', 'SET', 'UNION']:
                if not node.value.contains('.'):
                    for argument in node.children:
                        let _ = try self.annotation(argument, parameters, aliases, self_type, depth + 1)
                return Err(self.unresolved_type(node))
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
            # Substitution can merge alternatives or insert a nested union.
            # Keep the same tags and layout as the concrete argument.
            if composite.base == 'Union' and arguments != composite.arguments:
                return self.union_type(arguments)
            if composite.base == '$projection' and arguments.len() == 3:
                return self.associated_member_type(arguments.get(0), arguments.get(1), arguments.get(2))
            return self.apply_type(composite.base, arguments)
        return template

    pub fn infer(self, template: string, actual: string, fixed: map[string, string], found: map[string, string]) -> string:
        if template == JSON_TYPE:
            return ''
        if template.slice(0, 1) == '$':
            if fixed.get(template) is not None:
                return ''
            # Generic calls distribute over an inferred homogeneous junction.
            # An explicit junction parameter still matches its whole shape.
            if self.junction(actual):
                let members = self.arguments(actual)
                for member in members:
                    if members.get(0) != member:
                        return `Cannot infer type parameter '{template.slice(1, template.len())}' from heterogeneous junction`
                if members.len() == 0:
                    return `Cannot infer type parameter '{template.slice(1, template.len())}' from heterogeneous junction`
                return self.infer(template, members.get(0), fixed, found)
            let previous = found.get(template, '')
            if previous != '' and previous != actual and refinement_storage(previous) == actual:
                return ''
            if previous != '' and previous != actual and refinement_storage(actual) == previous:
                found.set(template, actual)
                return ''
            if previous != '' and previous != actual and self.same_extent_type(previous, actual):
                return ''
            if previous != '' and previous != actual:
                return `Conflicting inference for type parameter '{template.slice(1, template.len())}': {previous} and {actual}`
            found.set(template, actual)
            return ''
        let written = self.applications.get(template)
        let obtained = self.applications.get(actual)
        if written is AppliedRecord and written.base == 'Option' and actual != 'none' and self.base(actual) != 'Option':
            # A nested Option in a map, tuple or record can receive a plain payload.
            return self.infer(written.arguments.get(0), actual, fixed, found)
        if written is AppliedRecord and written.base in ['any', 'all'] and obtained is AppliedRecord and written.base == obtained.base:
            # A junction can repeat an alternative and need not follow the
            # declaration's order. Match concrete alternatives first.
            let seen: set[string] = {}
            let unbound: list[string] = []
            for pattern in written.arguments:
                if pattern.starts_with('$') and fixed.get(pattern) is None and found.get(pattern) is None and not unbound.contains(pattern):
                    unbound.append(pattern)
            let position: int64 = 0
            for member in obtained.arguments:
                if not seen.add(member):
                    continue
                let matches = false
                for pattern in written.arguments:
                    let expected = fixed.get(pattern, found.get(pattern, pattern))
                    if self.accepts(expected, member):
                        matches := true
                        break
                if not matches and position < unbound.len():
                    found.set(unbound.get(position), member)
                    position += 1
                else if not matches and unbound.len() == 1:
                    let variable = unbound.get(0)
                    return `Cannot infer type parameter '{variable.slice(1, variable.len())}' from heterogeneous junction`
            return ''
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
