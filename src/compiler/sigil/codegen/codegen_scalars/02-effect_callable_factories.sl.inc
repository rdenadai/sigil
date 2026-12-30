    # Factories are eligible only when every path returns the same kind of
    # tail suspension. The ordinary callable still computes the actual payload.
    fn effect_factory_signature(self, binding: Node, call: Node, kind: string) -> Option[Signature]:
        if call.kind != 'CallExpression' or not has_callable_user_effects(kind) or self.substitutions.len() != 0:
            return None
        if self.local_or_global(call.value) is StorageSlot:
            return None
        let reference = self.kinds.get(key(call.kind, call.token, call.value))
        if reference is not Annotation or reference.reference_module != self.scope or reference.reference_name != call.value:
            return None
        let source = self.source_body
        if (binding.kind != 'ConstantDeclaration' and
            (source is not list[Node] or self.effect_factory_binding_written(source, binding.value))):
            return None
        let factory = self.signatures.get(qualified(self.scope, call.value))
        if (factory is not Signature or factory.return_type != kind or factory.generics.names.len() != 0 or
            factory.asynchronous or user_effects(factory) or factory.body.len() == 0):
            return None
        let immediate = self.literal_factory_tail(factory, kind)
        if immediate is Signature:
            return immediate
        let initial = factory.body.get(0)
        let returned = factory.body.get(factory.body.len() - 1)
        if (initial.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or initial.children.len() == 0 or
            returned.kind != 'ReturnStatement' or returned.children.len() != 1):
            return None
        let result = returned.children.get(0)
        if result.kind != 'Identifier' or result.value != initial.value:
            return None
        let parts = callable_parts(kind)
        if parts.len() == 0:
            return None
        let forwarded = self.forwarded_handler_target(factory, initial, parts)
        if forwarded is Signature:
            return forwarded
        if not self.suspension_type(parts.get(parts.len() - 1)):
            return None
        let lambda_node = initial.children.get(initial.children.len() - 1)
        let tail = self.effect_factory_lambda_tail(lambda_node, kind)
        if tail is not Node:
            return None
        let identity = self.effect_factory_operation(tail)
        if identity == '':
            return None
        for index in 1..(factory.body.len() - 1):
            if not self.effect_factory_statement(factory.body.get(index), initial.value, kind, identity):
                return None
        let value = Node('ReturnStatement', '', tail.token, [tail])
        return Signature('', tail.token, [], [], parts.get(parts.len() - 1), [value], GenericParameters())

    fn effect_factory_binding_written(self, nodes: list[Node], name: string) -> bool:
        for node in nodes:
            if node.kind == 'DestructuringAssignment' and self.effect_factory_target_mentions(node.children.get(1), name):
                return true
            if node.kind == 'AssignmentExpression' and self.effect_factory_target_mentions(node.children.get(0), name):
                return true
            if self.effect_factory_binding_written(node.children, name):
                return true
        return false

    fn effect_factory_target_mentions(self, node: Node, name: string) -> bool:
        if node.value == name:
            return true
        for child in node.children:
            if self.effect_factory_target_mentions(child, name):
                return true
        return false

    fn effect_factory_lambda_tail(self, node: Node, kind: string) -> Option[Node]:
        if node.kind != 'LambdaExpression' or callable_parts(self.node_kind(node)) != callable_parts(kind):
            return None
        let operation = node.children.get(2).children.get(0)
        let parts = callable_parts(kind)
        if operation.kind != 'PerformExpression' or self.node_kind(operation) != parts.get(parts.len() - 1):
            return None
        for index in 0..(operation.children.len() - 1):
            if not self.tail_capture_quiet(operation.children.get(index)):
                return None
        return operation

    fn effect_factory_operation(self, request: Node) -> string:
        let annotation = self.kinds.get(key(request.kind, request.token, request.value))
        if annotation is not Annotation or annotation.reference_module != '@effect-operation':
            return ''
        let reference = request.children.get(request.children.len() - 1)
        return `{annotation.reference_name}.{reference.children.get(0).value}`

    fn effect_factory_statement(self, node: Node, alias: string, kind: string, identity: string) -> bool:
        if node.kind == 'AssignmentExpression':
            let target = node.children.get(0)
            let value = node.children.get(1)
            if target.kind != 'Identifier' or node.token.value not in ['=', ':=']:
                return false
            if target.value != alias:
                return self.tail_capture_quiet(value)
            let tail = self.effect_factory_lambda_tail(value, kind)
            return tail is Node and self.effect_factory_operation(tail) == identity
        if node.kind == 'CallExpression' and node.value == 'print':
            for argument in node.children:
                if not self.tail_capture_quiet(argument):
                    return false
            return true
        if node.kind != 'ConditionalStatement':
            return false
        for branch in node.children:
            if branch.kind != 'ElseStatement' and not self.tail_capture_quiet(branch.children.get(0)):
                return false
            let statements = branch.kind == 'ElseStatement' ? branch.children : branch.children.get(1).children
            for statement in statements:
                if not self.effect_factory_statement(statement, alias, kind, identity):
                    return false
        return true

    # A private higher-order function can split the body of an immutable
    # parameter when every caller passes the same named function. An escaping
    # reference, indirect call or differing target leaves it dynamic.
    fn fixed_handler_callback(self, subject: Node, binding: StorageSlot) -> Option[Signature]:
        let body = self.source_body
        if (body is not list[Node] or not has_callable_user_effects(binding.kind) or
            self.substitutions.len() != 0 or self.effect_factory_binding_written(body, subject.value) or
            self.handler_parameter_shadowed(body, subject.value)):
            return None
        for routine in self.unit.analysis.signatures:
            if routine.body is not body:
                continue
            let index = routine.parameter_index(subject.value)
            if (index < 0 or routine.parameter_types.get(index) != binding.kind or routine.class_callable or
                routine.c_export_name != '' or routine.generics.names.len() != 0 or routine.module_name != self.scope or
                self.unit.analysis.exports.functions.get(routine.name) is not None):
                return None
            let candidates: set[string] = {}
            if not self.direct_handler_arguments(self.unit.nodes, routine, index, candidates) or candidates.len() != 1:
                return None
            for name in candidates:
                let target = self.signatures.get(qualified(self.scope, name))
                let parts = callable_parts(binding.kind)
                if (target is Signature and target.parameters.len() == subject.children.len() and
                    target.parameter_types.len() + 1 == parts.len() and target.generics.names.len() == 0 and
                    target.module_name == self.scope and self.local_or_global(name) is None and
                    not target.asynchronous and target.return_type == parts.get(parts.len() - 1)):
                    for slot in 0..target.parameter_types.len():
                        if parts.get(slot) != target.parameter_types.get(slot):
                            return None
                    return target
        return None

    fn handler_parameter_shadowed(self, nodes: list[Node], name: string) -> bool:
        for node in nodes:
            if node.value == name and node.kind not in ['Identifier', 'CallExpression']:
                return true
            if self.handler_parameter_shadowed(node.children, name):
                return true
        return false

    fn direct_handler_arguments(self, nodes: list[Node], routine: Signature, index: int64, targets: set[string]) -> bool:
        for node in nodes:
            if node.value == routine.name:
                if node.kind == 'CallExpression':
                    if node.children.len() != routine.parameters.len():
                        return false
                    for argument in node.children:
                        if argument.kind in ['NamedArgument', 'TypeArguments', 'SpreadExpression']:
                            return false
                    let argument = node.children.get(index)
                    let info = self.kinds.get(key(argument.kind, argument.token, argument.value))
                    if (argument.kind != 'Identifier' or info is not Annotation or info.reference_name != argument.value or
                        info.reference_module != self.scope):
                        return false
                    targets.add(argument.value)
                else if node.kind != 'FunctionDeclaration':
                    return false
            if not self.direct_handler_arguments(node.children, routine, index, targets):
                return false
        return true

    # A parameterless forwarding function with just one parameterless
    # request adds no live values to the continuation. Keep the original
    # binding and its destination type when exposing the operation.
    fn expose_forwarded_requests(self, commands: list[Node], routine: Signature, callbacks: map[string, Node] = {}) -> list[Node]:
        let body: list[Node] = []
        for statement in commands:
            if statement.kind == 'ForStatement' and statement.children.len() == 3:
                let block = statement.children.get(2)
                let steps = self.expose_forwarded_requests(block.children, routine, callbacks=callbacks)
                let children = [statement.children.get(0), statement.children.get(1), Node(block.kind, block.value, block.token, steps)]
                body.append(Node(statement.kind, statement.value, statement.token, children))
                continue
            if (statement.kind == 'TryStatement' and statement.children.len() == 2 and
                statement.children.get(1).kind == 'FinallyClause'):
                let block = statement.children.get(0)
                let protected = self.expose_forwarded_requests(block.children, routine, callbacks=callbacks)
                let expanded = Node(block.kind, block.value, block.token, protected)
                body.append(Node(statement.kind, statement.value, statement.token, [expanded, statement.children.get(1)]))
                continue
            if statement.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement'] or statement.children.len() == 0:
                body.append(statement)
                continue
            let last = statement.children.len() - 1
            let call = statement.children.get(last)
            let request = call.kind == 'ClassMemberAccess' ? self.protocol_default_request(call, routine) : self.forwarded_operand(call)
            if call.kind == 'CallExpression' and call.children.len() == 0 and callbacks.get(call.value) is Node:
                request := callbacks.get(call.value)
            if call.kind == 'BinaryExpression' and call.children.get(0).kind == 'CallExpression':
                let left = call.children.get(0)
                let replacement = callbacks.get(left.value)
                if left.children.len() == 0 and replacement is Node:
                    request := Node(call.kind, call.value, call.token, [replacement, call.children.get(1)])
            if call.kind == 'CoalesceExpression':
                let fallback = self.forwarded_request(call.children.get(1))
                if fallback is Node:
                    request := Node(call.kind, call.value, call.token, [call.children.get(0), fallback])
            if request is Node:
                let children: list[Node] = [...statement.children]
                children.set(last, request)
                body.append(Node(statement.kind, statement.value, statement.token, children))
            else:
                body.append(statement)
        return body

    fn forwarded_request(self, call: Node) -> Option[Node]:
        if call.kind != 'CallExpression' or call.children.len() != 0:
            return None
        let info = self.kinds.get(key(call.kind, call.token, call.value))
        if info is not Annotation or info.reference_module != self.scope or info.reference_name != call.value:
            return None
        let target = self.signatures.get(qualified(self.scope, call.value))
        return self.forwarded_target_request(target)

    fn forwarded_target_request(self, target: Option[Signature], allow_suffix: bool = false) -> Option[Node]:
        if (target is not Signature or target.asynchronous or not user_effects(target) or
            target.parameters.len() != 0 or target.generics.names.len() != 0 or target.body.len() != 1):
            return None
        let returned = target.body.get(0)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let source = returned.children.get(0)
        let request = source
        if (allow_suffix and source.kind == 'BinaryExpression' and source.children.get(1).kind == 'IntegerLiteral' and
            signed(target.return_type) and self.node_kind(source) == target.return_type):
            request := source.children.get(0)
        if request.kind != 'PerformExpression' or request.children.len() != 1 or self.node_kind(request) != target.return_type:
            return None
        return source

    # The factory still executes, including argument evaluation. A final
    # unconditional assignment fixes the returned callable independently
    # of earlier aliases. Require a signature match without adapters.
    fn forwarded_handler_target(self, factory: Signature, initial: Node, parts: list[string]) -> Option[Signature]:
        if factory.body.len() != 3 or initial.kind != 'VariableDeclaration':
            return None
        let update = factory.body.get(1)
        if update.kind != 'AssignmentExpression' or update.token.value not in ['=', ':='] or update.children.len() != 2:
            return None
        let destination = update.children.get(0)
        let candidate = update.children.get(1)
        if destination.kind != 'Identifier' or destination.value != initial.value or candidate.kind != 'Identifier':
            return None
        let info = self.kinds.get(key(candidate.kind, candidate.token, candidate.value))
        if info is not Annotation or info.reference_module != self.scope or info.reference_name != candidate.value:
            return None
        let target = self.signatures.get(qualified(self.scope, candidate.value))
        if (target is not Signature or target.asynchronous or target.generics.names.len() != 0 or
            not user_effects(target) or target.parameter_types.len() + 1 != parts.len() or
            target.return_type != parts.get(parts.len() - 1)):
            return None
        for index in 0..target.parameter_types.len():
            if parts.get(index) != target.parameter_types.get(index):
                return None
        return target

    # The handler lives in the caller. Its payload and resumed body are
    # compiled in the provider's annotation table and specialization.
    fn suspension_emitter(self, provider: Option[ScalarFunction]) -> ScalarFunction:
        let unit = provider is ScalarFunction ? provider.unit : self.unit
        let emitter = ScalarFunction(unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        if provider is ScalarFunction:
            emitter.substitutions := provider.substitutions
        return emitter

    fn handle_provider_suspension(self, node: Node, clause: Node, kind: string) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let reference = self.kinds.get(key(subject.kind, subject.token, subject.value))
        if reference is not Annotation or reference.reference_module == '' or reference.reference_name == '':
            return Err(unsupported(clause))
        let source = self.layouts.modules.get(reference.reference_module)
        let declared = self.signatures.get(qualified(reference.reference_module, reference.reference_name))
        if (source is not CompileUnit or declared is not Signature or declared.asynchronous or declared.body.len() == 0 or
            declared.measure_group != '' or not user_effects(declared) or not self.suspension_type(kind)):
            return Err(unsupported(clause))
        if declared.generics.names.len() == 0 and reference.reference_module == self.scope:
            return Err(unsupported(clause))
        let provider = ScalarFunction(source, self.signatures, self.constants, self.layouts,
                                      self.element_types, self.native_declarations, self.global_slots)
        let entry = declared
        if declared.generics.names.len() != 0:
            let instance = try self.specialize_function(declared, subject, kind, symbol(declared.module_name, declared.name))
            entry := instance.signature
            provider.substitutions := instance.bindings
            let forwarded = try provider.forwarded_specialization(entry)
            if forwarded is FunctionSpecialization:
                entry := forwarded.signature
                provider.substitutions := forwarded.bindings
        if entry.return_type != kind:
            return Err(unsupported(clause))
        let supplied: int64 = 0
        for index in 0..subject.children.len():
            let argument = subject.children.get(index)
            if argument.kind == 'TypeArguments' or (subject.kind == 'IndexedCall' and index == subject.children.len() - 1):
                continue
            if argument.kind in ['NamedArgument', 'SpreadExpression'] or not self.suspension_input_call(argument):
                return Err(unsupported(argument))
            supplied += 1
        if supplied != entry.parameters.len():
            return Err(unsupported(subject))
        for parameter in entry.parameter_types:
            if not self.suspension_type(parameter):
                return Err(unsupported(subject))
        let placeholders: list[string] = []
        let emitted = self.provider_body_suspension(node, clause, kind, provider, entry, placeholders)
        for id in placeholders:
            let _ = provider.kinds.remove(id)
        return emitted

    fn provider_body_suspension(self, node: Node, clause: Node, kind: string, provider: ScalarFunction,
                                entry: Signature, placeholders: list[string]) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let statements = entry.body
        let wrapped: Option[Node] = None
        let cleanup: list[Node] = []
        let outer = statements.get(0)
        if (statements.len() == 1 and outer.kind == 'TryStatement' and outer.children.len() == 2 and
            outer.children.get(1).kind == 'FinallyClause'):
            wrapped := outer
            cleanup := outer.children.get(1).children
            statements := outer.children.get(0).children
        if wrapped is None and provider.scope == self.scope:
            statements := self.terminal_handler_body(statements, entry, subject)
        statements := provider.expose_forwarded_requests(statements, entry)
        let prefix: list[Node] = []
        let saved: list[Node] = []
        let kinds = entry.parameter_types.clone()
        let names: set[string] = {}
        for parameter in entry.parameters:
            names.add(parameter.value)
        let target = clause.children.get(clause.children.len() - 2)
        let operation = self.effect_key(target)
        # Resolve explicit fields and implicit defaults in the provider's
        # annotation table after substituting its concrete generic arguments.
        statements := provider.expose_record_requests(statements, operation, placeholders)
        let requests = provider.count_effect_requests(statements, operation)
        if requests > 1 and wrapped is None and node.children.len() == 2 and statements.len() > 0:
            let start = statements.get(0)
            if start.kind in ['VariableDeclaration', 'ConstantDeclaration'] and start.children.len() > 0:
                let first_request = provider.aggregate_stage_request(start.children.get(start.children.len() - 1), names)
                if first_request is Node:
                    let contract = try self.effect_operation(target)
                    let frame = EffectSuspension(entry, contract, first_request, [], [], [], 0, statements, kinds, None)
                    if provider.plan_binding_stages(frame, operation, requests, names):
                        return self.emit_suspension(node, clause, kind, frame, provider=provider)
        for statement in statements:
            if statement.kind == 'CallExpression' and statement.value == 'print' and provider.plain_effect_print(statement):
                prefix.append(statement)
                continue
            if statement.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or statement.children.len() == 0:
                break
            let value = statement.children.get(statement.children.len() - 1)
            if value.kind == 'PerformExpression':
                break
            let stored = provider.node_kind(statement)
            if (statement.value == '_' or names.contains(statement.value) or not provider.suspension_type(stored)
                or not provider.suspension_prefix_expression(value)):
                return Err(unsupported(statement))
            names.add(statement.value)
            saved.append(statement)
            prefix.append(statement)
            kinds.append(stored)
        if prefix.len() == statements.len():
            return Err(unsupported(clause))
        let first = statements.get(prefix.len())
        let request = first
        if first.kind in ['ReturnStatement', 'VariableDeclaration', 'ConstantDeclaration'] and first.children.len() > 0:
            request := first.children.get(first.children.len() - 1)
        if request.kind != 'PerformExpression':
            return Err(unsupported(clause))
        if (provider.effect_key(request.children.get(request.children.len() - 1)) != operation or
            requests != 1 or
            provider.count_effect_requests(cleanup, operation) != 0):
            return Err(unsupported(clause))
        for index in 0..(request.children.len() - 1):
            if not provider.suspension_input_call(request.children.get(index)):
                return Err(unsupported(request))
        let contract = try self.effect_operation(target)
        let remainder = provider.suspension_remainder(wrapped, statements, prefix.len())
        let frame = EffectSuspension(entry, contract, request, cleanup, prefix, saved, 0, remainder, kinds, None)
        return self.emit_suspension(node, clause, kind, frame, provider=provider)

    # Resolve an immutable parameter for this particular handle call, not
    # for all invocations of the callee. A reassigned or shadowed parameter
    # must keep ordinary dynamic dispatch.
    fn confirmed_callback_requests(self, entry: Signature, subject: Node) -> map[string, Node]:
        let requests: map[string, Node] = {}
        if entry.parameters.len() != subject.children.len():
            return requests
        for argument in subject.children:
            if argument.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']:
                return requests
        for index in 0..entry.parameters.len():
            let kind = entry.parameter_types.get(index)
            let argument = subject.children.get(index)
            if argument.kind != 'Identifier' or not has_callable_user_effects(kind):
                continue
            let name = entry.parameters.get(index).value
            if self.handler_parameter_shadowed(entry.body, name) or self.effect_factory_binding_written(entry.body, name):
                continue
            let target: Option[Signature] = None
            let slot = self.local_or_global(argument.value)
            if slot is StorageSlot:
                let known = self.effect_lambdas.get(slot.address)
                if known is Signature and known.name != '':
                    target := known
            else:
                let info = self.kinds.get(key(argument.kind, argument.token, argument.value))
                if info is Annotation and info.reference_module == self.scope and info.reference_name == argument.value:
                    target := self.signatures.get(qualified(self.scope, argument.value))
            let candidate = target
            if candidate is not Signature or callable_parts(kind) != [candidate.return_type]:
                continue
            let request = self.forwarded_target_request(candidate, allow_suffix=true)
            if request is Node:
                requests.set(name, request)
        return requests

    # Wrapper calls in an eager argument or operand are transparent only
    # when their entire body is the request and they take no arguments.
    fn forwarded_operand(self, node: Node) -> Option[Node]:
        let direct = self.forwarded_request(node)
        if direct is Node:
            return direct
        if node.kind not in ['BinaryExpression', 'LogicalExpression', 'CallExpression', 'Parenthesized', 'CastExpression']:
            return None
        let changed = false
        let parts: list[Node] = []
        for child in node.children:
            let replacement = self.forwarded_operand(child)
            if replacement is Node:
                changed := true
                parts.append(replacement)
            else:
                parts.append(child)
        if changed:
            return Node(node.kind, node.value, node.token, parts)
        return None

    # A transparent generic wrapper has no live locals of its own. Resolve
    # the inner type arguments in the wrapper's substitutions, then bind
    # the original arguments directly to the inner parameters.
    fn forwarded_specialization(self, entry: Signature) -> Result[Option[FunctionSpecialization], CodegenError]:
        if entry.body.len() not in [1, 2]:
            return Ok(None)
        let first = entry.body.get(0)
        let tail = entry.body.get(entry.body.len() - 1)
        if tail.kind != 'ReturnStatement' or tail.children.len() != 1 or first.children.len() == 0:
            return Ok(None)
        if entry.body.len() == 2:
            let result = tail.children.get(0)
            if (first.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or self.node_kind(first) != entry.return_type or
                result.kind != 'Identifier' or result.value != first.value):
                return Ok(None)
        let call = first.children.get(first.children.len() - 1)
        if call.kind not in ['CallExpression', 'IndexedCall'] or self.node_kind(call) != entry.return_type:
            return Ok(None)
        let info = self.kinds.get(key(call.kind, call.token, call.value))
        if info is not Annotation or info.reference_module != self.scope or info.reference_name == entry.name:
            return Ok(None)
        let target = self.signatures.get(qualified(self.scope, info.reference_name))
        if (target is not Signature or target.generics.names.len() == 0 or not user_effects(target) or target.asynchronous or
            target.body.len() == 0 or target.measure_group != '' or target.parameters.len() != entry.parameters.len()):
            return Ok(None)
        let position: int64 = 0
        for index in 0..call.children.len():
            let input = call.children.get(index)
            if input.kind == 'TypeArguments' or (call.kind == 'IndexedCall' and index == call.children.len() - 1):
                continue
            if (position >= entry.parameters.len() or input.kind != 'Identifier' or
                input.value != entry.parameters.get(position).value):
                return Ok(None)
            position += 1
        if position != entry.parameters.len():
            return Ok(None)
        let instance = try self.specialize_function(target, call, entry.return_type, symbol(target.module_name, target.name))
        if instance.signature.parameter_types != entry.parameter_types:
            return Ok(None)
        return Ok(instance)

    fn effect_lambda_signature(self, binding: Node, node: Node, kind: string) -> Option[Signature]:
        if not has_callable_user_effects(kind) or self.substitutions.len() != 0:
            return None
        if node.kind == 'Identifier':
            return self.immutable_effect_alias(binding, node, kind)
        if node.kind != 'LambdaExpression':
            return None
        let source = self.source_body
        if (binding.kind != 'ConstantDeclaration' and
            (source is not list[Node] or self.effect_factory_binding_written(source, binding.value))):
            return None
        let body = node.children.get(2).children.get(0)
        let commands = self.forwarded_lambda_body(body)
        let request = self.lambda_stage_request(commands)
        if request is not Node:
            return None
        let parts = callable_parts(kind)
        let parameters: list[Node] = [...node.children.get(0).children]
        if parts.len() != parameters.len() + 1 or parts != callable_parts(self.node_kind(node)):
            return None
        let returned = parts.get(parts.len() - 1)
        if not self.suspension_type(returned) or self.node_kind(body) != returned:
            return None
        for index in 0..(request.children.len() - 1):
            if not self.suspension_input_call(request.children.get(index)):
                return None
        let types: list[string] = []
        for index in 0..parameters.len():
            let parameter = parts.get(index)
            if not self.suspension_type(parameter):
                return None
            types.append(parameter)
        for name in self.lambda_capture_names(body, parameters):
            let slot = self.values.get(name)
            if slot is not StorageSlot or not self.suspension_type(slot.kind):
                return None
            parameters.append(Node('Identifier', name, body.token, []))
            types.append(slot.kind)
        return Signature('', body.token, parameters, types, returned, commands, GenericParameters())

    fn handle_lambda_suspension(self, node: Node, clause: Node, kind: string,
                                binding: StorageSlot) -> Result[Operand, CodegenError]:
        let signature = self.effect_lambdas.get(binding.address)
        if signature is not Signature or signature.return_type != kind:
            return Err(unsupported(clause))
        let request = self.lambda_stage_request(signature.body)
        if request is not Node:
            return Err(unsupported(clause))
        let handled = clause.children.get(clause.children.len() - 2)
        let bindings = clause.children.get(clause.children.len() - 1)
        if bindings.value == 'short' or self.effect_key(request.children.get(request.children.len() - 1)) != self.effect_key(handled):
            return Err(unsupported(clause))
        let subject = node.children.get(0)
        let arity = callable_parts(binding.kind).len() - 1
        if subject.children.len() != arity:
            return Err(unsupported(subject))
        for argument in subject.children:
            if not self.suspension_input_call(argument) or argument.kind in ['NamedArgument', 'SpreadExpression']:
                return Err(unsupported(argument))
        let operation = try self.effect_operation(handled)
        let capture_tail_call = self.effect_factory_bindings.contains(binding.address)
        let suspension = EffectSuspension(signature, operation, request, [], [], [], 0, signature.body,
                                          signature.parameter_types, None, closure=binding,
                                          capture_tail_call=capture_tail_call)
        return self.emit_suspension(node, clause, kind, suspension)

    # A local lambda called directly with literal inputs can use the
    # ordinary binding stages. Do not hoist through a guard, move a user
    # call across the suspension, or reuse annotations across call sites.
    fn local_suspension_calls(self, routine: Signature, statements: list[Node], placeholders: list[string]) -> list[Node]:
        if statements.len() < 2 or self.substitutions.len() != 0:
            return statements
        let declaration = statements.get(0)
        if declaration.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or declaration.children.len() == 0:
            return statements
        let lambda_node = declaration.children.get(declaration.children.len() - 1)
        if lambda_node.kind != 'LambdaExpression' or not has_callable_user_effects(self.node_kind(lambda_node)):
            return statements
        let parameters = lambda_node.children.get(0).children
        let body = lambda_node.children.get(2).children.get(0)
        let types = callable_parts(self.node_kind(lambda_node))
        if parameters.len() != 1 or types.len() != 2 or self.node_kind(body) != types.get(1):
            return statements
        let parameter = parameters.get(0).value
        if not self.literal_lambda_body(body):
            return statements
        let commands: list[Node] = []
        let names: set[string] = {}
        for part in routine.parameters:
            names.add(part.value)
        for index in 1..statements.len():
            let statement = statements.get(index)
            if (statement.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement'] or
                statement.children.len() == 0 or names.contains(statement.value) or statement.value == declaration.value):
                return statements
            let children: list[Node] = [...statement.children]
            let value = children.get(children.len() - 1)
            let replacement = self.expand_lambda_sites(value, declaration.value, parameter, types, body, commands, placeholders)
            if replacement is not Node:
                return statements
            children.set(children.len() - 1, replacement)
            commands.append(Node(statement.kind, statement.value, statement.token, children))
        return placeholders.len() == 0 ? statements : commands

    fn literal_lambda_body(self, node: Node) -> bool:
        if node.kind not in ['Identifier', 'PerformExpression', 'OperationReference', 'OperationName', 'StringTemplate',
                             'TemplateText', 'BinaryExpression', 'IntegerLiteral', 'BooleanLiteral', 'StringLiteral',
                             'MatchExpression', 'MatchArm', 'WildcardPattern']:
            return false
        for part in node.children:
            if not self.literal_lambda_body(part):
                return false
        return true

    fn replace_lambda_parameter(self, body: Node, parameter: string, argument: Node) -> Node:
        if body.kind == 'Identifier' and body.value == parameter:
            return argument
        if body.children.len() == 0:
            return body
        let parts: list[Node] = []
        for child in body.children:
            parts.append(self.replace_lambda_parameter(child, parameter, argument))
        return Node(body.kind, body.value, body.token, parts)

    fn expand_lambda_sites(self, node: Node, name: string, parameter: string, types: list[string], body: Node,
                           commands: list[Node], placeholders: list[string]) -> Option[Node]:
        if node.kind == 'CallExpression':
            if node.value != name or node.children.len() != 1 or self.node_kind(node) != types.get(1):
                return None
            let input = node.children.get(0)
            if input.kind not in ['IntegerLiteral', 'BooleanLiteral', 'StringLiteral'] or self.node_kind(input) != types.get(0):
                return None
            let value = self.replace_lambda_parameter(body, parameter, input)
            let binding = `@lambda.{node.token.line}.{node.token.column}`
            for tag in ['VariableDeclaration', 'Identifier']:
                let id = key(tag, node.token, binding)
                placeholders.append(id)
                self.kinds.set(id, Annotation { kind: tag, token: node.token, value: binding, inferred: types.get(1) })
            commands.append(Node('VariableDeclaration', binding, node.token, [value]))
            return Node('Identifier', binding, node.token, [])
        if node.kind == 'Identifier':
            return node.value == name ? None : node
        if node.kind in ['IntegerLiteral', 'StringLiteral', 'BooleanLiteral', 'TemplateText']:
            return node
        if node.kind not in ['StringTemplate', 'BinaryExpression', 'Parenthesized']:
            return None
        let children: list[Node] = []
        for part in node.children:
            if node.kind == 'BinaryExpression' and part.kind == 'BinaryExpression':
                return None
            let item = self.expand_lambda_sites(part, name, parameter, types, body, commands, placeholders)
            if item is not Node:
                return None
            children.append(item)
        return Node(node.kind, node.value, node.token, children)

    # Expose a final omitted parameter only when the default is a direct
    # operation with no arguments and the callee itself cannot suspend.
    # Earlier explicit arguments stay ahead of the request in source order.
    fn explicit_default_call(self, call: Node) -> Node:
        if call.kind != 'CallExpression':
            return call
        let info = self.kinds.get(key(call.kind, call.token, call.value))
        if info is not Annotation or info.reference_module != self.scope or info.reference_name != call.value:
            return call
        let target = self.signatures.get(qualified(self.scope, call.value))
        if (target is not Signature or target.parameters.len() != call.children.len() + 1 or target.asynchronous or
            target.generics.names.len() != 0 or user_effects(target)):
            return call
        let omitted = target.parameters.get(call.children.len())
        if omitted.children.len() != 2:
            return call
        let request = omitted.children.get(1)
        if request.kind != 'PerformExpression' or request.children.len() != 1:
            return call
        for part in call.children:
            if part.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments'] or not self.suspension_input_call(part):
                return call
        return Node(call.kind, call.value, call.token, [...call.children, request])

    fn expose_default_calls(self, statements: list[Node]) -> list[Node]:
        let body: list[Node] = []
        for statement in statements:
            if statement.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement'] or statement.children.len() == 0:
                body.append(statement)
                continue
            let index = statement.children.len() - 1
            let value = statement.children.get(index)
            let replacement = self.explicit_default_call(value)
            if value.kind == 'BinaryExpression' and value.children.len() == 2:
                let right = self.explicit_default_call(value.children.get(1))
                if right is not value.children.get(1):
                    replacement := Node(value.kind, value.value, value.token, [value.children.get(0), right])
            if replacement is value:
                body.append(statement)
            else:
                let parts: list[Node] = [...statement.children]
                parts.set(index, replacement)
                body.append(Node(statement.kind, statement.value, statement.token, parts))
        return body

    fn lambda_stage_request(self, commands: list[Node]) -> Option[Node]:
        if commands.len() == 0:
            return None
        let initial = commands.get(0)
        let request = self.branch_request(initial.children.get(initial.children.len() - 1), {}, {})
        if request is not Node:
            return None
        let key_value = self.effect_key(request.children.get(request.children.len() - 1))
        return self.count_effect_requests(commands, key_value) == 1 ? request : None

    # A closed-over argument belongs to the closure, not to the caller's
    # current local slot. Substitute names in one pass, so forwarding two
    # parameters in reverse order never overwrites either value.
    fn forwarded_lambda_body(self, body: Node) -> list[Node]:
        let call = body.kind == 'BinaryExpression' ? body.children.get(0) : body
        if call.kind != 'CallExpression':
            return [Node('ReturnStatement', '', body.token, [body])]
        let target = self.suspension_routine(call, self.node_kind(call))
        if (target is not Signature or target.asynchronous or target.parameters.len() != call.children.len() or
            target.body.len() not in [1, 2] or target.measure_group != ''):
            return []
        let arguments: map[string, Node] = {}
        for index in 0..call.children.len():
            let source = call.children.get(index)
            if source.kind != 'Identifier' or self.node_kind(source) != target.parameter_types.get(index):
                return []
            arguments.set(target.parameters.get(index).value, source)
        let commands: list[Node] = []
        if target.body.len() == 2:
            let binding = target.body.get(0)
            if binding.kind != 'VariableDeclaration' or body is not call or binding.children.len() == 0:
                return []
            for input in call.children:
                if input.value == binding.value:
                    return []
            let request = binding.children.get(binding.children.len() - 1)
            if request.kind != 'PerformExpression' or request.children.len() != 1:
                return []
            commands.append(binding)
            arguments.set(binding.value, Node('Identifier', binding.value, binding.token, []))
        let last = target.body.get(target.body.len() - 1)
        if last.kind != 'ReturnStatement' or last.children.len() != 1:
            return []
        let mapped = self.forwarded_lambda_value(last.children.get(0), arguments)
        if mapped is not Node or self.node_kind(mapped) != target.return_type:
            return []
        let value = body is call ? mapped : Node(body.kind, body.value, body.token, [mapped, body.children.get(1)])
        commands.append(Node(last.kind, last.value, last.token, [value]))
        return commands

    fn forwarded_lambda_value(self, value: Node, arguments: map[string, Node]) -> Option[Node]:
        if value.kind == 'Identifier':
            let mapped = arguments.get(value.value)
            if mapped is Node and mapped.value == value.value:
                return value
            return mapped
        if value.kind not in ['BinaryExpression', 'StringTemplate', 'TemplateText', 'IntegerLiteral', 'StringLiteral',
                              'PerformExpression', 'OperationReference', 'OperationName']:
            return None
        let parts: list[Node] = []
        for part in value.children:
            let mapped = self.forwarded_lambda_value(part, arguments)
            if mapped is not Node:
                return None
            parts.append(mapped)
        return Node(value.kind, value.value, value.token, parts)

    fn forwarded_closure(self, routine: Signature, subject: Node) -> Option[Node]:
        if (routine.body.len() != 1 or routine.parameters.len() != 1 or subject.children.len() != 1 or routine.asynchronous or
            routine.measure_group != '' or routine.body.get(0).kind != 'ReturnStatement' or routine.body.get(0).children.len() != 1):
            return None
        let invoked = routine.body.get(0).children.get(0)
        let source = subject.children.get(0)
        if (invoked.kind != 'CallExpression' or invoked.children.len() != 0 or invoked.value != routine.parameters.get(0).value or
            source.kind != 'Identifier' or self.node_kind(invoked) != routine.return_type):
            return None
        let slot = self.values.get(source.value)
        if slot is not StorageSlot or slot.kind != routine.parameter_types.get(0) or self.effect_lambdas.get(slot.address) is None:
            return None
        return Node('CallExpression', source.value, source.token, [])

    fn literal_factory_tail(self, factory: Signature, kind: string) -> Option[Signature]:
        let returned = factory.body.get(factory.body.len() - 1)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let source = returned.children.get(0)
        let remaining = factory.body.len() - 1
        loop remaining > 0:
            remaining -= 1
            let step = factory.body.get(remaining)
            if (source.kind != 'Identifier' or step.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or
                step.value != source.value or step.children.len() == 0):
                return None
            source := step.children.get(step.children.len() - 1)
        let tail = self.effect_factory_lambda_tail(source, kind)
        if tail is not Node or self.effect_factory_operation(tail) == '':
            return None
        let returned_type = self.node_kind(tail)
        if not self.suspension_type(returned_type):
            return None
        let value = Node('ReturnStatement', '', tail.token, [tail])
        return Signature('', tail.token, [], [], returned_type, [value], GenericParameters())
