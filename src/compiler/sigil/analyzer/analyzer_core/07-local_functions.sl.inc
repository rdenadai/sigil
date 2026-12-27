    fn captured_local(self, index: int64) -> bool:
        return index >= 0 and index < self.local_function_floor and self.bindings.get(index).scope != 'module'

    fn local_function(self, node: Node) -> None:
        let name = node.value
        if self.local_names.get(name) is not None:
            self.error(node.token, 'E0360', `Function '{name}' already declared`)
            return
        let headed = node.children.len() >= 5 and node.children.get(0).kind == 'Parameters'
        let parameters: list[Node] = headed ? node.children.get(0).children : []
        let returned: list[Node] = headed ? node.children.get(1).children : []
        let block = headed ? node.children.get(2) : Node('Block', '', node.token, node.children)
        if headed:
            let effects = node.children.get(4)
            if (node.children.get(0).value != '++' or node.children.get(3).children.len() != 0 or
                effects.value != '' or effects.children.len() != 0):
                self.skip(node.token)
                return
        if (self.scope == '' or self.constructor or first_yield(block.children) is not None or
            self.lambda_capture_problem(node, parameters) != ''):
            self.skip(node.token)
            return
        let types: list[string] = []
        let names: set[string] = {}
        for parameter in parameters:
            if parameter.children.len() == 0 or parameter.children.len() > 2 or parameter.value == '_':
                self.skip(parameter.token)
                return
            if not names.add(parameter.value):
                self.error(node.token, 'E0360', `Parameter '{parameter.value}' already declared`)
                return
            let kind = self.annotation(parameter.children.get(0))
            if kind == '':
                return
            types.append(kind)
        let result = returned.len() == 0 ? 'none' : self.annotation(returned.get(0))
        if result == '':
            return
        if block.children.len() > 0 and block.children.get(0).kind == 'ContractClause':
            self.skip(block.children.get(0).token)
            return
        let signature = Signature(name, node.token, parameters, types, result, block.children, self.empty_generics)
        signature.module_name := self.module_name
        let parts: list[string] = []
        for kind in types:
            parts.append(kind)
        parts.append(result)
        let closure_kind = self.records.apply_type('Callable', parts)
        let binding = self.bindings.len()
        self.bind_declaration(node, closure_kind, None, immutable_pattern=true)
        self.local_functions.set(binding, signature)
        self.annotate(node, closure_kind, '@local-function', binding_index=binding)
        self.local_function_body(signature)

    fn local_function_body(self, signature: Signature) -> None:
        let scope = self.scope
        let current = self.current_signature
        let returns = self.expected_return
        let loop_depth = self.loop_depth
        let finally_depth = self.finally_depth
        let try_scope_depth = self.try_scope_depth
        let effects = self.effect_coverage
        let known = self.known_integers
        let narrowed = self.narrowed
        let floor = self.local_function_floor
        self.enter_scope()
        self.scope := `{scope}.local.{signature.token.line}.{signature.token.column}`
        self.current_signature := signature
        self.expected_return := signature.return_type
        self.loop_depth := 0
        self.finally_depth := 0
        self.try_scope_depth := 0
        self.effect_coverage := []
        self.narrowed := {}
        self.local_function_floor := self.bindings.len()
        let before = self.errors.len()
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            let kind = signature.parameter_types.get(index)
            if parameter.children.len() > 1:
                let default = parameter.children.get(1)
                let checking = self.checking_default
                self.checking_default := true
                let actual = self.expression_type(default, kind)
                self.checking_default := checking
                if kind == 'int8' and actual != '' and not self.fits_narrow_literal(kind, default):
                    break
                if actual != '' and not self.can_store(kind, actual, default):
                    self.error(default.token, 'E0300', `Default for parameter '{parameter.value}' expects {kind}, got {actual}`)
                    break
            let binding = self.bindings.len()
            self.local_names.set(parameter.value, binding)
            self.bindings.append(Binding { name: parameter.value, type_name: kind, scope: self.scope,
                                           token: parameter.token, mutable: true, parameter: true })
            self.annotate(parameter, kind, binding_index=binding)
        let exits = self.errors.len() != before or self.statements(signature.body)
        if signature.return_type != 'none' and not exits and self.errors.len() == before and self.unsupported is None:
            self.error(signature.token, 'E0369', `Function '{signature.name}' must return {signature.return_type} on all paths`)
        self.leave_scope()
        self.scope := scope
        self.current_signature := current
        self.expected_return := returns
        self.loop_depth := loop_depth
        self.finally_depth := finally_depth
        self.try_scope_depth := try_scope_depth
        self.effect_coverage := effects
        self.known_integers := known
        self.narrowed := narrowed
        self.local_function_floor := floor
