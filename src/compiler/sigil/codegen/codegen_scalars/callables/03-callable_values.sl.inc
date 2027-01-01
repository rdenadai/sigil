    fn packed_callable(self, kind: string, target: string, environment: string) -> Operand:
        let callee = self.output(`insertvalue {CALLABLE_VALUE} zeroinitializer, ptr {target}, 0`)
        let value = self.output(`insertvalue {CALLABLE_VALUE} {callee}, ptr {environment}, 1`)
        return Operand { kind: kind, value: value, owned: true }

    fn equal_callables(self, left: string, right: string) -> string:
        let target_a = self.output(`extractvalue {CALLABLE_VALUE} {left}, 0`)
        let target_b = self.output(`extractvalue {CALLABLE_VALUE} {right}, 0`)
        let environment_a = self.output(`extractvalue {CALLABLE_VALUE} {left}, 1`)
        let environment_b = self.output(`extractvalue {CALLABLE_VALUE} {right}, 1`)
        let target = self.output(`icmp eq ptr {target_a}, {target_b}`)
        let environment = self.output(`icmp eq ptr {environment_a}, {environment_b}`)
        return self.output(`and i1 {target}, {environment}`)

    fn named_callable(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is not Annotation or info.reference_name == '' or info.reference_module.starts_with('@'):
            return Err(unsupported(node))
        let declared = self.signatures.get(qualified(info.reference_module, info.reference_name))
        if declared is not Signature or declared.c_import_name != '' or declared.native_intrinsic == 'sigil_worker_spawn':
            return Err(unsupported(node))
        let callee = declared
        let target = symbol(declared.module_name, declared.name)
        if declared.generics.names.len() != 0:
            let parts = callable_parts(kind)
            let instance = try self.specialize_function(declared, node, parts.get(parts.len() - 1), target)
            self.layouts.register_specialization(instance)
            callee := instance.signature
            target := instance.label
        let name = try self.define_callable_wrapper(callee, target, node)
        if user_effects(callee):
            self.register_named_value(kind, name, callee, declared.generics.names.len() != 0)
        return Ok(self.packed_callable(kind, name, 'null'))

    # The function that a value of a named function holds.
    fn define_callable_wrapper(self, callee: Signature, target: string, node: Node) -> Result[string, CodegenError]:
        let name = `{target}.callable`
        if self.native_declarations.get(name) is None:
            let parameters = ['ptr %environment', 'ptr %handlers', 'ptr %signal']
            let arguments: list[string] = []
            let operands: list[Operand] = []
            if user_effects(callee):
                arguments.append('ptr %handlers')
                arguments.append('ptr %signal')
            if callee.measure_group != '':
                arguments.append('i64 -1')
            for index in 0..callee.parameter_types.len():
                let ty = self.layouts.payload_type(callee.parameter_types.get(index))
                let argument = `{ty} %arg{index}`
                parameters.append(argument)
                if callee.native_intrinsic != '':
                    operands.append(Operand { kind: callee.parameter_types.get(index), value: `%arg{index}` })
                arguments.append(argument)
            let result = self.layouts.llvm_type(callee.return_type)
            if callee.native_intrinsic != '':
                # Use the same argument conversions, result slots and element
                # operations as a direct call. Callable arguments are complete,
                # including optional TLS parameters supplied by the caller.
                let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                             self.element_types, self.native_declarations, self.global_slots)
                let site = Node('NativeCallable', callee.name, node.token, [])
                let returned = try emitter.native_call(callee, operands, site)
                emitter.lines.append(result == 'void' ? '    ret void' : `    ret {result} {returned.value}`)
                let header = `internal {result} {name}({', '.join(parameters)})`
                self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
                return Ok(name)
            let call = `call {result} {target}({', '.join(arguments)})`
            let lines = [`define internal {result} {name}({', '.join(parameters)}) \{`, 'entry:']
            if result == 'void':
                lines.append(`    {call}`)
                lines.append('    ret void')
            else:
                lines.append(`    %returned = {call}`)
                lines.append(`    ret {result} %returned`)
            lines.append('}')
            self.native_declarations.set(name, '\n'.join(lines))
        return Ok(name)

    fn check_decorated_target(self, node: Node, target: string) -> None:
        if node.value.starts_with('.decorator.') and node.value.ends_with('.slot'):
            let missing = self.output(`icmp eq ptr {target}, null`)
            let name = node.value.split('.').get(4)
            let diagnostic = `.decorator.before_initialization.{encoding.hex(encoding.utf8(name))}`
            self.check_decorator_value(missing, node, diagnostic, `decorated function '{name}' called before initialization`)

    fn call_value(self, node: Node, slot: StorageSlot, closure_kind: string) -> Result[Operand, CodegenError]:
        if has_callable_user_effects(closure_kind):
            let framed = try self.frame_closure_call(node, slot, closure_kind)
            if framed is Operand:
                return Ok(framed)
            let dispatched = try self.frame_dispatch_call(node, slot, closure_kind)
            if dispatched is Operand:
                return Ok(dispatched)
        let parts = callable_parts(closure_kind)
        let declared = self.local_callables.get(slot.address)
        let start = self.managed_slots.len()
        let closure = self.hold_argument(self.load_slot(slot, closure_kind))
        let target = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 0`)
        self.check_decorated_target(node, target)
        let environment = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 1`)
        let effectful = has_callable_user_effects(closure_kind)
        if effectful and self.effect_signal == 'null':
            return Err(unsupported(node))
        self.mark_unframed(effectful)
        let arguments = [`ptr {environment}`, `ptr {self.effect_handlers}`, `ptr {self.effect_signal}`]
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is Annotation and info.reference_module == '@callable-signature':
            let signature = self.signatures.get(qualified(info.variant, info.reference_name))
            if signature is not Signature:
                return Err(unsupported(node))
            let label = symbol(signature.module_name, signature.name)
            let supplied = try self.call_arguments(node, signature, signature.module_name, label)
            for value in supplied:
                arguments.append(`{self.layouts.payload_type(value.kind)} {value.value}`)
        else if declared is LocalCallable:
            let produced = self.node_kind(node)
            let distributed: set[int64] = junction_kind(produced) ? self.junction_parameters(node, declared.signature) : {}
            if distributed.len() != 0 and effectful:
                return Err(unsupported(node))
            if distributed.len() > 1:
                for argument in node.children:
                    if argument.kind == 'NamedArgument':
                        return Err(unsupported(argument))
            let supplied = try self.call_arguments(node, declared.signature, self.scope, declared.label,
                                                    closure_environment=environment, distributed=distributed)
            if distributed.len() != 0:
                # The callback takes the captured closure before the user arguments.
                let indices: set[int64] = {}
                for index in distributed:
                    indices.add(index + 1)
                let result = try self.distribute_call(node, produced, None, '', [closure, ...supplied], indices)
                self.release_temporaries(start)
                return Ok(result)
            for value in supplied:
                arguments.append(`{self.layouts.payload_type(value.kind)} {value.value}`)
        else:
            # Literal narrowing and contextual conversions need the original argument,
            # including when an inline tuple supplies multiple arguments.
            let origins: list[Node] = []
            let supplied = try self.builtin_operands(node, origins=origins)
            if parts.len() != supplied.len() + 1:
                return Err(unsupported(node))
            for index in 0..supplied.len():
                let value = self.hold_argument(try self.convert(supplied.get(index), parts.get(index), origins.get(index)))
                arguments.append(`{self.layouts.payload_type(value.kind)} {value.value}`)
        let kind = parts.get(parts.len() - 1)
        if declared is LocalCallable and self.has_precondition(declared.signature):
            self.mark_contract_call(node)
        let call = `call {self.layouts.llvm_type(kind)} {target}({', '.join(arguments)})`
        let value = '0'
        if kind == 'none':
            self.lines.append(`    {call}`)
        else:
            value := self.output(call)
        self.release_temporaries(start)
        if effectful:
            try self.check_effect_abort()
        return Ok(Operand { kind: kind, value: value, owned: self.needs_storage(kind) })

    fn collect_lambda_captures(self, node: Node, excluded: set[string], captures: set[string], before_binding: int64 = -1) -> None:
        if node.kind == 'LambdaExpression':
            let nested = excluded.clone()
            for parameter in node.children.get(0).children:
                nested.add(parameter.value)
            self.collect_lambda_captures(node.children.get(2).children.get(0), nested, captures, before_binding)
            return
        # Super dispatch reads the current receiver even though its
        # spelling contains no explicit reference to self.
        if (node.value == 'super' and node.kind in ['ClassMemberAccess', 'CallExpression'] and
            not excluded.contains('self') and self.values.get('self') is StorageSlot):
            captures.add('self')
        if node.kind in ['Identifier', 'CallExpression', 'ClassMemberAccess', 'IndexedCall', 'IndexExpression'] and not excluded.contains(node.value):
            let found = self.kinds.get(key(node.kind, node.token, node.value))
            let binding = found is Annotation ? found.binding_index : -1
            if before_binding < 0 or binding < 0 or binding < before_binding:
                if self.values.get(node.value) is StorageSlot:
                    captures.add(node.value)
                if found is Annotation and found.reference_module in ['@local-function', '@local-function-reference']:
                    let request = self.specializations.get(key(node.kind, node.token, node.value))
                    if request is SpecializedCall:
                        let prefix = self.generic_local_prefix(binding)
                        for slot in self.values.keys():
                            if slot.starts_with(prefix):
                                captures.add(slot)
        for child in node.children:
            self.collect_lambda_captures(child, excluded, captures, before_binding)

    fn lambda_capture_names(self, body: Node, parameters: list[Node]) -> list[string]:
        let excluded: set[string] = {}
        for parameter in parameters:
            excluded.add(parameter.value)
        let captures: set[string] = {}
        self.collect_lambda_captures(body, excluded, captures)
        let names: list[string] = []
        for capture in captures:
            names.append(capture)
        names.sort()
        return names

    fn lambda_value(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let parts = callable_parts(kind)
        let parameters = node.children.get(0).children
        if parts.len() != parameters.len() + 1:
            return Err(unsupported(node))
        let body = node.children.get(2).children.get(0)
        let names = self.lambda_capture_names(body, parameters)
        let types: list[string] = []
        let slots: list[StorageSlot] = []
        for capture in names:
            let slot = self.values.get(capture)
            if slot is not StorageSlot:
                return Err(unsupported(node))
            slots.append(slot)
            types.append(self.layouts.payload_type(slot.kind))
        let shape = `\{ {', '.join(types)} \}`
        let binding_names = self.substitutions.keys()
        binding_names.sort()
        let specialization: list[string] = []
        for binding in binding_names:
            specialization.append(self.substitutions.get(binding, ''))
        let context = ','.join([kind, shape, ','.join(specialization)])
        let name = `.sigil.lambda{self.source_label}.{node.token.line}.{node.token.column}.{encoding.hex(encoding.utf8(context))}`
        if self.native_declarations.get(name) is None:
            try self.define_lambda(name, parameters, body, parts, shape, names, slots, has_callable_user_effects(kind))
        let values: list[Operand] = []
        for slot in slots:
            values.append(self.load_slot(slot, slot.kind))
        let environment = self.capture_environment(name, shape, values)
        if has_callable_user_effects(kind):
            let routine = self.lambda_routine(node, parts)
            self.register_closure_value(kind, `@{name}`, routine, names, slots, shape)
        return Ok(self.packed_callable(kind, `@{name}`, environment))

    # A frame can run a lambda like a local function that returns its body.
    fn lambda_routine(self, node: Node, parts: list[string]) -> Option[Signature]:
        let parameters = node.children.get(0).children
        let body = node.children.get(2).children.get(0)
        if body.kind == 'TryExpression':
            return None
        let kind = parts.get(parts.len() - 1)
        let kinds: list[string] = []
        for index in 0..parameters.len():
            kinds.append(parts.get(index))
        let statement = kind == 'none' ? body : Node('ReturnStatement', '', body.token, [body])
        return Signature('.lambda', node.token, parameters, kinds, kind, [statement], GenericParameters())

    fn define_lambda(self, name: string, parameters: list[Node], body: Node, parts: list[string], shape: string,
                     names: list[string], slots: list[StorageSlot], effectful: bool = false, c_abi: bool = false) -> Result[None, CodegenError]:
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.substitutions := self.substitutions
        emitter.returns := parts.get(parts.len() - 1)
        if effectful:
            emitter.effect_handlers := '%handlers'
            emitter.effect_signal := '%signal'
            emitter.effect_returns := true
        self.install_captures(emitter, names, slots, shape)
        let arguments = c_abi ? [] : ['ptr %environment', 'ptr %handlers', 'ptr %signal']
        for index in 0..parameters.len():
            let kind = parts.get(index)
            let value = `%arg{index}`
            let parameter_type = c_abi ? c_parameter_type(kind) : self.layouts.payload_type(kind)
            arguments.append(`{parameter_type} {value}`)
            emitter.bind(parameters.get(index).value, Operand { kind: kind, value: value })
        if emitter.returns == 'none':
            if body.kind == 'CallExpression' and body.value == 'print':
                let _ = try emitter.statement(body)
            else:
                emitter.release(try emitter.expression(body))
            try emitter.emit_return_value(Operand { kind: 'none', value: '0' })
        else if body.kind == 'TryExpression' and emitter.returns.starts_with('Result['):
            # Propagation has already returned Err from this lambda. Transfer
            # ownership of the success payload using the ordinary Ok path.
            let wrapped = Node('CallExpression', 'Ok', body.token, [body])
            try emitter.emit_return_value(try emitter.result_expression(wrapped, emitter.returns))
        else:
            let value = try emitter.convert(try emitter.expression(body), emitter.returns, body)
            try emitter.emit_return_value(value)
        let returns = c_abi ? c_return_type(emitter.returns) : self.layouts.llvm_type(emitter.returns)
        let header = `internal {returns} @{name}({', '.join(arguments)})`
        self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(None)

    fn capture_environment(self, name: string, shape: string, values: list[Operand]) -> string:
        if values.len() == 0:
            return 'null'
        let destructor_name = `@{name}.release`
        if self.native_declarations.get(destructor_name) is None:
            let destructor = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                            self.element_types, self.native_declarations, self.global_slots)
            for index in 0..values.len():
                let kind = values.get(index).kind
                if destructor.needs_storage(kind):
                    let address = destructor.output(`getelementptr inbounds {shape}, ptr %environment, i32 0, i32 {index}`)
                    destructor.release_slot(StorageSlot { kind: kind, address: address })
            destructor.lines.append('    ret void')
            let header = `internal void {destructor_name}(ptr %environment)`
            self.native_declarations.set(destructor_name, '\n'.join(destructor.defined_function(header, destructor.lines)))
        self.native_declarations.set('sigil_closure_alloc', 'declare ptr @sigil_closure_alloc(i64, ptr)')
        let size = `ptrtoint (ptr getelementptr ({shape}, ptr null, i32 1) to i64)`
        let environment = self.output(`call ptr @sigil_closure_alloc(i64 {size}, ptr {destructor_name})`)
        for index in 0..values.len():
            let operand = values.get(index)
            let value = self.retain(operand)
            let address = self.output(`getelementptr inbounds {shape}, ptr {environment}, i32 0, i32 {index}`)
            self.lines.append(`    store {self.layouts.payload_type(operand.kind)} {value}, ptr {address}`)
        return environment

    # Recover a static continuation only for a named decorator whose entire
    # implementation is "return another_function". Its normal initializer
    # still evaluates and stores the callable. Other wrappers may capture an
    # environment or choose a different implementation at runtime.
    fn decorated_suspension_target(self, wrapper: Signature) -> Option[Signature]:
        if wrapper.parameters.len() != 0 or wrapper.body.len() != 1 or wrapper.asynchronous:
            return None
        let result = wrapper.body.get(0)
        if result.kind != 'ReturnStatement' or result.children.len() != 1:
            return None
        let call = result.children.get(0)
        if (call.kind != 'CallExpression' or call.children.len() != 0 or
            not call.value.starts_with('.decorator.') or not call.value.ends_with('.slot')):
            return None
        let parts = call.value.split('.')
        if parts.len() != 6 or parts.get(4) != wrapper.name:
            return None
        let name = `.decorator.{parts.get(2)}.{parts.get(3)}.initialize`
        let initializer = self.signatures.get(qualified(self.scope, name))
        if initializer is not Signature or initializer.body.len() != 2:
            return None
        let variable = initializer.body.get(0)
        if variable.kind != 'ConstantDeclaration' or variable.children.len() != 2:
            return None
        let binding = variable.children.get(1)
        if binding.kind != 'DecoratorValue' or binding.children.len() != 2:
            return None
        let decorator = self.fixed_named_signature(binding.children.get(1))
        if decorator is not Signature or decorator.body.len() != 1 or decorator.generics.names.len() != 0:
            return None
        let returned = decorator.body.get(0)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let selected = self.fixed_named_signature(returned.children.get(0))
        if (selected is not Signature or selected.name == wrapper.name or selected.parameters.len() != 0 or
            selected.generics.names.len() != 0 or selected.return_type != wrapper.return_type or
            selected.body.len() == 0 or selected.asynchronous or selected.measure_group != '' or not user_effects(selected)):
            return None
        return selected

    fn fixed_named_signature(self, node: Node) -> Option[Signature]:
        if node.kind != 'Identifier':
            return None
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is not Annotation or info.reference_module != self.scope or info.reference_name != node.value:
            return None
        return self.signatures.get(qualified(self.scope, node.value))

    fn check_decorated_suspension(self, subject: Node, signature: Signature) -> Result[None, CodegenError]:
        let wrapper = self.signatures.get(qualified(self.scope, subject.value))
        if wrapper is not Signature:
            return Ok(None)
        let fixed = self.decorated_suspension_target(wrapper)
        if fixed is not Signature or fixed is not signature:
            return Ok(None)
        let call = wrapper.body.get(0).children.get(0)
        let slot = self.global_slots.get(qualified(self.scope, call.value))
        if slot is not StorageSlot:
            return Err(unsupported(subject))
        let value = self.load_slot(slot, slot.kind)
        let target = self.output(`extractvalue {CALLABLE_VALUE} {value.value}, 0`)
        self.check_decorated_target(call, target)
        self.release(value)
        return Ok(None)
