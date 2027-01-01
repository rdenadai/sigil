    fn method_request(self, owner: ClassLayout, method: ClassMethod, node: Node, returned: string = '') -> Result[FunctionSpecialization, CodegenError]:
        let label = class_symbol(owner.name, `method.{method.signature.name}`)
        let specialization = try self.specialize_function(method.signature, node, returned == '' ? self.node_kind(node) : returned, label)
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if (junction_kind(specialization.signature.return_type) and
            (self.junction_parameters(node, specialization.signature).len() != 0 or
             info is Annotation and info.reference_module == '@junction-member')):
            # The callback invokes one scalar specialization, even when
            # the expression that requested it produces a whole junction.
            specialization.signature.return_type := self.unit.analysis.records.substitute(method.signature.return_type, specialization.bindings)
        specialization.signature.module_name := owner.module_name
        specialization.receiver := owner.name
        specialization.method := method
        return Ok(specialization)

    fn method_dispatch_label(self, receiver: string, signature: Signature, arguments: list[string], from_super: bool) -> string:
        let label = method_dispatch_symbol(receiver, signature.name, arguments, from_super)
        self.layouts.register_method_dispatch(MethodDispatch(label, receiver, signature, arguments, from_super))
        return label

    fn method_target_owner(self, target: MethodDispatchTarget) -> Option[LoweredClass]:
        let dispatch = target.dispatch
        let name = dispatch.signature.name
        if not dispatch.from_super:
            let owner = target.layout.methods.get(name)
            return owner is ClassLayout ? self.layouts.object_layout(owner.name) : None
        let after_owner = false
        for kind in target.layout.source.order:
            if not after_owner:
                after_owner := kind == dispatch.receiver
                continue
            let owner = self.layouts.object_layout(kind)
            if owner is LoweredClass:
                let method = owner.source.methods.get(name)
                if method is ClassMethod and not method.is_abstract:
                    return owner
        return None

    fn resolve_method_target(self, target: MethodDispatchTarget) -> Result[None, CodegenError]:
        let dispatch = target.dispatch
        let owner = self.method_target_owner(target)
        if owner is not LoweredClass:
            return Err(unsupported(target.layout.source.node))
        let name = dispatch.signature.name
        let method = owner.source.methods.get(name)
        let module_node = self.layouts.modules.get(owner.source.module_name)
        if method is not ClassMethod or method.is_abstract or module_node is not CompileUnit:
            return Err(unsupported(owner.source.node))
        let declared = method.signature
        let bindings: map[string, string] = {}
        for parameter, argument in owner.bindings:
            bindings.set(parameter, argument)
        let generics = declared.generics.names
        if generics.len() != dispatch.arguments.len():
            return Err(unsupported(method.node))
        for index in 0..generics.len():
            bindings.set(`${generics.get(index)}`, dispatch.arguments.get(index))
        let records = module_node.analysis.records
        let parameters: list[string] = []
        for kind in declared.parameter_types:
            parameters.append(records.substitute(kind, bindings))
        let result = records.substitute(declared.return_type, bindings)
        if (parameters.len() != dispatch.signature.parameter_types.len() or
            self.layouts.llvm_type(result) != self.layouts.llvm_type(dispatch.signature.return_type)):
            return Err(unsupported(method.node))
        for index in 0..parameters.len():
            if self.layouts.payload_type(parameters.get(index)) != self.layouts.payload_type(dispatch.signature.parameter_types.get(index)):
                return Err(unsupported(method.node))
        let label = class_symbol(owner.source.name, `method.{name}`)
        let target_label = label
        if generics.len() != 0:
            let signature = Signature(name, declared.token, declared.parameters, parameters, result, declared.body, declared.generics)
            signature.module_name := owner.source.module_name
            signature.asynchronous := declared.asynchronous
            signature.effects := declared.effects
            signature.default_effects := declared.default_effects
            signature.inherited_defaults := declared.inherited_defaults
            signature.generator_element := records.substitute(declared.generator_element, bindings)
            signature.class_bindings := bindings
            let suffix = encoding.hex(encoding.utf8(', '.join(dispatch.arguments)))
            let specialization = FunctionSpecialization(`{label}.types.{suffix}`, signature, bindings)
            specialization.arguments := dispatch.arguments
            specialization.receiver := owner.source.name
            specialization.method := method
            self.layouts.register_specialization(specialization)
            target_label := specialization.label
        if user_effects(declared):
            if not user_effects(dispatch.signature):
                return Err(unsupported(method.node))
            dispatch.effectful_targets.add(target_label)
        dispatch.targets.set(target.layout.source.name, target_label)
        return Ok(None)

    fn emit_method_dispatch(self, dispatch: MethodDispatch) -> list[string]:
        let signature = dispatch.signature
        let result_type = self.layouts.llvm_type(signature.return_type)
        let parameters = ['ptr %self']
        if user_effects(signature):
            self.effect_handlers := '%handlers'
            self.effect_signal := '%signal'
            parameters.append('ptr %handlers')
            parameters.append('ptr %signal')
        let arguments: list[Operand] = []
        for index in 0..signature.parameter_types.len():
            let kind = signature.parameter_types.get(index)
            let value = `%p{index}`
            parameters.append(`{self.layouts.payload_type(kind)} {value}`)
            arguments.append(Operand { kind: kind, value: value })
        let names = dispatch.targets.keys()
        names.sort()
        let implementations: set[string] = {}
        for value in dispatch.targets.values():
            implementations.add(value)
        if implementations.len() == 1:
            self.dispatch_return(dispatch, names.get(0), arguments)
        else:
            let table = self.object_vtable('%self')
            for index in 0..names.len():
                let name = names.get(index)
                let expected = class_symbol(name, 'vtable')
                let found = self.output(`icmp eq ptr {table}, {expected}`)
                self.lines.append(`    br i1 {found}, label %method_call{index}, label %method_next{index}`)
                self.lines.append(`method_call{index}:`)
                self.dispatch_return(dispatch, name, arguments)
                self.lines.append(`method_next{index}:`)
            self.lines.append('    unreachable')
        return self.defined_function(`internal {result_type} {dispatch.label}({', '.join(parameters)})`, self.lines)

    fn dispatch_return(self, dispatch: MethodDispatch, dynamic_kind: string, arguments: list[Operand]) -> None:
        let target = dispatch.targets.get(dynamic_kind, '')
        let kind = dispatch.signature.return_type
        # Overrides may drop effects, so each implementation has its own ABI.
        let value = self.object_invoke(target, kind, arguments, '%self', dispatch.effectful_targets.contains(target))
        self.lines.append(kind == 'none' ? '    ret void' : `    ret {self.layouts.llvm_type(kind)} {value.value}`)
