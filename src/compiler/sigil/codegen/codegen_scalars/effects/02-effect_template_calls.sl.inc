    # A template consumes the prefix before entering its last call. Expose
    # the callee's straight-line bindings to the same operand splitter. Use
    # private names so the outer clauses keep their own lexical environment.
    fn expand_template_call(self, template: Node, placeholders: list[string]) -> Node:
        if template.kind != 'StringTemplate' or template.children.len() < 2:
            return template
        let index = template.children.len() - 1
        let call = template.children.get(index)
        if call.kind != 'CallExpression' or self.local_or_global(call.value) is StorageSlot:
            return template
        let routine = self.suspension_routine(call, 'string')
        if (routine is not Signature or routine.asynchronous or routine.measure_group != '' or routine.body.len() < 2 or
            routine.parameters.len() != call.children.len() or self.substitutions.len() != 0):
            return template
        let last = routine.body.len() - 1
        let scope = routine.body.get(last)
        if (scope.kind != 'TryStatement' or scope.children.len() != 2 or scope.children.get(1).kind != 'FinallyClause' or
            scope.children.get(0).children.len() != 1):
            return template
        let returned = scope.children.get(0).children.get(0)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1 or self.node_kind(returned.children.get(0)) != 'string':
            return template
        let steps: list[Node] = []
        let names: map[string, Node] = {}
        for position in 0..call.children.len():
            let arg = call.children.get(position)
            if (arg.kind in ['SpreadExpression', 'NamedArgument'] or routine.parameter_types.get(position) != 'string' or
                self.node_kind(arg) != 'string'):
                return template
            names.set(routine.parameters.get(position).value, self.stage_binding(arg, 'string', steps, placeholders))
        for position in 0..last:
            let step = routine.body.get(position)
            if step.kind == 'CallExpression' and step.value == 'print' and self.suspension_input_call(step):
                let action = self.mapped_operand(step, names)
                steps.append(Node('EffectCleanup', '', step.token, [action]))
                continue
            if step.kind != 'VariableDeclaration' or step.children.len() == 0 or self.node_kind(step) != 'string' or names.contains(step.value):
                return template
            let input = step.children.get(step.children.len() - 1)
            let value = self.mapped_operand(input, names)
            if value.kind == 'HandleExpression':
                let branch = self.expose_operand_clause(value, steps, placeholders)
                if branch is not Node:
                    return template
                value := branch
            value := self.expand_operand_methods(value, placeholders)
            names.set(step.value, self.stage_binding(value, 'string', steps, placeholders))
        let cleanup = self.mapped_operand(scope.children.get(1), names)
        for action in cleanup.children:
            if action.kind != 'CallExpression' or action.value != 'print' or not self.suspension_input_call(action):
                return template
        let result = self.mapped_operand(returned.children.get(0), names)
        let wrapped = Node('EffectOperandFinally', call.value, call.token, [result, cleanup])
        let value = self.staged_member(wrapped, 'string', placeholders)
        for offset in 0..steps.len():
            let step = steps.get(steps.len() - offset - 1)
            let name = `@call.{call.token.line}.{call.token.column}.{offset}`
            value := self.staged_member(Node('EffectOperandScope', name, call.token, [step, value]), 'string', placeholders)
        let parts: list[Node] = [...template.children]
        parts.set(index, value)
        return Node(template.kind, template.value, template.token, parts)

    fn mapped_operand(self, source: Node, names: map[string, Node]) -> Node:
        let result = source
        for name, binding in names:
            result := self.replace_lambda_parameter(result, name, binding)
        return result

    # A direct, nonresuming inner clause evaluates the operation inputs
    # first. Requests in the clause body belong to the enclosing handler.
    fn expose_operand_clause(self, node: Node, steps: list[Node], placeholders: list[string]) -> Option[Node]:
        if node.children.len() != 2:
            return None
        let request = node.children.get(0)
        let clause = node.children.get(1)
        let size = clause.children.len()
        let bindings = clause.children.get(size - 1).children
        if (request.kind != 'PerformExpression' or request.children.len() != 2 or bindings.len() != 1 or
            self.node_kind(request.children.get(0)) != 'string' or
            self.effect_key(request.children.get(1)) != self.effect_key(clause.children.get(size - 2)) or
            self.count_effect_requests([request.children.get(0)], self.effect_key(request.children.get(1))) != 0):
            return None
        let input = self.stage_binding(request.children.get(0), 'string', steps, placeholders)
        let parameter = bindings.get(0).value
        for index in 0..(size - 2):
            let action = self.replace_lambda_parameter(clause.children.get(index), parameter, input)
            if index == size - 3:
                if (action.kind == 'ReturnStatement' and action.children.len() == 1 and
                    self.suspension_input_call(action.children.get(0)) and self.node_kind(action.children.get(0)) == 'string'):
                    return action.children.get(0)
                return None
            if action.kind == 'ReceiverMember' and self.node_kind(action) == 'string':
                let value = self.expand_operand_methods(action, placeholders)
                if value.kind != 'EffectOperandScope':
                    return None
                let _ = self.stage_binding(value, 'string', steps, placeholders)
            else if (action.kind == 'CallExpression' and action.value == 'print' or
                     action.kind == 'MatchStatement' and self.suspension_input_call(action) and not self.suspension_contains_return(action)):
                steps.append(Node('EffectCleanup', '', action.token, [action]))
            else:
                return None
        return None

    fn operand_cleanup(self, expression: Node, request: Node) -> list[Node]:
        if expression.kind == 'EffectOperandFinally' and self.contains_operand(expression.children.get(0), request):
            return expression.children.get(1).children
        for part in expression.children:
            let cleanup = self.operand_cleanup(part, request)
            if cleanup.len() > 0:
                return cleanup
        return []

    fn bind_operand_environment(self, emitter: ScalarFunction, names: list[string], request: Node) -> Result[None, CodegenError]:
        let captures = `[{names.len() + 2} x ptr]`
        for index in 0..names.len():
            let name = names.get(index)
            let slot = self.values.get(name)
            if slot is not StorageSlot:
                return Err(unsupported(request))
            let field = emitter.output(`getelementptr inbounds {captures}, ptr %frame, i32 0, i32 {index + 1}`)
            let address = emitter.output(`load ptr, ptr {field}`)
            let saved = StorageSlot { ...slot, address: address }
            # Enclosing variables are shared with the clause. Private
            # bindings in a suspended call instead belong to each copy.
            if name.starts_with('@suspended.field.'):
                emitter.bind(name, emitter.load_slot(saved, saved.kind))
            else:
                emitter.values.set(name, saved)
        return Ok(None)
