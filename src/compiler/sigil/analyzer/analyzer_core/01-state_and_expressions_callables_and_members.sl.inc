    fn lambda_type(self, node: Node, expected: string) -> string:
        let parts = node.children
        let params = parts.get(0)
        let returns = parts.get(1).children
        let body = parts.get(2).children
        let effects = parts.get(4)
        if (parts.get(3).children.len() != 0 or params.value != '' or
                body.len() != 1 or self.constructor and effects.children.len() != 0):
            self.skip(node.token)
            return ''
        let required = self.declared_effects(effects)
        if required is not list[string]:
            return ''
        let capture_problem = self.lambda_capture_problem(body.get(0), params.children)
        if capture_problem != '':
            self.error(node.token, 'E0381', capture_problem, help=self.receiver_capture_help(capture_problem))
            return ''
        let target = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : expected
        let contextual = self.records.is_callable_kind(target) ? self.records.arguments(target) : []
        if effects.value == '' and callable_effects(target).contains('Blocking'):
            required.append('Blocking')
        let explicit_promise = effects.value != '' and effects.children.len() == 0
        let pure_callback = explicit_promise or self.records.base(target) == 'PureCallable' and required.len() == 0
        if pure_callback and not self.capture_types:
            self.capture_purity := true
        let types: list[string] = []
        for index in 0..params.children.len():
            let param = params.children.get(index)
            if param.children.len() not in [1, 2]:
                self.skip(param.token)
                return ''
            let type_node = param.children.get(0)
            let kind = ''
            if type_node.kind == 'Unannotated':
                if index + 1 >= contextual.len():
                    self.error(node.token, 'E0373', `Cannot infer the type of parameter '{param.value}'`,
                               help=''.join(['Write it, such as `lambda ', param.value, ': int32 => ...`']))
                    return ''
                kind := contextual.get(index)
                if kind.starts_with('$') and not self.active_generics.names.contains(kind.slice(1, kind.len())):
                    self.skip(node.token)
                    return ''
            else:
                kind := self.annotation(type_node)
                if kind == '':
                    return ''
            types.append(kind)
        let result = returns.len() != 0 ? self.annotation(returns.get(0)) : contextual.len() != 0 ? contextual.get(contextual.len() - 1) : ''
        if returns.len() != 0 and result == '':
            return ''
        if self.lambda_open_result(result):
            result := ''
        let enclosing_default = self.collecting_effects
        self.collecting_effects := None
        let enclosing_effects = self.lambda_effects
        let enclosing_inference = self.infer_lambda_blocking
        self.infer_lambda_blocking := effects.value == '' and target == ''
        let enclosing_handlers = self.effect_coverage
        let enclosing_finally = self.finally_depth
        let outer_numbers = self.known_integers
        self.enter_scope()
        self.lambda_depth += 1
        self.lambda_effects := required
        self.effect_coverage := []
        self.finally_depth := 0
        let scope = self.scope
        let first_binding = self.bindings.len()
        let outer_floor = self.local_function_floor
        self.local_function_floor := first_binding
        self.scope := `{scope}.lambda`
        for index in 0..params.children.len():
            let param = params.children.get(index)
            let kind = types.get(index)
            if param.children.len() == 2:
                # Earlier parameters are visible in a default. Keep checking
                # the body even if the initializer itself is ill-typed.
                let default = param.children.get(1)
                let actual = self.expression_type(default, kind)
                if actual != '' and self.fits_narrow_literal(kind, default) and not self.can_store(kind, actual, default):
                    let wanted = self.records.shown(kind, source_types=true)
                    let got = self.records.shown(actual, source_types=true)
                    self.error(default.token, 'E0300', `Default for parameter '{param.value}' expects {wanted}, got {got}`)
            if self.local_names.get(param.value, -1) >= 0:
                self.error(node.token, 'E0360', `Parameter '{param.value}' already declared`)
            self.local_names.set(param.value, self.bindings.len())
            self.bindings.append(Binding { name: param.value, type_name: kind, mutable: true, parameter: true,
                                           scope: self.scope, token: param.token })
        let value = body.get(0)
        # A lambda returns to its own caller even when it is created in
        # a handler clause, a protected statement or another function.
        let outer_return = self.expected_return
        let outer_try = self.try_scope_depth
        self.expected_return := result
        self.try_scope_depth := 0
        let inferred = self.expression_type(value, result)
        self.mark_float_placement(value, false)
        self.try_scope_depth := outer_try
        self.expected_return := outer_return
        self.scope := scope
        self.local_function_floor := outer_floor
        self.lambda_depth -= 1
        self.lambda_effects := enclosing_effects
        self.infer_lambda_blocking := enclosing_inference
        self.collecting_effects := enclosing_default
        self.effect_coverage := enclosing_handlers
        self.finally_depth := enclosing_finally
        self.leave_scope()
        self.known_integers := outer_numbers
        if inferred == '':
            return ''
        let wraps = value.kind == 'TryExpression' and self.records.base(result) == 'Result'
        let output = wraps ? self.records.arguments(result).get(0) : result
        if result != '' and result != 'none' and not self.can_store(output, inferred, value):
            self.lambda_body_error(value, inferred, output)
            return ''
        let returned = result == '' ? inferred : result
        if pure_callback:
            let name = `<lambda:{node.token.line}:{node.token.column}>`
            let body = [Node('ReturnStatement', '', value.token, [value])]
            let signature = Signature(name, node.token, params.children, types.clone(), returned, body, self.empty_generics)
            signature.module_name := self.module_name
            signature.pure := explicit_promise
            signature.capture_floor := first_binding
            # A rejected callback prevents evaluation before the evaluator
            # can run the body. Diagnose the outer site like other unknown
            # comptime operands, preserving the original purity explanation.
            let site = self.active_comptime_site
            if site is Node and not explicit_promise:
                let failure = self.initial_purity(signature, name, {})
                if failure is PurityFailure and failure.description != '' and failure.code != 'E0392':
                    let where = `See line {failure.token.line}`
                    if failure.note != '':
                        where := '; '.join([where, failure.note])
                    let why = 'A pure function is needed because the type that receives it ends with `& {}`'
                    let message = `cannot evaluate this expression: This function is not pure: it {failure.description}`
                    self.error(site.token, 'E0405', message, note=`{where}. {why}`)
                    return ''
            self.pure_callbacks.append(FunctionReference(signature, node.token))
        types.append(returned)
        let family = pure_callback ? 'PureCallable' : required.len() == 0 ? 'Lambda' : callable_effect_family('Callable', required)
        return self.records.apply_type(family, types)

    fn routine_reference_types(self, entry: Node) -> Option[Node]:
        if entry.kind == 'IndexExpression' and entry.children.len() == 2:
            let index = entry.children.get(1)
            if index.kind == 'Identifier' and (index.children.len() == 0 or
                                               index.children.len() == 1 and index.children.get(0).kind == 'TypeArguments'):
                let children: list[Node] = index.children.len() == 0 ? [] : index.children.get(0).children
                let annotation = Node('TypeAnnotation', index.value, index.token, children)
                return Node('TypeArguments', '', index.token, [annotation])
            return None
        let name = entry
        loop name.kind == 'ClassMemberAccess' and name.children.len() == 1 and name.children.get(0).kind == 'ClassMemberAccess':
            name := name.children.get(0)
        if name.children.len() == 1 and name.children.get(0).kind == 'TypeArguments':
            return name.children.get(0)
        return None

    fn top_level_routine(self, entry: Node) -> Option[Signature]:
        let written = self.routine_reference_types(entry)
        if entry.kind == 'IndexExpression' and written is Node:
            return self.top_level_routine(entry.children.get(0))
        if entry.kind == 'Identifier' and (entry.children.len() == 0 or written is Node) and self.lookup(entry.value) < 0:
            let slot = self.functions.get(entry.value, -1)
            return slot < 0 ? self.imported_functions.get(entry.value) : self.signatures.get(slot)
        if entry.kind != 'ClassMemberAccess' or entry.children.len() != 1 or self.lookup(entry.value) >= 0:
            return None
        let namespace = entry.value
        let member = entry.children.get(0)
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1 and member.children.get(0).kind == 'ClassMemberAccess':
            namespace := `{namespace}.{member.value}`
            member := member.children.get(0)
        if member.kind != 'ClassMemberAccess' or (member.children.len() != 0 and written is None):
            return None
        let owner = self.modules.get(self.module_paths.get(namespace, ''))
        if owner is ModuleExports:
            let routine = owner.functions.get(member.value)
            if routine is Signature:
                self.import_signature_types(routine, owner.layouts)
                return routine
        return None

    fn named_function_value(self, node: Node, candidate: Signature, expected: string = '',
                            specialized: Option[list[string]] = None) -> string:
        if candidate.proof_only:
            self.error(node.token, 'E0436', `The lemma '{candidate.name}' can only be called: it is not a value`,
                       help='No program has the code of a lemma')
            return ''
        let target = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : expected
        if not callable_effects(target).contains('Blocking'):
            self.function_references.append(FunctionReference(candidate, node.token))
        let types = specialized ?? [...candidate.parameter_types, candidate.return_type]
        let family = callable_effect_family(`fn:{candidate.name}`, candidate.effects)
        let kind = self.records.apply_type(family, types)
        self.annotate(node, kind, candidate.module_name, candidate.name)
        return kind

    fn callable_written(self, kind: string) -> bool:
        # The written form of a callable type is not applied, so its name is read from the text.
        let name = kind.split('[').get(0)
        return name in ['Callable', 'PureCallable', 'Lambda'] or name.starts_with('fn:') or name.starts_with('Callable!')

    fn callable_value(self, node: Node, index: int64, kind: string, narrowed: bool) -> string:
        let applied = self.bindings.get(index).callable_kind
        let effective = self.gadt_kind(applied != '' ? applied : kind)
        # A callback can use fewer effects than its declared interface allows.
        # The caller must still honour the declared effect set.
        if kind != effective and not self.require_call_effects(callable_effects(kind), node.token):
            return ''
        let arguments: list[Node] = []
        if not self.callable_operands(node, arguments):
            return ''
        self.note_indirect_defaults(node, index, effective, arguments.len())
        let target = self.callable_initializers.get(index)
        if target is Signature and not self.written_locals.contains(index):
            let named = false
            for argument in arguments:
                if argument.kind == 'NamedArgument':
                    named := true
            if named or arguments.len() < target.parameters.len():
                let result = self.call_signature(node, target, '')
                self.track_blocking_call(node, target)
                if self.bindings.get(index).mutable and arguments.len() < target.parameters.len():
                    self.note_callable_default(node.token, index, '', '')
                self.annotate(node, result, '@callable-signature', target.name, binding_index=index, variant=target.module_name)
                return result
        if target is None and self.snapshot_missing_argument(node, index, arguments.len()):
            return ''
        let expanded = Node(node.kind, node.value, node.token, arguments)
        let indices: list[string] = []
        let result = self.indirect_arguments(expanded, effective, index, indices)
        let caller = self.current_signature
        if (result != '' and caller is Signature and self.lambda_depth == 0 and not self.checking_default and
            self.blocking_sources.contains(index) and self.collecting_effects is None):
            let calls = self.indirect_calls.get(index, [])
            calls.append(FunctionReference(caller, node.token))
            self.indirect_calls.set(index, calls)
        if indices.len() > 0:
            self.annotate(node, result, '@junction-callable', effective, binding_index=index, variant=','.join(indices))
            return result
        # A call that leaves out a default of a mutable callable has to wait for the writes.
        if result != '' and self.bindings.get(index).mutable and arguments.len() < self.records.arguments(effective).len() - 1:
            self.note_callable_default(node.token, index, '', '')
        let route = narrowed ? '@narrowed-callable' : ''
        self.annotate(node, result, route, narrowed ? kind : '', binding_index=index)
        return result

    fn callable_operands(self, node: Node, arguments: list[Node]) -> bool:
        for child in node.children:
            if child.kind == 'SpreadExpression':
                if not self.expand_spread(child, arguments):
                    return false
            else:
                arguments.append(child)
        return true

    fn check_callable_arguments(self, node: Node, kind: string, required: int64 = -1,
                               indices: Option[list[string]] = None) -> string:
        let distributed: list[string] = []
        if self.in_async_function() and callable_effects(kind).contains('Blocking'):
            self.error(node.token, 'E0374', 'Blocking call in async fn would stop every Task',
                       help='The call reads input, uses files, or computes for long. Await io.read_line(), io.read_text() or io.write_text() instead, or do it in a worker')
            return ''
        if not self.require_call_effects(callable_effects(kind), node.token):
            return ''
        let types = self.records.arguments(kind)
        if types.len() == 0:
            self.skip(node.token)
            return ''
        let count = types.len() - 1
        let result = types.get(count)
        # A callable that names a function knows the defaults of the arguments the call leaves out.
        let needed = required >= 0 ? required : count
        if node.children.len() < needed:
            if required < 0:
                # Without a function behind the callable, no argument can be left out.
                self.error(node.token, 'E0306', `'{node.value}' expects {count} arguments, got {node.children.len()}`)
                return ''
            self.skip(node.token)
            return ''
        if node.children.len() > count:
            self.error(node.token, 'E0306', `'{node.value}' expects {count} arguments, got {node.children.len()}`)
            return ''
        for position in 0..node.children.len():
            let argument = node.children.get(position)
            if argument.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']:
                self.skip(argument.token)
                return ''
            let wanted = types.get(position)
            let actual = self.expression_type(argument, wanted)
            if self.records.base(result) == 'Task' and self.records.junction(actual) and not self.records.takes_junction(wanted, actual) and wanted != 'bool':
                return self.junction_task_error(node.token)
            if (indices is list[string] and self.records.junction(actual) and not self.records.takes_junction(wanted, actual) and
                wanted != 'bool' and self.junction_argument_fits(wanted, actual, argument, 0)):
                if node.children.len() != count:
                    self.skip(argument.token)
                    return ''
                if not self.junction_effects_allowed(node.token, callable_effects(kind)):
                    return ''
                distributed.append(actual)
                indices.append(string(position + 1))
            else if actual != '' and not self.can_store(wanted, actual, argument):
                self.error(argument.token, 'E0307', `Argument {position + 1} expects {wanted}, got {actual}`)
        return distributed.len() == 0 ? result : self.junction_call_result(distributed, result, 0)

    fn cast_expression(self, node: Node) -> string:
        let target = type_name(node.value)
        if target == '':
            self.skip(node.token)
            return ''
        for operand in node.children:
            let hint = target in ['float64', 'complex'] ? '@wide-float' : target == 'float32' ? 'float32' : ''
            let source = refinement_storage(self.expression_type(operand, hint))
            if source == '':
                return ''
            if target == 'string':
                self.remember_text_evaluation(node, source)
            if target == 'string' and source.contains('$'):
                self.defer_text_cast(source)
                continue
            if target == 'complex' and source == 'string' and (operand.token != node.children.get(0).token or
                    node.children.get(1).kind != 'ImplicitFloat'):
                self.error(node.token, 'E0300', 'complex reads a text only as its one argument',
                           help='Write complex(text), or give two numbers')
                return ''
            if target == 'complex' and source == 'complex':
                self.error(node.token, 'E0300', 'Cannot use complex as a complex component')
                return ''
            if target == 'string' and source == 'cstring' and not self.records.contains(source):
                continue
            if target == 'string' and source == 'none':
                if gives_no_value(operand):
                    self.error(node.token, 'E0300', 'Cannot cast none to string', note='A call that returns None gives no value')
                    return ''
                continue
            if target == 'string' and self.class_text_operand(operand, source):
                continue
            if target == 'string' and self.records.junction(source):
                if not self.records.junction_printable(source):
                    self.error(operand.token, 'E0300', `Cannot cast {self.records.shown(source)} to string`)
                    return ''
                continue
            if target == 'string' and (self.composite_text_kind(source) or self.records.contains_class(source) or
                    self.records.protocol_layout(source) is RecordLayout or self.records.is_callable_kind(source) or
                    self.records.base(source) in ['Iterator', 'range', 'Task']):
                let shown = self.records.shown(source, source_types=true)
                if not self.check_composite_text(source, node.token, 'E0300', `Cannot cast {shown} to string`, {}):
                    return ''
                continue
            if not castable(source, target):
                if target == 'string' or target == 'bool':
                    if source != 'complex' and source != 'none' and self.records.base(source) != source:
                        self.skip(node.token)
                        return ''
                self.error(node.token, 'E0300', `Cannot cast {self.records.shown(source, source_types=true)} to {self.records.shown(target, source_types=true)}`, help=self.cast_unwrap_help(source, target))
                return ''
        return target

    fn integer_constant(self, node: Node) -> Option[int64]:
        if node.kind == 'ComptimeExpression':
            let known = self.comptime_values.get(constant_site(node))
            # A signature is read before the bodies that evaluate their values.
            if known is None and self.signature_phase:
                known := self.signature_constant(node)
            return known is ConstantValue and integer_type(known.kind) ? known.number : None
        if node.kind == 'IntegerLiteral':
            return integer_literal(node.value)
        if node.kind == 'Identifier':
            if self.signature_phase:
                return self.module_numbers.get(node.value)
            let index = self.lookup(node.value)
            if index < 0:
                let imported = self.imported_values.get(node.value)
                if imported is Binding and not imported.mutable and integer_type(imported.type_name):
                    return imported.integer_value
                return None
            let constant = self.bindings.get(index).integer_value
            return constant is not None ? constant : self.known_integers.get(index)
        if node.kind == 'UnaryExpression' and node.token.kind in ['-', '+', '~']:
            let operand = node.children.get(0)
            if node.token.kind == '-' and operand.kind == 'IntegerLiteral' and minimum_integer_magnitude(operand.value):
                return int64.lowest()
            let inner = self.integer_constant(operand)
            if node.token.kind == '-' and inner is int64 and inner == int64.lowest():
                return None
            return node.token.kind == '+' or inner is None ? inner : node.token.kind == '~' ? ~(inner ?? 0) : -(inner ?? 0)
        if node.kind == 'BinaryExpression':
            let lhs = self.integer_constant(node.children.get(0))
            let rhs = self.integer_constant(node.children.get(1))
            let a = lhs ?? 0
            let b = rhs ?? 0
            # Unlike the quotient, a remainder always fits its dividend's width.
            if node.token.kind == '%' and lhs is not None and b != 0:
                return b == -1 ? 0 : a % b
            if lhs is None or rhs is None:
                return None
            if node.token.kind in ['+', '-', '*']:
                return self.wide_integer_operation(node.token.kind, lhs, rhs)
            if node.token.kind == '//' and b != 0 and fits_int32(a) and fits_int32(b):
                let quotient = a // b
                return fits_int32(quotient) ? quotient : None
        return None

    fn fixed_integer(self, node: Node) -> bool:
        if node.kind == 'Identifier':
            let index = self.lookup(node.value)
            return index >= 0 and not self.bindings.get(index).mutable
        for child in node.children:
            if not self.fixed_integer(child):
                return false
        return true

    fn contains_protocol_element(self, kind: string) -> bool:
        # Json is recursive and contains no protocol witnesses.
        if kind == JSON_TYPE:
            return false
        if self.records.protocol_layout(kind) is RecordLayout:
            return true
        if self.records.base(kind) in ['tuple', 'tuple...', 'Option', 'Result', 'Union', 'list', 'set', 'map', 'array', 'Iterator']:
            for member in self.records.arguments(kind):
                if self.contains_protocol_element(member):
                    return true
        return false

    fn place_container_protocols(self, node: Node, source: string, target: string, anchor: Token) -> bool:
        if source == target:
            return false
        if not self.contains_protocol_element(target) or not self.records.junction_retype(source, target, lifted=false):
            return false
        # Validate the entire shape before registering any nested witnesses.
        self.place_junction_members(node, source, target, anchor)
        return true
