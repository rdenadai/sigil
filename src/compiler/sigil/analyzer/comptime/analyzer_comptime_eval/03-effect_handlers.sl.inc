    fn effects_handled(self, effects: list[string]) -> bool:
        for identity in effects:
            let found = false
            for handler in self.handlers:
                if handler.effects.contains(identity):
                    found := true
                    break
            if not found:
                return false
        return true

    fn evaluate_handle(self, node: Node, locals: ConstantScope, depth: int64,
                       hint: string) -> Result[ConstantValue, ConstantProblem]:
        let frame = ConstantHandler(locals, self.comptime_module)
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            let op = clause.children.get(clause.children.len() - 2)
            let identity = self.records.effect_names.get(op.value, op.value)
            frame.effects.add(identity)
            frame.clauses.set(`{identity}:{op.children.get(0).value}`, clause)
        self.handlers.append(frame)
        let result = self.evaluate(node.children.get(0), locals, depth + 1, hint)
        let _ = self.handlers.pop()
        let stopped = frame.aborted
        if stopped is ConstantValue:
            return Ok(stopped)
        return result

    fn evaluate_operation(self, node: Node, locals: ConstantScope, depth: int64,
                          hint: string) -> Result[ConstantValue, ConstantProblem]:
        let count = node.children.len() - 1
        let op = node.children.get(count)
        let identity = self.records.effect_names.get(op.value, op.value)
        let key = `{identity}:{op.children.get(0).value}`
        let index = self.handlers.len()
        loop index > 0:
            index -= 1
            let frame = self.handlers.get(index)
            let clause = frame.clauses.get(key)
            if clause is not Node:
                continue
            let body = single_shot_clause(clause)
            if body is not list[Node]:
                return Err(unsupported(clause))
            let names = clause.children.get(clause.children.len() - 1).children
            if names.len() != count:
                return Err(unsupported(node))
            let scope = ConstantScope({}, frame.scope)
            for position in 0..count:
                let operand = try self.evaluate(node.children.get(position), locals, depth + 1)
                scope.values.set(names.get(position).value, operand)
            # Clause code sees the declaration environment and outer handlers.
            # Restore the subject context even on abort or evaluator failure.
            let active = self.handlers
            let address = self.comptime_module
            let tail = self.tail_function
            self.handlers := []
            for outer in 0..index:
                self.handlers.append(active.get(outer))
            self.tail_function := None
            self.enter_comptime_module(frame.address)
            let result = self.block(body, scope, depth + 1, hint)
            self.enter_comptime_module(address)
            self.tail_function := tail
            self.handlers := active
            let control = try result
            let value = control.value
            if value is not ConstantValue:
                return Err(unsupported(clause))
            if control.kind == '@handler.resume':
                return Ok(value)
            if control.kind == '@handler.abort':
                frame.aborted := value
                return Err(effectful())
            return Err(unsupported(clause))
        return Err(effectful())
