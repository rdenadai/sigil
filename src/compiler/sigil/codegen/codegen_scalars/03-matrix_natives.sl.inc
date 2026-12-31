    fn matrix_result_slot(self, ty: string) -> string:
        # C can leave the inactive Result payload unwritten. Ownership code visits both fields.
        let slot = self.entry_slot(ty)
        self.lines.append(`    store {ty} zeroinitializer, ptr {slot}`)
        return slot

    fn matrix_call_position(self, token: Token) -> None:
        self.native_declarations.set('sigil_matrix_call_at', 'declare void @sigil_matrix_call_at(ptr, i64)')
        let place = (token.line << 32) | token.column
        self.lines.append(`    call void @sigil_matrix_call_at(ptr @{self.source_label}, i64 {place})`)

    fn matrix_native_call(self, callee: string, kind: string, values: list[Operand], node: Node) -> Result[Operand, CodegenError]:
        let parts = sum_parts(kind)
        let wraps_result = parts.len() == 2
        let dtype = self.matrix_dtype(matrix_element_kind(wraps_result ? parts.get(0) : kind))
        if dtype < 0 or dtype > 5:
            return Err(unsupported(node))
        let parameters: list[string] = []
        let arguments: list[string] = []
        for index in 0..values.len():
            let operand = values.get(index)
            let element = ((callee == 'sigil_matrix_fill' and index == 2) or callee == 'sigil_matrix_arange' or
                           (callee == 'sigil_matrix_linspace' and index < 2))
            let ty = self.layouts.llvm_type(operand.kind)
            let value = operand.value
            if element:
                let slot = self.entry_slot(self.layouts.element_storage_type(operand.kind))
                self.store_element(slot, operand.kind, value)
                ty := 'ptr'
                value := slot
            else if callee == 'sigil_matrix_test' and index == 1:
                value := self.output(`zext i1 {value} to i8`)
                ty := 'i8'
            parameters.append(ty)
            arguments.append(`{ty} {value}`)
        if callee in ['sigil_matrix_create', 'sigil_matrix_fill', 'sigil_matrix_arange', 'sigil_matrix_linspace', 'sigil_matrix_eye',
                      'sigil_matrix_nest', 'sigil_matrix_flat']:
            parameters.append('i32')
            arguments.append(`i32 {dtype}`)
        if callee in ['sigil_matrix_nest', 'sigil_matrix_flat']:
            let leaf = values.get(1).kind
            let depth: int64 = 0
            let arrays: int64 = 0
            loop true:
                let listed = list_element(leaf)
                let fixed = array_parts(leaf)
                if listed != '':
                    leaf := listed
                else if fixed.len() == 2:
                    # The runtime only reads the mask after checking the maximum supported rank.
                    if depth < 32:
                        arrays := arrays | (int64(1) << depth)
                    leaf := fixed.get(0)
                else:
                    break
                depth += 1
            let source = self.matrix_dtype(leaf)
            if source < 0 or depth == 0:
                return Err(unsupported(node))
            parameters.append('i32')
            parameters.append('i64')
            parameters.append('i64')
            arguments.append(`i32 {source}`)
            arguments.append(`i64 {depth}`)
            arguments.append(`i64 {arrays}`)
        self.native_declarations.set('sigil_matrix_take_call', 'declare void @sigil_matrix_take_call()')
        self.lines.append('    call void @sigil_matrix_take_call()')
        if wraps_result:
            let ty = self.layouts.llvm_type(kind)
            let slot = self.matrix_result_slot(ty)
            parameters.append('ptr')
            arguments.append(`ptr {slot}`)
            self.native_declarations.set(callee, `declare void @{callee}({', '.join(parameters)})`)
            self.lines.append(`    call void @{callee}({', '.join(arguments)})`)
            return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`), owned: true })
        self.native_declarations.set(callee, `declare ptr @{callee}({', '.join(parameters)})`)
        return Ok(Operand { kind: kind, value: self.output(`call ptr @{callee}({', '.join(arguments)})`), owned: true })
