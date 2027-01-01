    # Construction allocates a fresh receiver, but a field expression can
    # keep a borrowed value or call a function that reaches outside it.
    fn construct(self, frame: Frame, node: Node, module_name: string, layout: ClassLayout, kind: string,
                 values: list[int64]) -> int64:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports or self.flow_failed:
            self.flow_failed := true
            return -1
        let made = self.flow.arena.make(fresh=self.flow.step)
        let initialized: set[string] = {}
        let enclosing = self.type_arguments
        for name in layout.order:
            let owner = self.classes.get(name)
            if owner is not ClassLayout:
                self.flow_failed := true
                break
            let projected = unit.layouts.class_as(kind, owner.name)
            self.type_arguments := unit.layouts.class_bindings(projected)
            for field_name, field in owner.fields:
                if not initialized.add(field_name) or not field.initialized:
                    continue
                let key = `{name}.{field_name}`
                if not self.active_defaults.add(key):
                    self.flow_failed := true
                    break
                let index = field.node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
                # Follow a field initializer as an implicit call. Its effects
                # belong to the construction site, and its result can alias
                # the value held by this particular field.
                let fields = self.flow.create(layout.node.value)
                let previous = self.repeat()
                self.give(fields, self.scan_value(fields, field.node.children.get(index), owner.module_name))
                fields.done := true
                self.flow.step := previous
                let _ = self.active_defaults.remove(key)
                let site = self.reason(node, module_name, `calls '{layout.node.value}'`, `{fields.index}`)
                let call = LocalCall(fields.index, {}, site)
                call.created := true
                call.result := self.flow.arena.field(made, field_name)
                self.link_call(frame, fields, call)
        self.type_arguments := enclosing
        let constructor = layout.methods.get('new')
        if constructor is ClassMethod and not self.flow_failed:
            let types = unit.layouts.class_bindings(kind)
            let given = self.bind_arguments(frame, node, layout.module_name, constructor.signature, values, types)
            if constructor.synthetic:
                self.call_parents(frame, node, module_name, layout, kind, made, [], given)
            else:
                self.call_constructor(frame, node, module_name, layout, constructor, kind, made, given)
        return made

    fn call_constructor(self, frame: Frame, node: Node, module_name: string, layout: ClassLayout,
                        method: ClassMethod, kind: string, receiver: int64, given: map[string, int64]) -> None:
        let unit = self.units.get(module_name)
        if unit is not ModuleExports:
            self.flow_failed := true
            return
        if method.synthetic:
            self.call_parents(frame, node, module_name, layout, kind, receiver, [], given)
            return
        let types = unit.layouts.class_bindings(unit.layouts.class_as(kind, layout.name))
        let bound = self.bind_arguments(frame, node, layout.module_name, method.signature, [], types, supplied=given)
        let arguments = [receiver]
        for parameter in method.signature.parameters:
            let supplied = bound.get(parameter.value)
            if supplied is not int64:
                self.flow_failed := true
                return
            arguments.append(supplied)
        # With no explicit super call, the caller supplies no arguments
        # to the base. Its defaults belong to the construction, not to
        # the derived constructor's own body or parameter namespace.
        if layout.bases.len() > 0:
            let explicit = false
            for statement in method.signature.body:
                if statement.kind != 'ContractClause':
                    explicit := statement.kind == 'CallExpression' and statement.value == 'super'
                    break
            if not explicit:
                let projected = unit.layouts.class_as(kind, layout.name)
                self.call_parents(frame, node, module_name, layout, projected, receiver, [], {})
        let _ = self.core_call(frame, node, module_name, layout, method, arguments, receiver_kind=kind)

    # The analyzer combines required parameter names for an inherited
    # constructor. Project this argument set back onto each contributing
    # declaration. A direct super(...) supplies a new argument set.
    fn call_parents(self, frame: Frame, node: Node, module_name: string, layout: ClassLayout, kind: string,
                    receiver: int64, values: list[int64], inherited: map[string, int64]) -> None:
        let given = inherited.clone()
        let position: int64 = 0
        let owners: list[ClassLayout] = []
        for index in 1..layout.order.len():
            let owner = self.classes.get(layout.order.get(index))
            if owner is not ClassLayout:
                self.flow_failed := true
                return
            let method = owner.methods.get('new')
            if method is not ClassMethod or (method.synthetic and layout.bases.len() > 1):
                continue
            owners.append(owner)
            for parameter in method.signature.parameters:
                if position < values.len():
                    let child = node.children.get(position)
                    let name = child.kind == 'NamedArgument' ? child.value : parameter.value
                    given.set(name, values.get(position))
                    position += 1
            if layout.bases.len() == 1:
                break
        if position != values.len():
            self.flow_failed := true
            return
        for owner in owners:
            let method = owner.methods.get('new')
            if method is ClassMethod:
                self.call_constructor(frame, node, module_name, owner, method, kind, receiver, given)
