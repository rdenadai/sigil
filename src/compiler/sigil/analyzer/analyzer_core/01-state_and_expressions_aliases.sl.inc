    fn lambda_capture_problem(self, body: Node, parameters: list[Node]) -> string:
        if self.lookup('self') < 0 or self.current_class == '':
            return ''
        let shadowed: set[string] = {}
        for parameter in parameters:
            shadowed.add(parameter.value)
        let pending = [body]
        loop pending.len() > 0:
            let child = pending.pop()
            if child is Node:
                if child.kind in ['Identifier', 'ClassMemberAccess', 'CallExpression'] and not shadowed.contains(child.value):
                    let index = self.lookup(child.value)
                    if child.value in ['self', 'super'] or self.receiver_aliases.contains(index):
                        return 'Lambdas cannot capture self because this creates an uncollectable cycle'
                    if self.receiver_values.contains(index):
                        let kind = self.bindings.get(index).type_name
                        let display = self.records.is_callable_kind(kind) ? 'callable' : self.records.shown(kind, source_types=true)
                        return `Lambdas cannot capture '{child.value}', a '{display}' taken from self: it can hold self, which creates an uncollectable cycle`
                    if self.constructor and index >= 0:
                        let capture = self.bindings.get(index)
                        if (capture.scope != 'module' and self.records.base(capture.type_name) != WEAK_TYPE and
                            self.can_hold_receiver(capture.type_name)):
                            return `Lambdas in a constructor cannot capture '{child.value}' because it can hold self`
                for nested in child.children:
                    pending.append(nested)
        return ''

    fn track_receiver_alias(self, destination: int64, kind: string, initializer: Node) -> None:
        if self.current_class == '':
            return
        let origin = initializer.kind in ['Identifier', 'ClassMemberAccess'] ? self.lookup(initializer.value) : -1
        let receiver = origin >= 0 and (initializer.value == 'self' or self.receiver_aliases.contains(origin))
        let same_receiver = self.constructor ? self.may_be_receiver(initializer, {}) : receiver and initializer.kind == 'Identifier'
        let owns_receiver = (receiver or self.receiver_values.contains(origin)) and self.can_hold_receiver(kind)
        # An assignment in one branch does not replace a binding on the other path.
        if not self.constructor or self.local_names.get(self.bindings.get(destination).name, -1) == destination:
            let _ = self.receiver_aliases.remove(destination)
        let _ = self.receiver_values.remove(destination)
        if same_receiver:
            self.receiver_aliases.add(destination)
        if owns_receiver:
            self.receiver_values.add(destination)

    fn can_hold_receiver(self, kind: string) -> bool:
        let pending = [kind]
        let seen: set[string] = {}
        loop pending.len() > 0:
            let current = pending.pop() ?? ''
            if seen.contains(current):
                continue
            seen.add(current)
            let base = self.records.base(current)
            # A weak handle keeps the control block alive, never its referent.
            if base == WEAK_TYPE:
                continue
            if (base in ['Iterator', 'Task'] or current.starts_with('$') or self.records.is_callable_kind(current) or
                self.records.protocol_layout(current) is not None):
                return true
            let layout = self.classes.get(base)
            if layout is ClassLayout:
                for candidate in self.classes.values():
                    if not candidate.order.contains(layout.name):
                        continue
                    if candidate.order.contains(self.current_class) or self.records.class_as(self.self_kind, candidate.name) != '':
                        return true
                    let applied = candidate.name == layout.name ? current : candidate.self_kind
                    for owner_name in candidate.order:
                        let owner = self.classes.get(owner_name)
                        if owner is ClassLayout:
                            for field in owner.fields.values():
                                pending.append(self.projected_field(applied, owner, field))
            let stored = self.records.get(current)
            if stored is RecordLayout:
                let bindings = self.records.bindings(stored, current)
                for field in stored.fields:
                    pending.append(self.records.substitute(field.kind, bindings))
            for part in self.records.arguments(current):
                pending.append(part)
        return false

    fn receiver_capture_help(self, problem: string) -> string:
        if problem.starts_with('Lambdas cannot capture self'):
            return 'Capture `Weak(self)` of std.language.weak, and call `get` in the lambda'
        return ''

    fn may_be_receiver(self, value: Node, names: set[string]) -> bool:
        let parts = value.children
        if value.kind == 'Identifier':
            return value.value == 'self' or names.contains(value.value) or self.receiver_aliases.contains(self.lookup(value.value))
        if value.kind == 'Parenthesized':
            return self.may_be_receiver(parts.get(0), names)
        if value.kind == 'AssignmentExpression':
            return self.may_be_receiver(parts.get(1), names)
        if value.kind == 'TernaryExpression':
            let condition = parts.get(0)
            if condition.kind == 'BooleanLiteral':
                return self.may_be_receiver(parts.get(condition.value.lower() == 'true' ? 1 : 2), names)
            return self.may_be_receiver(parts.get(1), names) or self.may_be_receiver(parts.get(2), names)
        if value.kind == 'CoalesceExpression':
            return self.may_be_receiver(parts.get(0), names) or self.may_be_receiver(parts.get(1), names)
        if value.kind == 'MatchExpression':
            for arm in parts:
                if arm.kind == 'MatchArm' and arm.children.len() > 0 and self.may_be_receiver(arm.children.get(arm.children.len() - 1), names):
                    return true
        return false

    # A later assignment can reach the first statement on the next iteration.
    # Propagate aliases to a fixed point before visiting the loop body.
    fn loop_receiver_aliases(self, body: list[Node]) -> None:
        let pending: list[Node] = [...body]
        let writes: list[Node] = []
        loop pending.len() > 0:
            let item = pending.pop()
            if item is not Node or item.children.len() == 0:
                continue
            let children = item.children
            if item.kind == 'AssignmentExpression' and children.get(0).kind == 'Identifier':
                writes.append(Node('ReceiverWrite', children.get(0).value, item.token, [children.get(1)]))
            else if item.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                writes.append(Node('ReceiverWrite', item.value, item.token, [children.get(children.len() - 1)]))
            else if item.kind in ['DestructuringAssignment', 'DestructuringDeclaration']:
                self.receiver_sources(children.get(1), children.get(0), writes)
            for child in children:
                pending.append(child)
        let names: set[string] = {}
        let changed = true
        loop changed:
            changed := false
            for write in writes:
                let name = write.value
                let value = write.children.get(0)
                if not names.contains(name) and self.may_be_receiver(value, names):
                    names.add(name)
                    changed := true
        for name in names:
            let index = self.lookup(name)
            if index >= 0:
                self.receiver_aliases.add(index)

    fn receiver_sources(self, pattern: Node, value: Node, writes: list[Node]) -> None:
        if pattern.kind == 'IdentifierPattern':
            writes.append(Node('ReceiverWrite', pattern.value, pattern.token, [value]))
        else if pattern.kind == 'TuplePattern' and value.kind == 'TupleLiteral':
            for index in 0..min(pattern.children.len(), value.children.len()):
                self.receiver_sources(pattern.children.get(index), value.children.get(index), writes)

    fn constructor_pattern_reads(self, pattern: Node, value: Node) -> bool:
        if value.kind == 'Parenthesized':
            return self.constructor_pattern_reads(pattern, value.children.get(0))
        if pattern.kind == 'StructPattern' and self.may_be_receiver(value, {}):
            for field in pattern.children:
                if field.kind != 'RestPattern' and not self.initialized_fields.contains(field.value):
                    self.error(field.token, 'E0367', `Field '{field.value}' read before constructor initialization`)
                    return false
        else if pattern.kind == 'TuplePattern' and value.kind == 'TupleLiteral':
            for index in 0..min(pattern.children.len(), value.children.len()):
                if not self.constructor_pattern_reads(pattern.children.get(index), value.children.get(index)):
                    return false
        else if pattern.kind == 'TuplePattern' and value.kind == 'TernaryExpression':
            return (self.constructor_pattern_reads(pattern, value.children.get(1)) and
                    self.constructor_pattern_reads(pattern, value.children.get(2)))
        return true

    fn snapshot_missing_argument(self, node: Node, index: int64, count: int64) -> bool:
        if self.bindings.get(index).callable_required < 0 and not self.bindings.get(index).mutable:
            # A frozen snapshot keeps the parameter names for the diagnostic
            # but no longer knows which default an indirect call could use.
            let snapshot = self.snapshot_signatures.get(index)
            if snapshot is Signature and count < snapshot.parameters.len():
                self.arity_error(node, snapshot, count)
                return true
            let sources = self.blocking_sources.get(index, [])
            if sources.len() > 0 and count < sources.get(0).target.parameters.len():
                self.arity_error(node, sources.get(0).target, count)
                return true
        return false

    # Preserve both named alternatives. Neither can serve as the
    # initializer for resolving defaults or for dispatching the call.
    callback_choices: map[int64, list[Signature]] = {}

    fn remember_callback_choice(self, index: int64, initializer: Node) -> None:
        let pending = [initializer]
        let choices: list[Signature] = []
        loop pending.len() > 0:
            let item = pending.pop()
            if item is not Node:
                return
            if item.kind == 'Parenthesized':
                pending.append(item.children.get(0))
            else if item.kind == 'TernaryExpression':
                pending.append(item.children.get(2))
                pending.append(item.children.get(1))
            else:
                let target = self.top_level_routine(item)
                if target is not Signature or target.generics.names.len() != 0:
                    return
                choices.append(target)
        if choices.len() > 1:
            self.callback_choices.set(index, choices)

    fn request_alias_purity(self, index: int64, token: Token) -> bool:
        let routine = self.local_functions.get(index)
        if routine is Signature and routine.generics.names.len() == 0:
            self.pure_callbacks.append(FunctionReference(routine, token))
            return true
        let initializer = self.callable_initializers.get(index)
        let choices = self.callback_choices.get(index, [])
        if initializer is Signature:
            self.pure_callbacks.append(FunctionReference(initializer, token))
        else if choices.len() > 0:
            for option in choices:
                self.pure_callbacks.append(FunctionReference(option, token))
        else:
            return false
        self.pure_aliases.set(index, token)
        return true

    # One bracketed type can also be an index. Search only visible module
    # paths here, and leave indexing a field or a shadowing variable alone.
    fn module_specialization(self, receiver: Node, arguments: Node, origin: Node, expected: string) -> Option[string]:
        if self.lookup(receiver.value) >= 0:
            return None
        let path = receiver.value
        let address = self.module_paths.get(path, '')
        let member = receiver.children.get(0)
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            let parent = self.modules.get(address)
            path := `{path}.{member.value}`
            address := self.module_paths.get(path, '')
            if address == '' and parent is ModuleExports:
                address := parent.namespaces.get(member.value, '')
            if address == '' and not self.namespace_paths.contains(path):
                return None
            member := member.children.get(0)
        let provider = self.modules.get(address)
        if provider is not ModuleExports or member.kind != 'ClassMemberAccess' or member.children.len() != 0:
            return None
        let candidate = provider.functions.get(member.value)
        if candidate is not Signature or candidate.generics.names.len() == 0:
            return None
        if self.reject_worker_value(candidate, member):
            return ''
        if candidate.native_intrinsic != '':
            return None
        self.import_signature_types(candidate, provider.layouts)
        let reference = Node(member.kind, member.value, member.token, [arguments])
        return self.specialized_function_reference(reference, candidate, origin, expected=expected)

    fn reject_module_type_value(self, path: string, member: Node, exported: ModuleExports) -> bool:
        let qualified = `{path}.{member.value}`
        let example = ''
        if exported.class_names.get(member.value) is string or self.records.named_refinement(qualified) is RefinementLayout:
            example := `{qualified}(...)`
        else if self.records.enum_type(qualified) is EnumLayout:
            example := `{qualified}.Variant`
        else if self.records.get(qualified) is RecordLayout:
            example := ''.join([qualified, ' { ... }'])
        else if exported.named_types.get(member.value) is None:
            return false
        let help = example == '' ? '' : ''.join(['Write `', example, '` for a value, or `value is ', qualified, '` to test one'])
        self.error(member.token, 'E0300', `'{qualified}' names a type, not a value`, help=help)
        return true

    # A dotted import adds a child to a copy of the namespace in this
    # scope. It must not overwrite a public value or an unrelated facade.
    fn register_import_path(self, node: Node, address: string) -> bool:
        let prefix = ''
        let owner = ''
        for part in address.split('.'):
            let parent = self.modules.get(owner)
            prefix := prefix == '' ? part : `{prefix}.{part}`
            let previous = self.module_paths.get(prefix, '')
            let conflict = self.import_conflict(prefix) and previous != prefix and not self.namespace_paths.contains(prefix)
            if address == prefix and not address.contains('.') and self.namespace_paths.contains(prefix):
                conflict := true
            if owner != '' and parent is ModuleExports:
                let child = parent.namespaces.get(part, '')
                if child != '':
                    conflict := conflict or child != prefix
                    previous := child
                else if (parent.values.get(part) is Binding or parent.functions.get(part) is Signature or
                         parent.class_names.get(part) is string or parent.record_types.get(part) is string or
                         parent.named_types.get(part) is string or parent.effects.get(part) is EffectOperations or
                         parent.other_names.contains(part)):
                    conflict := true
            if conflict:
                self.error(node.token, 'E0360', `Import '{prefix}' conflicts with an existing name`)
                return false
            if prefix != address:
                self.namespace_paths.add(prefix)
            owner := previous
        self.module_paths.set(address, address)
        return true
