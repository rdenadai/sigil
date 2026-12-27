    fn ordered_scalar(self, kind: string) -> int64:
        # Matches the order table in runtime/lists.c.
        return match kind:
            'byte' => 0
            'int8' => 1
            'int32' => 2
            'int64' => 3
            'float32' => 4
            'float64' => 5
            'char' => 6
            'string' => 7
            _ => -1

    fn lower_list_sort(self, receiver: Operand, member: Node, element: string, token: Token) -> Result[Operand, CodegenError]:
        return match sort_arguments(member):
            Ok(arguments) => self.emit_list_sort(receiver, member, element, token, arguments)
            Err(_) => Err(unsupported(member))

    fn emit_list_sort(self, receiver: Operand, member: Node, element: string, token: Token,
                      arguments: SortArguments) -> Result[Operand, CodegenError]:
        let callback = arguments.callback
        let key = Operand { kind: '', value: '' }
        let result_kind = ''
        if callback is Node:
            let value = collection_argument(callback)
            let parts = callable_parts(self.node_kind(value))
            if parts.len() != 2 or parts.get(0) != element or parts.get(1) == 'none':
                return Err(unsupported(value))
            key := self.hold_argument(try self.expression(value))
            result_kind := parts.get(1)
        let descending = '0'
        let flag = arguments.descending
        if flag is Node:
            let predicate = try self.condition(collection_argument(flag))
            descending := self.output(`zext i1 {predicate} to i8`)
        let status = ''
        if callback is Node:
            let target = self.output(`extractvalue {CALLABLE_VALUE} {key.value}, 0`)
            let environment = self.output(`extractvalue {CALLABLE_VALUE} {key.value}, 1`)
            let adapter = self.iterator_callback_adapter(element, result_kind, false)
            self.element_types.add(result_kind)
            let keys = element_operations(result_kind)
            let compare = try self.order_callback(result_kind, callback)
            status := self.output(`call i8 @sigil_list_sort_keys(ptr {receiver.value}, ptr @{keys}, ptr @{adapter}, ptr {target}, ptr {environment}, ptr {compare}, i8 {descending})`)
        else:
            let order = self.ordered_scalar(element)
            if order < 0:
                let compare = try self.order_callback(element, member)
                status := self.output(`call i8 @sigil_list_sort_by(ptr {receiver.value}, ptr {compare}, i8 {descending})`)
            else:
                status := self.output(`call i8 @sigil_list_sort(ptr {receiver.value}, i8 {order}, i8 {descending})`)
        self.check_status(status, token)
        return Ok(Operand { kind: 'none', value: '' })

    fn order_callback(self, kind: string, node: Node) -> Result[string, CodegenError]:
        let order = self.ordered_scalar(kind)
        if order >= 0:
            return Ok(self.output(`call ptr @sigil_list_order(i8 {order})`))
        let name = `.sigil.order.{encoding.hex(encoding.utf8(kind))}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let left = Operand { kind: kind, value: emitter.load_element('%left', kind) }
            let right = Operand { kind: kind, value: emitter.load_element('%right', kind) }
            let comparison = try emitter.derived_order(left, right, node)
            emitter.lines.append(`    ret i32 {comparison}`)
            let definition = emitter.defined_function(`internal i32 @{name}(ptr %left, ptr %right)`, emitter.lines)
            self.native_declarations.set(name, '\n'.join(definition))
        return Ok(`@{name}`)

    fn lower_list_search(self, receiver: Operand, member: Node, element: string) -> Result[Operand, CodegenError]:
        let argument = collection_argument(member.children.get(0))
        let value = try self.convert(try self.expression(argument), element, argument)
        let slot = self.entry_slot(self.layouts.element_storage_type(element))
        self.store_element(slot, element, value.value)
        let compare = try self.order_callback(element, argument)
        self.native_declarations.set('sigil_list_search', 'declare i64 @sigil_list_search(ptr, ptr, ptr)')
        let result = self.output(`call i64 @sigil_list_search(ptr {receiver.value}, ptr {slot}, ptr {compare})`)
        self.release(value)
        return Ok(self.option_index(result))

    fn option_index(self, result: string) -> Operand:
        let kind = 'Option[int64]'
        let found = self.output(`icmp sge i64 {result}, 0`)
        let position = self.output(`select i1 {found}, i64 {result}, i64 0`)
        let ty = self.layouts.llvm_type(kind)
        let tag = self.output(`insertvalue {ty} zeroinitializer, i1 {found}, 0`)
        return Operand { kind: kind, value: self.output(`insertvalue {ty} {tag}, i64 {position}, 1`) }
