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

    fn can_store(self, target: string, actual: string, value: Node, placement: Option[Token] = None) -> bool:
        let concrete = actual != 'none' and self.records.base(actual) != 'Option'
        let needed = concrete and self.records.base(target) == 'Option' ? self.records.arguments(target).get(0) : target
        if needed == 'sigil_module_3_std_8_language_4_core___Error' and actual.starts_with('$'):
            return self.records.covers(actual, needed, self.active_generics)
        let interface_layout = self.records.protocol_layout(needed)
        if interface_layout is RecordLayout and interface_layout.name == self.records.base(needed):
            if needed != actual:
                self.place_protocol(value, actual, needed, interface_layout, placement ?? value.token)
            return true
        if target != actual and self.records.junction(actual) and self.records.junction_parameter(target):
            let payload = target
            loop self.records.base(payload) == 'Option':
                payload := self.records.arguments(payload).get(0)
            if self.records.junction_retype(actual, payload):
                self.place_junction_members(value, actual, payload, placement ?? value.token)
                return true
        if self.place_container_protocols(value, actual, target, placement ?? value.token):
            return true
        if (target != actual and value.kind in ['ListLiteral', 'SetLiteral', 'ArrayLiteral', 'MapLiteral'] and
            self.records.forgets_promise(target, actual)):
            let parts = self.records.arguments(actual).clone()
            let position = self.records.base(target) == 'map' ? 1 : 0
            parts.set(position, self.records.without_promise(parts.get(position)))
            return self.records.accepts(target, self.records.apply_type(self.records.base(actual), parts))
        if self.defer_pure_callback(needed, actual, value):
            return true
        if self.records.accepts(target, actual):
            if target != actual and self.records.base(target) == 'tuple...' and self.records.base(actual) in ['tuple', 'tuple...']:
                self.annotate(value, target, '@storage-conversion', actual)
            return true
        if (target == 'int8' and (actual == 'int32' or actual == 'int64') or target == 'int32' and actual == 'int64') and self.fixed_integer(value):
            let number = self.integer_constant(value)
            return number is not None and fits_integer(target, number ?? 0)
        return false

    fn defer_pure_callback(self, target: string, actual: string, value: Node) -> bool:
        if self.records.base(target) != 'PureCallable':
            return false
        let family = self.records.base(actual)
        if self.records.arguments(target) != self.records.arguments(actual) or callable_effects(actual).len() != 0:
            return false
        let source = value
        loop source.kind == 'Parenthesized':
            source := source.children.get(0)
        if source.kind == 'Identifier':
            let index = self.lookup(source.value)
            if index >= 0 and family == 'Callable' and self.bindings.get(index).parameter:
                let note = 'A pure function is needed because the type that receives it ends with `& {}`'
                let detail = 'its type does not end with `& {}`'
                self.error(source.token, 'E0393', `'{source.value}' is not pure: {detail}`, note=note)
                return true
            if self.request_alias_purity(index, source.token):
                return true
        if family == 'Callable':
            let callback = self.method_callbacks.get(purity_site(source))
            if callback is MethodCallback:
                self.pure_bound_callbacks.append(callback)
                return true
        if not (family.starts_with('fn:') or family == 'Lambda'):
            return false
        # A generic pure function already has a specialized method check
        # at this reference, including promises on the concrete type.
        let named = self.top_level_routine(source)
        if named is Signature and named.pure and named.generics.names.len() > 0:
            return true
        for reference in self.function_references:
            if reference.token == source.token:
                let routine = reference.target
                if routine.module_name != '' and not routine.class_callable and routine.generics.names.len() == 0:
                    self.pure_callbacks.append(reference)
                    return true
        self.skip(source.token)
        return true

    fn place_protocol(self, node: Node, concrete: string, target: string, interface_layout: RecordLayout, anchor: Token, checked: bool = false) -> None:
        if self.records.base(concrete) == 'Union':
            if target.starts_with('.row.'):
                let problem = self.records.row_problem(concrete, interface_layout, anchor)
                if problem is AnalysisIssue:
                    let _ = self.annotation_issue(problem)
                return
            self.place_union_protocol(node, concrete, target, interface_layout, anchor, checked)
            return
        if not self.check_record_boxing(concrete, target, anchor):
            return
        let routine = self.current_signature
        if concrete.contains('$') and routine is Signature:
            let conversion = (concrete, target)
            if not routine.boxed_records.contains(conversion):
                routine.boxed_records.append(conversion)
        # Type parameters have no concrete witness until specialization.
        # Check their declared bounds here and box the specialized argument later.
        if concrete.starts_with('$'):
            let failure = self.records.value_conformance(concrete, target, self.active_generics)
            if failure != '':
                self.error(anchor, 'E0305', failure)
            return
        if concrete.contains('$') or self.records.protocol_layout(concrete) is not None:
            let issue = self.protocol_value_issue(concrete, target, self.active_generics, anchor)
            if issue is AnalysisIssue:
                let _ = self.annotation_issue(issue)
            return
        let pure_witness = false
        for method in interface_layout.methods.values():
            if method.is_static:
                self.skip(node.token)
                return
            if method.signature.pure:
                let implementation = self.classes.get(self.records.base(concrete))
                if implementation is not ClassLayout:
                    self.skip(node.token)
                    return
                pure_witness := true
        if not checked:
            let failure = self.protocol_value_issue(concrete, target, self.active_generics, anchor)
            if failure is AnalysisIssue:
                let _ = self.annotation_issue(failure)
                return
            if target == CORE_STRINGABLE and self.records.get(concrete) is RecordLayout:
                let display = self.records.shown(concrete, source_types=true)
                if not self.check_composite_text(concrete, anchor, 'E0305', `Type '{display}' has no text`, {}):
                    return
            self.protocol_placements.append(ProtocolPlacement(concrete, target, self.active_generics, anchor))
            # The requested interface already contains its inherited
            # methods. A parent witness only supplies dispatch storage.
            if pure_witness:
                self.pure_protocol_placements.append(ProtocolPlacement(concrete, target, self.active_generics, anchor))
        let witness = ProtocolWitness { concrete: concrete, requirement: target }
        if self.protocol_witnesses.contains(witness):
            return
        self.protocol_witnesses.append(witness)
        let bindings = self.records.bindings(interface_layout, target)
        for parent in interface_layout.parents:
            let requirement = self.records.substitute(parent, bindings)
            let layout = self.records.protocol_layout(requirement)
            if layout is RecordLayout:
                self.place_protocol(node, concrete, requirement, layout, anchor, checked=true)

    fn fits_narrow_literal(self, kind: string, node: Node, anchor: Option[Token] = None) -> bool:
        if kind != 'int8' and kind != 'int32':
            return true
        let value = signed_integer_literal(node)
        if value is None or fits_integer(kind, value ?? 0):
            return true
        self.error(anchor ?? self.signed_choice_site(node, node.token), 'E0380', `Value {value ?? 0} out of range for {kind}`)
        return false

    fn unary_type(self, node: Node, expected: string = '') -> string:
        let child = node.children.get(0)
        # The sign belongs to the literal when deciding whether the minimum fits int32.
        if node.token.kind == '-' and child.kind == 'IntegerLiteral' and signed_integer_literal(node) == -2147483648:
            # The positive magnitude still participates in imported purity proofs.
            self.annotate(child, 'int64')
            return 'int32'
        if node.token.kind == '-' and child.kind == 'IntegerLiteral' and minimum_integer_magnitude(child.value):
            return 'int64'
        if node.token.kind in ['++', '--']:
            let operand = node.children.get(0)
            let target = self.static_target(operand)
            if target is StaticTarget:
                return self.static_assignment(node, operand, target)
            if operand.kind == 'ReceiverMember' and operand.children.len() == 2:
                return self.assignment(node)
            if operand.kind == 'Identifier':
                return self.postfix_scalar(node, operand)
            if (operand.kind == 'ClassMemberAccess' and self.lookup(operand.value) < 0 and
                (self.module_paths.get(operand.value) is not None or self.namespace_paths.contains(operand.value))):
                return self.module_member_assignment(node, operand)
        let kind = refinement_storage(self.expression_type(node.children.get(0), expected))
        if kind == '':
            return ''
        if node.token.kind in ['++', '--'] and not self.records.junction(kind):
            if child.kind != 'ClassMemberAccess':
                self.error(node.token, 'E0365', 'Postfix increment requires mutable assignable target')
                return ''
            let index = self.lookup(child.value)
            if index >= 0 and child.children.len() == 1:
                let binding = self.bindings.get(index)
                if self.immutable_postfix_field(binding, child.children.get(0)):
                    self.error(node.token, 'E0366', 'Postfix increment requires mutable target')
                    return ''
            return self.field_update_type(node, kind)
        if node.token.kind in ['++', '--'] and self.records.junction(kind):
            let access = node.children.get(0)
            if access.kind == 'ClassMemberAccess' and access.children.len() == 1:
                let index = self.lookup(access.value)
                if index >= 0:
                    let receiver = self.bindings.get(index).type_name
                    let name = access.children.get(0).value
                    let owner = self.classes.get(self.records.base(receiver))
                    if owner is ClassLayout:
                        let layout = self.find_class_owner(owner, name, false)
                        let field = layout is ClassLayout ? layout.fields.get(name) : None
                        if field is ClassField and field.constant:
                            self.error(node.token, 'E0365', 'Postfix increment requires mutable junction field')
                            return ''
                    let interface_layout = self.records.protocol_layout(receiver)
                    if interface_layout is RecordLayout:
                        let field = interface_layout.field(name)
                        if field is RecordField and not field.mutable:
                            self.error(node.token, 'E0365', 'Postfix increment requires mutable junction field')
                            return ''
        if node.token.kind == '-' and self.records.record_arithmetic(kind, 'negate') is Signature:
            self.annotate(node, kind, '@record-arithmetic', 'negate')
            return kind
        if node.token.kind == '-' and self.records.covers(kind, 'Negatable', self.active_generics):
            self.annotate(node, kind, '@generic-arithmetic', 'negate')
            return kind
        if node.token.kind == '-' and self.records.has_core_method(kind, 'negate', allow_user_effects=true):
            let owner = self.records.root_method(kind, 'negate')
            if owner is ClassLayout:
                let method = owner.methods.get('negate')
                if method is ClassMethod:
                    if not self.require_call_effects(method.signature.effects, node.token):
                        return ''
                    self.track_blocking_call(node, method.signature)
                    if not self.check_derived_use(kind, owner, method, node.token):
                        return ''
                    let returns = self.member_signature(kind, owner, method).return_type
                    self.annotate(node, returns, '@class-arithmetic', 'negate')
                    return returns
        return self.unary_result(node, kind, 0)

    fn postfix_scalar(self, node: Node, operand: Node) -> string:
        let index = self.lookup(operand.value)
        if index < 0:
            let imported = self.imported_values.get(operand.value)
            if imported is Binding:
                return self.imported_assignment(node, operand, imported, imported.module_name, imported.name)
            if self.unresolved_name(operand.value):
                self.error(operand.token, 'E0361', `Undefined variable '{operand.value}'`)
                return ''
            self.skip(operand.token)
            return ''
        if self.captured_local(index):
            self.error(operand.token, 'E0366', `Cannot assign to captured variable '{operand.value}'`)
            return ''
        let binding = self.bindings.get(index)
        let kind = binding.type_name
        if kind.starts_with('.refined.'):
            return self.refinement_assignment_error(kind, node.token)
        if self.records.junction(kind):
            if not binding.mutable:
                self.error(node.token, 'E0365', 'Postfix increment requires mutable junction identifier')
                return ''
            self.annotate(operand, kind, binding_index=index)
            return self.checked_junction_update(node, kind, self.unary_result(node, kind, 0))
        if not binding.mutable:
            self.error(node.token, 'E0366', 'Postfix increment requires mutable target')
            return ''
        if not numeric_type(kind):
            self.skip(node.token)
            return ''
        self.annotate(operand, kind, binding_index=index)
        let old = self.known_integers.get(index)
        if old is not None and fits_int32(old ?? 0):
            let result = (old ?? 0) + (node.token.kind == '++' ? int64(1) : int64(-1))
            self.known_integers.set(index, result)
        else:
            let _ = self.known_integers.remove(index)
        return kind

    fn unary_result(self, node: Node, kind: string, depth: int64) -> string:
        if self.records.junction(kind):
            if depth >= 32 or node.token.kind == '+':
                self.skip(node.token)
                return ''
            let results: list[string] = []
            for member in self.records.arguments(kind):
                let result = self.unary_result(node, member, depth + 1)
                if result == '':
                    return ''
                results.append(result)
            return self.records.apply_type(self.records.base(kind), results)
        if depth > 0 and node.token.kind in ['-', '+', '~', '++', '--'] and refinement_storage(kind) != kind:
            return self.unary_result(node, refinement_storage(kind), depth)
        if depth > 0 and node.token.kind in ['++', '--']:
            if numeric_type(kind) or kind in ['byte', 'complex']:
                return kind
            self.error(node.token, 'E0382', 'Postfix increment requires numeric junction members')
            return ''
        if node.token.kind == 'NOT':
            if kind != 'bool':
                self.error(node.token, 'E0300', `Unary 'not' requires bool`)
                return ''
            return 'bool'
        if node.token.kind == '~':
            if kind == 'byte' or not integer_type(kind):
                self.error(node.token, 'E0300', `Unary '~' requires integer operand`)
                return ''
            return kind
        if node.token.kind == '+' and numeric_type(kind):
            return kind
        if node.token.kind == '-' and kind == 'byte':
            self.error(node.token, 'E0300', `Unary '-' requires signed numeric operand`)
            return ''
        if node.token.kind == '-' and (numeric_type(kind) or self.records.covers(kind, 'Negatable', self.active_generics)):
            return kind
        if depth > 0 and node.token.kind == '-' and (self.records.record_arithmetic(kind, 'negate') is Signature or
                                                      self.records.has_core_method(kind, 'negate')):
            return kind
        if node.token.kind == '-' and self.records.base(kind) == 'Matrix':
            self.error(node.token, 'E0300', `Unary operator requires numeric operand, got {kind}`, help='Use `m.negate()`')
            return ''
        if node.token.kind == '-' and self.classes.get(self.records.base(kind)) is ClassLayout:
            let name = self.records.shown(kind, source_types=true)
            return self.missing_arithmetic(node, kind, 'negate', `Unary operator requires numeric operand, got {name}`)
        if node.token.kind == '-' and kind.slice(0, 1) == '$':
            self.error(node.token, 'E0300', `Unary operator requires numeric operand, got {kind}`)
            return ''
        self.skip(node.token)
        return ''

    fn optional_comparison_hint(self, kind: string, operand: Node) -> string:
        if operand.kind == 'JunctionLiteral' and self.records.base(kind) in ['list', 'tuple', 'map', 'array', 'set']:
            return self.junction_collection_hint(operand, kind)
        if operand.kind in ['ClassMemberAccess', 'RecordLiteral'] and self.records.enum_type(kind) is not None:
            return kind
        let family = self.records.base(kind)
        if operand.kind == 'RecordLiteral':
            let layout = self.records.get(operand.value)
            if layout is RecordLayout and layout.name == family and not self.is_open(kind):
                return kind
        # An aggregate compared with a held value can mix None with a
        # concrete element. Resolve the unique payload before inferring
        # its elements, just as at an ordinary placement.
        if family in ['Option', 'Union'] and operand.kind in ['ListLiteral', 'ArrayLiteral', 'TupleLiteral', 'MapLiteral']:
            let payload = self.collection_literal_hint(operand, kind)
            if self.collection_literal_member(operand, payload):
                return payload
        if family in ['tuple', 'map'] and self.collection_literal_member(operand, kind):
            return kind
        if (family == 'list' and operand.kind == 'ListLiteral' or family == 'array' and operand.kind == 'ArrayLiteral'):
            let element = self.records.arguments(kind).get(0)
            let base = refinement_storage(element)
            if self.records.base(element) in ['Option', 'Union']:
                return kind
            if numeric_type(base) and base not in ['byte', 'complex']:
                for value in operand.children:
                    if not self.is_number_operand(value, base):
                        return ''
                # Comparing against a refined list reads its storage. It
                # does not insert the literal elements into the refined list.
                if family == 'list' and element != base:
                    return `list[{base}]`
                return kind
        if family in ['list', 'array', 'set'] and not kind.contains('.refined.') and self.written_numbers(kind, operand):
            return kind
        if family == 'Union' and operand.kind == 'JunctionLiteral':
            let parts = self.records.arguments(kind)
            if parts.contains('float64') and not parts.contains('float32'):
                return '@wide-float'
        if self.records.base(kind) == 'Result' and operand.kind == 'CallExpression' and operand.value in ['Ok', 'Err']:
            return kind
        if self.records.base(kind) != 'Option':
            return ''
        let payload = self.records.arguments(kind).get(0)
        if operand.kind in ['ClassMemberAccess', 'RecordLiteral'] and self.records.enum_type(payload) is not None:
            return payload
        if self.records.base(payload) == 'Matrix' and operand.kind == 'MatrixLiteral':
            return payload
        if payload == 'int8' and operand.kind == 'JunctionLiteral':
            return '@call:int8'
        if self.records.base(payload) == 'Result' and operand.kind == 'CallExpression' and operand.value in ['Ok', 'Err']:
            return payload
        return ''

    # A collection literal, nested or not, whose values are all written
    # numbers that the element type of `kind` can take.
    fn written_numbers(self, kind: string, operand: Node) -> bool:
        if kind in ['int8', 'int32', 'int64', 'float32', 'float64']:
            return self.is_number_operand(operand, kind)
        let family = self.records.base(kind)
        let wanted = match family:
            'list' => 'ListLiteral'
            'array' => 'ArrayLiteral'
            'set' => 'SetLiteral'
            _ => ''
        if operand.kind != wanted:
            return false
        let element = self.records.arguments(kind).get(0)
        for value in operand.children:
            if not self.written_numbers(element, value):
                return false
        return true

    fn supports_comparing_tasks(self, kind: string, token: Token) -> bool:
        let signature = self.current_signature
        if signature is Signature and kind.contains('$') and not signature.comparison_uses.contains(kind):
            signature.comparison_uses.append(kind)
        if self.records.holds_task(kind):
            self.error(token, 'E0300', 'Task values have no ==')
            return false
        return true
