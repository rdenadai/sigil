    fn constant_tail_candidate(self, signature: Signature) -> Option[Signature]:
        if signature.generics.names.len() != 0 or signature.class_callable or signature.native_intrinsic != '':
            return None
        let source = self.constant_module_function(signature.name, self.comptime_module)
        if source is not Signature or source is not signature:
            return None
        let scalars = ['bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64']
        if signature.return_type != 'none' and signature.return_type not in scalars:
            return None
        for kind in signature.parameter_types:
            if kind not in scalars:
                return None
        for clause in signature.body:
            if clause.kind == 'ContractClause' and clause.value == 'ensures':
                return None
        return signature

    fn execute_constant_entries(self, signature: Signature, first: ConstantScope, depth: int64,
                                result: string) -> Result[ConstantControl, ConstantProblem]:
        if self.tail_function is Signature:
            let completed = try self.scalar_tail_loop(signature, first)
            if completed is ConstantControl:
                return Ok(completed)
        let locals = first
        let base = self.steps
        loop:
            let outcome = try self.run_constant_body(signature.body, locals, depth, result)
            let next = outcome.restart
            if next is not ConstantScope:
                return Ok(outcome)
            self.tail_entries += 1
            if self.tail_entries > 10000000:
                return Err(step_limit())
            if self.tail_entries % 1024 == 0 and self.tail_started.elapsed() > comptime_clock.seconds(10.0):
                return Err(step_limit())
            # The expression budget limits work in one frame. A transfer
            # consumes a logical entry instead of retaining its predecessor.
            self.steps := base
            locals := next
        return Err(step_limit())

    fn constant_return(self, expression: Node, caller: ConstantScope, depth: int64, hint: string,
                       signature: Signature) -> Result[ConstantControl, ConstantProblem]:
        let node = expression
        let scope = caller
        loop node.kind in ['TernaryExpression', 'Parenthesized']:
            if node.kind == 'Parenthesized':
                node := node.children.get(0)
                continue
            let test = node.children.get(0)
            let value = try self.evaluate(test, scope, depth + 1)
            let truth = value.number != 0
            let branch = ConstantScope({}, scope)
            self.narrow_constant_condition(test, scope, branch, truth)
            node := node.children.get(truth ? 1 : 2)
            scope := branch
        if node.kind != 'CallExpression' or node.value != signature.name or scope.value(node.value) is not None:
            return Ok(ConstantControl('return', try self.evaluate(node, scope, depth, hint)))
        # Evaluate in source order against the old frame. Only after the
        # last argument may defaults read the replacement parameters.
        let supplied: map[int64, ConstantValue] = {}
        for index in 0..node.children.len():
            let argument = node.children.get(index)
            let named = argument.kind == 'NamedArgument'
            let slot = named ? signature.parameter_index(argument.value) : index
            if slot < 0 or slot >= signature.parameter_types.len() or slot in supplied:
                return Err(unsupported(argument))
            let value = named ? argument.children.get(0) : argument
            supplied.set(slot, try self.evaluate(value, scope, depth + 1, signature.parameter_types.get(slot)))
        let frame = ConstantScope({}, self.comptime_globals(self.comptime_module))
        let _ = try self.bind_constant_parameters(signature, supplied, frame, self.records, self.comptime_module, depth)
        let transfer = ConstantControl('tail')
        transfer.restart := frame
        return Ok(transfer)
