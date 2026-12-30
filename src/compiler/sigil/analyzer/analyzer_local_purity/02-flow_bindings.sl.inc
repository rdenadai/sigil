    # Bindings use the analyzer's stable symbol IDs. Two declarations with the
    # same name in sibling scopes therefore never share a storage cell.
    fn variable(self, node: Node, module_name: string) -> string:
        if node.value == 'self':
            return 'self'
        let info = self.info(node, module_name)
        if info is Annotation and info.binding_index >= 0:
            let binding = self.binding(info.binding_index, module_name)
            if binding is Binding and binding.scope != 'module':
                return `{info.binding_index}`
        if node.kind in ['IdentifierPattern', 'ShorthandPattern', 'BindingPattern', 'RestPattern', 'HandlerBinding', 'Parameter']:
            let unit = self.units.get(module_name)
            if unit is ModuleExports:
                for index in 0..unit.proof_bindings.len():
                    let item = unit.proof_bindings.get(index)
                    if item.name == node.value and item.token == node.token:
                        return `{index}`
        self.flow_failed := true
        return ''

    fn reason(self, node: Node, module_name: string, action: string, callee: string = '') -> Cause:
        let token = node.token
        let key = expression_key(node.kind, token, node.value)
        let id = `{module_name}:{key}`
        self.sites.set(id, token)
        return Cause { site: id, home: module_name, line: token.line, column: token.column, text: action, callee: callee }

    fn bind_name(self, frame: Frame, target: Node, cell: int64, module_name: string, declaration: bool,
                 always: bool) -> None:
        if declaration and frame.name == '<module>' and target.value != '_':
            if cell >= 0:
                let root = self.flow.outside(AliasRoot { kind: 'module', owner: `{module_name}:{target.value}` })
                let _ = self.flow.arena.join(root, cell)
            return
        let key = self.variable(target, module_name)
        let current = declaration ? None : self.lookup_cell(frame, key)
        if declaration or current is int64 and always and not self.flow.has_closures:
            frame.scope.set(key, self.flow.arena.stored(cell))
        else if current is int64:
            let _ = self.flow.arena.join(current, cell)
        else:
            self.flow_failed := true

    fn bind_pattern(self, frame: Frame, pattern: Node, value: int64, module_name: string,
                    declaration: bool, always: bool = false) -> None:
        if pattern.kind in ['IdentifierPattern', 'ShorthandPattern', 'Identifier', 'BindingPattern']:
            let info = self.info(pattern, module_name)
            if pattern.kind == 'IdentifierPattern' and info is Annotation and info.variant != '' and info.binding_index < 0:
                return
            self.bind_name(frame, pattern, value, module_name, declaration, always)
            return
        if pattern.kind == 'RestPattern':
            if pattern.value == '_':
                return
            let rest = self.flow.arena.make()
            let _ = self.flow.arena.join(self.flow.arena.field(rest, '*'), value)
            self.bind_name(frame, pattern, value < 0 ? -1 : rest, module_name, declaration, always)
            return
        let by_position = pattern.kind == 'TuplePattern'
        for part in pattern.children:
            if part.kind == 'RestPattern':
                by_position := false
        for index in 0..pattern.children.len():
            let part = pattern.children.get(index)
            let name = ''
            if by_position:
                name := `{index}`
            else if pattern.kind == 'StructPattern':
                name := part.value
            else if pattern.kind in ['TuplePattern', 'ListPattern']:
                name := '*'
            let inner = value < 0 or name == '' ? value : self.flow.arena.field(value, name)
            self.bind_pattern(frame, part, inner, module_name, declaration, always)

    fn static_storage(self, frame: Frame, info: Annotation, site: Node, module_name: string, writing: bool) -> int64:
        let owner = self.classes.get(info.reference_name)
        if owner is not ClassLayout:
            self.flow_failed := true
            return -1
        let field = owner.static_fields.get(info.variant)
        if field is not ClassField:
            self.flow_failed := true
            return -1
        let key = `{info.reference_name}.{info.variant}`
        let display = `static field '{owner.node.value}.{info.variant}'`
        self.flow.variables.set(key, display)
        if writing:
            frame.facts.add(Fact { kind: 'GlobalWrite', subject: key }, self.reason(site, module_name, `assigns the {display}`))
        else if not field.constant or self.can_change(field.kind):
            frame.facts.add(Fact { kind: 'read', subject: key }, self.reason(site, module_name, `reads the {display}`))
        return self.flow.outside(AliasRoot { kind: 'module', owner: key })

    fn assign(self, frame: Frame, node: Node, value: int64, module_name: string, always: bool) -> None:
        let target = node.children.get(0)
        let location = self.info(target, module_name)
        if location is Annotation and location.reference_module == '@static-field':
            let cell = self.static_storage(frame, location, node, module_name, true)
            let _ = self.flow.arena.join(cell, value)
            return
        if target.kind == 'Identifier':
            let info = self.info(target, module_name)
            if info is Annotation:
                let binding = self.binding(info.binding_index, module_name)
                if binding is Binding and binding.scope == 'module':
                    let key = `{module_name}:{binding.name}`
                    let action = `assigns the module variable '{binding.name}'`
                    frame.facts.add(Fact { kind: 'GlobalWrite', subject: key }, self.reason(node, module_name, action))
                    let cell = self.flow.outside(AliasRoot { kind: 'module', owner: key })
                    let _ = self.flow.arena.join(cell, value)
                    return
            self.bind_name(frame, target, value, module_name, false, always)
            return
        let holder: int64 = -1
        let part = target
        if target.kind == 'ReceiverMember' and target.children.len() == 2:
            holder := self.scan_value(frame, target.children.get(0), module_name)
            part := target.children.get(1)
        else if target.kind == 'ClassMemberAccess' and target.children.len() == 1:
            part := target.children.get(0)
            if location is Annotation and location.reference_module == '@static-target' and part.children.len() == 1:
                holder := self.static_storage(frame, location, target, module_name, false)
                part := part.children.get(0)
            else:
                holder := self.read_name(frame, target, module_name, writing=true)
        else:
            self.flow_failed := true
            return
        # Junction assignment writes the field on each contained receiver,
        # not on the fresh storage allocated for the junction itself.
        if holder >= 0 and location is Annotation and location.reference_module == '@junction-write':
            holder := self.flow.arena.field(holder, '*')
        loop holder >= 0 and part.kind == 'ClassMemberAccess' and part.children.len() == 1:
            holder := self.flow.arena.field(holder, part.value)
            part := part.children.get(0)
        if holder < 0 or part.kind not in ['Identifier', 'ClassMemberAccess'] or part.children.len() != 0:
            self.flow_failed := true
            return
        self.flow.write(frame, holder, self.reason(node, module_name, `assigns the field '{part.value}'`))
        let _ = self.flow.arena.join(self.flow.arena.field(holder, part.value), value)

    fn can_change(self, kind: string) -> bool:
        return kind != 'none' and not text_scalar(refinement_storage(kind))

    fn parameter(self, frame: Frame, parameter: Node, kind: string, module_name: string) -> None:
        let cell: int64 = -1
        let unit = self.units.get(module_name)
        if unit is not ModuleExports or self.mutable_part(kind, unit, {}) or unit.layouts.get(kind) is RecordLayout:
            let root = AliasRoot { kind: 'parameter', frame: frame.index, owner: parameter.value }
            cell := self.flow.arena.make([root])
            self.flow.rooted.append(cell)
            frame.rooted.append(cell)
        frame.parameters.set(parameter.value, cell)
        frame.scope.set(self.variable(parameter, module_name), cell)
