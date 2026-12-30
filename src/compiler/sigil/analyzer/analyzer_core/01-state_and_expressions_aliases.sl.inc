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
                        let display = self.records.is_callable_kind(kind) ? 'callable' : self.records.shown(kind)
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
        let same_receiver = receiver and initializer.kind == 'Identifier'
        let owns_receiver = (receiver or self.receiver_values.contains(origin)) and self.can_hold_receiver(kind)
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
