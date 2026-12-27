    fn constructor_parameters(self, source: LoweredClass) -> list[ConstructorParameter]:
        let parameters: list[ConstructorParameter] = []
        for index in 1..source.source.order.len():
            let owner = self.layouts.object_layout(source.source.order.get(index))
            if owner is not LoweredClass:
                continue
            let constructor = owner.source.methods.get('new')
            if constructor is not ClassMethod or constructor.synthetic:
                continue
            let signature = constructor.signature
            for index in 0..signature.parameters.len():
                parameters.append(ConstructorParameter { owner: owner.source.name, name: signature.parameters.get(index).value,
                                                         kind: signature.parameter_types.get(index) })
            if not source.named_dispatch:
                break
        return parameters

    fn constructor_argument_owner(self, chain: ConstructorChain, parameter: ConstructorParameter) -> string:
        # The lexical parent validates the call. At runtime the first
        # constructor in the concrete C3 order takes the value by name.
        for index in (chain.position + 1)..chain.order.len():
            let owner = self.layouts.object_layout(chain.order.get(index))
            if owner is LoweredClass:
                let constructor = owner.source.methods.get('new')
                if constructor is ClassMethod and not constructor.synthetic:
                    for candidate in constructor.signature.parameters:
                        if candidate.value == parameter.name:
                            return owner.source.name
        return parameter.owner

    fn cooperative_super(self, node: Node, source: LoweredClass, self_slot: StorageSlot, chain: ConstructorChain,
                         implicit: bool, forward_parameters: bool) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let inherited = chain.arguments
        chain.arguments := {}
        for name, value in inherited:
            chain.arguments.set(name, value)
        let parameters = self.constructor_parameters(source)
        if not implicit:
            for parameter in parameters:
                let owner = self.constructor_argument_owner(chain, parameter)
                let _ = chain.arguments.remove(qualified(owner, parameter.name))
        if forward_parameters:
            for parameter in parameters:
                let slot = self.values.get(parameter.name)
                if slot is StorageSlot:
                    let value = self.hold_argument(self.load_slot(slot, slot.kind))
                    chain.arguments.set(qualified(parameter.owner, parameter.name), value)
        for index in 0..node.children.len():
            let argument = node.children.get(index)
            let position = index
            if argument.kind == 'NamedArgument':
                position := -1
                for candidate in 0..parameters.len():
                    if parameters.get(candidate).name == argument.value:
                        position := candidate
                        break
            if position < 0 or position >= parameters.len():
                return Err(unsupported(argument))
            let parameter = parameters.get(position)
            let child = collection_argument(argument)
            let value = try self.convert(try self.expression(child), parameter.kind, child)
            let owner = self.constructor_argument_owner(chain, parameter)
            chain.arguments.set(qualified(owner, parameter.name), self.hold_argument(value))
        let caller_position = chain.position
        for index in (caller_position + 1)..chain.order.len():
            let name = chain.order.get(index)
            if chain.visited.add(name):
                let owner = self.layouts.object_layout(name)
                if owner is not LoweredClass:
                    return Err(unsupported(node))
                let constructor = owner.source.methods.get('new')
                if constructor is ClassMethod and not constructor.synthetic:
                    chain.position := index
                    try self.inline_constructor(node, owner, constructor, self_slot, chain.arguments)
        chain.position := caller_position
        chain.arguments := inherited
        self.release_temporaries(start)
        return Ok(Operand { kind: 'none', value: '0' })

    fn inline_constructor(self, node: Node, owner: LoweredClass, constructor: ClassMethod, self_slot: StorageSlot,
                          pool: map[string, Operand]) -> Result[None, CodegenError]:
        let unit = self.layouts.modules.get(owner.source.module_name)
        if unit is not CompileUnit:
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let signature = constructor.signature
        let receiver = self.load_slot(self_slot, self_slot.kind)
        let instance = Operand { ...receiver, kind: owner.source.name }
        let forwarded: map[string, Operand] = {}
        for parameter in signature.parameters:
            let supplied = pool.get(qualified(owner.source.name, parameter.value))
            if supplied is Operand:
                forwarded.set(parameter.value, supplied)
        let callee = class_symbol(owner.source.name, 'method.new')
        let invocation = Node('CallExpression', 'super', node.token, [])
        let arguments = try self.call_arguments(invocation, signature, owner.source.module_name, callee, instance,
                                                implicit_parent=owner, bindings=signature.class_bindings, forwarded=forwarded)
        let previous_unit = self.unit
        let previous_scope = self.scope
        let previous_kinds = self.kinds
        let previous_source = self.source_label
        let previous_specializations = self.specializations
        let previous_bindings = self.substitutions
        let previous_values = self.values
        let previous_exit = self.constructor_exit
        let previous_constructor_scope = self.constructor_scope
        let source = ScalarFunction(unit, self.signatures, self.constants, self.layouts,
                                    self.element_types, self.native_declarations, self.global_slots)
        self.unit := source.unit
        self.scope := source.scope
        self.kinds := source.kinds
        self.source_label := source.source_label
        self.specializations := source.specializations
        self.substitutions := owner.bindings
        self.values := { 'self': StorageSlot { kind: owner.source.name, address: self_slot.address } }
        self.constructor_scope := start
        let done = `constructor_done{self.next_label()}`
        self.constructor_exit := done
        for index in 0..signature.parameters.len():
            self.bind(signature.parameters.get(index).value, arguments.get(index))
        if not (try self.block(signature.body, scoped=false)):
            self.unwind(start)
            self.lines.append(`    br label %{done}`)
        loop self.managed_slots.len() > start:
            let _ = self.managed_slots.pop()
        self.lines.append(`{done}:`)
        self.constructor_scope := previous_constructor_scope
        self.constructor_exit := previous_exit
        self.values := previous_values
        self.substitutions := previous_bindings
        self.specializations := previous_specializations
        self.source_label := previous_source
        self.kinds := previous_kinds
        self.scope := previous_scope
        self.unit := previous_unit
        return Ok(None)
