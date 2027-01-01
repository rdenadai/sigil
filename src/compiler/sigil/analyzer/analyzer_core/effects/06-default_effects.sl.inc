    # Calls may precede declarations. Keep the same set alive until the
    # default has been checked, including through a bound method signature.
    fn parameter_effects(self, signature: Signature, name: string) -> set[string]:
        let known = signature.default_effects.get(name)
        if known is set[string]:
            return known
        let effects: set[string] = {}
        signature.default_effects.set(name, effects)
        return effects

    fn parameter_default_type(self, signature: Signature, parameter: Node, value: Node, kind: string) -> string:
        let previous = self.collecting_effects
        self.collecting_effects := self.parameter_effects(signature, parameter.value)
        let actual = self.expression_type(value, kind)
        self.collecting_effects := previous
        return actual

    fn note_omission(self, token: Token, effects: set[string], callee: Option[Signature] = None) -> None:
        let use = OmittedArgument(token, effects)
        use.callee := callee
        let current = self.current_signature
        if self.lambda_depth > 0:
            use.declared := self.lambda_effects
        else if current is Signature:
            use.declared := current.effects
            use.caller := current
        for coverage in self.effect_coverage:
            use.covered.append(coverage)
        use.enclosing := self.collecting_effects
        use.cleanup := self.finally_depth > 0
        self.omitted_arguments.append(use)

    fn default_covered(self, use: OmittedArgument, identity: string) -> bool:
        let catalog = self.exports.effect_catalog.get(identity)
        if catalog is not EffectOperations or use.covered.len() == 0:
            return false
        for operation in catalog.operations.keys():
            let found = false
            for handler in use.covered:
                if handler.operations.get(identity, {}).contains(operation):
                    found := true
            if not found:
                return false
        return true

    fn protocol_defaults(self, node: Node) -> None:
        let layout = self.records.protocol_layout(node.value)
        if layout is not RecordLayout:
            return
        for member in node.children:
            if member.kind != 'ProtocolMethod':
                continue
            let method = layout.methods.get(member.value)
            if method is not ClassMethod:
                continue
            let signature = method.signature
            for parameter in signature.parameters:
                if parameter.children.len() > 1:
                    # Generic protocol parameters are in scope while checking
                    # defaults, but are not method type parameters.
                    let original = signature.generics
                    signature.generics := layout.generics
                    let previous = self.self_kind
                    self.self_kind := layout.name
                    self.function_body(signature, `{node.value}.{member.value}`, not method.is_static, clauses_only=true)
                    self.self_kind := previous
                    signature.generics := original
                    break

    fn infer_omitted_effects(self) -> None:
        self.link_indirect_calls()
        # Nested defaults can call later declarations. Propagate their
        # requirements until the finite sets stop growing.
        let changed = true
        loop changed:
            changed := self.link_default_effects()
            infer_blocking(self.blocking_calls)
            for use in self.omitted_arguments:
                let callee = use.callee
                if callee is Signature and callee.blocking:
                    use.required.add('Blocking')
                let outer = use.enclosing
                let caller = use.caller
                if (outer is None and caller is Signature and not caller.asynchronous and
                    not caller.blocking and use.required.contains('Blocking')):
                    caller.blocking := true
                    changed := true
                if outer is set[string]:
                    for identity in use.required:
                        if not outer.contains(identity) and not self.default_covered(use, identity):
                            outer.add(identity)
                            changed := true

    fn check_omitted_effects(self) -> None:
        self.infer_omitted_effects()
        for use in self.omitted_arguments:
            if use.enclosing is not None:
                continue
            for identity in use.required:
                if identity == 'Blocking':
                    let caller = use.caller
                    if caller is Signature and caller.asynchronous:
                        self.error(use.token, 'E0374', 'Blocking call in async fn would stop every Task',
                                   help='The call reads input, uses files, or computes for long. Await io.read_line(), io.read_text() or io.write_text() instead, or do it in a worker')
                        return
                    if caller is None and not use.declared.contains(identity) and use.declared.len() > 0:
                        self.skip(use.token)
                        return
                    continue
                if use.covered.len() > 0:
                    use.covered.get(use.covered.len() - 1).suspension(use.token)
                if use.cleanup:
                    self.error(use.token, 'E0375', 'finally cannot suspend')
                    return
                if use.declared.contains(identity) or self.default_covered(use, identity):
                    continue
                let catalog = self.exports.effect_catalog.get(identity)
                let display = catalog is EffectOperations ? catalog.name : identity
                self.error(use.token, 'E0375', `Unhandled effect '{display}'`)
                return

        # An omitted default can introduce a suspension after the call was checked.
        # Only a single direct call runs its arguments in the surrounding frame.
        for coverage in self.propagating_computations:
            let token = coverage.propagation
            if token is Token and coverage.separate_frame:
                self.error(token, 'E0430', '\'try\' cannot leave the computation of this `handle`',
                           help='Use `try` on the value of the `handle`, or bind the value of the `try` with a `let` before it')
