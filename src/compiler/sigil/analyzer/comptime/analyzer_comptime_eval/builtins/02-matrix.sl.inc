    fn matrix_constant(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let shape = literal_matrix_shape(node)
        if shape is not list[int64]:
            return Err(unsupported(node))
        let selected = matrix_context(hint, self.records)
        let element = selected == '' ? 'float64' : selected
        let items: list[ConstantValue] = []
        for index in 0..(node.children.len() - 1):
            let child = node.children.get(index)
            items.append(try self.constant_typed_expression(child, element, locals, depth))
        let value = ConstantValue(self.records.apply_type('Matrix', [element]), items=items)
        value.dimensions := shape
        return Ok(value)

    fn matrix_dimensions(self, value: ConstantValue) -> list[int64]:
        if value.variant == 'vector':
            return [value.items.len()]
        return value.dimensions

    fn matrix_scalar(self, source: ConstantValue, operation: string) -> Result[ConstantValue, ConstantProblem]:
        let shape = self.matrix_dimensions(source)
        if operation == 'sigil_linalg_determinant':
            if shape.len() != 2 or shape.get(0) != shape.get(1):
                return Err(constant_failure('determinant requires a square matrix'))
            # Charge for the factorization before entering the native routine.
            self.steps += source.items.len() * shape.get(0)
        else:
            self.steps += source.items.len()
        if self.exhausted():
            return Err(step_limit())
        let data: list[float64] = []
        for item in source.items:
            data.append((try constant_cast('float64', item)).real)
        let built: Result[Matrix[float64], matrix.MatrixError] = matrix.from_flat(data, shape)
        return match built:
            Ok(table) => floating_value('float64', operation == 'sigil_linalg_norm' ? linalg.norm(table) : linalg.determinant(table))
            Err(issue) => Err(constant_failure(issue.message))
