    # A direct delegated resume keeps the enclosing clause alive until its
    # callback finishes. Keep the locals outside the try in the snapshot so
    # every resumed or abandoned frame runs finally against its own slots.
    fn delegated_scope(self, statements: list[Node], routine: Signature, subject: Node) -> list[Node]:
        if (routine.parameters.len() != subject.children.len() or routine.asynchronous or
            routine.measure_group != '' or routine.generics.names.len() != 0):
            return statements
        let outer: list[Node] = []
        let used: set[string] = {}
        for parameter in routine.parameters:
            used.add(parameter.value)
        for statement in statements:
            if (statement.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement'] or
                statement.children.len() == 0):
                return statements
            let expression = statement.children.get(statement.children.len() - 1)
            if expression.kind != 'HandleExpression':
                if statement.kind == 'ReturnStatement' or not self.suspension_prefix_expression(expression):
                    return statements
                outer.append(statement)
                used.add(statement.value)
                continue
            if expression.children.len() != 2 or self.node_kind(expression) != routine.return_type:
                return statements
            let clause = expression.children.get(1)
            let call = expression.children.get(0)
            if (call.kind != 'CallExpression' or call.children.len() != 0 or clause.children.len() != 3 or
                clause.children.get(2).children.len() != 0):
                return statements
            let action = clause.children.get(0)
            if (action.kind != 'TryStatement' or action.children.len() != 2 or action.children.get(1).kind != 'FinallyClause'):
                return statements
            let protected = action.children.get(0)
            let binding = self.delegated_answer(protected.children)
            if binding is not Node or not self.suspension_input_call(binding):
                return statements
            let position = routine.parameter_index(call.value)
            let name = call.value
            if position >= 0:
                let argument = subject.children.get(position)
                if argument.kind != 'Identifier' or self.local_or_global(argument.value) is StorageSlot:
                    return statements
                name := argument.value
            let callback = self.signatures.get(qualified(self.scope, name))
            if (callback is not Signature or callback.body.len() < 2 or callback.generics.names.len() != 0 or
                callback.parameters.len() != 0 or callback.return_type != routine.return_type or
                callback.measure_group != '' or callback.asynchronous):
                return statements
            let initial = callback.body.get(0)
            let last = callback.body.get(callback.body.len() - 1)
            if (initial.kind != 'VariableDeclaration' or used.contains(initial.value) or
                last.kind != 'ReturnStatement' or last.children.len() != 1):
                return statements
            let first = initial.children.get(initial.children.len() - 1)
            let operation = self.effect_key(clause.children.get(1))
            if (first.kind != 'PerformExpression' or first.children.len() != 1 or
                self.effect_key(first.children.get(0)) != operation or
                self.count_effect_requests(callback.body, operation) != 1 or
                self.node_kind(first) != self.node_kind(binding)):
                return statements
            let inputs: list[Node] = [...initial.children]
            inputs.set(inputs.len() - 1, binding)
            let body = [Node(initial.kind, initial.value, initial.token, inputs)]
            used.add(initial.value)
            for index in 1..(callback.body.len() - 1):
                let binding_node = callback.body.get(index)
                if (binding_node.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or used.contains(binding_node.value)):
                    return statements
                used.add(binding_node.value)
                body.append(binding_node)
            let cleanup = action.children.get(1)
            let extra: list[Node] = []
            if statement.kind == 'ReturnStatement':
                body.append(last)
            else:
                if used.contains(statement.value) or not self.suspension_input_call(last.children.get(0)):
                    return statements
                let fields: list[Node] = [...statement.children]
                fields.set(fields.len() - 1, last.children.get(0))
                body.append(Node(statement.kind, statement.value, statement.token, fields))
                for index in (outer.len() + 1)..statements.len():
                    extra.append(statements.get(index))
                if extra.len() == 0:
                    return statements
            let block = Node('Block', '', protected.token, body)
            if extra.len() == 0:
                outer.append(Node(action.kind, action.value, action.token, [block, cleanup]))
            else:
                let tail = Node('Block', '', action.token, extra)
                outer.append(Node('EffectBoundTry', '', action.token, [block, cleanup, tail]))
            return outer
        return statements

    fn delegated_answer(self, body: list[Node]) -> Option[Node]:
        if body.len() not in [1, 2]:
            return None
        let returned = body.get(body.len() - 1)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let result = returned.children.get(0)
        if body.len() == 2:
            let binding = body.get(0)
            if (binding.kind != 'VariableDeclaration' or result.kind != 'Identifier' or result.value != binding.value):
                return None
            result := binding.children.get(binding.children.len() - 1)
        return result.kind == 'ResumeExpression' and result.children.len() == 1 ? result.children.get(0) : None
