    # A finite handler that only resumes with string projections can
    # be distributed into a straight-line protected scope. Closures are
    # bound at their original depth. The scopes share captured objects,
    # but each resumed try owns its own error and cleanup temporaries.
    fn local_try_projection(self, handler: Node, clause: Node, kind: string) -> Result[Option[Operand], CodegenError]:
        let call = handler.children.get(0)
        if (handler.children.len() != 2 or call.kind != 'CallExpression' or call.children.len() != 1 or
            self.node_kind(call.children.get(0)) != 'string' or clause.children.len() not in [4, 5] or
            self.substitutions.len() != 0 or self.local_or_global(call.value) is StorageSlot):
            return Ok(None)
        let result_types = sum_parts(kind)
        if result_types.len() != 2 or result_types.get(1) != 'string' or sum_parts(self.returns).len() != 0:
            return Ok(None)
        let routine = self.suspension_routine(call, kind)
        if (routine is not Signature or routine.asynchronous or routine.measure_group != '' or
            routine.parameter_types != ['string'] or routine.body.len() < 3):
            return Ok(None)
        let length = routine.body.len()
        let scope = routine.body.get(length - 2)
        let returned = routine.body.get(length - 1)
        if (scope.kind != 'TryStatement' or scope.children.len() != 3 or scope.children.get(1).kind != 'CatchClause' or
            scope.children.get(2).kind != 'FinallyClause' or returned.kind != 'ReturnStatement' or
            returned.children.len() != 1 or self.node_kind(returned.children.get(0)) != kind):
            return Ok(None)
        let catcher = scope.children.get(1)
        let cleanup = scope.children.get(2)
        if (catcher.children.len() != 2 or catcher.children.get(0).kind != 'IdentifierPattern' or
            not self.local_try_cleanup(cleanup.children)):
            return Ok(None)
        let prefix: list[Node] = []
        for index in 0..(length - 2):
            let step = routine.body.get(index)
            if step.kind == 'VariableDeclaration' and step.children.len() > 0:
                if not self.suspension_input_call(step.children.get(step.children.len() - 1)):
                    return Ok(None)
            else if not self.local_try_function(step):
                return Ok(None)
            prefix.append(step)
        let size = clause.children.len()
        let bindings = clause.children.get(size - 1).children
        if bindings.len() != 1:
            return Ok(None)
        let parameter = bindings.get(0).value
        let answers: list[Node] = []
        for index in 0..(size - 2):
            let statement = clause.children.get(index)
            if index == size - 3:
                if statement.kind != 'ReturnStatement' or statement.children.len() != 1:
                    return Ok(None)
                statement := statement.children.get(0)
            if statement.kind != 'ResumeExpression' or statement.children.len() != 1:
                return Ok(None)
            let value = statement.children.get(0)
            if not self.local_try_answer(value, parameter):
                return Ok(None)
            answers.append(value)
        let name = routine.parameters.get(0).value
        let operation = self.effect_key(clause.children.get(size - 2))
        let count = self.count_effect_requests([scope], operation)
        if count < 2 or count > 4 or count != self.count_effect_requests(routine.body, operation):
            return Ok(None)
        let token = Token { ...returned.token, kind: ':=', value: ':=' }
        let target = Node('Identifier', '@completed.try', returned.token, [])
        let write = Node('AssignmentExpression', '', token, [target, returned.children.get(0)])
        let finish = Node('EffectCleanup', '', cleanup.token, cleanup.children)
        let failures = self.project_local_resumes(catcher.children.get(1).children, parameter, name,
                                                  operation, answers, finish, write, None)
        if failures.len() == 0:
            return Ok(None)
        let failed = Node('Block', '', catcher.token, failures)
        let caught = Node(catcher.kind, catcher.value, catcher.token, [catcher.children.get(0), failed])
        let steps = self.project_local_resumes(scope.children.get(0).children, parameter, name, operation, answers, finish, write, caught)
        if steps.len() == 0:
            return Ok(None)
        let saved = self.values
        let previous = self.effect_catch_kind
        let start = self.managed_slots.len()
        let input = try self.expression(call.children.get(0))
        self.values := saved.clone()
        self.effect_catch_kind := result_types.get(1)
        self.bind(name, input)
        self.bind(target.value, Operand { kind: kind, value: 'zeroinitializer', owned: true })
        if (try self.block(prefix, scoped=false)) or (try self.block(steps)):
            return Err(unsupported(scope))
        let slot = self.values.get(target.value)
        if slot is not StorageSlot:
            return Err(unsupported(scope))
        let result = self.retain(self.load_slot(slot, kind))
        self.release_temporaries(start)
        self.values := saved
        self.effect_catch_kind := previous
        return Ok(Operand { kind: kind, value: result, owned: true })

    fn local_try_cleanup(self, statements: list[Node]) -> bool:
        for step in statements:
            if step.kind == 'CallExpression' and step.value == 'print' and self.count_local_transfers(step) == 0:
                continue
            if not self.local_try_function(step):
                return false
        return true

    fn local_try_function(self, step: Node) -> bool:
        if step.kind != 'FunctionDeclaration':
            return false
        let info = self.kinds.get(key(step.kind, step.token, step.value))
        return info is Annotation and not has_callable_user_effects(info.inferred)

    fn count_local_transfers(self, node: Node) -> int64:
        let count: int64 = node.kind in ['PerformExpression', 'TryExpression', 'ResumeExpression'] ? 1 : 0
        for part in node.children:
            count += self.count_local_transfers(part)
        return count

    fn local_try_answer(self, value: Node, name: string) -> bool:
        if value.kind == 'Identifier':
            return value.value == name
        if value.kind in ['StringLiteral', 'TemplateText']:
            return true
        if value.kind != 'StringTemplate':
            return false
        for part in value.children:
            if not self.local_try_answer(part, name):
                return false
        return true

    # Each nonterminal request forks a fresh suffix. On leaving the
    # handler also unwind that request's abandoned original once, without
    # executing the return expression a second time.
    fn project_local_resumes(self, body: list[Node], parameter: string, input_name: string, operation: string,
                             answers: list[Node], finish: Node, write: Node, catcher: Option[Node]) -> list[Node]:
        let result: list[Node] = []
        for index in 0..body.len():
            let step = body.get(index)
            if self.local_try_function(step):
                result.append(step)
                continue
            if step.kind != 'CallExpression' or step.value != 'print' or step.children.len() != 1:
                return []
            let expression = step.children.get(0)
            let fallible = expression.kind == 'TryExpression'
            let last = index + 1 == body.len()
            if fallible and (not last or catcher is None):
                return []
            let call = fallible ? expression.children.get(0) : expression
            if call.kind != 'CallExpression' or call.children.len() != 1:
                return []
            let request = call.children.get(0)
            if (request.kind != 'PerformExpression' or request.children.len() != 2 or self.node_kind(request) != 'string' or
                self.effect_key(request.children.get(1)) != operation):
                return []
            let argument = request.children.get(0)
            if argument.kind != 'StringLiteral' and (argument.kind != 'Identifier' or argument.value != input_name):
                return []
            let rest: list[Node] = []
            if not last:
                let tail: list[Node] = []
                for position in (index + 1)..body.len():
                    tail.append(body.get(position))
                rest := self.project_local_resumes(tail, parameter, input_name, operation, answers, finish, write, catcher)
                if rest.len() == 0:
                    return []
            for answer in answers:
                let value = self.replace_lambda_parameter(answer, parameter, argument)
                let invoke = Node(call.kind, call.value, call.token, [value])
                let output = fallible ? Node(expression.kind, expression.value, expression.token, [invoke]) : invoke
                let action = Node(step.kind, step.value, step.token, [output])
                let sequence = last ? [action, finish, write] : [action, ...rest]
                if fallible and catcher is Node:
                    let block = Node('Block', '', step.token, sequence)
                    result.append(Node('TryStatement', '', step.token, [block, catcher]))
                else:
                    result.append(Node('EffectCleanup', '', step.token, sequence))
            result.append(finish)
            return result
        return []
