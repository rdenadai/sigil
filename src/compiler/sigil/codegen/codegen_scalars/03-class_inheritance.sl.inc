    fn object_vtable(self, receiver: string) -> string:
        let slot = self.output(`getelementptr inbounds %sigil.class_header, ptr {receiver}, i32 0, i32 1`)
        return self.output(`load ptr, ptr {slot}`)

    fn object_dispatch(self, receiver: string, slot: int64, name: string) -> string:
        let table = self.object_vtable(receiver)
        if self.layouts.has_multiple_inheritance:
            self.native_declarations.set('sigil_vtable_lookup', 'declare ptr @sigil_vtable_lookup(ptr, ptr, i64)')
            let methods = self.output(`getelementptr inbounds ptr, ptr {table}, i64 {CLASS_HASH_SLOT + 1}`)
            # A module can mix indexed tables with named tables for C3
            # hierarchies. Only the latter need the runtime lookup.
            self.native_declarations.set('sigil_vtable_marker', '@sigil_vtable_marker = external constant i8')
            let marker_slot = self.output(`getelementptr inbounds ptr, ptr {methods}, i64 1`)
            let marker = self.output(`load ptr, ptr {marker_slot}`)
            let named = self.output(`icmp eq ptr {marker}, @sigil_vtable_marker`)
            let label = self.next_label()
            let index = slot - CLASS_HASH_SLOT - 1
            self.lines.append(`    br i1 {named}, label %named_methods{label}, label %indexed_methods{label}`)
            self.lines.append(`indexed_methods{label}:`)
            let entry = self.output(`getelementptr inbounds ptr, ptr {methods}, i64 {index}`)
            let direct = self.output(`load ptr, ptr {entry}`)
            self.lines.append(`    br label %method_join{label}`)
            self.lines.append(`named_methods{label}:`)
            let lookup = self.output(`call ptr @sigil_vtable_lookup(ptr {methods}, ptr {self.dispatch_key(name)}, i64 {index})`)
            self.lines.append(`    br label %method_join{label}`)
            self.lines.append(`method_join{label}:`)
            return self.output(`phi ptr [ {direct}, %indexed_methods{label} ], [ {lookup}, %named_methods{label} ]`)
        let address = self.output(`getelementptr inbounds ptr, ptr {table}, i64 {slot}`)
        return self.output(`load ptr, ptr {address}`)

    fn super_method_call(self, node: Node) -> Result[Operand, CodegenError]:
        let member = node.children.get(0)
        let info = self.kinds.get(key(member.kind, member.token, member.value))
        let stored = self.values.get('self')
        if info is not Annotation or info.reference_module != '@super' or stored is not StorageSlot:
            return Err(unsupported(node))
        let current = self.layouts.object_layout(stored.kind)
        if current is not LoweredClass:
            return Err(unsupported(node))
        let ancestor = self.layouts.object_layout(current.projections.get(info.reference_name, info.reference_name))
        if ancestor is not LoweredClass:
            return Err(unsupported(node))
        let method = ancestor.source.methods.get(member.value)
        if method is not ClassMethod or not method.available:
            return Err(unsupported(member))
        let start = self.managed_slots.len()
        let receiver = self.hold_argument(self.load_slot(stored, ancestor.source.name))
        let instance = Operand { ...receiver, kind: ancestor.source.name }
        let callee = class_symbol(ancestor.source.name, `method.{member.value}`)
        let target = callee
        let signature = method.signature
        let bindings = signature.class_bindings
        if signature.generics.names.len() != 0:
            let specialization = try self.method_request(ancestor.source, method, member)
            callee := specialization.label
            signature := specialization.signature
            target := self.method_dispatch_label(current.source.name, signature, specialization.arguments, from_super=true)
            bindings := specialization.bindings
        let returned = self.node_kind(member)
        let distributed: set[int64] = junction_kind(returned) ? self.junction_parameters(member, signature) : {}
        let arguments = try self.call_arguments(member, signature, ancestor.source.module_name, callee, instance, bindings=bindings,
                                                distributed=distributed)
        if distributed.len() != 0:
            if user_effects(signature) or signature.asynchronous or ancestor.source.precondition_owners.get(member.value) is not None:
                return Err(unsupported(member))
            if target == callee and self.layouts.has_multiple_inheritance:
                target := self.method_dispatch_label(current.source.name, signature, [], from_super=true)
            return self.distribute_method(member, returned, signature, instance, arguments, distributed, start, target)
        if target == callee and self.layouts.has_multiple_inheritance:
            target := (user_effects(signature) ? self.method_dispatch_label(current.source.name, signature, [], from_super=true) :
                       self.super_dispatch(instance.value, current.source.name, member.value, callee))
        if ancestor.source.precondition_owners.get(member.value) is not None:
            self.mark_contract_call(member)
        return self.invoke_method(target, signature, arguments, start, member, instance.value)

    fn super_constructor_call(self, node: Node, implicit: bool = false, forward_parameters: bool = false) -> Result[Operand, CodegenError]:
        let stored = self.values.get('self')
        if not self.constructing or stored is not StorageSlot:
            return Err(unsupported(node))
        let source = self.layouts.object_layout(stored.kind)
        if source is not LoweredClass:
            return Err(unsupported(node))
        let chain = self.constructor_chain
        if chain is ConstructorChain:
            return self.cooperative_super(node, source, stored, chain, implicit, forward_parameters)
        let parent = self.layouts.object_layout(source.parent_constructor)
        if parent is not LoweredClass:
            return Err(unsupported(node))
        let constructor = parent.source.methods.get('new')
        if constructor is not ClassMethod:
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let receiver = self.hold_argument(self.load_slot(stored, parent.source.name))
        let instance = Operand { ...receiver, kind: parent.source.name }
        let callee = class_symbol(parent.source.name, 'method.new')
        let implicit_parent = implicit ? parent : None
        let values = try self.call_arguments(node, constructor.signature, parent.source.module_name, callee,
                                             instance, implicit_parent, forward_parameters, bindings=constructor.signature.class_bindings)
        if self.has_precondition(constructor.signature):
            self.mark_contract_call(node)
        return self.invoke_method(callee, constructor.signature, values, start, node, stored.address, result_kind='none')

    fn implicit_parent_argument(self, layout: LoweredClass, parameter: Node, receiver: Operand, kind: string) -> Result[Operand, CodegenError]:
        let index = layout.field_index(parameter.value)
        if index >= 0 and layout.fields.get(index).initialized:
            let callee = class_symbol(layout.field_owners.get(index), `default.{parameter.value}`)
            let field = layout.fields.get(index)
            let suspends = suspending_default(field.initializer_effects)
            if suspends and self.effect_signal == 'null':
                return Err(unsupported(parameter))
            let value = self.object_invoke(callee, field.kind, [], receiver.value, suspends)
            if suspends:
                try self.check_effect_abort()
            return self.convert(value, kind, parameter)
        if kind.starts_with('Option['):
            return Ok(Operand { kind: kind, value: 'zeroinitializer' })
        return Err(unsupported(parameter))

    fn lower_field_default(self, layout: LoweredClass, field: ClassField) -> Result[list[string], CodegenError]:
        self.substitutions := layout.bindings
        let receiver = Operand { kind: layout.source.name, value: '%self' }
        let slot = self.entry_slot('ptr')
        self.lines.append(`    store ptr {receiver.value}, ptr {slot}`)
        self.values.set('self', StorageSlot { kind: receiver.kind, address: slot })
        let parameters = ['ptr %self']
        if suspending_default(field.initializer_effects):
            self.effect_handlers := '%handlers'
            self.effect_signal := '%signal'
            self.effect_returns := true
            self.returns := field.kind
            parameters.append('ptr %handlers')
            parameters.append('ptr %signal')
        let child = field.node.children.get(field.node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0)
        let value = try self.convert(try self.expression(child), field.kind, child)
        let ty = self.layouts.llvm_type(field.kind)
        if field.kind == 'none':
            self.lines.append('    ret void')
        else:
            self.lines.append(`    ret {ty} {self.retain(value)}`)
        let name = class_symbol(layout.source.name, `default.{field.node.value}`)
        return Ok(self.defined_function(`internal {ty} {name}({', '.join(parameters)})`, self.lines))
