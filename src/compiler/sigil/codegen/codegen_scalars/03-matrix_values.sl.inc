    fn matrix_dtype(self, element: string) -> int64:
        return match element:
            'bool' => 0
            'int8' => 1
            'int32' => 2
            'int64' => 3
            'float32' => 4
            'float64' => 5
            'byte' => 6
            _ => -1

    fn matrix_position(self, token: Token) -> None:
        self.native_declarations.set('sigil_matrix_at', 'declare void @sigil_matrix_at(ptr, i64)')
        let place = (token.line << 32) | token.column
        self.lines.append(`    call void @sigil_matrix_at(ptr @{self.source_label}, i64 {place})`)

    fn matrix_literal(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let element = matrix_element_kind(kind)
        let dtype = self.matrix_dtype(element)
        if dtype < 0 or dtype > 5:
            return Err(unsupported(node))
        let count = node.children.len() - 1
        let shape = node.children.get(count).value
        let axes = shape.split(',')
        let fields: list[string] = []
        for axis in axes:
            fields.append(`i64 {axis}`)
        let shape_label = `.sigil.matrix.shape.{encoding.hex(encoding.utf8(shape))}`
        self.native_declarations.set(shape_label, `@{shape_label} = private unnamed_addr constant [{axes.len()} x i64] [{', '.join(fields)}]`)
        let storage = self.layouts.element_storage_type(element)
        let array_type = `[{count} x {storage}]`
        let values = self.matrix_literal_storage(node, element, array_type, count)
        let data = values is string ? values : self.entry_slot(array_type)
        if values is None:
            for index in 0..count:
                let child = node.children.get(index)
                let value = try self.coerce(try self.expression(child), element, child)
                let address = self.output(`getelementptr inbounds {array_type}, ptr {data}, i32 0, i64 {index}`)
                self.store_element(address, element, value)
        self.native_declarations.set('sigil_matrix_literal', 'declare ptr @sigil_matrix_literal(i32, i64, ptr, ptr)')
        let result = self.output(`call ptr @sigil_matrix_literal(i32 {dtype}, i64 {axes.len()}, ptr @{shape_label}, ptr {data})`)
        return Ok(Operand { kind: kind, value: result, owned: true })

    fn matrix_literal_storage(self, node: Node, element: string, shape: string, count: int64) -> Option[string]:
        let storage = self.layouts.element_storage_type(element)
        let fields: list[string] = []
        for index in 0..count:
            let child = node.children.get(index)
            let value = ''
            if element == 'bool' and child.kind == 'BooleanLiteral':
                value := child.value.lower() == 'true' ? '1' : '0'
            else if element == 'float64' and child.kind == 'FloatLiteral':
                value := float_constant(child.value)
            else if element != 'bool':
                let number = signed_integer_literal(child)
                if number is int64 and (element != 'float32' or number >= -16777216 and number <= 16777216):
                    value := floating(element) ? float_constant(number.to_string()) : number.to_string()
            if value == '':
                return None
            fields.append(`{storage} {value}`)
        let data = ', '.join(fields)
        let label = `.sigil.matrix.values{self.source_label}.{node.token.line}.{node.token.column}.{element}`
        self.native_declarations.set(label, `@{label} = private unnamed_addr constant {shape} [{data}]`)
        return `@{label}`

    fn matrix_binary(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let left = self.hold_argument(try self.expression(node.children.get(0)))
        let right = self.hold_argument(try self.expression(node.children.get(1)))
        let result = try self.matrix_operation(node, kind, node.token.kind, left, right)
        self.release_temporaries(start)
        return Ok(result)

    fn matrix_operation(self, node: Node, kind: string, operator: string, left: Operand, right: Operand) -> Result[Operand, CodegenError]:
        let action = match operator:
            '+' => 0
            '-' => 1
            '*' => 2
            '/' => 3
            _ => -1
        if action < 0:
            return Err(unsupported(node))
        let left_matrix = matrix_element_kind(left.kind)
        let right_matrix = matrix_element_kind(right.kind)
        if left_matrix == '' and right_matrix == '':
            return Err(unsupported(node))
        let scalar = 'null'
        if left_matrix == '' or right_matrix == '':
            let value = left_matrix == '' ? left : right
            let element = left_matrix == '' ? right_matrix : left_matrix
            scalar := self.entry_slot(self.layouts.element_storage_type(element))
            self.store_element(scalar, element, try self.coerce(value, element, node))
        let a = left_matrix == '' ? 'null' : left.value
        let b = right_matrix == '' ? 'null' : right.value
        self.matrix_position(node.token)
        self.native_declarations.set('sigil_matrix_operate', 'declare ptr @sigil_matrix_operate(i32, ptr, ptr, ptr)')
        let result = self.output(`call ptr @sigil_matrix_operate(i32 {action}, ptr {a}, ptr {b}, ptr {scalar})`)
        return Ok(Operand { kind: kind, value: result, owned: true })

    fn matrix_from_scalar(self, operand: Operand, kind: string, node: Node) -> Result[Operand, CodegenError]:
        let element = matrix_element_kind(kind)
        let dtype = self.matrix_dtype(element)
        if dtype < 0 or dtype > 5:
            return Err(unsupported(node))
        let place = self.entry_slot(self.layouts.element_storage_type(element))
        self.store_element(place, element, try self.coerce(operand, element, node))
        self.native_declarations.set('sigil_matrix_literal', 'declare ptr @sigil_matrix_literal(i32, i64, ptr, ptr)')
        let value = self.output(`call ptr @sigil_matrix_literal(i32 {dtype}, i64 0, ptr null, ptr {place})`)
        return Ok(Operand { kind: kind, value: value, owned: true })
