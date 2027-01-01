    # Resolve register numbers once for pure scalar expressions. Unknown
    # operators, conversions and effectful bodies use the normal evaluator.
    # A register holds an int32 widened to int64, so +, - and * cannot
    # overflow the host before the result has been checked.
    fn tail_register(self, node: Node, signature: Signature, registers: list[int64], program: list[int64]) -> int64:
        if node.kind == 'Parenthesized':
            return self.tail_register(node.children.get(0), signature, registers, program)
        if node.kind == 'Identifier':
            return signature.parameter_index(node.value)
        if node.kind == 'IntegerLiteral':
            let value = integer_literal(node.value)
            if value is not int64 or not fits_int32(value):
                return -1
            registers.append(value)
            return registers.len() - 1
        if node.kind != 'BinaryExpression' or node.token.kind not in ['+', '-', '*']:
            return -1
        let left = self.tail_register(node.children.get(0), signature, registers, program)
        let right = self.tail_register(node.children.get(1), signature, registers, program)
        if left < 0 or right < 0:
            return -1
        let operation: int64 = node.token.kind == '+' ? 1 : node.token.kind == '-' ? 2 : 3
        program.append(operation)
        program.append(left)
        program.append(right)
        program.append(registers.len())
        registers.append(0)
        return registers.len() - 1

    fn scalar_tail_loop(self, signature: Signature, locals: ConstantScope) -> Result[Option[ConstantControl], ConstantProblem]:
        if signature.body.len() != 1 or signature.body.get(0).kind != 'ReturnStatement' or signature.body.get(0).children.len() != 1:
            return Ok(None)
        let expression = signature.body.get(0).children.get(0)
        if (expression.kind == 'CallExpression' and expression.value == signature.name and
            expression.children.len() == 0 and signature.parameters.len() == 0):
            # A deterministic cycle with no inputs or intervening operations.
            return Err(step_limit())
        if expression.kind != 'TernaryExpression' or signature.return_type != 'int32':
            return Ok(None)
        let test = expression.children.get(0)
        if test.kind != 'LogicalExpression' or test.token.kind not in ['==', '!=', '<', '>', '<=', '>=']:
            return Ok(None)
        let yes = expression.children.get(1)
        let no = expression.children.get(2)
        let again = yes.kind == 'CallExpression'
        let call = again ? yes : no
        if (call.kind != 'CallExpression' or call.value != signature.name or call.children.len() != signature.parameters.len() or
            signature.parameter_index(signature.name) >= 0):
            return Ok(None)
        let registers: list[int64] = []
        for parameter in signature.parameters:
            let value = locals.value(parameter.value)
            if value is not ConstantValue or value.kind != 'int32':
                return Ok(None)
            registers.append(value.number)
        let program: list[int64] = []
        let left = self.tail_register(test.children.get(0), signature, registers, program)
        let right = self.tail_register(test.children.get(1), signature, registers, program)
        if left < 0 or right < 0 or program.len() != 0:
            return Ok(None)
        let moves: list[int64] = []
        for argument in call.children:
            let source = self.tail_register(argument, signature, registers, program)
            if source < 0:
                return Ok(None)
            if source < signature.parameters.len():
                # Snapshot direct references before writing any parameter.
                program.append(0)
                program.append(source)
                program.append(source)
                program.append(registers.len())
                source := registers.len()
                registers.append(0)
            moves.append(source)
        let transfer_end = program.len()
        let result = self.tail_register(again ? no : yes, signature, registers, program)
        if result < 0:
            return Ok(None)
        let comparison = test.token.kind
        let limit = program.len()
        loop self.cpu_budget is EvaluationTime or self.tail_entries < 10000000:
            if self.tail_entries % 1024 == 0 and self.expired_tail_budget():
                return Err(step_limit())
            let a = registers.get(left)
            let b = registers.get(right)
            let truth = match comparison:
                '==' => a == b
                '!=' => a != b
                '<' => a < b
                '>' => a > b
                '<=' => a <= b
                _ => a >= b
            let offset: int64 = truth == again ? 0 : transfer_end
            let end = truth == again ? transfer_end : limit
            loop offset < end:
                let op = program.get(offset)
                let first = registers.get(program.get(offset + 1))
                let second = registers.get(program.get(offset + 2))
                let value = op == 1 ? first + second : op == 2 ? first - second : op == 3 ? first * second : first
                if not fits_int32(value):
                    return Err(constant_failure('integer overflow'))
                registers.set(program.get(offset + 3), value)
                offset += 4
            if truth != again:
                return Ok(ConstantControl('return', ConstantValue('int32', registers.get(result))))
            for index in 0..moves.len():
                registers.set(index, registers.get(moves.get(index)))
            self.tail_entries += 1
        return Err(step_limit())
