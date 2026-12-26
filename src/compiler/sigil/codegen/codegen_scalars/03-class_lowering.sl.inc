    fn object_field(self, receiver: Operand, layout: LoweredClass, index: int64) -> StorageSlot:
        let address = self.output(`getelementptr inbounds {class_type(layout.source.name)}, ptr {receiver.value}, i32 0, i32 {index + 3}`)
        return StorageSlot { kind: layout.fields.get(index).kind, address: address }

    fn object_member(self, receiver: Operand, member: Node, token: Token, layout: LoweredClass) -> Result[Operand, CodegenError]:
        if member.kind == 'CallExpression':
            let method = layout.method(member.value)
            if method is not ClassMethod:
                return Err(unsupported(member))
            let start = self.managed_slots.len()
            let held = self.retain(receiver)
            self.hold_temporary(Operand { kind: receiver.kind, value: held, owned: true })
            let values = try self.positional_values(member, method.signature)
            # The first slots of the object and vtable match the runtime's class ABI.
            let location = self.output(`getelementptr inbounds {class_type(layout.source.name)}, ptr {held}, i32 0, i32 1`)
            let table = self.output(`load ptr, ptr {location}`)
            let address = self.output(`getelementptr inbounds ptr, ptr {table}, i64 {layout.method_slot(member.value)}`)
            let callee = self.output(`load ptr, ptr {address}`)
            let result = self.object_invoke(callee, method.signature.return_type, values, held)
            self.release_temporaries(start)
            return Ok(result)
        let index = layout.field_index(member.value)
        if member.kind != 'ClassMemberAccess' or index < 0:
            return Err(unsupported(member))
        let slot = self.object_field(receiver, layout, index)
        let value = self.load_slot(slot, slot.kind)
        let field = receiver.owned ? Operand { ...value, value: self.retain(value), owned: self.needs_storage(value.kind) } : value
        self.release(receiver)
        return member.children.len() == 0 ? Ok(field) : self.member_access(field, member.children.get(0), token)

    fn positional_values(self, node: Node, signature: Signature) -> Result[list[Operand], CodegenError]:
        if node.children.len() != signature.parameters.len():
            return Err(unsupported(node))
        let values: list[Operand] = []
        for index in 0..node.children.len():
            let part = node.children.get(index)
            let argument = try self.expression(part)
            let kind = signature.parameter_types.get(index)
            let value = try self.coerce(argument, kind, part)
            if self.needs_storage(argument.kind):
                self.hold_temporary(Operand { kind: argument.kind, value: self.retain(argument), owned: true })
            values.append(Operand { kind: kind, value: value })
        return Ok(values)

    fn object_invoke(self, callee: string, kind: string, values: list[Operand], receiver: string = '') -> Operand:
        let arguments: list[string] = []
        if receiver != '':
            arguments.append(`ptr {receiver}`)
        for value in values:
            arguments.append(`{self.layouts.llvm_type(value.kind)} {value.value}`)
        let call = `call {self.layouts.llvm_type(kind)} {callee}({', '.join(arguments)})`
        if kind == 'none':
            self.lines.append(`    {call}`)
            return Operand { kind: kind, value: '' }
        return Operand { kind: kind, value: self.output(call), owned: self.needs_storage(kind) }

    fn object_call(self, node: Node, annotation: Annotation) -> Result[Operand, CodegenError]:
        let layout = self.layouts.objects.get(annotation.reference_name)
        if layout is not LoweredClass:
            return Err(unsupported(node))
        let invocation = node
        loop invocation.kind == 'ClassMemberAccess' and invocation.children.len() == 1:
            invocation := invocation.children.get(0)
        if invocation.kind != 'CallExpression':
            return Err(unsupported(node))
        let creating = annotation.reference_module == '@new'
        let method = layout.source.methods.get(creating ? 'new' : invocation.value)
        let callee = class_symbol(layout.source.name, creating ? 'factory' : `method.{invocation.value}`)
        if method is not ClassMethod:
            if creating and invocation.children.len() == 0:
                return Ok(self.object_invoke(callee, layout.source.name, []))
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let values = try self.positional_values(invocation, method.signature)
        let result = self.object_invoke(callee, method.signature.return_type, values)
        self.release_temporaries(start)
        return Ok(result)

    fn assign_object_field(self, node: Node) -> Result[Operand, CodegenError]:
        let target = node.children.get(0)
        if target.kind not in ['ClassMemberAccess', 'ReceiverMember'] or node.token.kind not in ['=', ':=']:
            return Err(unsupported(node))
        let receiver_expression = target.kind == 'ReceiverMember'
        let binding = self.local_or_global(target.value)
        let receiver = Operand { kind: '', value: '' }
        if receiver_expression:
            receiver := try self.expression(target.children.get(0))
        else if binding is StorageSlot:
            receiver := self.load_slot(binding, binding.kind)
        else:
            return Err(unsupported(node))
        let member = target.children.get(receiver_expression ? 1 : 0)
        let layout = self.layouts.objects.get(receiver.kind)
        if layout is not LoweredClass or member.kind != 'ClassMemberAccess' or member.children.len() != 0:
            return Err(unsupported(target))
        let index = layout.field_index(member.value)
        if index < 0:
            return Err(unsupported(target))
        let start = self.managed_slots.len()
        let held = Operand { kind: receiver.kind, value: self.retain(receiver), owned: true }
        self.hold_temporary(held)
        let child = node.children.get(1)
        let operand = try self.expression(child)
        let slot = self.object_field(held, layout, index)
        let adjusted = try self.coerce(operand, slot.kind, child)
        let value = Operand { kind: slot.kind, value: adjusted, owned: operand.owned }
        self.check_object_writable(held, value, node.token)
        self.store_object_field(slot, value)
        # Expressions returning the new value must hold it across release of the receiver.
        let result = Operand { kind: slot.kind, value: self.retain(Operand { ...value, owned: false }), owned: self.needs_storage(slot.kind) }
        self.release_temporaries(start)
        return Ok(result)

    fn check_object_writable(self, holder: Operand, pending: Operand, token: Token) -> None:
        let count = self.output(`load i64, ptr {holder.value}`)
        let frozen = self.output(`icmp slt i64 {count}, 0`)
        let label = self.next_label()
        self.lines.append(`    br i1 {frozen}, label %frozen{label}, label %writable{label}`)
        self.lines.append(`frozen{label}:`)
        self.release(pending)
        self.release_function_values()
        let place = (token.line << 32) | token.column
        self.lines.append(`    call void @sigil_class_refuse_frozen(ptr @{self.source_label}, i64 {place})`)
        self.lines.append('    unreachable')
        self.lines.append(`writable{label}:`)

    fn store_object_field(self, slot: StorageSlot, operand: Operand) -> None:
        let value = self.retain(operand)
        if self.needs_storage(slot.kind):
            self.release_slot(slot)
        self.lines.append(`    store {self.layouts.llvm_type(slot.kind)} {value}, ptr {slot.address}`)

    fn lower_method(self, layout: LoweredClass, method: ClassMethod) -> Result[list[string], CodegenError]:
        let signature = method.signature
        self.constructing := signature.name == 'new'
        self.returns := self.constructing ? 'none' : signature.return_type
        let parameters: list[string] = []
        if self.constructing:
            # The factory's owned slot carries an explicit reassignment of self back to its caller.
            parameters.append('ptr %self.slot')
            self.values.set('self', StorageSlot { kind: layout.source.name, address: '%self.slot' })
        else if not method.is_static:
            parameters.append('ptr %self')
            self.bind('self', Operand { kind: layout.source.name, value: '%self' })
        for parameter in self.bind_parameters(signature):
            parameters.append(parameter)
        let returned = try self.block(signature.body, scoped=false)
        if not returned:
            if self.returns == 'none':
                self.release_function_values()
                self.lines.append('    ret void')
            else:
                return Err(unsupported(method.node))
        let name = class_symbol(layout.source.name, `method.{signature.name}`)
        return Ok(self.defined_function(`{self.layouts.llvm_type(self.returns)} {name}({', '.join(parameters)})`, self.lines))

    fn allocate_instance(self, layout: LoweredClass, frozen_identity: string = '') -> Operand:
        let name = layout.source.name
        let ty = class_type(name)
        let table = class_symbol(name, 'vtable')
        let bytes = `ptrtoint (ptr getelementptr ({ty}, ptr null, i64 1) to i64)`
        let instance = self.output(`call ptr @calloc(i64 1, i64 {bytes})`)
        let absent = self.output(`icmp eq ptr {instance}, null`)
        self.guard(absent, '.out_of_memory', layout.source.node.token)
        let header = frozen_identity == '' ? '1' : '-9223372036854775807'
        self.lines.append(`    store i64 {header}, ptr {instance}`)
        let location = self.output(`getelementptr inbounds {ty}, ptr {instance}, i32 0, i32 1`)
        self.lines.append(`    store ptr {table}, ptr {location}`)
        let identity = frozen_identity == '' ? self.output('call i64 @sigil_class_new_id()') : frozen_identity
        let id_slot = self.output(`getelementptr inbounds {ty}, ptr {instance}, i32 0, i32 2`)
        self.lines.append(`    store i64 {identity}, ptr {id_slot}`)
        return Operand { kind: name, value: instance, owned: true }

    fn lower_factory(self, layout: LoweredClass) -> Result[list[string], CodegenError]:
        let name = layout.source.name
        let holder = self.allocate_instance(layout)
        let instance = holder.value
        let owned = self.hold_temporary(holder)
        for index in 0..layout.fields.len():
            let field = layout.fields.get(index)
            if field.initialized:
                let child = field.node.children.get(field.node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0)
                let operand = try self.expression(child)
                let value = try self.coerce(operand, field.kind, child)
                self.store_object_field(self.object_field(holder, layout, index), Operand { kind: field.kind, value: value, owned: operand.owned })
        let parameters: list[string] = []
        let result = instance
        let constructor = layout.source.methods.get('new')
        if constructor is ClassMethod:
            let arguments: list[Operand] = []
            let signature = constructor.signature
            for index in 0..signature.parameter_types.len():
                let kind = signature.parameter_types.get(index)
                parameters.append(`{self.layouts.llvm_type(kind)} %p{index}`)
                arguments.append(Operand { kind: kind, value: `%p{index}` })
            self.object_invoke(class_symbol(name, 'method.new'), 'none', arguments, owned)
            result := self.output(`load ptr, ptr {owned}`)
        let _ = self.managed_slots.pop()
        self.lines.append(`    ret ptr {result}`)
        return Ok(self.defined_function(`ptr {class_symbol(name, 'factory')}({', '.join(parameters)})`, self.lines))

    fn lower_frozen_copy(self, layout: LoweredClass) -> list[string]:
        let name = layout.source.name
        let missing = self.output('icmp eq ptr %source, null')
        self.lines.append(`    br i1 {missing}, label %absent, label %present`)
        self.lines.append('absent:')
        self.lines.append('    ret ptr null')
        self.lines.append('present:')
        let count = self.output('load i64, ptr %source')
        let already_frozen = self.output(`icmp slt i64 {count}, 0`)
        self.lines.append(`    br i1 {already_frozen}, label %share, label %copy`)
        self.lines.append('share:')
        self.lines.append('    call void @sigil_class_retain(ptr %source)')
        self.lines.append('    ret ptr %source')
        self.lines.append('copy:')
        let visit = self.output('call ptr @sigil_snapshot_enter(ptr %source)')
        let before = Operand { kind: name, value: '%source' }
        let id_slot = self.output(`getelementptr inbounds {class_type(name)}, ptr %source, i32 0, i32 2`)
        let identity = self.output(`load i64, ptr {id_slot}`)
        let instance = self.allocate_instance(layout, identity)
        for index in 0..layout.fields.len():
            let old_slot = self.object_field(before, layout, index)
            let copied = self.snapshot(self.load_slot(old_slot, old_slot.kind))
            let new_slot = self.object_field(instance, layout, index)
            self.lines.append(`    store {self.layouts.llvm_type(new_slot.kind)} {copied}, ptr {new_slot.address}`)
        self.lines.append(`    call void @sigil_snapshot_leave(ptr {visit})`)
        self.lines.append(`    ret ptr {instance.value}`)
        return self.defined_function(`ptr {class_symbol(name, 'frozen_copy')}(ptr %source)`, self.lines)

    fn lower_destroy(self, layout: LoweredClass) -> list[string]:
        let name = layout.source.name
        let instance = Operand { kind: name, value: '%self' }
        for index in 0..layout.fields.len():
            let field = layout.fields.get(index)
            if self.needs_storage(field.kind):
                self.release_slot(self.object_field(instance, layout, index))
        self.lines.append('    ret void')
        return self.defined_function(`void {class_symbol(name, 'destroy')}(ptr %self)`, self.lines)

    fn lower_equality(self, layout: LoweredClass) -> list[string]:
        let name = layout.source.name
        self.lines.append('    %missing.left = icmp eq ptr %left, null')
        self.lines.append('    %missing.right = icmp eq ptr %right, null')
        self.lines.append('    %missing = or i1 %missing.left, %missing.right')
        self.lines.append('    br i1 %missing, label %absent, label %compare')
        self.lines.append('absent:')
        self.lines.append('    %same = icmp eq ptr %left, %right')
        self.lines.append('    ret i1 %same')
        self.lines.append('compare:')
        let result = self.object_invoke(class_symbol(name, 'method.equals'), 'bool', [Operand { kind: name, value: '%right' }], '%left')
        self.lines.append(`    ret i1 {result.value}`)
        return self.defined_function(`i1 {class_symbol(name, 'equals')}(ptr %left, ptr %right)`, self.lines)

    fn lower_vtable(self, layout: LoweredClass) -> list[string]:
        let name = layout.source.name
        let table = [`ptr {class_symbol(name, 'destroy')}`]
        for method in layout.method_order:
            let owner = layout.methods.get(method)
            if owner is ClassLayout:
                let method_entry = `method.{method}`
                table.append(`ptr {class_symbol(owner.name, method_entry)}`)
        let ty = `[{table.len()} x ptr]`
        return [`{class_symbol(name, 'vtable')} = private constant {ty} [{', '.join(table)}]`]

    fn equal_enums(self, left: string, right: string) -> string:
        return self.output(`call i1 @.sigil.enum.equals(ptr {left}, ptr {right})`)
