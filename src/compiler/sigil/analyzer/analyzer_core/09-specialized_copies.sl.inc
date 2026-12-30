    fn check_record_storage(self, kind: string, token: Token) -> bool:
        let unsupported = self.records.unsupported_record_class(kind)
        if unsupported == '':
            return true
        self.error(token, 'E0381', `Record field cannot store '{self.records.shown(unsupported, source_types=true)}'`)
        return false

    fn check_override_types(self, base: ClassLayout, owner: ClassLayout, name: string, call: CopyCall) -> None:
        # An override can rename a method's type parameters. Match them by
        # position, as the virtual call does, before following its promises.
        let declared = call.target.generics.names
        let checked: set[string] = {}
        for concrete in self.class_order:
            if concrete.is_abstract or not concrete.order.contains(base.name):
                continue
            let holder = self.find_class_owner(concrete, name, true)
            if holder is not ClassLayout or holder.name == owner.name or not checked.add(holder.name):
                continue
            let implementation = holder.methods.get(name)
            if implementation is not ClassMethod:
                continue
            let parameters = implementation.signature.generics.names
            if parameters.len() != declared.len():
                continue
            let bindings: map[string, string] = {}
            for index in 0..declared.len():
                let parameter = declared.get(index)
                let actual = call.bindings.get(`${parameter}`)
                if actual is string:
                    let key = parameters.get(index)
                    bindings.set(`${key}`, actual)
            let specialized = CopyCall(call.caller, implementation.signature, bindings, call.token)
            specialized.overrides_only := true
            self.copy_calls.append(specialized)

    specialized_references: map[string, CopyCall] = {}

    fn check_specialized_copies(self) -> None:
        # A stored specialization carries its type arguments to every
        # invocation, even when the variable only exposes Callable.
        if self.specialized_references.len() != 0:
            for index, calls in self.indirect_calls:
                for source in self.blocking_sources.get(index, []):
                    let reference = self.specialized_references.get(`{source.token.line}:{source.token.column}`)
                    if reference is CopyCall:
                        for call in calls:
                            self.copy_calls.append(CopyCall(call.target, reference.target, reference.bindings, call.token))

        # Signatures precede their bodies. Propagate each pending use through
        # generic callers until the call that supplies the concrete type.
        # Growing recursive substitutions have already been rejected.
        let changed = true
        loop changed:
            changed := false
            for call in self.copy_calls:
                let caller = call.caller
                let target = call.target
                let collections = target.arm_collections.len()
                for index in call.collections..collections:
                    let (kind, conditions) = target.arm_collections.get(index)
                    let remaining: list[tuple[string, string]] = []
                    let possible = true
                    for (left, right) in conditions:
                        let actual = self.records.substitute(left, call.bindings)
                        let required = self.records.substitute(right, call.bindings)
                        if not self.records.solve_variant_equations(actual, required, {}):
                            possible := false
                            break
                        if actual != required:
                            remaining.append((actual, required))
                    if not possible:
                        continue
                    let concrete = self.records.substitute(kind, call.bindings)
                    if caller is Signature and (remaining.len() > 0 or concrete.contains('$')):
                        let use = (concrete, remaining)
                        if not caller.arm_collections.contains(use):
                            caller.arm_collections.append(use)
                            changed := true
                    else if self.checked_collection(concrete, call.token) == '':
                        return
                call.collections := collections
                let tuples = call.overrides_only ? 0 : target.tuple_copies.len()
                for index in call.tuples..tuples:
                    let template = self.records.substitute(target.tuple_copies.get(index), target.class_bindings)
                    let kind = self.records.substitute(template, call.bindings)
                    if kind.contains('$') and caller is Signature:
                        if not caller.tuple_copies.contains(kind):
                            caller.tuple_copies.append(kind)
                            changed := true
                    else:
                        let cycle = self.records.frozen_class_cycle(kind)
                        if cycle != '':
                            self.error(call.token, 'E0379', `Recursive class field involving '{cycle}'`)
                            return
                call.tuples := tuples
                let fields = call.overrides_only ? 0 : target.stored_fields.len()
                for index in call.fields..fields:
                    let template = self.records.substitute(target.stored_fields.get(index), target.class_bindings)
                    let kind = self.records.substitute(template, call.bindings)
                    if kind.contains('$') and caller is Signature:
                        if not caller.stored_fields.contains(kind):
                            caller.stored_fields.append(kind)
                            changed := true
                    else if not self.check_record_storage(kind, call.token):
                        return
                call.fields := fields
                let methods = target.pure_methods.len()
                for index in call.methods..methods:
                    let use = target.pure_methods.get(index)
                    let template = self.records.substitute(use.receiver, target.class_bindings)
                    let kind = self.records.substitute(template, call.bindings)
                    if kind.contains('$') and caller is Signature:
                        let subject = use.bound == '@operation' ? caller.name : use.subject
                        let inherited = PureMethodUse { ...use, receiver: kind, subject: subject }
                        if kind.starts_with('$__variant_') and caller.pure_variants.contains(kind):
                            # When a recursive call receives a component of
                            # the arm, carry its condition to the outer type.
                            let (whole, pattern) = caller.pure_variants.get(kind) ?? (kind, '')
                            let nested = use.variant_pattern != ''
                            inherited := PureMethodUse { ...use, receiver: whole, variant_pattern: nested ? '@inside' : pattern,
                                                         variant_part: nested ? use.variant_part : kind }
                        if not caller.pure_methods.contains(inherited):
                            caller.pure_methods.append(inherited)
                            changed := true
                    else if not self.check_specialized_method(use, kind, call):
                        if self.unsupported is not None:
                            return
                        break
                call.methods := methods

    fn check_specialized_method(self, use: PureMethodUse, kind: string, call: CopyCall) -> bool:
        if use.variant_pattern != '':
            let operation = PureMethodUse { ...use, variant_pattern: '', variant_part: '' }
            if not self.records.arguments(use.variant_pattern).contains(use.variant_part):
                # As in fact_name, a part of a part collapses to a single
                # condition over the whole and every type it contains.
                let pending = [kind]
                let seen: set[string] = {}
                loop pending.len() > 0:
                    let current = pending.pop() ?? ''
                    if current == '' or not seen.add(current):
                        continue
                    if not self.check_specialized_method(operation, current, call):
                        return false
                    for child in self.records.arguments(current):
                        pending.append(child)
                return true
            let equations: map[string, string] = {}
            if not self.records.solve_variant_equations(kind, use.variant_pattern, equations):
                # No value in this specialization can reach the arm.
                return true
            let part = equations.get(use.variant_part, '')
            if part == '' or part.contains('$'):
                self.skip(call.token)
                return false
            return self.check_specialized_method(operation, part, call)
        let layout = self.classes.get(self.records.base(kind))
        let builds_default = use.bound == CORE_DEFAULT and use.name == 'default'
        # A structural operation can call user code inside the value, even
        # when the outer type has no class method to dispatch to.
        let provided = use.name in ['to_string', 'equals', 'hash', 'compare', 'clone'] and (
            layout is not ClassLayout or self.find_class_owner(layout, use.name, true) is None)
        if use.bound in ['@operation', '@contract'] or builds_default or provided:
            let failure = prove_operation_purity(kind, use.name, call.token, self.module_name, self.exports, self.modules)
            if failure is not PurityFailure:
                return true
            if failure.description == '':
                self.skip(call.token)
            else:
                let actual = self.records.shown(kind, source_types=true)
                let method = `{actual}.{use.name}`
                if use.bound == '@contract':
                    let clause = ''.join(['`', use.clause, '`'])
                    let subject = `{clause} clause of '{use.subject}'`
                    let name = call.target.name
                    self.error(call.token, 'E0393', `The {subject} must be pure but '{method}' is not`,
                               note=`'{name}' calls the {subject}`,
                               help='A contract only reads values, so do this work outside of it')
                    return false
                # The concrete operation affects both the caller's body
                # and the generic target's promise at this specialization.
                let caller = call.caller
                if caller is Signature and caller.pure:
                    let reason = failure.reason == '' ? failure.description : failure.reason
                    let invocation = call.overrides_only ? 'can call the override' : 'calls'
                    let called = `calls '{method}'`
                    let detail = use.name == 'default' and failure.action.starts_with(called) ?
                                 failure.action.slice(called.len(), failure.action.len()) : ''
                    let action = `{invocation} '{use.subject}' with {actual}{detail}, which {reason}`
                    self.error(call.token, 'E0390', `'{caller.name}' is declared pure but {action}`,
                               note=failure.note, help='Remove the statement, or drop `pure`')
                    if use.name == 'default' and self.classes.get(self.records.base(kind)) is not ClassLayout:
                        return false
                if call.overrides_only and not call.target.pure:
                    return false
                if self.reported_promise(call.token):
                    return false
                self.error(call.token, 'E0393', `'{use.subject}' is declared pure but '{method}' is not`,
                           help=`Remove the effects of '{method}', or use another type`)
            return false
        if layout is not ClassLayout:
            let protocol_layout = self.records.protocol_layout(kind)
            if protocol_layout is RecordLayout:
                # A value erased to a protocol can dispatch to any witness.
                # Only a promise on the selected requirement survives erasure.
                let required = protocol_layout.methods.get(use.name)
                if required is ClassMethod and required.signature.pure:
                    return true
                if not self.reported_promise(call.token):
                    let actual = self.records.shown(kind, source_types=true)
                    let target = `{actual}.{use.name}`
                    let routine = call.target.name
                    let note = use.subject == routine ? '' : `'{routine}' calls '{use.subject}'`
                    self.error(call.token, 'E0393', `'{use.subject}' is declared pure but '{target}' is not`,
                               note=note, help=`Remove the effects of '{target}', or use another type`)
                return false
            # These provided operations have no user body. Do not infer
            # that for a record's own static implementation with the same name.
            let required = self.records.protocol_layout(use.bound)
            if required is RecordLayout and self.records.provides_instance_requirements(kind, required, self.empty_generics):
                return true
            if use.bound == CORE_SIZED and use.name == 'len' and self.records.value_conformance(kind, use.bound, self.empty_generics) == '':
                return true
            self.skip(call.token)
            return false
        let checked: set[string] = {}
        for concrete in self.pure_dispatch_targets(layout):
            if use.is_static and concrete.name != layout.name:
                continue
            if concrete.is_abstract or not concrete.order.contains(layout.name):
                continue
            let owner = self.find_class_owner(concrete, use.name, true)
            if owner is not ClassLayout:
                self.skip(call.token)
                return false
            if checked.add(owner.name) and not self.check_method_target(use, kind, layout, owner, call):
                return false
        return true

    fn check_method_target(self, use: PureMethodUse, kind: string, layout: ClassLayout, owner: ClassLayout, call: CopyCall) -> bool:
        let home = owner.module_name == self.module_name ? self.exports : self.modules.get(owner.module_name)
        if home is not ModuleExports:
            self.skip(call.token)
            return false
        let method = owner.methods.get(use.name)
        if method is not ClassMethod or method.is_abstract or method.is_static != use.is_static:
            self.skip(call.token)
            return false
        if method.signature.pure:
            return true
        # Protocol dispatch supplies every parameter, evaluating any
        # omitted default from the requirement in the calling context.
        # A method declared in a base sees that base's arguments. They can
        # differ in name, order and shape from the ones on the receiver.
        let projected = self.records.class_as(kind, owner.name)
        let types = self.records.class_bindings(projected)
        let failure = prove_local_purity(method.signature, owner.module_name, home, self.modules, owner=owner.name,
                                         supplied=method.signature.parameters.len(), types=types)
        if failure is None and types.len() != 0:
            failure := self.specialized_witness(method.signature, types)
        if failure is not PurityFailure:
            return true
        if failure.description == '':
            self.skip(call.token)
            return false
        let target = `{owner.node.value}.{use.name}`
        if use.promised:
            # Inherited class arguments were checked at the declaration
            # of the base list. Their witness belongs there, not at a call.
            if call.overrides_only or call.target.class_bindings.contains(use.receiver):
                let template = self.records.substitute(use.receiver, call.target.class_bindings)
                let concrete = self.records.substitute(template, call.bindings)
                for placement in self.pure_protocol_placements:
                    if placement.concrete != concrete or placement.requirement != use.bound:
                        continue
                    if self.reported_promise(placement.token):
                        return false
            let bound = self.records.shown(use.bound, source_types=true)
            if use.receiver.starts_with('$'):
                let requirements = call.target.generics.bounds.get(use.receiver.slice(1, use.receiver.len()), [])
                if requirements.len() > 1:
                    let labels: list[string] = []
                    for requirement in requirements:
                        labels.append(self.records.shown(requirement, source_types=true))
                    bound := ' & '.join(labels)
            let note = self.witness_note(owner, home, use.name, failure)
            self.error(call.token, 'E0393', `'{layout.node.value}' does not fit '{bound}': '{target}' is not pure: it {failure.description}`, note=note)
        else:
            let routine = call.target.name
            let note = use.subject == routine or use.subject.ends_with(`.{routine}`) ? '' : `'{routine}' calls '{use.subject}'`
            self.error(call.token, 'E0393', `'{use.subject}' is declared pure but '{target}' is not`,
                       note=note, help=`Remove the effects of '{target}', or use another type`)
        return false

    fn inherited_purity_obligations(self, layout: ClassLayout, parent: ClassLayout, parent_type: string, site: Token) -> None:
        let arguments = self.records.class_bindings(parent_type)
        for name, bounds in parent.generics.bounds:
            let concrete = arguments.get(`${name}`, '')
            if self.classes.get(concrete) is not ClassLayout:
                continue
            let names: list[string] = []
            for requirement in bounds:
                names.append(self.records.shown(self.records.substitute(requirement, arguments), source_types=true))
            for requirement in bounds:
                let bound = self.records.substitute(requirement, arguments)
                let required = self.records.protocol_layout(bound)
                if required is RecordLayout:
                    for method in required.methods.values():
                        if method.signature.pure:
                            let placement = ProtocolPlacement(concrete, bound, layout.generics, site)
                            placement.display := ' & '.join(names)
                            self.pure_protocol_placements.append(placement)
                            break

    fn reported_promise(self, site: Token) -> bool:
        for issue in self.errors:
            if issue.code == 'E0393' and issue.token.line == site.line and issue.token.column == site.column:
                return true
        return false

    fn only_purity_issues(self) -> bool:
        for issue in self.errors:
            if issue.code not in ['E0390', 'E0391', 'E0392', 'E0393']:
                return false
        return true

    # A pure implementation can call an unqualified operation on a class
    # parameter. At a protocol placement the parameter is already known.
    fn specialized_witness(self, signature: Signature, types: map[string, string]) -> Option[PurityFailure]:
        for use in signature.pure_methods:
            let site = use.site
            if site is not Token or use.promised or not use.receiver.starts_with('$'):
                continue
            let kind = self.records.substitute(use.receiver, types)
            let layout = self.classes.get(self.records.base(kind))
            if kind.contains('$') or layout is not ClassLayout:
                continue
            let owner = self.find_class_owner(layout, use.name, true)
            if owner is not ClassLayout:
                continue
            let method = owner.methods.get(use.name)
            let home = owner.module_name == self.module_name ? self.exports : self.modules.get(owner.module_name)
            if method is not ClassMethod or method.signature.pure or home is not ModuleExports:
                continue
            let projected = self.records.class_as(kind, owner.name)
            let failure = prove_local_purity(method.signature, owner.module_name, home, self.modules, owner=owner.name,
                                             supplied=method.signature.parameters.len(), types=self.records.class_bindings(projected))
            if failure is PurityFailure:
                if failure.description == '':
                    return failure
                let parameter = use.receiver.slice(1, use.receiver.len())
                let actual = self.records.shown(kind, source_types=true)
                let reason = failure.reason == '' ? failure.description : failure.reason
                let action = `calls '{parameter}.{use.name}' with {actual}, which {reason}`
                let note = `'{owner.node.value}.{use.name}' {failure.description} at line {failure.token.line}`
                return PurityFailure { token: site, description: action, note: note }
        return None
