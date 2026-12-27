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
            factory.asynchronous or user_effects(factory) or factory.body.len() < 2):
            return None
        let initial = factory.body.get(0)
        let returned = factory.body.get(factory.body.len() - 1)
        if (initial.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or initial.children.len() == 0 or
            returned.kind != 'ReturnStatement' or returned.children.len() != 1):
            return None
        let result = returned.children.get(0)
        if result.kind != 'Identifier' or result.value != initial.value:
            return None
        let parts = callable_parts(kind)
        if parts.len() == 0 or not self.suspension_type(parts.get(parts.len() - 1)):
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
            if not self.effect_factory_quiet(operation.children.get(index)):
                return None
        return operation

    fn effect_factory_operation(self, request: Node) -> string:
        let annotation = self.kinds.get(key(request.kind, request.token, request.value))
        if annotation is not Annotation or annotation.reference_module != '@effect-operation':
            return ''
        let reference = request.children.get(request.children.len() - 1)
        return `{annotation.reference_name}.{reference.children.get(0).value}`

    fn effect_factory_quiet(self, node: Node) -> bool:
        if node.kind == 'TemplateText':
            return true
        let kind = self.node_kind(node)
        if kind != 'string' and not self.suspension_value(kind):
            return false
        if node.kind not in ['Identifier', 'IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'CharLiteral', 'ByteLiteral',
                             'StringLiteral', 'StringTemplate', 'UnaryExpression', 'BinaryExpression',
                             'Parenthesized', 'LogicalExpression']:
            return false
        for child in node.children:
            if not self.effect_factory_quiet(child):
                return false
        return true

    fn effect_factory_statement(self, node: Node, alias: string, kind: string, identity: string) -> bool:
        if node.kind == 'AssignmentExpression':
            let target = node.children.get(0)
            let value = node.children.get(1)
            if target.kind != 'Identifier' or node.token.value not in ['=', ':=']:
                return false
            if target.value != alias:
                return self.effect_factory_quiet(value)
            let tail = self.effect_factory_lambda_tail(value, kind)
            return tail is Node and self.effect_factory_operation(tail) == identity
        if node.kind == 'CallExpression' and node.value == 'print':
            for argument in node.children:
                if not self.effect_factory_quiet(argument):
                    return false
            return true
        if node.kind != 'ConditionalStatement':
            return false
        for branch in node.children:
            if branch.kind != 'ElseStatement' and not self.effect_factory_quiet(branch.children.get(0)):
                return false
            let statements = branch.kind == 'ElseStatement' ? branch.children : branch.children.get(1).children
            for statement in statements:
                if not self.effect_factory_statement(statement, alias, kind, identity):
                    return false
        return true

    # The tail position leaves no user computation after the request. The
    # internal effect exit brings only the retained payload back to the split.
    fn capture_factory_perform(self, label: string, subject: Node, closure: StorageSlot, operation: Signature,
                               request: Node, payload: string) -> Result[None, CodegenError]:
        let callback = `@{label}.capture`
        let shape = '{ ptr, ptr, ptr }'
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        let destination = emitter.effect_capture(shape, 0)
        let signal = emitter.effect_capture(shape, 1)
        let identity = emitter.effect_capture(shape, 2)
        let arguments = self.effect_argument_type(operation)
        for index in 0..operation.parameter_types.len():
            let kind = operation.parameter_types.get(index)
            let ty = self.layouts.payload_type(kind)
            let slot = emitter.output(`getelementptr inbounds {arguments}, ptr %arguments, i32 0, i32 {index}`)
            let value = emitter.output(`load {ty}, ptr {slot}`)
            let borrowed = Operand { kind: kind, value: value }
            let target = emitter.output(`getelementptr inbounds {arguments}, ptr {destination}, i32 0, i32 {index}`)
            emitter.lines.append(`    store {ty} {emitter.retain(borrowed)}, ptr {target}`)
        emitter.lines.append(`    store ptr {identity}, ptr {signal}`)
        emitter.lines.append('    ret void')
        let header = `internal void {callback}(ptr %environment, ptr %arguments, ptr %resumed)`
        self.native_declarations.set(callback, '\n'.join(emitter.defined_function(header, emitter.lines)))

        let outer = self.effect_handlers
        let exit_key = self.entry_slot('i8')
        let environment = self.entry_slot(shape)
        let captures = [payload, self.effect_signal, exit_key]
        for index in 0..captures.len():
            let address = self.output(`getelementptr inbounds {shape}, ptr {environment}, i32 0, i32 {index}`)
            self.lines.append(`    store ptr {captures.get(index)}, ptr {address}`)
        let frame = self.entry_slot(EFFECT_HANDLER)
        let reference = request.children.get(request.children.len() - 1)
        let entry = [outer, self.effect_key(reference), callback, environment]
        for index in 0..entry.len():
            let address = self.output(`getelementptr inbounds {EFFECT_HANDLER}, ptr {frame}, i32 0, i32 {index}`)
            self.lines.append(`    store ptr {entry.get(index)}, ptr {address}`)
        self.effect_handlers := frame
        let done = `factory_effect_capture{self.next_label()}`
        self.effect_exits.append(EffectExit { key: exit_key, label: done, scope_start: self.managed_slots.len(),
                                             try_depth: self.try_frames.len(), loop_depth: self.loops.len() })
        self.release(try self.call_value(subject, closure, closure.kind))
        self.lines.append('    unreachable')
        self.lines.append(`{done}:`)
        self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let _ = self.effect_exits.pop()
        self.effect_handlers := outer
        return Ok(None)
