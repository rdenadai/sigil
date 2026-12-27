    fn matrix_operation_index(self, names: list[string], name: string) -> int64:
        for index in 0..names.len():
            if names.get(index) == name:
                return index
        return -1

    fn matrix_numeric_member(self, receiver: Operand, member: Node, element: string, token: Token) -> Result[Operand, CodegenError]:
        let name = member.value
        let matrix = receiver.value
        let kind = self.node_kind(member)
        let reductions = ['sum', 'prod', 'min', 'max', 'mean', 'argmin', 'argmax', 'all', 'any']
        let functions = ['sqrt', 'exp', 'expm1', 'log', 'log1p', 'log2', 'log10', 'sin', 'cos', 'tan',
                         'asin', 'acos', 'atan', 'floor', 'ceil', 'trunc', 'round']
        if name in reductions:
            return self.matrix_reduction(matrix, member, kind, self.matrix_operation_index(reductions, name), token)
        if name in ['var', 'std', 'median', 'quantile']:
            return self.matrix_distribution(matrix, member, kind, token)
        if name in ['to_list', 'to_flat_list', 'to_rows', 'to_array', 'to_nested']:
            return self.matrix_collection(matrix, member, kind)
        let callee = `sigil_matrix_{name}`
        let parameters = 'ptr'
        let arguments = `ptr {matrix}`
        if name in functions:
            callee := 'sigil_matrix_map'
            parameters := 'i32, ptr'
            arguments := `i32 {self.matrix_operation_index(functions, name)}, ptr {matrix}`
        else if name in ['matmul', 'both', 'either', 'searchsorted']:
            let child = self.matrix_member_argument(member, name == 'searchsorted' ? 'values' : 'other', 0)
            let other = self.hold_argument(try self.expression(child))
            if other.kind != receiver.kind:
                return Err(unsupported(child))
            parameters := 'ptr, ptr'
            arguments := `ptr {matrix}, ptr {other.value}`
        else if name in ['cumsum', 'cumprod', 'sort', 'argsort']:
            let child = self.matrix_member_argument(member, 'axis', 0)
            let axis = try self.coerce(try self.expression(child), 'int64', child)
            parameters := 'ptr, i64'
            arguments := `ptr {matrix}, i64 {axis}`
        else if name == 'clip':
            let lower = self.matrix_member_argument(member, 'lower', 0)
            let upper = self.matrix_member_argument(member, 'upper', 1)
            let min_slot = self.entry_slot(self.layouts.element_storage_type(element))
            let max_slot = self.entry_slot(self.layouts.element_storage_type(element))
            self.store_element(min_slot, element, try self.coerce(try self.expression(lower), element, lower))
            self.store_element(max_slot, element, try self.coerce(try self.expression(upper), element, upper))
            parameters := 'ptr, ptr, ptr'
            arguments := `ptr {matrix}, ptr {min_slot}, ptr {max_slot}`
        else if name == 'pow':
            let child = self.matrix_member_argument(member, 'exponent', 0)
            let exponent = try self.coerce(try self.expression(child), element, child)
            let extended = element == 'float32' ? self.output(`fpext float {exponent} to double`) : exponent
            parameters := 'ptr, double'
            arguments := `ptr {matrix}, double {extended}`
        else if name not in ['negate', 'abs', 'negated', 'unique']:
            return Err(unsupported(member))
        self.native_declarations.set(callee, `declare ptr @{callee}({parameters})`)
        self.matrix_position(token)
        return Ok(Operand { kind: kind, value: self.output(`call ptr @{callee}({arguments})`), owned: true })

    fn matrix_reduction(self, matrix: string, member: Node, kind: string, operation: int64, token: Token) -> Result[Operand, CodegenError]:
        if matrix_element_kind(kind) != '':
            let child = self.matrix_member_argument(member, 'axis', 0)
            let axis = try self.coerce(try self.expression(child), 'int64', child)
            self.native_declarations.set('sigil_matrix_reduce_axis', 'declare ptr @sigil_matrix_reduce_axis(i32, ptr, i64)')
            self.matrix_position(token)
            let value = self.output(`call ptr @sigil_matrix_reduce_axis(i32 {operation}, ptr {matrix}, i64 {axis})`)
            return Ok(Operand { kind: kind, value: value, owned: true })
        let slot = self.entry_slot(self.layouts.element_storage_type(kind))
        self.native_declarations.set('sigil_matrix_reduce', 'declare void @sigil_matrix_reduce(i32, ptr, ptr)')
        self.matrix_position(token)
        self.lines.append(`    call void @sigil_matrix_reduce(i32 {operation}, ptr {matrix}, ptr {slot})`)
        return Ok(Operand { kind: kind, value: self.load_element(slot, kind) })

    fn matrix_distribution(self, matrix: string, member: Node, kind: string, token: Token) -> Result[Operand, CodegenError]:
        let quantiles = member.value in ['median', 'quantile']
        let whole = matrix_element_kind(kind) == ''
        let callee = quantiles ? 'sigil_matrix_quantile' : 'sigil_matrix_spread'
        let parameters = 'ptr, i8, i64, i64, i8, ptr'
        let extra = '0'
        let part = '0.5'
        if member.value == 'quantile':
            let child = self.matrix_member_argument(member, 'part', 0)
            part := try self.coerce(try self.expression(child), 'float64', child)
        let axis = '0'
        if not whole:
            let child = self.matrix_member_argument(member, 'axis', member.value == 'quantile' ? 1 : 0)
            axis := try self.coerce(try self.expression(child), 'int64', child)
        if not quantiles:
            let child = self.matrix_member_argument(member, 'ddof', 1)
            if child.kind != '':
                extra := try self.coerce(try self.expression(child), 'int64', child)
        let last = 'null'
        if whole:
            last := self.entry_slot(self.layouts.element_storage_type(kind))
        let operands = `ptr {matrix}, i8 {whole ? 1 : 0}, i64 {axis}`
        let distribution = `i64 {extra}, i8 {member.value == 'std' ? 1 : 0}`
        if quantiles:
            parameters := 'ptr, i8, i64, i8, double, ptr'
            distribution := `i8 {member.value == 'median' ? 1 : 0}, double {part}`
        self.native_declarations.set(callee, `declare ptr @{callee}({parameters})`)
        self.matrix_position(token)
        let value = self.output(`call ptr @{callee}({operands}, {distribution}, ptr {last})`)
        return Ok(Operand { kind: kind, value: whole ? self.load_element(last, kind) : value, owned: not whole })

    fn matrix_collection(self, matrix: string, member: Node, kind: string) -> Result[Operand, CodegenError]:
        let parts = sum_parts(kind)
        if parts.len() != 2 or not self.layouts.available(kind):
            return Err(unsupported(member))
        let leaf = parts.get(0)
        let widths: list[string] = []
        let elements: list[string] = []
        loop true:
            let listed = list_element(leaf)
            let fixed = array_parts(leaf)
            if listed != '':
                widths.append('-1')
                elements.append(listed)
                leaf := listed
            else if fixed.len() == 2:
                widths.append(fixed.get(1))
                elements.append(fixed.get(0))
                leaf := fixed.get(0)
            else:
                break
        if elements.len() == 0:
            return Err(unsupported(member))
        let level_type = '{ i64, ptr }'
        let levels_type = `[{elements.len()} x {level_type}]`
        let levels = self.entry_slot(levels_type)
        for index in 0..elements.len():
            let element = elements.get(index)
            self.element_types.add(element)
            let length = self.output(`getelementptr inbounds {levels_type}, ptr {levels}, i32 0, i64 {index}, i32 0`)
            self.lines.append(`    store i64 {widths.get(index)}, ptr {length}`)
            let ops = self.output(`getelementptr inbounds {levels_type}, ptr {levels}, i32 0, i64 {index}, i32 1`)
            self.lines.append(`    store ptr @{element_operations(element)}, ptr {ops}`)
        let rank = member.value == 'to_flat_list' ? 0 : elements.len()
        let operation = `.matrix.operation.{member.value}`
        self.constants.set(operation, `matrix.{member.value}`)
        let ty = self.layouts.llvm_type(kind)
        let slot = self.matrix_result_slot(ty)
        self.native_declarations.set('sigil_matrix_collect', 'declare void @sigil_matrix_collect(ptr, ptr, i64, ptr, ptr)')
        self.lines.append(`    call void @sigil_matrix_collect(ptr @{operation}, ptr {matrix}, i64 {rank}, ptr {levels}, ptr {slot})`)
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`), owned: true })
