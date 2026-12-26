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
        let descending = '0'
        let flag = arguments.descending
        if flag is Node:
            let predicate = try self.condition(collection_argument(flag))
            descending := self.output(`zext i1 {predicate} to i8`)
        let callback = arguments.callback
        let status = ''
        if callback is Node:
            let value = collection_argument(callback)
            let info = self.kinds.get(key(value.kind, value.token, value.value))
            if info is not Annotation or info.reference_name == '' or info.reference_module.starts_with('@'):
                return Err(unsupported(value))
            let callee = self.signatures.get(qualified(info.reference_module, info.reference_name))
            if (callee is not Signature or callee.c_import_name != '' or callee.native_intrinsic != '' or
                callee.parameter_types != [element] or callee.return_type == 'none'):
                return Err(unsupported(value))
            let adapter = self.sort_key_adapter(element, callee.return_type)
            self.element_types.add(callee.return_type)
            let keys = element_operations(callee.return_type)
            let target = symbol(callee.module_name, callee.name)
            let compare = try self.order_callback(callee.return_type, value)
            status := self.output(`call i8 @sigil_list_sort_keys(ptr {receiver.value}, ptr @{keys}, ptr @{adapter}, ptr {target}, ptr null, ptr {compare}, i8 {descending})`)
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

    fn sort_key_adapter(self, element: string, result: string) -> string:
        let name = `.sigil.sort_key.{encoding.hex(encoding.utf8(qualified(element, result)))}`
        if self.native_declarations.get(name) is None:
            let input = self.layouts.llvm_type(element)
            let output_type = self.layouts.llvm_type(result)
            let definition = [`define internal i8 @{name}(ptr %function, ptr %environment, ptr %element, ptr %key) \{`,
                              `    %value = load {input}, ptr %element`,
                              `    %order = call {output_type} %function({input} %value)`,
                              `    store {output_type} %order, ptr %key`, '    ret i8 1', '}']
            self.native_declarations.set(name, '\n'.join(definition))
        return name
