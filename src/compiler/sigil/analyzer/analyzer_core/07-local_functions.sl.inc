    fn captured_local(self, index: int64) -> bool:
        return index >= 0 and index < self.local_function_floor and self.bindings.get(index).scope != 'module'

    fn local_function(self, node: Node, decorators: Option[Node] = None) -> None:
        let name = node.value
        if self.local_names.get(name) is not None:
            self.error(node.token, 'E0360', `Function '{name}' already declared`)
            return
        let headed = node.children.len() >= 5 and node.children.get(0).kind == 'Parameters'
        let parameters: list[Node] = headed ? node.children.get(0).children : []
        let returned: list[Node] = headed ? node.children.get(1).children : []
        let block = headed ? node.children.get(2) : Node('Block', '', node.token, node.children)
        let generics = self.empty_generics
        let available = self.active_generics
        let required: list[string] = []
        let asynchronous = headed and node.children.get(0).value.starts_with('async+')
        let promised = self.has_pure_signature(node)
        if headed:
            let effects = node.children.get(4)
            if (node.children.get(0).value not in ['++', 'async++', '+pure+', 'async+pure+'] or
                (promised or asynchronous) and effects.children.len() != 0):
                self.skip(node.token)
                return
            let declared = self.declared_effects(effects)
            if declared is not list[string]:
                return
            required := declared
            let header = node.children.get(3)
            if header.children.len() > 0:
                generics := self.generic_names(header, node.token)
                self.shadow_generic_names(available, generics)
                available := self.combined_generics(available, generics)
                self.function_row_bounds(header, node.children.get(0), node.children.get(1), available)
                self.set_generic_bounds(header, node.token, available, routine=true)
                for parameter in generics.names:
                    generics.bounds.set(parameter, available.bounds.get(parameter, []))
        if self.scope == '':
            self.skip(node.token)
            return
        if asynchronous and block.children.len() > 0 and block.children.get(0).kind == 'ContractClause':
            self.skip(block.children.get(0).token)
            return
        let signature = Signature(name, node.token, parameters, [], 'none', block.children, generics)
        signature.module_name := self.module_name
        signature.effects := required
        signature.blocking := required.contains('Blocking')
        signature.asynchronous := asynchronous
        let before_signature = self.current_signature
        let before_generics = self.active_generics
        self.current_signature := signature
        self.active_generics := available
        let complete = self.local_function_types(signature, returned)
        self.current_signature := before_signature
        self.active_generics := before_generics
        if not complete:
            return
        let element = self.generator_result(node, signature.body, signature.return_type, asynchronous, required, false)
        if element is not string:
            return
        signature.generator_element := element
        if asynchronous:
            signature.return_type := self.records.apply_type('Task', [signature.return_type])
        let parts: list[string] = []
        for kind in signature.parameter_types:
            parts.append(kind)
        parts.append(signature.return_type)
        signature.pure := promised
        signature.capture_floor := self.bindings.len()
        let family = promised ? 'PureCallable' : callable_effect_family('Callable', required)
        let closure_kind = self.records.apply_type(family, parts)
        let binding = self.bindings.len()
        self.bind_declaration(node, closure_kind, None, immutable_pattern=true)
        if self.lambda_capture_problem(node, parameters) != '':
            self.receiver_values.add(binding)
        self.local_functions.set(binding, signature)
        let address = generics.names.len() == 0 ? '@local-function' : '@local-generic-function'
        let parent = generics.names.len() == 0 ? '' : self.local_generic_owner
        self.annotate(node, closure_kind, address, parent, binding_index=binding, variant=','.join(generics.names))
        if decorators is Node:
            # Check against the open callable. Each concrete instantiation
            # later binds its own decorator result, just like module functions.
            let expected = self.records.apply_type('Callable', [closure_kind, closure_kind])
            let wrapper = decorators
            self.active_generics := available
            loop wrapper.kind == 'Decorator':
                let expression = wrapper.children.get(0)
                let binding_node = Node('DecoratorValue', '', expression.token, [node, expression])
                let actual = self.check_decorator_signature(binding_node, expression, expected)
                if actual == '':
                    break
                wrapper := wrapper.children.get(1)
            self.active_generics := before_generics
        # Keep the signature visible when the body has an invalid clause,
        # so later calls do not produce a second, unrelated unknown name.
        for clause in leading_contracts(block.children):
            if clause.value == 'decreases':
                self.error(clause.token, 'E0400', 'A local function takes no `decreases`',
                           help='Move the recursion to a function at the top of the file, and call it here')
                return
        # The closure can observe the current field state, but declaring it
        # never executes its assignments on the constructor's path.
        let fields = self.branch_fields()
        self.local_function_body(signature, available, binding)
        self.restore_fields(fields)

    fn local_function_types(self, signature: Signature, returned: list[Node]) -> bool:
        let names: set[string] = {}
        for parameter in signature.parameters:
            if parameter.children.len() == 0 or parameter.children.len() > 2:
                self.skip(parameter.token)
                return false
            if not names.add(parameter.value):
                self.error(signature.token, 'E0360', `Parameter '{parameter.value}' already declared`)
                return false
            let kind = self.annotation(self.rewrite_signature_row(parameter.children.get(0), self.active_generics))
            if kind == '':
                return false
            signature.parameter_types.append(kind)
        signature.return_type := returned.len() == 0 ? 'none' : self.annotation(self.rewrite_signature_row(returned.get(0), self.active_generics))
        return signature.return_type != ''

    fn local_function_body(self, signature: Signature, available: GenericParameters, binding: int64) -> None:
        let scope = self.scope
        let current = self.current_signature
        let enclosing = self.recursive_enclosing
        if enclosing is None:
            self.recursive_enclosing := current
        let returns = self.expected_return
        let loop_depth = self.loop_depth
        let finally_depth = self.finally_depth
        let try_scope_depth = self.try_scope_depth
        let effects = self.effect_coverage
        let generics = self.active_generics
        let known = self.known_integers
        let narrowed = self.narrowed
        let floor = self.local_function_floor
        let generic_owner = self.local_generic_owner
        if signature.generics.names.len() != 0:
            self.local_generic_owner := `{binding}`
        self.enter_scope(inherit_numbers=true)
        self.known_integers := self.copy_integers()
        self.scope := `{scope}.local.{signature.token.line}.{signature.token.column}`
        self.current_signature := signature
        let output = signature.asynchronous ? self.records.arguments(signature.return_type).get(0) : signature.return_type
        self.expected_return := output
        self.loop_depth := 0
        # The synthesized initializer evaluates decorators at their declaration.
        let initializes = signature.name.starts_with('.decorator.') and signature.name.ends_with('.initialize')
        self.finally_depth := initializes ? finally_depth : 0
        self.try_scope_depth := 0
        self.effect_coverage := []
        self.active_generics := available
        self.narrowed := {}
        self.local_function_floor := self.bindings.len()
        let before = self.errors.len()
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            let kind = signature.parameter_types.get(index)
            if parameter.children.len() > 1:
                let default = parameter.children.get(1)
                let checking = self.checking_default
                self.checking_default := true
                let actual = self.parameter_default_type(signature, parameter, default, kind)
                self.checking_default := checking
                if kind == 'int8' and actual != '' and not self.fits_narrow_literal(kind, default):
                    break
                if actual != '' and not self.can_store(kind, actual, default):
                    self.error(default.token, 'E0300', `Default for parameter '{parameter.value}' expects {kind}, got {actual}`)
                    break
            let binding = self.bindings.len()
            self.local_names.set(parameter.value, binding)
            self.bindings.append(Binding { name: parameter.value, type_name: kind, scope: self.scope,
                                           token: parameter.token, mutable: true, parameter: true })
            self.annotate(parameter, kind, binding_index=binding)
        let exits = self.errors.len() != before or self.statements(signature.body)
        if signature.generator_element == '' and output != 'none' and not exits and self.errors.len() == before and self.unsupported is None:
            self.error(signature.token, 'E0369', `Function '{signature.name}' must return {output} on all paths`)
        self.leave_scope()
        self.scope := scope
        self.current_signature := current
        self.recursive_enclosing := enclosing
        self.expected_return := returns
        self.loop_depth := loop_depth
        self.finally_depth := finally_depth
        self.try_scope_depth := try_scope_depth
        self.effect_coverage := effects
        self.active_generics := generics
        self.known_integers := known
        self.narrowed := narrowed
        self.local_function_floor := floor
        self.local_generic_owner := generic_owner

    fn local_function_reference(self, node: Node, binding: int64, signature: Signature, origin: Option[Node] = None) -> string:
        # The rest of a resource scope (SEP-123) is passed to its provider, which
        # calls it once before it returns. Its effects are those of this call.
        let caller = self.current_signature
        if signature.name.starts_with('.inject.') and caller is Signature:
            self.tracked_references.add(`{node.token.line}.{node.token.column}`)
            self.blocking_calls.append(BlockingEdge(caller, signature, node.token, true))
        else:
            self.function_references.append(FunctionReference(signature, node.token))
        let template = self.bindings.get(binding).type_name
        let parameters = signature.generics.names
        if parameters.len() == 0 and node.children.len() == 0:
            self.annotate(node, template, binding_index=binding)
            return template
        if node.children.len() == 0:
            self.error(node.token, 'E0372', `Generic function '{node.value}' requires explicit specialization`)
            return ''
        return self.specialized_function_reference(node, signature, origin ?? node, binding=binding)

    fn specialized_function_reference(self, node: Node, signature: Signature, origin: Node,
                                      binding: int64 = -1, expected: string = '') -> string:
        let parameters = signature.generics.names
        let substitutions: map[string, string] = {}
        let written = node.children.get(0).children
        if written.len() != parameters.len():
            if node.kind == 'ClassMemberAccess':
                self.error(node.token, 'E0372', `Function '{signature.name}' expects {parameters.len()} type argument(s)`)
            else:
                self.error(node.token, 'E0372', `Function '{node.value}' expects {parameters.len()} type argument(s), got {written.len()}`)
            return ''
        for index in 0..written.len():
            let before = self.errors.len()
            let kind = self.annotation(written.get(index))
            if kind == '':
                # Ambiguous brackets parse as an index. Once the callable is
                # known, anchor a value used as a type at the whole argument.
                if origin.kind == 'IndexExpression' and self.errors.len() == before + 1:
                    let problem = self.errors.get(before)
                    if problem.code == 'E0361' and self.lookup(problem.token.value) >= 0:
                        self.errors.set(before, AnalysisIssue { token: written.get(index).token, code: 'E0372',
                            message: 'Generic type argument must name a type, not a value' })
                return ''
            substitutions.set(`${parameters.get(index)}`, kind)
        let arguments: list[string] = []
        for name in parameters:
            let kind = substitutions.get(`${name}`, '')
            if kind == '':
                self.error(node.token, 'E0373', `Could not infer type parameter '{name}'`)
                return ''
            if self.records.stores_c_pointer(kind):
                self.error(node.token, 'E0338', `Type argument {name} of '{signature.name}' is {kind}; a C pointer cannot be a type argument`,
                           help='Pass the C pointer to a function that is not generic')
                return ''
            arguments.append(kind)
        let failure = self.records.validate_bounds(signature.generics, substitutions, self.active_generics, node.token)
        if failure is AnalysisIssue:
            return self.annotation_issue(failure)
        if signature.generics.bounds.len() > 0:
            self.bound_checks.append(BoundUse(signature.generics, substitutions, self.active_generics, node.token))
        for kind in signature.type_uses:
            if self.checked_collection(self.records.substitute(kind, substitutions), node.token) == '':
                return ''
        for kind in signature.comparison_uses:
            let compared = self.records.substitute(kind, substitutions)
            if not self.supports_comparing_tasks(compared, node.token) or not self.require_equality(compared, node.token):
                return ''
        for kind in signature.hash_uses:
            if not self.check_hashed_value(self.records.substitute(kind, substitutions), node.token):
                return ''
        let reference = CopyCall(self.current_signature, signature, substitutions, node.token)
        self.copy_calls.append(reference)
        self.specialized_references.set(`{origin.token.line}:{origin.token.column}`, reference)
        self.collection_checks.append(CollectionCheck(signature, substitutions, signature.type_uses.len(),
                                                       signature.hash_uses.len(), node.token))
        if not self.check_matrix_sources(signature, substitutions, node.token) or not self.check_order_uses(signature, substitutions, node.token):
            return ''
        for kind in signature.iteration_uses:
            if not self.check_iteration_element(self.records.substitute(kind, substitutions), node.token):
                return ''
        if not self.validate_print_uses(signature, substitutions, node.token):
            return ''
        let types: list[string] = []
        for kind in signature.parameter_types:
            types.append(self.records.substitute(kind, substitutions))
        let returns = self.records.substitute(signature.return_type, substitutions)
        if self.capture_types:
            self.capture_specialized_call(origin, [], arguments, types, substitutions)
        if binding < 0:
            return self.named_function_value(origin, signature, expected, specialized=[...types, returns])
        let closure_kind = self.records.apply_type('Callable', [...types, returns])
        self.annotate(origin, closure_kind, '@local-function-reference', binding_index=binding, variant=self.local_generic_owner)
        return closure_kind

    fn shadow_generic_names(self, enclosing: GenericParameters, inner: GenericParameters) -> None:
        for index in 0..inner.names.len():
            let name = inner.names.get(index)
            let selected = name
            loop enclosing.names.contains(selected):
                selected := `{selected}'`
            if selected != name:
                inner.names.set(index, selected)
                inner.aliases.set(name, selected)

    fn check_decorator_signature(self, node: Node, expression: Node, target: string) -> string:
        let routine = self.top_level_routine(expression)
        # Applying the decorator executes its code, not the wrapped body.
        if routine is Signature and self.own_routine(routine):
            self.statics.depend(`function:{routine.name}`)
        let actual = ''
        if routine is Signature and routine.generics.names.len() != 0:
            if routine.parameters.len() != 1 or routine.asynchronous or routine.c_import_name != '' or routine.native_intrinsic != '':
                self.error(expression.token, 'E0384', 'A generic decorator must take one argument and return its type')
                return ''
            let types = self.records.arguments(target)
            let input = Node('TupleCallPart', types.get(0), expression.token, [])
            let first = self.specialized_calls.len()
            let invocation = Node('DecoratorApplication', routine.name, expression.token, [input])
            let returned = self.call_signature(invocation, routine, types.get(1),
                                                explicit_types=self.routine_reference_types(expression), origin=node)
            if returned == '':
                return ''
            let parameter = types.get(0)
            for index in first..self.specialized_calls.len():
                let call = self.specialized_calls.get(index)
                if call.kind == node.kind and call.token == node.token:
                    parameter := call.types.get(0)
                    break
            let family = callable_effect_family(`fn:{routine.name}`, routine.effects)
            actual := self.records.apply_type(family, [parameter, returned])
            self.annotate(node, actual, routine.module_name, routine.name)
        else:
            let before = self.errors.len()
            actual := self.expression_type(expression, target)
            if (actual == '' and self.errors.len() > before and expression.kind in ['Identifier', 'CallExpression'] and
                self.lookup(expression.value) < 0 and self.functions.get(expression.value) is None):
                # The reference also rejects the decorator that has no type, once, for the innermost one.
                let kept: list[AnalysisIssue] = []
                for issue in self.errors:
                    if issue.message != 'Decorator must be a unary callable':
                        kept.append(issue)
                self.errors := kept
                self.error(expression.token, 'E0384', 'Decorator must be a unary callable')
        if actual == '':
            return ''
        let effects = callable_effects(actual)
        if not self.require_call_effects(effects, expression.token):
            return ''
        if (not self.records.accepts(target, actual) or
            (target.contains('PureCallable[') or actual.contains('PureCallable[')) and
            self.records.arguments(target) != self.records.arguments(actual)):
            let kind = self.records.base(self.records.arguments(target).get(0)) == 'ClassValue' ? 'Class' : 'Function'
            self.error(expression.token, 'E0384', `{kind} decorator must accept and return the same {kind.lower()} value type`)
            return ''
        return actual

    # A result like list[U] can still contain a parameter belonging to
    # the callee. Infer it from the body, while preserving parameters
    # that already belong to the enclosing generic function.
    fn lambda_open_result(self, kind: string) -> bool:
        if not kind.contains('$'):
            return false
        if kind.starts_with('$') and not kind.contains('['):
            return not self.active_generics.names.contains(kind.slice(1, kind.len()))
        for part in self.records.arguments(kind):
            if self.lambda_open_result(part):
                return true
        return false
