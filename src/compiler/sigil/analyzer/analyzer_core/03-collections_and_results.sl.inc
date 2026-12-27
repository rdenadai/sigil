    fn text_member(self, node: Node, receiver: string, member: Node, shape: Signature, binding: int64) -> string:
        let count = member.children.len()
        if shape.parameters.len() == 0 and count != 0:
            self.error(member.token, 'E0306', `{shape.name} expects no arguments`)
            return ''
        if receiver == 'string' and member.value in ['slice', 'pad_start', 'pad_end']:
            if count == 0:
                let required = shape.parameters.get(0)
                self.error(member.token, 'E0306', `Missing required argument '{required.value}'`)
                return ''
            if count > 2:
                self.error(member.token, 'E0306', 'Function expects at most 2 arguments')
                return ''
        for argument in member.children:
            if argument.kind == 'NamedArgument' and shape.name == 'float.to_string':
                continue
            if argument.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']:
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
        let actual = self.call_signature(member, signature, '')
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

    fn protocol_member(self, node: Node, receiver: string, member: Node, interface_layout: RecordLayout, binding: int64) -> string:
        if member.kind == 'CallExpression':
            let method = interface_layout.methods.get(member.value)
            if method is not ClassMethod:
                if member.value in ['equals', 'hash'] and interface_layout.field(member.value) is None:
                    let result = self.equality_member(member, receiver)
                    self.annotate(node, result, binding_index=binding)
                    return result
                self.error(member.token, 'E0362', `Unknown member '{member.value}' on '{interface_layout.source_name}'`)
                return ''
            if method.is_static or method.signature.asynchronous and method.signature.return_type.contains('$Self'):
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
            self.error(member.token, 'E0362', `Unknown member '{member.value}' on '{interface_layout.source_name}'`)
            return ''
        if member.children.len() != 0:
            self.skip(member.token)
            return ''
        let kind = self.records.substitute(field.kind, self.records.bindings(interface_layout, receiver))
        self.annotate(member, kind)
        self.annotate(node, kind, binding_index=binding)
        return kind

    fn value_member(self, node: Node, receiver: string, member: Node, binding: int64, expected: string = '') -> string:
        if member.kind == 'ClassMemberAccess' and member.children.len() == 0:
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
            if (not self.records.is_callable_kind(receiver) and not receiver.starts_with('ptr[') and
                (fields is not RecordLayout or fields.field(member.value) is None)):
                let inferred = self.equality_member(member, receiver)
                self.annotate(node, inferred, binding_index=binding)
                return inferred
        if receiver.starts_with('ptr[') or receiver == 'cstring' and not self.records.contains(receiver):
            return self.pointer_member(node, receiver, member, binding)
        let raw = refinement_storage(receiver)
        if member.kind == 'CallExpression' and text_scalar(raw):
            let shape = text_method(raw, member.value, member.children.len(), member.token)
            if shape is Signature:
                return self.text_member(node, raw, member, shape, binding)
            if member.value == 'to_string':
                return self.provided_text_member(node, receiver, member, binding)

        if member.kind == 'CallExpression' and member.value == 'to_string' and self.composite_text_kind(receiver):
            let layout = self.records.get(receiver)
            if layout is not RecordLayout or layout.field(member.value) is None:
                return self.provided_text_member(node, receiver, member, binding)

        let family = self.records.base(receiver)
        if family == 'Matrix' and member.kind == 'CallExpression':
            return self.matrix_member(node, receiver, member, binding, expected)
        if family == 'Option':
            self.error(node.token, 'E0362', `Type '{self.records.shown(receiver)}' has no members`)
            return ''
        if family not in ['list', 'set', 'map', 'array']:
            let result = self.record_member(receiver, member, node.token, expected)
            self.annotate(node, result, binding_index=binding)
            return result
        if member.kind != 'CallExpression' or member.value == 'to_string':
            self.skip(member.token)
            return ''
        if (binding >= 0 and not self.bindings.get(binding).mutable and
            not self.bindings.get(binding).scope.ends_with('.catch') and mutates_collection(member.value)):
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
        if map_contains and arguments.len() == 2:
            let mode_argument = arguments.get(1)
            if mode_argument.kind == 'NamedArgument' and mode_argument.value != 'by':
                self.skip(mode_argument.token)
                return ''
            let written = mode_argument.kind == 'NamedArgument' ? mode_argument.children.get(0) : mode_argument
            loop written.kind == 'Parenthesized' and written.children.len() == 1:
                written := written.children.get(0)
            let selector = written.kind == 'ClassMemberAccess' and written.value == 'MapPart' and written.children.len() == 1
            let hidden = self.lookup('MapPart') >= 0 or self.records.enum_type('MapPart') is not None or self.imported_name('MapPart')
            if not selector or hidden:
                self.error(written.token, 'E0344', `map.contains argument 'by' must be written as MapPart.Key or MapPart.Value`)
                return ''
            let part = written.children.get(0)
            if part.value not in ['Key', 'Value'] or part.children.len() != 0:
                self.error(written.token, 'E0344', `map.contains argument 'by' must be written as MapPart.Key or MapPart.Value`)
                return ''
            mode := part.value.lower()
            arguments := [arguments.get(0)]
        for argument in arguments:
            if argument.kind in ['SpreadExpression', 'NamedArgument', 'TypeArguments']:
                self.skip(argument.token)
                return ''
        let needle = map_contains and mode == 'value' ? value : element
        if member.value == 'contains' and not self.require_equality(needle, member.token):
            return ''
        let shape = collection_method(family, member.value, needle, value, arguments.len(), member.token)
        if shape is not Signature:
            let noun = family == 'map' ? 'map' : 'collection'
            if member.value == 'get_or':
                self.skip(member.token)
                return ''
            self.error(member.token, 'E0362', `Unknown {noun} member '{member.value}'`)
            return ''
        if map_contains and arguments.len() != 1:
            self.skip(member.token)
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
            let argument = arguments.get(0)
            let actual = self.key_hint(element, argument)
            if actual == '' or not self.check_key_conversion(element, actual, argument):
                return ''
        let implicit_absent = family == 'map' and member.value == 'get' and self.records.base(value) == 'Option' and member.children.len() == 1
        if arguments.len() != shape.parameter_types.len():
            self.skip(member.token)
            return ''
        let inferred = self.call_signature(Node(member.kind, member.value, member.token, arguments), signature, '')
        let actual = implicit_absent and inferred != '' ? value : inferred
        let lowering = implicit_absent ? 'absent-fallback' : map_contains and member.children.len() == 2 ? `contains-{mode}` : ''
        self.annotate(member, actual, '@collection', receiver, variant=lowering)
        self.annotate(node, actual, binding_index=binding)
        return actual

    fn require_equality(self, kind: string, token: Token) -> bool:
        if text_scalar(kind) or kind == 'none' or kind.starts_with('$'):
            return true
        let message = `Cannot compare values of type {self.records.shown(kind)}`
        return self.check_equality_parts(kind, token, message, {})

    fn check_equality_parts(self, kind: string, token: Token, message: string, seen: set[string]) -> bool:
        if not seen.add(kind) or self.records.specialization_grows(kind):
            return true
        let owner = self.records.root_method(kind, 'equals')
        if owner is ClassLayout:
            if not self.records.has_core_method(kind, 'equals'):
                let display = self.records.shown(kind)
                self.error(token, 'E0300', message,
                    note=`'{display}.equals' does not have the signature that the built-in operation calls`,
                    help='Declare it as `fn equals(self, other: Self) -> bool`, or give the method another name')
                return false
            self.require_nonblocking_method(kind, 'equals', token, 'E0300', message)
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
        let ambiguity = self.records.refinement_union_issue(kind, token)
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
            signature.type_uses.append(kind)
        return kind

    fn coalesce_expression(self, node: Node) -> string:
        let left = self.option_storage_type(node.children.get(0))
        if left == '':
            return ''
        if self.records.base(left) != 'Option':
            self.error(node.token, 'E0300', 'Left operand of ?? must be Option')
            return ''
        let payload = self.records.arguments(left).get(0)
        let fallback = node.children.get(1)
        let actual = self.expression_type(fallback, payload)
        if actual == '':
            return ''
        # The right side may run conditionally. Drop its compile-time facts.
        self.known_integers := {}
        if payload == 'Unknown':
            return payload
        if not self.fits_narrow_literal(payload, fallback):
            return ''
        if not self.can_store(payload, actual, fallback):
            self.error(fallback.token, 'E0300', 'Fallback type of ?? must match Option payload')
            return ''
        return payload

    fn generator_type(self) -> string:
        let signature = self.current_signature
        return signature is Signature and self.lambda_depth == 0 ? signature.generator_element : ''

    fn iterator_element(self, source: string) -> string:
        if source == 'string':
            return 'char'
        let base = self.records.base(source)
        if base == 'map':
            return self.records.apply_type('Entry', self.records.arguments(source))
        return base in ['Iterator', 'list', 'set', 'array', 'range', 'tuple...'] ? self.records.arguments(source).get(0) : ''

    fn list_spread_type(self, item: Node, expected_element: string) -> string:
        let expected = expected_element == '' ? '' : self.records.apply_type('list', [expected_element])
        let source = self.expression_type(item.children.get(0), expected)
        if source == '':
            return ''
        let family = self.records.base(source)
        if source == 'string' or family in ['list', 'set', 'array', 'range', 'tuple...', 'Iterator']:
            let element = self.iterator_element(source)
            if not self.check_iteration_element(element, item.token):
                return ''
            if family == 'Iterator':
                if self.records.base(self.expected_return) != 'Result' or self.records.arguments(self.expected_return).get(1) not in [PIPELINE_ERROR_KIND, 'sigil_module_3_std_8_language_4_core___Error']:
                    self.error(item.token, 'E0369', 'A spread of an iterator requires a return type Result[..., PipelineError] or Result[..., Error]')
                    return ''
                if self.finally_depth != 0:
                    self.error(item.token, 'E0300', 'try in finally requires an exhaustive catch')
                    return ''
            self.annotate(item, self.records.apply_type('list', [element]))
            return element
        if family == 'map':
            self.error(item.token, 'E0300', 'List spread requires a list source',
                       help='Spread `iter(values)` for its entries, or `values.keys()`')
        else if (family in ['Matrix', 'Union'] or
                 source.starts_with('$') or self.core_class_method(source, 'iter') is not None):
            self.skip(item.token)
        else:
            self.error(item.token, 'E0300', 'List spread requires a list source')
        return ''

    fn class_membership_type(self, node: Node, needle: Node, held: string) -> string:
        let layout = self.classes.get(self.records.base(held))
        if layout is not ClassLayout or self.constructor and not self.allow_constructor_dispatch(node.token):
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
        let member = Node('CallExpression', 'contains', node.token, [needle])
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
        if not self.can_store(wanted, placed, needle):
            self.error(needle.token, 'E0307', `Argument 1 expects {self.records.shown(wanted)}, got {self.records.shown(actual)}`)
            return ''
        let message = `Cannot check membership of {self.records.shown(actual)} in {shown}`
        let operation = '`in`'
        let note = `'{shown}.contains' performs Blocking, and {operation} cannot`
        self.checked_methods.append(CheckedMethodUse(method.signature, node.token, 'E0300', message,
            note=note, help='Call the method: `values.contains(x)`'))
        self.class_memberships.add(purity_site(node))
        self.annotate(node, 'bool', '@class-membership', owner.name, variant=held)
        return 'bool'

    fn check_iteration_element(self, kind: string, token: Token) -> bool:
        if self.records.contains_complex(kind):
            self.error(token, 'E0381', 'Complex values are not supported as collection elements')
            return false
        let signature = self.current_signature
        if signature is Signature and kind.contains('$') and not signature.iteration_uses.contains(kind):
            signature.iteration_uses.append(kind)
        return true

    fn yield_statement(self, node: Node) -> None:
        let wanted = self.generator_type()
        let delegates = node.kind == 'YieldFromStatement'
        let label = delegates ? 'yield from' : 'yield'
        if wanted == '':
            if self.current_class != '' or self.lambda_depth != 0:
                self.skip(node.token)
                return
            let message = self.in_async_function() ? 'yield is not allowed in an async function' : `{label} is only allowed in a function body`
            self.error(node.token, 'E0326', message)
            return
        if self.finally_depth != 0:
            self.error(node.token, 'E0326', `{label} is not allowed inside finally`)
            return
        let operand = node.children.get(0)
        let actual = self.expression_type(operand, delegates ? '' : wanted)
        if actual == '':
            return
        let kind = delegates ? self.iterator_element(actual) : actual
        if kind == '':
            self.error(operand.token, 'E0300', `yield from requires an Iterator or a source accepted by iter(), not {self.records.shown(actual)}`)
            return
        if delegates and not self.check_iteration_element(kind, node.token):
            return
        if delegates ? kind != wanted : not self.can_store(wanted, kind, operand):
            let help = delegates ? `Delegate to a source of {wanted} values` : `Yield a value of type {wanted}`
            self.error(operand.token, 'E0300', `Cannot yield {self.records.shown(kind)} from a generator of Iterator[{wanted}]`, help=help)
            return
        if delegates:
            self.annotate(node, 'none', '@yield-source', kind)
        else:
            self.annotate(node, 'none')

    fn iterator_callback(self, node: Node) -> string:
        let name = node.value
        let reducing = name == 'reduce'
        let terminal = reducing or name == 'each'
        let count: int64 = reducing ? 3 : 2
        let arguments: list[Node] = []
        let anchors: list[Token] = []
        let spread = false
        for argument in node.children:
            if argument.kind == 'SpreadExpression':
                let value = argument.children.get(0)
                if value.kind != 'TupleLiteral':
                    self.skip(argument.token)
                    return ''
                spread := true
                for item in value.children:
                    arguments.append(item)
                    anchors.append(argument.token)
            else if argument.kind in ['NamedArgument', 'TypeArguments']:
                self.skip(argument.token)
                return ''
            else:
                arguments.append(argument)
                anchors.append(argument.token)
        if arguments.len() != count:
            self.error(node.token, 'E0306', `{name} expects {count} argument(s), got {arguments.len()}`,
                       help=`Provide {count} arguments`)
            return ''
        let source = self.expression_type(arguments.get(0))
        if source == '':
            return ''
        let element = self.iterator_element(source)
        if element == '':
            let detail = terminal ? '' : ' as its first argument'
            self.error(node.token, 'E0307', `{name} expects an iterable source{detail}`)
            return ''
        if not self.check_iteration_element(element, node.token):
            return ''
        let seed = reducing ? self.expression_type(arguments.get(1)) : 'none'
        if seed == '':
            return ''
        let callback = arguments.get(count - 1)
        let anchor = anchors.get(count - 1)
        if callback.kind == 'Identifier' and self.lookup(callback.value) < 0:
            let index = self.functions.get(callback.value, -1)
            let target = index < 0 ? self.imported_functions.get(callback.value) : self.signatures.get(index)
            if target is Signature:
                if terminal:
                    self.track_blocking_call(node, target)
                else if target.effects.len() > 0 or target.blocking:
                    self.error(anchor, 'E0375', `{name} callback must be effect-set pure`)
                    return ''
        let parts = reducing ? [seed, element, seed] : [element, name == 'filter' ? 'bool' : (terminal ? 'none' : '')]
        let contextual = self.records.apply_type('Callable', parts)
        let kind = self.expression_type(callback, contextual)
        if kind == '':
            return ''
        let types = self.records.arguments(kind)
        if not self.records.is_callable_kind(kind) or types.len() != count:
            self.error(anchor, 'E0307', `{name} expects a {reducing ? 'binary' : 'unary'} callback`)
            return ''
        let required = callable_effects(kind)
        if terminal:
            for requirement in required:
                if requirement == 'Blocking':
                    if self.in_async_function():
                        self.error(node.token, 'E0374', 'Blocking call in async fn would stop every Task')
                        return ''
                else:
                    if self.finally_depth != 0:
                        self.error(node.token, 'E0375', 'finally cannot suspend')
                        return ''
                    if not self.require_effect(requirement, node.token):
                        return ''
            if reducing and (types.get(0) != seed or types.get(1) != element):
                self.error(anchor, 'E0307', 'reduce callback parameters do not match seed and element types')
                return ''
            if reducing and types.get(2) != seed:
                self.error(anchor, 'E0307', 'reduce callback must return the accumulator type')
                return ''
            if not reducing and (types.get(0) != element or types.get(1) != 'none'):
                self.error(anchor, 'E0307', 'each callback must be T -> None')
                return ''
            let result = self.records.apply_type('Result', [seed, PIPELINE_ERROR_KIND])
            if spread:
                self.annotate(node, result, '@builtin-spread')
            return result
        if required.len() != 0:
            self.error(anchor, 'E0375', `{name} callback must be effect-set pure`)
            return ''
        if types.get(0) != element:
            self.error(anchor, 'E0307', `{name} callback parameter does not match element type`)
            return ''
        let result = types.get(1)
        if name == 'transform' and result == 'none':
            self.error(anchor, 'E0307', 'transform callback must return a value')
            return ''
        if name == 'filter' and result != 'bool':
            self.error(anchor, 'E0307', 'filter callback must return bool')
            return ''
        if not self.check_iteration_element(result, callback.token):
            return ''
        let output = self.records.apply_type('Iterator', [name == 'filter' ? element : result])
        if spread:
            self.annotate(node, output, '@builtin-spread')
        return output

    fn iterator_call(self, node: Node) -> string:
        let builtin = node.value
        let expected: int64 = builtin in ['take', 'skip'] ? 2 : 1
        if node.children.len() != expected:
            self.error(node.token, 'E0306', `{builtin} expects {expected} argument(s), got {node.children.len()}`)
            return ''
        let argument = node.children.get(0)
        let source = self.expression_type(argument)
        if source == '':
            return ''
        if builtin == 'iter':
            let layout = self.classes.get(self.records.base(source))
            if layout is ClassLayout:
                return self.class_iterator(node, source, layout, 'iter', 'iter expects an iterable source', 'E0307')
        let element = self.iterator_element(source)
        if builtin == 'next':
            if self.records.base(source) != 'Iterator':
                self.error(node.token, 'E0307', 'next expects Iterator')
                return ''
        else if element == '':
            if builtin == 'iter':
                self.error(node.token, 'E0307', 'iter requires a variadic tuple, list, set, array, range, or string')
            else:
                self.skip(node.token)
            return ''
        if self.records.base(source) != 'Iterator' and not self.check_iteration_element(element, node.token):
            return ''
        if builtin == 'next' or builtin == 'to_list':
            let contents = self.records.apply_type(builtin == 'next' ? 'Option' : 'list', [element])
            return self.records.apply_type('Result', [contents, PIPELINE_ERROR_KIND])
        if expected == 2:
            let count = node.children.get(1)
            let kind = self.expression_type(count)
            if kind not in ['int8', 'int32', 'int64']:
                self.error(count.token, 'E0307', `{builtin} expects an integer count`)
                return ''
            let known = self.integer_constant(count)
            if (known ?? 0) < 0:
                self.skip(count.token)
                return ''
        return self.records.apply_type('Iterator', [element])

    fn reversed_call(self, node: Node) -> string:
        if node.children.len() != 1 or node.children.get(0).kind == 'NamedArgument':
            self.error(node.token, 'E0306', 'reversed expects exactly one value')
            return ''
        let source = node.children.get(0)
        if source.kind == 'SpreadExpression':
            self.error(node.token, 'E0381', 'reversed cannot spread its argument')
            return ''
        if source.kind == 'TypeArguments':
            self.skip(node.token)
            return ''
        let kind = self.expression_type(source)
        if kind == '':
            return ''
        let family = self.records.base(kind)
        if kind == 'string' or family in ['list', 'array', 'range', 'tuple...']:
            let element = self.iterator_element(kind)
            return self.check_iteration_element(element, node.token) ? self.records.apply_type('Iterator', [element]) : ''
        let layout = self.classes.get(family)
        if layout is ClassLayout:
            return self.class_iterator(node, kind, layout, 'reversed', `reversed does not support {self.records.shown(kind)}`, 'E0307')
        if kind.starts_with('$') or self.records.protocol_layout(kind) is RecordLayout:
            self.skip(node.token)
            return ''
        let help = family == 'Matrix' ? 'Use `to_flat_list()` for its elements, or `to_rows()` for its rows' :
                   'Use a list, an array, a tuple[T, ...], a string, or a range'
        self.error(node.token, 'E0307', `reversed does not support {self.records.shown(kind)}`, help=help)
        return ''

    fn in_async_function(self) -> bool:
        let signature = self.current_signature
        return signature is Signature and signature.asynchronous and self.lambda_depth == 0 and not self.checking_default

    fn task_builtin(self, node: Node) -> string:
        let name = node.value
        if node.children.len() != 1 or node.children.get(0).kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']:
            self.error(node.token, 'E0306', `{name} expects one positional Task argument`)
            return ''
        if name == 'spawn' and not self.in_async_function():
            self.error(node.token, 'E0374', 'spawn is only valid inside async fn')
            return ''
        let kind = self.expression_type(node.children.get(0))
        if kind == '':
            return ''
        if self.records.base(kind) != 'Task':
            self.error(node.token, 'E0307', `{name} expects a Task, got {self.records.shown(kind)}`)
            return ''
        let result = name == 'spawn' ? kind : 'none'
        self.annotate(node, result, '@task-builtin', name)
        return result

    fn await_task(self, node: Node) -> string:
        if not self.in_async_function():
            self.error(node.token, 'E0374', 'await is only valid inside async fn')
            return ''
        if self.finally_depth != 0:
            self.error(node.token, 'E0374', 'await is not allowed inside finally')
            return ''
        let task = self.expression_type(node.children.get(0))
        if task == '':
            return ''
        if self.records.base(task) != 'Task':
            self.error(node.token, 'E0300', `await expects a Task, got {self.records.shown(task)}`)
            return ''
        return self.records.arguments(task).get(0)

    fn try_expression(self, node: Node, expected: string) -> string:
        if self.finally_depth != 0:
            self.error(node.token, 'E0300', 'try in finally requires an exhaustive catch')
            return ''
        let returns_result = self.records.base(self.expected_return) == 'Result'
        let hint = expected
        if returns_result and expected != '' and self.records.base(expected) != 'Result':
            hint := self.records.apply_type('Result', [expected, self.records.arguments(self.expected_return).get(1)])
        let operand = node.children.get(0)
        let source = self.expression_type(operand, hint)
        if source == '':
            return ''
        if self.records.base(source) != 'Result':
            self.error(node.token, 'E0300', 'try expression requires Result value')
            return ''
        if not returns_result:
            self.error(node.token, 'E0300', 'try expression requires enclosing function to return Result')
            return ''
        let given = self.records.arguments(source)
        if given.get(1) in ['Unknown', self.records.arguments(self.expected_return).get(1)]:
            return given.get(0)
        let required = self.records.arguments(self.expected_return).get(1)
        if required == 'sigil_module_3_std_8_language_4_core___Error':
            let reason = given.get(1) == PIPELINE_ERROR_KIND ? '' : self.records.error_conformance(given.get(1))
            if reason != '':
                self.error(node.token, 'E0305', reason)
                return ''
        else if not self.records.accepts(required, given.get(1)):
            self.error(node.token, 'E0300', 'try expression error type is incompatible with enclosing Result')
            return ''
        return given.get(0)

    fn safe_member_expression(self, node: Node, expected: string) -> string:
        let receiver = self.option_storage_type(node.children.get(0))
        if receiver == '':
            return ''
        if self.records.base(receiver) != 'Option':
            self.error(node.token, 'E0300', 'Receiver of ?. must be Option')
            return ''
        let selector = node.children.get(1)
        let inner = self.records.arguments(receiver).get(0)
        let layout = self.classes.get(self.records.base(inner))
        self.conditional_value_depth += 1
        let value = layout is ClassLayout ? self.class_member(node, layout, selector, -1, receiver_kind=inner, expected=expected) :
                    self.record_member(inner, selector, selector.token, expected)
        self.conditional_value_depth -= 1
        if value == '':
            return ''
        let result = self.records.base(value) == 'Option' ? value : self.records.apply_type('Option', [value])
        self.annotate(node, result, '@safe-member')
        return result

    fn open_result_issue(self, node: Node, kind: string) -> Option[AnalysisIssue]:
        if self.records.base(kind) != 'Result' or not self.records.arguments(kind).contains('Unknown'):
            return None
        if node.kind != 'CallExpression' or (node.value != 'Ok' and node.value != 'Err'):
            return None
        let missing = node.value == 'Ok' ? 'error' : 'success'
        return AnalysisIssue { token: node.token, code: 'E0373', message: `Cannot infer the {missing} type of '{node.value}'` }

    fn result_constructor(self, node: Node, expected: string) -> string:
        let arguments: list[Node] = []
        for argument in node.children:
            if argument.kind == 'NamedArgument':
                self.error(argument.token, 'E0306', `'{node.value}' takes no named arguments`)
                return ''
            if argument.kind == 'SpreadExpression':
                self.skip(argument.token)
                return ''
            if argument.kind != 'TypeArguments':
                arguments.append(argument)
        if arguments.len() != 1:
            self.error(node.token, 'E0306', `{node.value} expects one argument`)
            return ''
        let ok = node.value == 'Ok'
        let typed = self.records.base(expected) == 'Result'
        let kinds = typed ? self.records.arguments(expected) : []
        let value = arguments.get(0)
        let required = typed ? kinds.get(ok ? 0 : 1) : ''
        let actual = self.expression_type(value, required)
        if actual == '':
            return ''
        if not typed:
            let kind = self.records.apply_type('Result', ok ? [actual, 'Unknown'] : ['Unknown', actual])
            let issue = self.open_result_issue(node, kind)
            if issue is AnalysisIssue:
                self.open_results.append(issue)
            return kind
        return self.check_result_payload(node.value, value, actual, required) ? expected : ''

    fn needs_collection_context(self, node: Node, direct: bool = false) -> bool:
        let value = node
        loop value.kind == 'Parenthesized':
            value := value.children.get(0)
        if not direct and value.kind == 'TernaryExpression':
            return self.needs_collection_context(value.children.get(1)) and self.needs_collection_context(value.children.get(2))
        return value.kind in ['ListLiteral', 'ArrayLiteral', 'MapLiteral', 'SetLiteral'] and value.children.len() == 0

    fn collection_context(self, expected: string) -> string:
        let payload = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : expected
        return self.records.base(payload) in ['list', 'array', 'map', 'set'] ? payload : ''

    fn conditional_value(self, node: Node, expected: string) -> string:
        let condition = self.expression_type(node.children.get(0))
        if condition == '':
            return ''
        if not self.records.accepts('bool', condition):
            self.error(node.token, 'E0300', 'Ternary condition requires bool')
            return ''
        let wide_choice = expected in ['@wide-float', 'float64'] and self.is_numeric_choice(node, 'float64')
        let hint = (wide_choice ? '@wide-float' :
                    self.records.junction(expected) or self.records.base(expected) == 'Result' ? expected : '')
        let collection_hint = self.collection_context(expected)
        let left_arm = node.children.get(1)
        let right_arm = node.children.get(2)
        let left_empty = self.needs_collection_context(left_arm)
        let right_empty = self.needs_collection_context(right_arm)
        let arm_hint = collection_hint != '' and (left_empty or right_empty) ? collection_hint : hint
        let defer_left = left_empty and arm_hint == '' and not right_empty
        let previous = self.copy_narrowing(self.narrowed)
        self.apply_condition_facts(node.children.get(0), true)
        let left = defer_left ? '' : self.expression_type(left_arm, arm_hint)
        let positive = self.copy_narrowing(self.narrowed)
        self.narrowed := previous
        self.apply_condition_facts(node.children.get(0), false)
        let right_context = right_empty and arm_hint == '' ? left : arm_hint
        let right = self.expression_type(right_arm, right_context)
        let negative = self.narrowed
        if defer_left and right != '':
            self.narrowed := positive
            left := self.expression_type(left_arm, right)
        self.narrowed := self.common_narrowing([positive, negative])
        if left == 'none' and node.children.get(1).kind == 'CallExpression':
            self.error(node.children.get(1).token, 'E0300', 'This branch of the ternary has no value')
            return ''
        if right == 'none' and node.children.get(2).kind == 'CallExpression':
            self.error(node.children.get(2).token, 'E0300', 'This branch of the ternary has no value')
            return ''
        if left == '' or right == '':
            return ''
        if left == 'none' and right == 'none':
            self.error(node.token, 'E0373', 'Ternary result cannot be none')
            return ''
        let left_junction = self.records.junction(left)
        let right_junction = self.records.junction(right)
        if left_junction != right_junction:
            self.error(node.token, 'E0382', 'Ternary branches must both be junctions or both be scalar values')
            return ''
        if left_junction:
            let mode = self.records.base(left)
            if mode != self.records.base(right):
                self.error(node.token, 'E0382', 'Ternary junction branches must use the same mode')
                return ''
            if hint != '':
                if not self.records.accepts(hint, left) or not self.records.accepts(hint, right):
                    self.error(node.token, 'E0382', `Ternary branch type is not allowed by expected junction type {hint}`)
                    return ''
                return hint
            let members: list[string] = []
            for member in self.records.arguments(left):
                members.append(member)
            for member in self.records.arguments(right):
                members.append(member)
            return self.records.apply_type(mode, members)
        if left == right:
            return left
        if self.records.base(left) == 'Result':
            let joined = self.close_result_choices([left_arm, right_arm], [left, right], node.token)
            if joined is string:
                return joined
        if numeric_type(left) and numeric_type(right):
            for kind in ['complex', 'float64', 'float32', 'int64', 'int32', 'int8', 'byte']:
                if left == kind or right == kind:
                    return kind
        if left == 'none' or right == 'none':
            let payload = left == 'none' ? right : left
            return self.records.base(payload) == 'Option' ? payload : self.records.apply_type('Option', [payload])
        if self.records.base(left) == 'Option' and self.records.arguments(left).get(0) == right:
            return left
        if self.records.base(right) == 'Option' and self.records.arguments(right).get(0) == left:
            return right
        if self.errors.len() == 0 and self.unsupported is None:
            return self.join_disjoint_branches([left, right], node.token)
        return ''
