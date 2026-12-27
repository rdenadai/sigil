    fn bound_method_value(self, receiver: Operand, member: Node, kind: string) -> Result[Operand, CodegenError]:
        let target = ''
        let interface_layout = self.layouts.protocol_layout(receiver.kind)
        if interface_layout is LoweredProtocol:
            let index = interface_layout.slot(member.value)
            if index < 0:
                return Err(unsupported(member))
            target := self.protocol_slot(self.protocol_part(receiver, 1), index)
        else:
            let layout = self.layouts.object_layout(receiver.kind)
            if layout is not LoweredClass:
                return Err(unsupported(member))
            let method = layout.method(member.value)
            if method is ClassMethod and method.signature.generics.names.len() != 0:
                let owner = layout.methods.get(member.value)
                if owner is not ClassLayout:
                    return Err(unsupported(member))
                let parts = callable_parts(kind)
                let request = try self.method_request(owner, method, member, parts.get(parts.len() - 1))
                target := self.method_dispatch_label(layout.source.name, request.signature, request.arguments, from_super=false)
            else if method is ClassMethod and user_effects(method.signature):
                target := self.method_dispatch_label(layout.source.name, method.signature, [], from_super=false)
            else:
                target := self.object_dispatch(receiver.value, layout.method_slot(member.value), member.value)
        return self.pack_bound_method(receiver, member, kind, target)

    fn pack_bound_method(self, receiver: Operand, member: Node, kind: string, target: string) -> Result[Operand, CodegenError]:
        let shape = `\{ {self.layouts.payload_type(receiver.kind)}, ptr \}`
        let name = try self.method_value_thunk(kind, receiver.kind, shape, '', member)
        let operands = [receiver, Operand { kind: 'ptr[byte]', value: target }]
        let environment = self.capture_environment(name, shape, operands)
        return Ok(self.packed_callable(kind, `@{name}`, environment))

    fn static_method_value(self, node: Node, info: Annotation, kind: string) -> Result[Operand, CodegenError]:
        let layout = self.layouts.object_layout(self.resolve_kind(info.variant))
        if layout is not LoweredClass:
            return Err(unsupported(node))
        let owner_name = layout.projections.get(info.reference_name, layout.source.name)
        let owner = self.layouts.object_layout(owner_name)
        if owner is not LoweredClass:
            return Err(unsupported(node))
        let member = node
        loop member.kind == 'ClassMemberAccess' and member.children.len() > 0 and member.children.get(0).kind == 'ClassMemberAccess':
            member := member.children.get(0)
        let callee = class_symbol(owner.source.name, `method.{member.value}`)
        let method = owner.source.methods.get(member.value)
        if method is ClassMethod and method.signature.generics.names.len() != 0:
            let parts = callable_parts(kind)
            let request = try self.method_request(owner.source, method, member, parts.get(parts.len() - 1))
            self.layouts.register_specialization(request)
            callee := request.label
        let name = try self.method_value_thunk(kind, '', '', callee, member)
        return Ok(self.packed_callable(kind, `@{name}`, 'null'))

    fn method_value_thunk(self, kind: string, receiver_kind: string, shape: string, static_target: string,
                          member: Node) -> Result[string, CodegenError]:
        let parts = callable_parts(kind)
        if parts.len() == 0:
            return Err(unsupported(member))
        let context = qualified(qualified(kind, receiver_kind), static_target)
        let name = `.sigil.method_value.{encoding.hex(encoding.utf8(context))}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let parameters = ['ptr %environment', 'ptr %handlers', 'ptr %signal']
            let arguments: list[Operand] = []
            for index in 0..parts.len() - 1:
                let parameter = parts.get(index)
                let value = `%arg{index}`
                parameters.append(`{self.layouts.payload_type(parameter)} {value}`)
                arguments.append(Operand { kind: parameter, value: value })
            let receiver = ''
            let target = static_target
            if static_target == '':
                let value = Operand { kind: receiver_kind, value: emitter.load_element('%environment', receiver_kind) }
                receiver := self.layouts.protocol_layout(receiver_kind) is LoweredProtocol ? emitter.protocol_part(value, 0) : value.value
                let stored = emitter.output(`getelementptr inbounds {shape}, ptr %environment, i32 0, i32 1`)
                target := emitter.output(`load ptr, ptr {stored}`)
            let returns = parts.get(parts.len() - 1)
            let effectful = has_callable_user_effects(kind)
            if effectful:
                emitter.effect_handlers := '%handlers'
                emitter.effect_signal := '%signal'
            let output = emitter.object_invoke(target, returns, arguments, receiver, effectful)
            let ty = self.layouts.llvm_type(returns)
            emitter.lines.append(returns == 'none' ? '    ret void' : `    ret {ty} {output.value}`)
            let header = `internal {ty} @{name}({', '.join(parameters)})`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(name)
