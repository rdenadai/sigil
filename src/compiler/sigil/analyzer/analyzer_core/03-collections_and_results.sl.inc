    fn accepts_pipeline_failure(self) -> bool:
        if self.records.base(self.expected_return) != 'Result':
            return false
        let failure = self.records.arguments(self.expected_return).get(1)
        if failure == 'sigil_module_3_std_8_language_4_core___Error':
            return true
        if self.records.protocol_layout(failure) is RecordLayout:
            return self.records.value_conformance(PIPELINE_ERROR_KIND, failure, self.active_generics) == ''
        return self.records.accepts(failure, PIPELINE_ERROR_KIND)

    fn text_member(self, node: Node, receiver: string, member: Node, shape: Signature, binding: int64,
                   routed_receiver: string = '') -> string:
        for argument in member.children:
            if argument.kind == 'SpreadExpression':
                let expanded: list[Node] = []
                if not self.callable_operands(member, expanded):
                    return ''
                let resolved = text_method(receiver, member.value, expanded.len(), member.token)
                if resolved is not Signature:
                    self.skip(member.token)
                    return ''
                let call = Node(member.kind, member.value, member.token, expanded)
                return self.text_member(node, receiver, call, resolved, binding, routed_receiver)
        let count = member.children.len()
        if shape.parameters.len() == 0 and count != 0:
            self.error(member.token, 'E0306', `{shape.name} expects no arguments`)
            return ''
        if receiver == 'string' and member.value in ['slice', 'pad_start', 'pad_end']:
            if count == 0:
                let required = shape.parameters.get(0)
                self.error(member.token, 'E0306', `Missing required argument '{required.value}'`, help=`Provide argument '{required.value}'`)
                return ''
            if count > 2:
                self.error(member.token, 'E0306', 'Function expects at most 2 arguments', help='Provide no more than 2 arguments')
                return ''
        for argument in member.children:
            if argument.kind in ['SpreadExpression', 'TypeArguments']:
                self.skip(argument.token)
                return ''
        let returns = match shape.return_type:
            'option:index' => self.records.apply_type('Option', ['int64'])
            'option:pair' => self.records.apply_type('Option', [self.records.apply_type('tuple', ['string', 'string'])])
            'list:text' => self.records.apply_type('list', ['string'])
            _ => shape.return_type
        if shape.parameter_types.contains('list[string]'):
            let _ = self.records.apply_type('list', ['string'])
        let signature = Signature(shape.name, shape.token, shape.parameters, shape.parameter_types, returns, [], self.empty_generics)
        if receiver == 'string' and member.value == 'contains':
            signature.name := member.value
        let actual = self.call_signature(member, signature, '', routed_receiver=routed_receiver)
        let default = count == 1 and member.value == 'slice' ? 'slice-tail' : count == 1 and member.value in ['pad_start', 'pad_end'] ? 'pad-space' : ''
        self.annotate(member, actual, '@text-member', receiver, variant=default)
        self.annotate(node, actual, binding_index=binding)
        return actual

    fn pointer_member(self, node: Node, receiver: string, member: Node, binding: int64) -> string:
        let name = member.value
        if member.kind != 'CallExpression' or name not in ['read', 'write', 'offset', 'is_null'] or receiver == 'cstring' and name != 'is_null':
            self.error(member.token, 'E0362', `Unknown {receiver} member '{name}'`)
            return ''
        if name == 'is_null':
            if member.children.len() != 0:
                self.error(member.token, 'E0306', 'pointer.is_null expects no arguments')
                return ''
            self.annotate(member, 'bool')
            self.annotate(node, 'bool', binding_index=binding)
            return 'bool'
        if self.unsafe_depth == 0:
            let operation = name == 'offset' ? 'Pointer arithmetic' : 'Dereferencing a C pointer'
            self.error(member.token, 'E0353', `{operation} ({receiver}.{name}) needs an unsafe: block`,
                       help='The compiler cannot check that the pointer is valid; mark the code with unsafe:')
            return ''
        let pointee = self.records.arguments(receiver).get(0)
        if not self.records.c_memory_kind(pointee):
            self.error(member.token, 'E0354', `{receiver}.{name} needs a C type in memory, but {pointee} is not one`,
                       help='Cast the pointer first, as in ptr[byte](pointer)')
            return ''
        let argument_count: int64 = name == 'read' ? 0 : 1
        if member.children.len() != argument_count:
            self.skip(member.token)
            return ''
        if name != 'read':
            let argument = member.children.get(0)
            if argument.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']:
                self.skip(argument.token)
                return ''
            let expected = name == 'offset' ? 'int64' : pointee
            let actual = self.expression_type(argument, expected)
            if actual == '':
                return ''
            if not self.can_store(expected, actual, argument):
                self.skip(argument.token)
                return ''
        let kind = match name:
            'read' => pointee
            'offset' => receiver
            _ => 'none'
        self.annotate(member, kind)
        self.annotate(node, kind, binding_index=binding)
        return kind

    fn associated_member_available(self, layout: RecordLayout, bound: string, member: Node) -> bool:
        if layout.associated_types.len() == 0 or not bound.contains('.associated'):
            return true
        let uses: list[string] = []
        let method = layout.methods.get(member.value)
        if method is ClassMethod:
            uses.append(method.signature.return_type)
            for parameter in method.signature.parameter_types:
                uses.append(parameter)
        let field = layout.field(member.value)
        if field is RecordField:
            uses.append(field.kind)
        let bindings = self.records.bindings(layout, bound)
        for name in layout.associated_types:
            let key = `${name}`
            if bindings.get(key, '') != '.associated':
                continue
            let missing: map[string, string] = {}
            missing.set(key, '.associated')
            for kind in uses:
                if self.records.substitute(kind, missing).contains('.associated'):
                    self.error(member.token, 'E0372', `Protocol '{layout.source_name}' requires an associated type binding for '{name}'`)
                    return false
        return true

    fn field_called_as_method(self, member: Node, owner: string, kind: string) -> string:
        let name = member.value
        let help = `'{name}' is a field, not a method`
        if self.records.is_callable_kind(kind):
            let tick = '`'
            help := `{help}. To call its function, name it first: {tick}let {name} = ...{tick}`
        self.error(member.token, 'E0362', `Unknown member '{name}' on '{owner}'`, help=help)
        return ''

    fn protocol_member(self, node: Node, receiver: string, member: Node, interface_layout: RecordLayout, binding: int64) -> string:
        if not self.associated_member_available(interface_layout, receiver, member):
            return ''
        if member.kind == 'CallExpression':
            let method = interface_layout.methods.get(member.value)
            if method is not ClassMethod:
                let field = interface_layout.field(member.value)
                if field is RecordField:
                    let kind = self.records.substitute(field.kind, self.records.bindings(interface_layout, receiver))
                    if (self.records.junction(kind) and member.children.len() > 0 and
                        member.children.get(member.children.len() - 1).kind == 'TypeArguments'):
                        let selected = self.indexed_junction_field(member, kind)
                        self.annotate(node, selected, binding_index=binding)
                        return selected
                    return self.field_called_as_method(member, interface_layout.source_name, kind)
                if member.value == 'to_string' and field is None:
                    return self.provided_text_member(node, receiver, member, binding)
                if member.value in ['equals', 'hash'] and interface_layout.field(member.value) is None:
                    let result = self.equality_member(member, receiver)
                    self.annotate(node, result, binding_index=binding)
                    return result
                self.error(member.token, 'E0362', `Unknown member '{member.value}' on '{interface_layout.source_name}'`)
                return ''
            if method.is_static:
                self.skip(member.token)
                return ''
            let signature = self.bound_method_signature(interface_layout, receiver, method, receiver)
            self.track_blocking_call(node, signature)
            let output = self.call_signature(member, signature, '')
            self.annotate(member, output, '@protocol-method', receiver)
            self.annotate(node, output, binding_index=binding)
            return output
        let field = interface_layout.field(member.value)
        if field is not RecordField:
            let method = interface_layout.methods.get(member.value)
            if method is ClassMethod:
                return self.protocol_method_value(node, receiver, member, binding, interface_layout, method)
            let code = receiver.starts_with('.row.') ? 'E0308' : 'semantic'
            self.error(member.token, code, `Unknown member '{member.value}' on '{interface_layout.source_name}'`)
            return ''
        let kind = self.records.substitute(field.kind, self.records.bindings(interface_layout, receiver))
        self.annotate(member, kind)
        let selected = kind
        if member.children.len() == 1:
            let child = member.children.get(0)
            let family = self.records.base(kind)
            if interface_layout.name.starts_with('.row.') and self.mutates_row_field(member, family):
                return ''
            let layout = self.classes.get(family)
            selected := (layout is ClassLayout ? self.class_member(node, layout, child, -1, receiver_kind=kind) :
                         self.value_member(node, kind, child, -1))
        else if member.children.len() != 0:
            self.skip(member.token)
            return ''
        self.annotate(node, selected, binding_index=binding)
        return selected

    fn value_member(self, node: Node, receiver: string, member: Node, binding: int64, expected: string = '') -> string:
        if member.kind == 'CallExpression':
            self.member_receivers.set(purity_site(member), receiver)
        if self.records.junction(receiver):
            if member.kind == 'TypeArguments':
                self.error(member.token, 'E0372', 'Type arguments require a function')
                return ''
            if member.kind == 'ClassMemberAccess' and member.children.len() == 1:
                # Project one field at a time so the final call binds arguments
                # outside all the per-element callbacks.
                let field = Node(member.kind, member.value, member.token, [])
                let projected = self.junction_member_type(node, receiver, field, 0)
                if projected == '':
                    return ''
                self.annotate(member, projected, '@junction-chain')
                return self.value_member(node, projected, member.children.get(0), binding, expected)
            if member.kind == 'CallExpression':
                let before = self.errors.len()
                let scalar = self.common_text_receiver(receiver, 0)
                if scalar != '':
                    let shape = text_method(scalar, member.value, member.children.len(), member.token)
                    if shape is Signature:
                        return self.text_member(node, scalar, member, shape, binding, routed_receiver=receiver)
                let common = self.junction_receiver_class(receiver, member, node.token)
                if self.errors.len() > before:
                    return ''
                let layout = self.classes.get(self.records.base(common))
                if layout is ClassLayout:
                    let owner = self.find_class_owner(layout, member.value, true)
                    if owner is ClassLayout:
                        let method = owner.methods.get(member.value)
                        if method is ClassMethod and not method.is_static and method.signature.generics.names.len() == 0:
                            let kind = self.class_member(node, layout, member, binding, receiver_kind=common, routed_receiver=receiver)
                            self.annotate(member, kind, '@junction-method', common)
                            return kind
            let before = self.annotations.len()
            let kind = self.junction_member_type(node, receiver, member, 0)
            # The projected call replaces its scalar annotation. Carry the
            # validated selector into each map callback without turning the
            # compile-time MapPart argument into a runtime value.
            let selector = ''
            if member.value == 'contains' and member.children.len() == 2:
                for index in before..self.annotations.len():
                    let scalar = self.annotations.get(index)
                    if scalar.token == member.token and scalar.reference_module == '@collection':
                        selector := scalar.variant
                        break
            self.annotate(member, kind, '@junction-member', variant=selector)
            self.annotate(node, kind, binding_index=binding)
            return kind
        if member.kind == 'ClassMemberAccess':
            let row_field = self.bound_row_field(receiver, member.value)
            if row_field is RecordField:
                if self.mutates_row_field(member, self.records.base(row_field.kind)):
                    return ''
                self.annotate(member, row_field.kind)
                if member.children.len() == 1:
                    return self.value_member(node, row_field.kind, member.children.get(0), -1, expected)
                self.annotate(node, row_field.kind, binding_index=binding)
                return row_field.kind
        if member.kind == 'ClassMemberAccess' and member.children.len() == 0:
            if receiver.starts_with('$'):
                let bounds = self.active_generics.bounds.get(receiver.slice(1, receiver.len()), [])
                for bound in self.method_bounds(bounds, member.value):
                    let layout = self.records.protocol_layout(bound)
                    if layout is RecordLayout:
                        let method = layout.methods.get(member.value)
                        if method is ClassMethod and not method.is_static:
                            if not self.bound_receiver_available(node, receiver, member, binding):
                                return ''
                            let signature = self.bound_method_signature(layout, bound, method, receiver)
                            let kind = self.method_value_type(node, member, method.signature, signature, expected)
                            self.annotate(member, kind, '@bound-method-value', receiver)
                            self.annotate(node, kind, binding_index=binding)
                            return kind
            let layout = self.records.get(receiver)
            if (layout is not RecordLayout or layout.field(member.value) is None) and self.records.protocol_layout(receiver) is None:
                if member.value == 'to_string' and (self.composite_text_kind(receiver) or text_scalar(refinement_storage(receiver))):
                    if self.provided_text_member(None, receiver, member, binding) == '':
                        return ''
                    return self.builtin_method_value(node, receiver, member, binding, ['string'])
                if member.value == 'get' and self.records.base(receiver) == 'map':
                    let parts = self.records.arguments(receiver)
                    return self.builtin_method_value(node, receiver, member, binding, [parts.get(0), parts.get(1), parts.get(1)])
                if member.value == 'equals' and self.records.equatable_value(receiver):
                    return self.builtin_method_value(node, receiver, member, binding, [receiver, 'bool'])
                if (member.value == 'to_json' and self.records.protocol_layout(TO_JSON) is RecordLayout and
                    self.records.value_conformance(receiver, TO_JSON, self.active_generics) == ''):
                    return self.builtin_method_value(node, receiver, member, binding, [JSON_TYPE])
            if receiver == 'string' and member.value == 'join':
                return self.builtin_method_value(node, receiver, member, binding, ['list[string]', 'string'])
            if self.records.base(receiver) == 'list' and member.value == 'append':
                return self.builtin_method_value(node, receiver, member, binding, [self.records.arguments(receiver).get(0), 'none'])
        let interface_layout = self.records.protocol_layout(receiver)
        if interface_layout is RecordLayout:
            return self.protocol_member(node, receiver, member, interface_layout, binding)
        if (member.kind == 'CallExpression' and member.value == 'to_json' and
            not receiver.starts_with('$') and self.records.protocol_layout(TO_JSON) is RecordLayout and
            self.records.value_conformance(receiver, TO_JSON, self.active_generics) == ''):
            if member.children.len() != 0:
                self.error(member.token, 'E0306', `'to_json' expects 0 arguments, got {member.children.len()}`)
                return ''
            self.annotate(member, JSON_TYPE, '@json-value')
            self.annotate(node, JSON_TYPE, binding_index=binding)
            return JSON_TYPE
        if member.kind == 'CallExpression' and member.value == 'clone':
            if not receiver.starts_with('$') or self.records.covers(receiver, 'Cloneable', self.active_generics):
                return self.clone_member(node, receiver, member, binding)
        if member.kind == 'CallExpression' and member.value == 'compare' and not receiver.starts_with('$'):
            if self.records.orderable(receiver, self.active_generics):
                let inferred = self.provided_compare(member, receiver)
                self.annotate(node, inferred, binding_index=binding)
                return inferred
            if text_scalar(receiver) or self.records.base(receiver) in ['tuple', 'tuple...']:
                let shown = self.records.shown(receiver, source_types=true)
                self.error(member.token, 'E0362', `Type '{shown}' has no members`)
                return ''
        if member.kind == 'CallExpression' and member.value in ['equals', 'hash'] and not receiver.starts_with('$'):
            let fields = self.records.get(receiver)
            if (not receiver.starts_with('ptr[') and
                (fields is not RecordLayout or fields.field(member.value) is None)):
                let inferred = self.equality_member(member, receiver)
                self.annotate(node, inferred, binding_index=binding)
                return inferred
        if receiver.starts_with('ptr[') or receiver == 'cstring' and not self.records.contains(receiver):
            return self.pointer_member(node, receiver, member, binding)
        if member.kind == 'CallExpression' and member.value in ['add', 'subtract', 'multiply', 'divide', 'negate']:
            let bound = match member.value:
                'add' => 'Addable'
                'subtract' => 'Subtractable'
                'multiply' => 'Multipliable'
                'divide' => 'Divisible'
                _ => 'Negatable'
            let matrix = (self.records.base(receiver) == 'Matrix' and member.value != 'negate' and
                          self.records.value_conformance(receiver, bound, self.active_generics) == '')
            let base = refinement_storage(receiver)
            if base != receiver and numeric_type(base):
                return self.provided_arithmetic_member(node, member, base, binding, expected)
            if (matrix or numeric_type(receiver) or self.records.record_arithmetic(receiver, member.value) is Signature or
                self.records.covers(receiver, bound, self.active_generics)):
                return self.provided_arithmetic_member(node, member, receiver, binding, expected)
        let raw = refinement_storage(receiver)
        if member.kind == 'CallExpression' and text_scalar(raw):
            let shape = text_method(raw, member.value, member.children.len(), member.token)
            if shape is Signature:
                return self.text_member(node, raw, member, shape, binding)
            if member.value == 'to_string':
                return self.provided_text_member(node, receiver, member, binding)
            if (text_method('string', member.value, member.children.len(), member.token) is Signature or
                text_method('char', member.value, member.children.len(), member.token) is Signature):
                if raw in ['string', 'char', 'float32', 'float64']:
                    self.error(member.token, 'E0362', `Unknown {raw} member '{member.value}'`)
                else:
                    self.error(node.token, 'E0362', `Type '{raw}' has no members`)
                return ''

        if (member.kind == 'CallExpression' and member.value == 'to_string' and
            (self.composite_text_kind(receiver) or self.records.base(receiver) == 'Matrix')):
            let layout = self.records.get(receiver)
            if layout is not RecordLayout or layout.field(member.value) is None:
                return self.provided_text_member(node, receiver, member, binding)

        let family = self.records.base(receiver)
        if (member.kind == 'CallExpression' and member.value in ['iter', 'reversed'] and
            (family in ['list', 'array', 'tuple...', 'string', 'range'] or family in ['map', 'set', 'Iterator'] and member.value == 'iter')):
            if member.children.len() != 0:
                self.error(member.token, 'E0306', `{member.value} expects no arguments`)
                return ''
            let element = self.iterator_element(receiver)
            if not self.check_iteration_element(element, member.token):
                return ''
            let result = self.records.apply_type('Iterator', [element])
            self.annotate(member, result, '@collection-iterator')
            self.annotate(node, result, binding_index=binding)
            return result
        if family == 'Matrix' and member.kind == 'CallExpression':
            return self.matrix_member(node, receiver, member, binding, expected)
        if family == 'Option':
            self.error(node.token, 'E0362', `Type '{self.records.shown(receiver, source_types=true)}' has no members`)
            return ''
        if family == 'tuple' and member.kind == 'CallExpression' and member.value == 'len':
            if member.children.len() != 0:
                self.error(member.token, 'E0306', 'len expects no arguments')
                return ''
            self.annotate(member, 'int64', '@tuple-length', receiver)
            self.annotate(node, 'int64', binding_index=binding)
            return 'int64'
        if family == 'tuple...' and member.kind == 'CallExpression' and member.value in ['contains', 'get', 'len']:
            let element = self.records.arguments(receiver).get(0)
            if member.value == 'contains' and not self.require_equality(element, member.token):
                return ''
            let shape = collection_method('list', member.value, element, element, member.children.len(), member.token)
            if shape is Signature:
                shape.name := member.value
                let result = self.call_signature(member, shape, '')
                self.annotate(member, result, '@collection', receiver)
                self.annotate(node, result, binding_index=binding)
                return result
        if raw in ['string', 'char', 'float32', 'float64']:
            # A method that is read without a call is a value, which is not an unknown member.
            if member.kind != 'CallExpression' and receiver != 'string':
                for count in 0..3:
                    if text_method(raw, member.value, count, member.token) is Signature:
                        self.skip(member.token)
                        return ''
            self.error(member.token, 'E0362', `Unknown {raw} member '{member.value}'`)
            return ''
        if family not in ['list', 'set', 'map', 'array']:
            let result = self.record_member(receiver, member, node.token, expected)
            self.annotate(node, result, binding_index=binding)
            return result
        let noun = family in ['map', 'array'] ? family : 'collection'
        if member.value == 'to_string':
            self.skip(member.token)
            return ''
        if member.kind != 'CallExpression':
            let item = self.records.arguments(receiver).get(0)
            for count in 0..3:
                if collection_method(family, member.value, item, item, count, member.token) is Signature:
                    self.skip(member.token)
                    return ''
            self.error(member.token, 'E0362', `Unknown {noun} member '{member.value}'`)
            return ''
        # The reference lets a clause change the contents of the values an operation gives it.
        if (binding >= 0 and not self.bindings.get(binding).mutable and
            not self.bindings.get(binding).pattern_name and
            not self.bindings.get(binding).scope.ends_with('.handler') and mutates_collection(member.value)):
            self.error(node.token, 'E0366', `Cannot mutate constant {family} '{self.bindings.get(binding).name}'`)
            return ''
        let types = self.records.arguments(receiver)
        let element = types.get(0)
        if family == 'list' and member.value == 'sort':
            return self.list_sort(node, member, receiver, element, binding)
        if family == 'list' and member.value == 'search':
            return self.list_search(node, member, receiver, element, binding)
        let value = family == 'map' ? types.get(1) : element
        let map_contains = family == 'map' and member.value == 'contains'
        let mode = 'key'
        let arguments = member.children
        if family in ['list', 'array', 'map', 'set']:
            for argument in member.children:
                if argument.kind == 'SpreadExpression':
                    arguments := []
                    if not self.callable_operands(member, arguments):
                        return ''
                    break
        if map_contains:
            mode := self.map_selector_mode(member, arguments)
            if mode == '':
                return ''
            if arguments.len() == 2:
                let index = map_needle_index(arguments)
                let part = arguments.get(1 - index)
                if part.kind != 'NamedArgument' or part.value == 'by':
                    arguments := [arguments.get(index)]
        for argument in arguments:
            if argument.kind in ['SpreadExpression', 'TypeArguments']:
                self.skip(argument.token)
                return ''
        let needle = map_contains and mode == 'value' ? value : element
        if member.value == 'contains' and not self.require_equality(needle, member.token):
            return ''
        let only_fallback = (family == 'map' and member.value == 'get' and arguments.len() == 1 and
                             arguments.get(0).kind == 'NamedArgument' and arguments.get(0).value != 'key')
        let supplied = only_fallback ? 2 : arguments.len()
        let shape = collection_method(family, member.value, needle, value, supplied, member.token, by_value=map_contains and mode == 'value')
        if shape is not Signature:
            if member.value == 'get_or':
                self.skip(member.token)
                return ''
            self.error(member.token, 'E0362', `Unknown {noun} member '{member.value}'`)
            return ''
        let returns = shape.return_type
        if returns == 'option:element':
            returns := self.records.apply_type('Option', [value])
        else if returns == 'list:key':
            returns := self.records.apply_type('list', [element])
        else if returns == 'list:value':
            returns := self.records.apply_type('list', [value])
        let signature = Signature(shape.name, member.token, shape.parameters, shape.parameter_types,
                                  returns, [], self.empty_generics)
        if arguments.len() == shape.parameter_types.len() and (family == 'map' and (member.value in ['set', 'get', 'remove'] or map_contains and mode == 'key') or family == 'set' and member.value in ['add', 'remove', 'contains']):
            let first = arguments.get(0)
            let reversed = family == 'map' and arguments.len() == 2 and first.kind == 'NamedArgument' and first.value != 'key'
            let argument = collection_argument(arguments.get(reversed ? 1 : 0))
            let actual = self.key_hint(element, argument)
            if actual == '' or not self.check_key_conversion(element, actual, argument):
                return ''
        let implicit_absent = family == 'map' and member.value == 'get' and self.records.base(value) == 'Option' and arguments.len() == 1
        if arguments.len() != shape.parameter_types.len() and shape.parameter_types.len() == 0:
            self.error(member.token, 'E0306', `{shape.name} expects no arguments`)
            return ''
        if member.value == 'contains' or family in ['list', 'array'] and member.value == 'get' and arguments.len() == 1:
            signature.name := member.value
        let inferred = self.call_signature(Node(member.kind, member.value, member.token, arguments), signature, '')
        let actual = implicit_absent and inferred != '' ? value : inferred
        let lowering = implicit_absent ? 'absent-fallback' : map_contains and member.children.len() == 2 ? `contains-{mode}` : ''
        self.annotate(member, actual, '@collection', receiver, variant=lowering)
        self.annotate(node, actual, binding_index=binding)
        return actual

    fn require_equality(self, kind: string, token: Token) -> bool:
        if text_scalar(kind) or kind == 'none' or kind.starts_with('$'):
            return true
        let message = `Cannot compare values of type {self.records.shown(kind, source_types=true)}`
        return self.check_equality_parts(kind, token, message, {})

    fn check_equality_parts(self, kind: string, token: Token, message: string, seen: set[string]) -> bool:
        if not seen.add(kind) or self.records.specialization_grows(kind):
            return true
        let owner = self.records.root_method(kind, 'equals')
        if owner is ClassLayout:
            let display = self.records.shown(kind, source_types=true)
            let help = 'Declare it as `fn equals(self, other: Self) -> bool`, or give the method another name'
            let method = owner.methods.get('equals')
            if not self.records.has_core_method(kind, 'equals'):
                let note = `'{display}.equals' does not have the signature that the built-in operation calls`
                if method is ClassMethod and method.signature.effects.len() != 0:
                    let names: list[string] = []
                    for identity in method.signature.effects:
                        let parts = identity.split('.')
                        names.append(parts.get(parts.len() - 1))
                    note := `'{display}.equals' performs {', '.join(names)}, and the runtime calls it where no handler can run`
                self.error(token, 'E0300', message, note=note, help=help)
                return false
            if method is ClassMethod:
                let note = `'{display}.equals' performs Blocking, and the runtime calls it where no handler can run`
                self.checked_methods.append(CheckedMethodUse(method.signature, token, 'E0300', message, note, help))
            return true
        let layout = self.records.get(kind)
        if layout is RecordLayout:
            let bindings = self.records.bindings(layout, kind)
            for field in layout.fields:
                if not self.check_equality_parts(self.records.substitute(field.kind, bindings), token, message, seen):
                    return false
        else if self.records.base(kind) in ['list', 'set', 'map', 'tuple', 'tuple...', 'array', 'Option', 'Result', 'Union']:
            for argument in self.records.arguments(kind):
                if not self.check_equality_parts(argument, token, message, seen):
                    return false
        return true

    fn checked_collection(self, kind: string, token: Token) -> string:
        let ambiguity = self.records.contained_union_issue(kind, token)
        if ambiguity is AnalysisIssue:
            return self.annotation_issue(ambiguity)
        let issue = self.records.collection_key_issue(kind, token)
        if issue is AnalysisIssue:
            return self.annotation_issue(issue)
        if self.records.has_complex_list(kind):
            self.error(token, 'E0381', 'Complex values are not supported as collection elements')
            return ''
        let signature = self.current_signature
        if signature is Signature and kind.contains('$') and not signature.type_uses.contains(kind):
            if self.gadt_equalities.len() == 0:
                signature.type_uses.append(kind)
            else:
                let constraints: list[tuple[string, string]] = []
                for parameter, required in self.gadt_equalities:
                    constraints.append((parameter, required))
                let use = (kind, constraints)
                if not signature.arm_collections.contains(use):
                    signature.arm_collections.append(use)
        return kind

    fn coalesce_expression(self, node: Node, expected: string) -> string:
        # Only the first left operand runs unconditionally.
        let first = self.option_storage_type(node.children.get(0))
        let fields = self.branch_fields()
        self.conditional_value_depth += 1
        let result = self.coalesce_chain(node, expected, first)
        self.conditional_value_depth -= 1
        self.restore_fields(fields)
        return result

    fn coalesce_chain(self, node: Node, expected: string, first: string) -> string:
        let sites: list[Node] = []
        let payloads: list[string] = []
        let places: list[string] = []
        let kinds: list[string] = []
        let current = node
        let left = first
        # Every left operand can end the chain. Intersect those exits as
        # we go so a later write cannot restore a fact lost on an earlier exit.
        let exits = self.copy_integers()
        let place = expected
        loop current.kind == 'CoalesceExpression':
            if left == '':
                return ''
            if self.records.base(left) != 'Option':
                self.error(current.token, 'E0300', 'Left operand of ?? must be Option')
                return ''
            let payload = self.records.arguments(left).get(0)
            loop self.records.base(place) == 'Option':
                place := self.records.arguments(place).get(0)
            let kind = (place.starts_with('.refined.') and self.records.accepts(place, payload) ? place : refinement_storage(payload))
            sites.append(current)
            payloads.append(payload)
            places.append(place)
            kinds.append(kind)
            place := self.is_open(kind) ? place : kind
            current := current.children.get(1)
            if current.kind == 'CoalesceExpression':
                left := self.option_storage_type(current.children.get(0))
                exits := self.common_integers([exits, self.known_integers], self.bindings.len())
        let actual = self.expression_type(current, place)
        self.known_integers := self.common_integers([exits, self.known_integers], self.bindings.len())
        let index = sites.len()
        loop index > 0 and actual != '':
            index -= 1
            let site = sites.get(index)
            actual := self.coalesce_result(site, payloads.get(index), places.get(index), kinds.get(index), actual)
            if index != 0 and actual != '':
                if self.is_open(actual):
                    self.open_literals.set(self.open_literal_site(site), actual)
                self.annotate(site, actual)
        return actual

    fn coalesce_result(self, node: Node, payload: string, place: string, kind: string, actual: string) -> string:
        let fallback = node.children.get(1)
        if self.is_open(kind):
            let target = place != '' ? place : actual
            kind := self.close_type(kind, target)
            self.close_literal(node.children.get(0), self.records.apply_type('Option', [kind]))
        if self.is_open(actual):
            actual := self.close_type(actual, kind)
            self.close_literal(fallback, actual)
        if payload == 'Unknown':
            return payload
        if not self.fits_narrow_literal(kind, fallback):
            return ''
        if not self.can_store(kind, actual, fallback):
            self.error(fallback.token, 'E0300', 'Fallback type of ?? must match Option payload',
                       note=`The Option payload is {self.records.shown(kind, source_types=true)}`)
            return ''
        return kind

    fn generator_type(self) -> string:
        let signature = self.current_signature
        return signature is Signature and self.lambda_depth == 0 ? signature.generator_element : ''

    fn iterator_element(self, source: string) -> string:
        return self.records.builtin_iteration_member(source)

    # A choice between freshly constructed lists can build a single
    # element representation. A variable may alias a list and cannot.
    fn collect_written_lists(self, node: Node, sites: list[Node]) -> bool:
        sites.append(node)
        if node.kind == 'ListLiteral':
            return true
        if node.kind == 'Parenthesized':
            return self.collect_written_lists(node.children.get(0), sites)
        if node.kind not in ['MatchExpression', 'TernaryExpression']:
            return false
        for index in 1..node.children.len():
            let child = node.children.get(index)
            let arm = node.kind == 'MatchExpression' ? child.children.get(child.children.len() - 1) : child
            if not self.collect_written_lists(arm, sites):
                return false
        return true

    fn spread_list_choice(self, item: Node, source: string) -> string:
        let sites: list[Node] = []
        if not self.collect_written_lists(item.children.get(0), sites):
            self.error(item.token, 'E0300', 'List spread requires a list source')
            return ''
        let elements: list[string] = []
        for member in self.records.arguments(source):
            if self.records.base(member) != 'list':
                self.error(item.token, 'E0300', 'List spread requires a list source')
                return ''
            elements.append(self.records.arguments(member).get(0))
        let element = self.join_match_types(elements)
        if element == '':
            element := self.join_disjoint_branches(elements, item.token)
        if element == '':
            return ''
        let target = self.records.apply_type('list', [element])
        for site in sites:
            self.place_enum_choice(site, target)
        self.annotate(item, target)
        return element

    fn list_spread_type(self, item: Node, expected_element: string, anchor: Token) -> string:
        let expected = expected_element == '' ? '' : self.records.apply_type('list', [expected_element])
        let expression = item.children.get(0)
        let source = self.expression_type(expression, expected)
        if source == '':
            return ''
        let layout = self.classes.get(self.records.base(source))
        if layout is ClassLayout:
            source := self.class_iterator(expression, source, layout, 'iter', 'List spread requires a list or an iterable source')
            if source == '':
                return ''
        let bound = self.records.iteration_bound_element(source, CORE_ITERABLE, self.active_generics)
        if bound != '':
            source := self.records.apply_type('Iterator', [bound])
        let family = self.records.base(source)
        if refinement_storage(source) == 'string' or family in ['list', 'set', 'array', 'range', 'tuple...', 'Iterator']:
            let element = self.iterator_element(source)
            if (self.records.base(expected_element) == 'PureCallable' and self.records.base(element) == 'Callable' and
                self.records.arguments(expected_element) == self.records.arguments(element)):
                self.error(anchor, 'E0393', 'This function is not pure: its type does not end with `& {}`',
                           note='A pure function is needed because the type that receives it ends with `& {}`')
                return ''
            let storage = refinement_storage(element)
            let selected = element
            if storage != element:
                if expected_element == '':
                    selected := storage
                else if self.records.accepts(expected_element, element) and storage == refinement_storage(expected_element):
                    selected := expected_element
            if not self.check_iteration_element(element, anchor):
                return ''
            if family == 'Iterator':
                if not self.accepts_pipeline_failure():
                    self.error(item.token, 'E0369', 'A spread of an iterator requires a return type Result[..., PipelineError] or Result[..., Error]')
                    return ''
                if self.finally_depth != 0:
                    self.error(item.token, 'E0300', 'try in finally requires an exhaustive catch')
                    return ''
            self.annotate(item, self.records.apply_type('list', [selected]))
            return selected
        if family == 'map':
            self.error(item.token, 'E0300', 'List spread requires a list source',
                       help='Spread `iter(values)` for its entries, or `values.keys()`')
        else if family == 'Union':
            return self.spread_list_choice(item, source)
        else if family == 'Matrix' or source.starts_with('$'):
            self.skip(item.token)
        else:
            self.error(item.token, 'E0300', 'List spread requires a list source')
        return ''

    fn class_membership_type(self, node: Node, needle: Node, held: string) -> string:
        if held.starts_with('$'):
            let actual = self.expression_type(needle)
            if actual != '':
                let name = self.records.shown(held)
                let item = self.records.shown(actual, source_types=true)
                self.error(node.token, 'E0300', `Cannot check membership of {item} in {name}`,
                           help=`Give '{name}' a bound such as [{name}: Container[{item}]]`)
            return ''
        let original = held
        let member = Node('CallExpression', 'contains', node.token, [needle])
        if self.records.junction(held):
            held := self.junction_receiver_class(held, member, node.token)
            if held == '':
                self.skip(node.token)
                return ''
        let layout = self.classes.get(self.records.base(held))
        if layout is not ClassLayout:
            self.skip(node.token)
            return ''
        let owner = self.find_class_owner(layout, 'contains', true)
        let method = owner is ClassLayout ? owner.methods.get('contains') : None
        let has_shape = (method is ClassMethod and not method.is_static and
                         method.signature.parameter_types.len() == 1 and method.signature.return_type == 'bool')
        let shown = self.records.shown(held, source_types=true)
        if not has_shape:
            let actual = self.expression_type(needle)
            if actual == '':
                return ''
            let message = `Cannot check membership of {self.records.shown(actual)} in {shown}`
            let note = method is ClassMethod ? `'{shown}.contains' does not have the signature that the built-in operation calls` : ''
            let declaration = '`fn contains(self, value: T) -> bool`'
            let help = method is ClassMethod ? `Declare it as {declaration}, or give the method another name` :
                `Declare {declaration} in '{layout.node.value}'`
            self.error(node.token, 'E0300', message, note=note, help=help)
            return ''
        if method is not ClassMethod or owner is not ClassLayout:
            return ''
        if not self.can_access_class_member(owner, method.public, member, 'method'):
            return ''
        let signature = self.member_signature(held, owner, method)
        let wanted = signature.parameter_types.get(0)
        if signature.generics.names.len() != 0 or self.records.holds_task(wanted):
            self.skip(node.token)
            return ''
        let actual = self.expression_type(needle, wanted)
        if actual == '' or not self.fits_narrow_literal(wanted, needle):
            return ''
        let placed = self.record_numeric_literal(wanted, actual, needle)
        if placed == '':
            return ''
        let distributed = (self.records.junction(actual) and not self.records.junction(wanted) and
                           self.junction_argument_fits(wanted, actual, needle, 0))
        if not distributed and not self.can_store(wanted, placed, needle):
            self.error(needle.token, 'E0307', `Argument 1 expects {self.records.shown(wanted)}, got {self.records.shown(actual)}`)
            return ''
        let message = `Cannot check membership of {self.records.shown(actual)} in {shown}`
        let operation = '`in`'
        if signature.effects.len() != 0:
            self.error(node.token, 'E0300', message, note=`'{shown}.contains' performs {self.displayed_text_effects(signature)}, and {operation} cannot`,
                       help='Call the method: `values.contains(x)`')
            return ''
        let note = `'{shown}.contains' performs Blocking, and {operation} cannot`
        self.checked_methods.append(CheckedMethodUse(method.signature, node.token, 'E0300', message,
            note=note, help='Call the method: `values.contains(x)`'))
        let operands = distributed ? [actual, original] : [original]
        let result = self.junction_call_result(operands, 'bool', 0)
        self.annotate(node, result, '@class-membership', owner.name, variant=original)
        return result

    fn check_iteration_element(self, kind: string, token: Token) -> bool:
        if self.records.contains_complex(kind):
            self.error(token, 'E0381', 'Complex values are not supported as collection elements')
            return false
        let signature = self.current_signature
        if signature is Signature and kind.contains('$') and not signature.iteration_uses.contains(kind):
            signature.iteration_uses.append(kind)
        return true

    fn common_text_receiver(self, receiver: string, depth: int64) -> string:
        if depth >= 32:
            return ''
        if not self.records.junction(receiver):
            let raw = refinement_storage(receiver)
            return text_scalar(raw) ? raw : ''
        let common = ''
        for part in self.records.arguments(receiver):
            let scalar = self.common_text_receiver(part, depth + 1)
            if scalar == '' or common != '' and common != scalar:
                return ''
            common := scalar
        return common
