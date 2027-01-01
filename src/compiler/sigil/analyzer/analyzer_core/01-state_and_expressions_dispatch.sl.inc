    # Intermediate receivers and pipe inputs have no expected type. Complete
    # each one before dispatching the next stage, including its annotations.
    fn infer_chain(self, node: Node, expected: string) -> string:
        let pending: list[Node] = []
        let current = node
        loop current.children.get(0).kind == node.kind:
            pending.append(current)
            current := current.children.get(0)
        let errors = self.errors.len()
        let kind = self.expression_type(current)
        loop pending.len() > 0:
            let stage = pending.remove(pending.len() - 1)
            let hint = pending.len() == 0 ? expected : ''
            if node.kind == 'PipeExpression':
                kind := self.pipe_step(stage, hint, kind, errors)
            else:
                kind := self.receiver_step(stage, hint, kind)
            if pending.len() > 0:
                kind := self.finish_expression(stage, '', false, kind, false)
        return kind

    fn receiver_step(self, node: Node, expected: string, receiver: string) -> string:
        let member = node.children.get(1)
        let bound = self.bind_receiver_method(node, node.children.get(0), member, member.value, receiver, expected)
        if bound is string:
            return bound
        let layout = self.classes.get(self.records.base(receiver))
        if layout is ClassLayout:
            return self.class_member(node, layout, node.children.get(1), -1, receiver_kind=receiver, expected=expected)
        return receiver == '' ? '' : self.value_member(node, receiver, node.children.get(1), -1, expected)

    fn infer_nonbinary(self, node: Node, expected: string) -> string:
        if node.kind == 'ClassValueExpression':
            let kind = self.records.class_types.get(node.value, '')
            if kind != '':
                return self.records.apply_type('ClassValue', [kind])
            self.error(node.token, 'E0361', `Decorated class '{node.value}' is not declared`)
            return ''
        if node.kind == 'ClassDecoratorGuard':
            return self.expression_type(node.children.get(0), expected)
        if node.kind == 'DecoratorValue':
            if node.children.len() > 2:
                let missing_effect = node.children.get(2).value
                self.error(node.token, 'E0384', `The decorator does not declare that it takes a function with the effect '{missing_effect}'`,
                           help=''.join(['Add `& {', missing_effect, '}` to the type of its parameter, and to its result unless it handles the effect']))
                return ''
            if node.value != '':
                # A rejected promise does not invalidate the decorator's
                # callable type. Report it alongside other pure targets.
                self.impure_decorators.append(node)
            let target = self.annotation(node.children.get(0))
            let expression = node.children.get(1)
            if target == '':
                return ''
            # The last decorator expression receives the original routine.
            let at = node.children.get(0).token
            self.decorator_sites.set(`{at.line}:{at.column}`, expression.token)
            return self.check_decorator_signature(node, expression, target)
        if node.kind == 'TupleCallPart':
            return node.value
        if node.kind == 'DerivedDefaultValue':
            return node.value
        if node.kind == 'VerifiedRefinement':
            let actual = self.expression_type(node.children.get(0), refinement_storage(node.value))
            return actual == refinement_storage(node.value) ? node.value : ''
        if node.kind == 'ComptimeExpression':
            return self.comptime_expression(node)
        if node.kind == 'CustomNumericLiteral':
            return self.custom_numeric_type(node, node, false)
        if node.kind == 'NumericValuePlaceholder':
            self.errors.append(AnalysisIssue { token: node.token, code: 'E0371',
                                               message: '\'$value\' is only valid inside a literal declaration' })
            return ''
        if node.kind == 'IntegerLiteral':
            let value = integer_literal(node.value)
            if value is None:
                return self.large_integer_type(node, expected)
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
                if prefixed_component_bits(component) is int64:
                    return 'complex'
            else if finite_decimal(component) or fitting_decimal(component, 'float64'):
                return 'complex'
            self.error(node.token, 'E0300', 'Complex literal component is out of range for float64')
            return ''
        if node.kind == 'StringLiteral':
            let problem = string_escape_problem(node.value)
            if problem != '':
                self.error(node.token, 'E0380', `string literal has an {problem}`)
                return ''
            return 'string'
        if node.kind == 'EllipsisLiteral':
            self.annotate(node, 'ellipsis')
            return 'ellipsis'
        if node.kind == 'NoneLiteral':
            return 'none'
        if node.kind == 'Parenthesized' and node.children.len() == 1:
            return self.expression_type(node.children.get(0), expected)
        if node.kind == 'PipeExpression':
            return self.pipe_type(node, expected)
        if node.kind == 'AssertMatchesCall':
            return self.assertion_pattern(node)
        # The arm of a statement match can be an assertion.
        if node.kind == 'AssertStatement':
            let _ = self.statement(node)
            return 'none'
        if node.kind == 'CastExpression':
            return self.cast_expression(node)
        if node.kind == 'IndexedCall':
            return self.indexed_call(node, expected)
        if node.kind == 'RecordLiteral':
            return self.record_literal(node, expected)
        if node.kind == 'LambdaExpression':
            return self.lambda_type(node, expected)
        if node.kind == 'ClassMemberAccess' and node.children.len() >= 1:
            if node.children.len() == 2 and node.children.get(1).kind == 'TypeArguments' and (
                node.token.kind in ['ARRAY', 'LIST', 'TUPLE', 'SET', 'MAP'] or
                node.value == 'Option' or node.children.get(0).value == 'default' and
                (node.value in ['Matrix', 'Result'] or self.records.get(node.value) is RecordLayout)):
                return self.aggregate_static_member(node, expected)
            if self.before_instance and node.value in ['self', 'super']:
                self.error(node.token, 'E0361', `Undefined variable '{node.value}'`,
                           help=self.checking_static_initializer ? '' : 'The object does not exist yet: use a static method or the other parameters, or `self` in the body of `new`')
                return ''
            if node.value == 'super' and self.current_class != '':
                return self.super_method(node, expected)
            let receiver = self.lookup(node.value)
            let chained = self.chain_method_value(node, expected)
            if chained is string:
                return chained
            if receiver >= 0 and node.children.len() == 1:
                let declared = self.bindings.get(receiver).type_name
                let narrowed = self.narrowed.get(receiver, declared)
                let kind = self.gadt_kind(narrowed)
                let layout = self.classes.get(self.records.base(kind))
                let selected = node.children.get(0)
                if selected.kind == 'ClassMemberAccess' and selected.children.len() == 0:
                    let provided = self.provided_parameters(kind, selected.value, selected.token)
                    if provided is list[string]:
                        return self.bind_provided_method(node, Node('Identifier', node.value, node.token, []), selected,
                                                         `{node.value}.{selected.value}`, provided, expected)
                if kind == 'complex' and selected.kind != 'CallExpression':
                    self.error(node.token, 'E0362', `Type 'complex' has no members`)
                    return ''
                let result = (layout is ClassLayout ? self.class_member(node, layout, selected, receiver, receiver_kind=kind, expected=expected) :
                              kind == '' ? '' : self.value_member(node, kind, selected, receiver, expected))
                if narrowed != declared:
                    self.annotate(node, result, '@narrowed', binding_index=receiver, variant=kind)
                return result
            if receiver < 0 and node.children.len() == 1:
                let imported = self.imported_values.get(node.value)
                if imported is Binding:
                    self.annotate(Node('ImportedReceiver', node.value, node.token, []), imported.type_name, imported.module_name, imported.name)
                    let layout = self.classes.get(self.records.base(imported.type_name))
                    if layout is ClassLayout:
                        return self.class_member(node, layout, node.children.get(0), -1, receiver_kind=imported.type_name, expected=expected)
                    return self.value_member(node, imported.type_name, node.children.get(0), -1, expected)
            if receiver < 0 and node.children.len() == 1 and self.active_generics.names.contains(node.value):
                return self.generic_static_member(node, expected)
            if node.children.len() == 2 and node.children.get(1).kind == 'TypeArguments':
                if node.value == 'ptr' and self.builtin_pointer_name():
                    self.error(node.token, 'E0362', 'ptr[T] has no static members',
                               help='Write `ptr[T]()` for a null pointer and `pointer.is_null()` to test one')
                    return ''
                if receiver >= 0:
                    self.error(node.token, 'E0372', `Type arguments require a class, but '{node.value}' is not one`)
                    return ''
            if node.value == 'Self' and self.current_class != '' and node.children.len() == 1:
                let enclosing = self.classes.get(self.current_class)
                if enclosing is ClassLayout:
                    return self.class_member(node, enclosing, node.children.get(0), -1, on_class=true,
                                             receiver_kind=self.self_kind, expected=expected)
            let class_name = self.records.class_types.get(node.value, '')
            let layout = self.classes.get(class_name)
            if layout is ClassLayout:
                return self.class_namespace(node, node, layout, expected)
            if receiver < 0 and node.children.len() == 1:
                let refinement = self.records.named_refinement(node.value)
                if refinement is RefinementLayout:
                    return self.refinement_member(node, node.children.get(0), refinement, expected)
                if self.records.named_type(node.value):
                    let alias = match self.records.alias_type(node.value):
                        Ok(kind) => kind
                        Err(issue) => self.annotation_issue(issue)
                    let owner = self.classes.get(self.records.base(alias))
                    if owner is ClassLayout:
                        let access = Node(node.kind, node.value, node.token, [node.children.get(0), self.alias_arguments(node, alias)])
                        return self.class_namespace(node, access, owner, expected)
                    if self.records.has_primitive_static(alias):
                        return self.primitive_static_member(node, alias, expected)
                    if node.children.get(0).value == 'default' and self.records.get(alias) is RecordLayout:
                        let empty = Node('TypeArguments', '', node.token, [])
                        return self.aggregate_static_member(Node(node.kind, node.value, node.token, [node.children.get(0), empty]), expected)
                    if self.records.enum_type(alias) is EnumLayout:
                        let variant = self.enum_access(node, alias)
                        if variant is string:
                            return variant
                let record_layout = self.records.get(node.value)
                if record_layout is RecordLayout and record_layout.static_methods.get(node.children.get(0).value) is Signature:
                    return self.record_static_call(node, node.children.get(0), record_layout, expected)
                if record_layout is RecordLayout and node.children.get(0).value == 'default':
                    return self.missing_record_default(node.children.get(0), record_layout)
            let enumeration = self.enum_access(node, expected)
            if enumeration is not None:
                return enumeration ?? ''
            if node.children.len() == 1 and (self.module_paths.get(node.value) is not None or self.namespace_paths.contains(node.value)):
                return self.module_member(node, expected)
            let primitive = type_name(node.token.kind)
            if primitive != '' and node.children.len() == 1:
                return self.primitive_static_member(node, primitive, expected)
            if (receiver < 0 and self.records.builtin_function(node.value) and self.functions.get(node.value, -1) < 0 and
                    self.imported_functions.get(node.value) is None):
                self.error(node.token, 'E0362', `Type '{node.value}' has no members`)
                return ''
            if (receiver < 0 and self.functions.get(node.value, -1) < 0 and self.imported_functions.get(node.value) is None and
                    not self.records.builtin_function(node.value) and self.unresolved_name(node.value)):
                self.error(node.token, 'E0361', `Undefined variable '{node.value}'`)
                return ''
        if node.kind == 'ReceiverMember':
            let target = node.children.get(0)
            if target.kind == 'IndexExpression' and target.children.len() == 2:
                let root = target.children.get(0)
                if root.kind == 'Identifier' and root.value == 'ptr' and self.lookup('ptr') < 0:
                    self.error(root.token, 'E0362', 'ptr[T] has no static members',
                               help='Write `ptr[T]()` for a null pointer and `pointer.is_null()` to test one')
                    return ''
                let base = self.bracket_type(root)
                if base is Node and base.children.len() == 0 and self.lookup(root.value) < 0:
                    let owner = self.classes.get(self.records.class_types.get(base.value, ''))
                    let aggregate = node.children.get(1).value == 'default' and (
                        base.value in ['Option', 'Matrix'] or self.records.get(base.value) is RecordLayout)
                    if aggregate or owner is ClassLayout or self.records.enum_type(base.value) is not None:
                        let written = self.bracket_type(target.children.get(1))
                        if written is Node:
                            let types = Node('TypeArguments', '', base.token, [written])
                            let access = Node('ClassMemberAccess', base.value, base.token, [node.children.get(1), types])
                            if owner is ClassLayout:
                                return self.class_namespace(node, access, owner, expected)
                            if aggregate:
                                return self.aggregate_static_member(access, expected, origin=node)
                            return self.enum_access(access, expected, node) ?? ''
            let receiver = self.expression_type(node.children.get(0))
            return self.receiver_step(node, expected, receiver)
        if node.kind == 'Identifier' and node.children.len() == 1 and node.children.get(0).kind == 'TypeArguments':
            let binding = self.lookup(node.value)
            let routine = self.local_functions.get(binding)
            if routine is Signature:
                return self.local_function_reference(node, binding, routine)
            if binding >= 0 and self.records.junction(self.bindings.get(binding).type_name):
                self.error(node.token, 'E0372', 'Type arguments require a function')
                return ''
            if binding < 0 and node.value != 'main':
                let index = self.functions.get(node.value, -1)
                let candidate = index < 0 ? self.imported_functions.get(node.value) : self.signatures.get(index)
                if candidate is Signature and self.reject_worker_value(candidate, node):
                    return ''
                if candidate is Signature and candidate.c_import_name == '' and candidate.native_intrinsic == '':
                    return self.specialized_function_reference(node, candidate, node, expected=expected)
                if candidate is None and self.unresolved_name(node.value):
                    self.error(node.token, 'E0361', `Undefined variable '{node.value}'`)
                    return ''
        if node.kind == 'Identifier' and node.children.len() == 0:
            if self.before_instance and node.value == 'self':
                self.error(node.token, 'E0361', `Undefined variable 'self'`,
                           help=self.checking_static_initializer ? '' : 'The object does not exist yet: use a static method or the other parameters, or `self` in the body of `new`')
                return ''
            let binding = self.lookup(node.value)
            if binding == FAILED_BINDING:
                return ''
            if binding >= 0:
                let routine = self.local_functions.get(binding)
                if routine is Signature:
                    return self.local_function_reference(node, binding, routine)
                let original = self.bindings.get(binding).type_name
                let narrowed = self.narrowed.get(binding, original)
                let inferred = self.gadt_kind(narrowed)
                self.annotate(node, inferred, narrowed == original ? '' : '@narrowed', binding_index=binding)
                return inferred
            let imported = self.imported_values.get(node.value)
            if imported is Binding:
                self.annotate(node, imported.type_name, imported.module_name, imported.name)
                return imported.type_name
            let index = self.functions.get(node.value, -1)
            if self.records.class_types.get(node.value) is string or self.records.get(node.value) is RecordLayout or self.records.enum_type(node.value) is EnumLayout:
                let example = self.records.class_types.get(node.value) is string ? `{node.value}(...)` :
                              self.records.enum_type(node.value) is EnumLayout ? `{node.value}.Variant` : ''.join([node.value, ' { ... }'])
                let help = ''.join(['Write `', example, '` for a value, or `value is ', node.value, '` to test one'])
                self.error(node.token, 'E0300', `'{node.value}' names a type, not a value`, help=help)
                return ''
            if self.records.named_type(node.value):
                self.error(node.token, 'E0300', `'{node.value}' names a type, not a value`)
                return ''
            let candidate = index < 0 ? self.imported_functions.get(node.value) : self.signatures.get(index)
            if candidate is Signature and self.reject_worker_value(candidate, node):
                return ''
            if candidate is Signature and candidate.c_import_name != '':
                self.error(node.token, 'E0337', `C function '{candidate.c_import_name}' can only be called directly`,
                           help='Write a function that calls it in an unsafe: block, and use that function as the value')
                return ''
            if candidate is Signature and candidate.generics.names.len() == 0 and node.value != 'main':
                return self.named_function_value(node, candidate, expected)
            if candidate is Signature and candidate.generics.names.len() > 0:
                self.error(node.token, 'E0372', `Generic function '{node.value}' requires explicit specialization`)
                return ''
            if candidate is None and self.records.builtin_function(node.value):
                let help = ''.join(['Call `', node.value, '(...)`, or give a lambda that calls it'])
                self.error(node.token, 'E0371', `'{node.value}' can only be called: it is not a value`, help=help)
                return ''
            if candidate is None and self.unresolved_name(node.value):
                self.error(node.token, 'E0361', `Undefined variable '{node.value}'`)
                return ''
        if node.kind == 'ChainedComparisonExpression':
            return self.chained_comparison(node)
        if node.kind == 'UnaryExpression':
            let operand = node.children.get(0)
            if node.token.kind == '-' and operand.kind == 'CustomNumericLiteral':
                return self.custom_numeric_type(node, operand, true)
            let hint = self.refinement_storage_hint(expected)
            let real = self.floating_literal_target(hint)
            return self.unary_type(node, self.literal_arithmetic(node) and floating_type(real) ? real : '')
        if node.kind == 'RangeExpression':
            return self.range_type(node)
        if node.kind == 'StringTemplate':
            return self.string_template(node)
        if node.kind == 'JunctionLiteral':
            let payload = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : ''
            return self.junction_literal(node, self.records.junction(payload) ? payload : expected)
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
            # A single named type argument parses as an index. Resolve the
            # callable before treating a name as a type, to preserve a[i].
            let written = self.bracket_type(index)
            if written is Node:
                let arguments = Node('TypeArguments', '', node.token, [written])
                if receiver.kind == 'Identifier' and receiver.children.len() == 0:
                    let binding = self.lookup(receiver.value)
                    let routine = self.local_functions.get(binding)
                    let reference = Node('Identifier', receiver.value, receiver.token, [arguments])
                    if routine is Signature and routine.generics.names.len() != 0:
                        return self.local_function_reference(reference, binding, routine, origin=node)
                    if binding < 0:
                        let position = self.functions.get(receiver.value, -1)
                        let candidate = position < 0 ? self.imported_functions.get(receiver.value) : self.signatures.get(position)
                        if candidate is Signature and candidate.generics.names.len() != 0 and candidate.native_intrinsic == '':
                            return self.specialized_function_reference(reference, candidate, node, expected=expected)
                if receiver.kind == 'ClassMemberAccess' and receiver.children.len() == 1:
                    let selected = self.module_specialization(receiver, arguments, node, expected)
                    if selected is string:
                        return selected
            let before_receiver = self.errors.len()
            let source = self.expression_type(receiver)
            if source == '' and self.errors.len() > before_receiver:
                let _ = self.expression_type(node.children.get(1))
                return ''
            if self.records.junction(source):
                let before_index = self.errors.len()
                let index = self.expression_type(node.children.get(1))
                if index == '' and self.errors.len() == before_index:
                    return ''
                if index == '' or not integer_type(index):
                    self.error(node.token, 'E0300', 'Junction index must be an integer')
                    return ''
                return source
            if self.records.base(source) in ['tuple', 'list', 'map', 'set', 'array']:
                self.error(node.token, 'E0381', 'Indexing is currently supported only for junctions')
                return ''
            self.skip(node.token)
            return ''
        if node.kind == 'CoalesceExpression':
            return self.coalesce_expression(node, expected)
        if node.kind == 'TryExpression':
            return self.try_expression(node, expected)
        if node.kind == 'AwaitExpression':
            return self.await_task(node)
        if node.kind == 'PerformExpression':
            return self.perform_effect(node)
        if node.kind == 'HandleExpression':
            return self.handle_effect(node, expected)
        if node.kind in ['ResumeExpression', 'AbortExpression']:
            return self.handler_action_type(node)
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
