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
        if not is_c_scalar(pointee) and not is_c_pointer(pointee):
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
        let arguments = self.records.bindings(interface_layout, receiver)
        if member.kind == 'CallExpression':
            let method = interface_layout.methods.get(member.value)
            if method is not ClassMethod:
                self.error(member.token, 'E0362', `Unknown member '{member.value}' on '{interface_layout.name}'`)
                return ''
            let parameters: list[string] = []
            for kind in method.signature.parameter_types:
                parameters.append(self.records.substitute(kind, arguments))
            let returns = self.records.substitute(method.signature.return_type, arguments)
            if method.is_static or returns.contains('$Self') or parameters.contains('$Self'):
                self.skip(member.token)
                return ''
            let signature = Signature(member.value, member.token, method.signature.parameters, parameters, returns, [], self.empty_generics)
            let output = self.call_signature(member, signature, '')
            self.annotate(member, output, '@protocol-method', receiver)
            self.annotate(node, output, binding_index=binding)
            return output
        let field = interface_layout.field(member.value)
        if field is not RecordField:
            self.error(member.token, 'E0362', `Unknown member '{member.value}' on '{interface_layout.name}'`)
            return ''
        if member.children.len() != 0:
            self.skip(member.token)
            return ''
        let kind = self.records.substitute(field.kind, arguments)
        self.annotate(member, kind)
        self.annotate(node, kind, binding_index=binding)
        return kind

    fn value_member(self, node: Node, receiver: string, member: Node, binding: int64) -> string:
        if receiver.starts_with('ptr[') or receiver == 'cstring' and not self.records.contains(receiver):
            return self.pointer_member(node, receiver, member, binding)
        let interface_layout = self.records.protocol_layout(receiver)
        if interface_layout is RecordLayout and interface_layout.name == self.records.base(receiver):
            return self.protocol_member(node, receiver, member, interface_layout, binding)
        if member.kind == 'CallExpression' and receiver in ['string', 'char', 'float32', 'float64']:
            let shape = text_method(receiver, member.value, member.children.len(), member.token)
            if shape is Signature:
                return self.text_member(node, receiver, member, shape, binding)

        let family = self.records.base(receiver)
        if family not in ['list', 'set', 'map', 'array']:
            let result = self.record_member(receiver, member, node.token)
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
            if member.value in ['sort', 'search', 'get_or']:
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
        let owner = self.records.root_method(kind, 'equals')
        if owner is ClassLayout and not self.records.has_core_method(kind, 'equals'):
            let display = self.records.shown(kind)
            self.error(token, 'E0300', `Cannot compare values of type {display}`,
                note=`'{display}.equals' does not have the signature that the built-in operation calls`,
                help='Declare it as `fn equals(self, other: Self) -> bool`, or give the method another name')
            return false
        return true

    fn checked_collection(self, kind: string, token: Token) -> string:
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
        return base in ['Iterator', 'list', 'set', 'array', 'range', 'tuple...'] ? self.records.arguments(source).get(0) : ''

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
        if given.get(1) == 'Unknown':
            return given.get(0)
        let required = self.records.arguments(self.expected_return).get(1)
        if required == 'sigil_module_3_std_8_language_4_core___Error':
            if self.records.contains_class(given.get(1)):
                self.skip(node.token)
                return ''
            let reason = given.get(1) == PIPELINE_ERROR_KIND ? '' : self.records.error_conformance(given.get(1))
            if reason != '':
                self.error(node.token, 'E0305', reason)
                return ''
        else if not self.records.accepts(required, given.get(1)):
            self.error(node.token, 'E0300', 'try expression error type is incompatible with enclosing Result')
            return ''
        return given.get(0)

    fn safe_member_expression(self, node: Node) -> string:
        let receiver = self.expression_type(node.children.get(0))
        if receiver == '':
            return ''
        if self.records.base(receiver) != 'Option':
            self.error(node.token, 'E0300', 'Receiver of ?. must be Option')
            return ''
        let selector = node.children.get(1)
        let value = self.record_member(self.records.arguments(receiver).get(0), selector, selector.token)
        if value == '' or self.records.base(value) == 'Option':
            return value
        return self.records.apply_type('Option', [value])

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
        let placed = self.record_numeric_literal(required, actual, value)
        if required == 'int8' and not self.fits_narrow_literal(required, value):
            return ''
        if required == 'sigil_module_3_std_8_language_4_core___Error':
            if self.records.contains_class(placed):
                self.skip(value.token)
                return ''
            let reason = self.records.error_conformance(placed)
            if reason != '':
                self.error(value.token, 'E0305', reason)
                return ''
        else if not self.can_store(required, placed, value):
            self.error(value.token, 'E0307', `{node.value} payload {placed} is not assignable to {required}`)
            return ''
        return expected

    fn conditional_value(self, node: Node, expected: string) -> string:
        let condition = self.expression_type(node.children.get(0))
        if condition == '':
            return ''
        if not self.records.accepts('bool', condition):
            self.error(node.token, 'E0300', 'Ternary condition requires bool')
            return ''
        let hint = self.records.junction(expected) ? expected : ''
        let previous = self.copy_narrowing(self.narrowed)
        self.apply_condition_facts(node.children.get(0), true)
        let left = self.expression_type(node.children.get(1), hint)
        let positive = self.copy_narrowing(self.narrowed)
        self.narrowed := previous
        self.apply_condition_facts(node.children.get(0), false)
        let right = self.expression_type(node.children.get(2), hint)
        self.narrowed := self.common_narrowing([positive, self.narrowed])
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
        if left == 'none' or right == 'none':
            let payload = left == 'none' ? right : left
            return self.records.base(payload) == 'Option' ? payload : self.records.apply_type('Option', [payload])
        self.skip(node.token)
        return ''

    fn bind_pattern(self, node: Node, subject: string, names: PatternBindings) -> bool:
        if not names.add(PatternBinding { name: node.value, kind: subject, token: node.token }):
            self.error(node.token, 'E0360', `Pattern name '{node.value}' is bound more than once`)
            return false
        self.annotate(node, subject)
        return true

    fn pattern_literal(self, node: Node, subject: string) -> string:
        let actual = self.infer_expression(node, '')
        if actual == '':
            return ''
        let integer = signed_integer_literal(node)
        let rank = argument_rank(node)
        let type_name = actual
        if integer is not None and subject in ['int8', 'int32', 'int64', 'float32', 'float64']:
            if not self.fits_narrow_literal(subject, node):
                return ''
            type_name := subject
        else if rank == 1 and floating_type(actual) and floating_type(subject):
            type_name := subject
        self.annotate(node, type_name)
        return type_name

    fn range_pattern(self, pattern: Node, subject: string) -> bool:
        if not (subject in ['int8', 'int32', 'int64']):
            self.error(pattern.token, 'E0300', 'Range pattern requires an integer subject')
            return false
        let lower = pattern.children.get(0)
        let upper = pattern.children.get(1)
        let lower_type = self.pattern_literal(lower, subject)
        let upper_type = self.pattern_literal(upper, subject)
        if lower_type == '' or upper_type == '':
            return false
        if lower_type != subject or upper_type != subject:
            self.error(pattern.token, 'E0300', 'Match range endpoints must match the integer subject type')
            return false
        let start = signed_integer_literal(lower)
        let stop = signed_integer_literal(upper)
        if start is None or stop is None:
            self.error(pattern.token, 'E0376', 'Match range endpoints must be integer constants')
            return false
        if (start ?? 0) > (stop ?? 0):
            self.error(pattern.token, 'E0376', 'Match range start must not exceed its end')
            return false
        return true

    fn alternative_pattern(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        let common = PatternBindings()
        if not self.check_pattern(pattern.children.get(0), subject, common):
            return false
        for index in 1..pattern.children.len():
            let alternative = PatternBindings()
            if not self.check_pattern(pattern.children.get(index), subject, alternative):
                return false
            if not common.agrees(alternative):
                self.error(pattern.token, 'E0376', 'OR pattern alternatives must define the same bindings')
                return false
        for binding in common.ordered:
            if not names.add(binding):
                self.error(pattern.token, 'E0360', `Pattern name '{binding.name}' is bound more than once`)
                return false
        return true

    fn record_pattern(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        let layout = self.records.get(subject)
        let written = self.records.get(pattern.value)
        if layout is RecordLayout and written is RecordLayout and layout.name == written.name:
            return self.record_pattern_fields(pattern, subject, layout, names)
        self.skip(pattern.token)
        return false

    fn record_pattern_fields(self, pattern: Node, subject: string, layout: RecordLayout, names: PatternBindings) -> bool:
        let fields: set[string] = {}
        let arguments = self.records.bindings(layout, subject)
        for field in pattern.children:
            if field.kind == 'RestPattern':
                if field.value != '_':
                    if self.records.owner_of_variant(layout.name) is not None:
                        self.error(field.token, 'E0376', 'A variant pattern cannot name the rest of the fields')
                    else:
                        self.skip(field.token)
                    return false
                continue
            if fields.contains(field.value):
                self.error(field.token, 'E0360', `Record field '{field.value}' appears more than once`)
                return false
            fields.add(field.value)
            let entry = layout.field(field.value)
            if entry is RecordField:
                let kind = self.records.substitute(entry.kind, arguments)
                if not self.check_pattern(field.children.get(0), kind, names):
                    return false
            else:
                let message = self.records.owner_of_variant(layout.name) is not None ? `Unknown variant field '{field.value}'` : `Unknown record field '{field.value}'`
                self.error(field.token, 'E0308', message)
                return false
        return true

    fn enum_pattern(self, pattern: Node, subject: string, enumeration: EnumLayout, names: PatternBindings, selects_member: bool) -> Option[bool]:
        if not (pattern.kind in ['IdentifierPattern', 'ShorthandPattern', 'BareStructPattern', 'StructPattern']):
            return None
        let variant = variant_name(pattern)
        let layout = self.records.get(enumeration.records.get(variant, ''))
        if pattern.value.contains('.'):
            let written = self.records.get(pattern.value)
            if written is RecordLayout:
                let owner = self.records.owner_of_variant(written.name)
                if owner is EnumLayout and owner.name != enumeration.name:
                    self.error(pattern.token, 'E0300', `'{pattern.value}' is a variant of {owner.source_name}, and the subject is {enumeration.name}`)
                    return false
                if owner is None:
                    self.error(pattern.token, 'E0376', `'{pattern.value}' is a type, not a variant`)
                    return false
            else:
                let parts = pattern.value.split('.')
                let _ = parts.pop()
                let owner = self.records.enum_type('.'.join(parts))
                if owner is EnumLayout:
                    self.error(pattern.token, 'E0362', `Enum '{owner.source_name}' has no variant '{variant}'`)
                else:
                    self.error(pattern.token, 'E0361', `Unknown variant '{pattern.value}'`)
                return false
        if layout is RecordLayout:
            if pattern.kind == 'ShorthandPattern':
                self.error(pattern.token, 'E0324', `'{variant}' names the field and a variant of {enumeration.name}`)
                return false
            if pattern.kind == 'StructPattern' and layout.fields.len() == 0:
                self.error(pattern.token, 'E0308', `Variant '{layout.source_name}' has no fields`)
                return false
            self.annotate(pattern, subject, variant=variant, selects_member=selects_member)
            let record_type = self.records.apply_type(layout.name, self.records.arguments(subject))
            return self.record_pattern_fields(pattern, record_type, layout, names)
        if pattern.kind == 'StructPattern':
            self.error(pattern.token, 'E0362', `Enum '{enumeration.source_name}' has no variant '{variant}'`)
            return false
        return None

    fn union_members(self, held: string) -> list[string]:
        let members = self.records.arguments(held)
        if self.records.base(held) == 'Option' and self.records.base(members.get(0)) == 'Union':
            return self.records.arguments(members.get(0))
        return members

    fn type_test(self, node: Node) -> string:
        let held = self.option_storage_type(node.children.get(0))
        if held == '':
            return ''
        let family = self.records.base(held)
        if family not in ['Union', 'Option']:
            if numeric_type(held) or held in ['bool', 'string', 'char', 'byte', 'none']:
                self.error(node.token, 'E0323', `Type test requires a union, Option or protocol subject, got {held}`)
            else:
                self.skip(node.token)
            return ''
        let type_node = node.children.get(1)
        let requested = self.annotation(type_node)
        if requested == '':
            return ''
        let variants = self.union_members(held)
        let selected = self.records.base(requested) == 'Union' ? self.records.arguments(requested) : [requested]
        for member in selected:
            if not variants.contains(member):
                self.error(type_node.token, 'E0322', `{self.records.shown(requested)} is not a member of {self.records.shown(held)}`)
                return ''
        self.annotate(node, 'bool', '@type-test', requested)
        return 'bool'

    fn union_pattern(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        let variants = self.union_members(subject)
        if pattern.kind == 'TypePattern':
            let annotation = pattern.children.get(1)
            let selected = self.annotation(annotation)
            if selected == '':
                return false
            let cases = self.records.base(selected) == 'Union' ? self.records.arguments(selected) : [selected]
            for kind in cases:
                if not variants.contains(kind):
                    self.error(annotation.token, 'E0322', `{self.records.shown(selected)} is not a member of {self.records.shown(subject)}`)
                    return false
            self.annotate(pattern, selected, selects_member=true)
            return self.check_pattern(pattern.children.get(0), selected, names)
        if pattern.kind == 'NoneLiteral':
            if self.records.base(subject) == 'Option':
                self.annotate(pattern, subject)
                return true
            self.error(pattern.token, 'E0322', `None is not a member of {self.records.shown(subject)}`)
            return false
        if pattern.kind == 'RangePattern':
            let signed = signed_integer_literal(pattern.children.get(0))
            let upper = signed_integer_literal(pattern.children.get(1))
            if signed is None or upper is None:
                self.skip(pattern.token)
                return false
            let preferred = fits_int32(signed ?? 0) and fits_int32(upper ?? 0) ? 'int32' : 'int64'
            let selected = self.pattern_union_member(variants, preferred, pattern.children.get(0))
            if selected == '' or not integer_type(selected):
                self.error(pattern.token, 'E0322', `No member of {self.records.shown(subject)} holds a {preferred} literal`)
                return false
            self.annotate(pattern, selected, selects_member=true)
            return self.range_pattern(pattern, selected)
        if pattern.kind in ['IntegerLiteral', 'FloatLiteral', 'ComplexLiteral', 'CharLiteral', 'ByteLiteral',
                            'StringLiteral', 'BooleanLiteral', 'UnaryExpression']:
            let actual = self.infer_expression(pattern, '')
            if actual == '':
                return false
            let selected = self.pattern_union_member(variants, actual, pattern)
            if selected == '':
                self.error(pattern.token, 'E0322', `No member of {self.records.shown(subject)} holds a {actual} literal`)
                return false
            if self.pattern_literal(pattern, selected) == '':
                return false
            self.annotate(pattern, selected, selects_member=true)
            return true
        self.skip(pattern.token)
        return false

    fn pattern_union_member(self, variants: list[string], actual: string, pattern: Node) -> string:
        if variants.contains(actual):
            return actual
        for candidate in ['int32', 'int64', 'float32', 'float64', 'complex']:
            if variants.contains(candidate) and self.records.accepts(candidate, actual):
                return candidate
        if variants.contains('int8') and self.can_store('int8', actual, pattern):
            return 'int8'
        for kind in variants:
            if self.records.accepts(kind, actual):
                return kind
        return ''

    fn whole_member_pattern(self, pattern: Node) -> bool:
        if irrefutable(pattern):
            return true
        if pattern.kind in ['StructPattern', 'TuplePattern']:
            for child in pattern.children:
                if child.kind == 'RestPattern':
                    continue
                let nested = child.kind == 'MapEntry' ? child.children.get(0) : child
                if not self.whole_member_pattern(nested):
                    return false
            return true
        return false

    fn covered_member(self, candidate: string, patterns: list[Node], literal_coverage: bool = true) -> bool:
        let positive = false
        let negative = false
        for pattern in patterns:
            if irrefutable(pattern):
                return true
            if pattern.kind == 'TypePattern' and self.whole_member_pattern(pattern.children.get(0)):
                let kind = self.annotation(pattern.children.get(1))
                if kind == candidate or (self.records.base(kind) == 'Union' and self.records.arguments(kind).contains(candidate)):
                    return true
            if candidate == 'bool' and pattern.kind == 'BooleanLiteral':
                positive := positive or pattern.value == 'true'
                negative := negative or pattern.value == 'false'
        return literal_coverage and positive and negative

    fn covers_union(self, subject: string, patterns: list[Node]) -> bool:
        if self.records.base(subject) == 'Option':
            let absent = false
            for pattern in patterns:
                if irrefutable(pattern):
                    return true
                absent := absent or pattern.kind == 'NoneLiteral'
            if not absent:
                return false
        for candidate in self.union_members(subject):
            if not self.covered_member(candidate, patterns):
                return false
        return true
