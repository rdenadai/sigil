    fn recursive_accumulator(self, routine: Signature, branches: list[Node]) -> Option[RecursiveAccumulator]:
        let kind = routine.return_type
        if kind not in ['int8', 'int32', 'int64']:
            return None
        let first = branches.get(1)
        let other = branches.get(2)
        let recurses_when_true = first.kind == 'BinaryExpression'
        let addition = recurses_when_true ? first : other
        let request = recurses_when_true ? other : first
        if addition.kind != 'BinaryExpression' or addition.token.value != '+' or self.node_kind(addition) != kind:
            return None
        let recursive = addition.children.get(0)
        let added = addition.children.get(1)
        if not self.recursive_terminal_shapes(routine, recursive, request) or self.node_kind(added) != kind:
            return None
        # Reading an integer literal or this call's scalar parameter cannot
        # observe changes made by the child or by an effect handler.
        if added.kind == 'Identifier':
            let parameter_names: set[string] = {}
            for parameter in routine.parameters:
                parameter_names.add(parameter.value)
            if not parameter_names.contains(added.value):
                return None
        else if added.kind != 'IntegerLiteral':
            return None
        return RecursiveAccumulator(routine, branches.get(0), recurses_when_true, recursive, addition, request)

    fn capture_recursive_accumulator(self, subject: Node, operation: Signature, shape: string, payload: string,
                                     plan: RecursiveAccumulator) -> Result[string, CodegenError]:
        let routine = plan.routine
        let label = symbol(routine.module_name, routine.name)
        let inputs = try self.call_arguments(subject, routine, routine.module_name, label)
        let kind = routine.return_type
        let empty = Node('ListLiteral', '', subject.token, [])
        let pending = try self.list_literal(empty, `list[{kind}]`)
        self.hold_temporary(pending)

        let original_names = self.values
        self.values := {}
        for index in 0..inputs.len():
            self.bind(routine.parameters.get(index).value, inputs.get(index))
        let group = self.next_label()
        let test = `recursive_accumulation_test{group}`
        let advance = `recursive_accumulation_advance{group}`
        let base_case = `recursive_accumulation_base{group}`
        let element = self.entry_slot(self.layouts.element_storage_type(kind))
        self.lines.append(`    br label %{test}`)
        self.lines.append(`{test}:`)
        let condition = try self.condition(plan.condition)
        let yes = plan.recurses_when_true ? advance : base_case
        let no = plan.recurses_when_true ? base_case : advance
        self.lines.append(`    br i1 {condition}, label %{yes}, label %{no}`)
        self.lines.append(`{advance}:`)
        let next = try self.call_arguments(plan.recursive, routine, routine.module_name, label)
        let added = try self.expression(plan.addition.children.get(1))
        self.store_element(element, kind, added.value)
        let appended = self.output(`call i8 @sigil_list_append(ptr {pending.value}, ptr {element})`)
        self.check_status(appended, plan.addition.token)
        for index in 0..next.len():
            let name = routine.parameters.get(index).value
            let slot = self.values.get(name)
            if slot is not StorageSlot:
                return Err(unsupported(plan.recursive))
            let value = next.get(index)
            self.lines.append(`    store {self.layouts.payload_type(value.kind)} {value.value}, ptr {slot.address}`)
        self.lines.append(`    br label %{test}`)
        self.lines.append(`{base_case}:`)
        try self.save_operation_arguments(plan.request, operation, shape, payload)
        self.values := original_names
        return Ok(pending.value)

    fn emit_recursive_accumulator(self, resumption: EffectResumption, discard: string,
                                  plan: RecursiveAccumulator) -> Result[None, CodegenError]:
        # The caller owns the immutable list. Each resume reads it in reverse,
        # preserving the original order of checked additions.
        self.native_declarations.set(discard, `define internal void {discard}(ptr %frame) \{ ret void \}`)
        let continuation = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                          self.element_types, self.native_declarations, self.global_slots)
        let kind = resumption.returned
        continuation.returns := kind
        let ty = self.layouts.payload_type(kind)
        let count = continuation.entry_slot('i64')
        let sum = continuation.entry_slot(ty)
        let element = continuation.entry_slot(self.layouts.element_storage_type(kind))
        let length = continuation.list_length('%frame')
        continuation.lines.append(`    store i64 {length}, ptr {count}`)
        continuation.lines.append(`    store {ty} %answer, ptr {sum}`)
        continuation.lines.append('    br label %recursive_accumulation_fold')
        continuation.lines.append('recursive_accumulation_fold:')
        let remaining = continuation.output(`load i64, ptr {count}`)
        let done = continuation.output(`icmp eq i64 {remaining}, 0`)
        continuation.lines.append(`    br i1 {done}, label %recursive_accumulation_return, label %recursive_accumulation_add`)
        continuation.lines.append('recursive_accumulation_add:')
        let position = continuation.output(`sub i64 {remaining}, 1`)
        let status = continuation.output(`call i8 @sigil_list_get(ptr %frame, i64 {position}, ptr {element})`)
        let list_value = Operand { kind: `list[{kind}]`, value: '%frame' }
        continuation.check_indexed_status(status, list_value, position, 'get', plan.addition.token)
        let right = continuation.load_element(element, kind)
        let left = continuation.output(`load {ty}, ptr {sum}`)
        let result = try continuation.integer_binary(plan.addition, kind, '+', left, right)
        continuation.lines.append(`    store {ty} {result.value}, ptr {sum}`)
        continuation.lines.append(`    store i64 {position}, ptr {count}`)
        continuation.lines.append('    br label %recursive_accumulation_fold')
        continuation.lines.append('recursive_accumulation_return:')
        let value = continuation.output(`load {ty}, ptr {sum}`)
        try continuation.emit_return_value(Operand { kind: kind, value: value })
        let header = `internal {ty} {resumption.callback}({ty} %answer, ptr %handlers, ptr %signal, ptr %frame)`
        self.native_declarations.set(resumption.callback, '\n'.join(continuation.defined_function(header, continuation.lines)))
        return Ok(None)
