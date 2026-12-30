    fn scan_body(self, signature: Signature, module_name: string, owner: string, types: map[string, string] = {}) -> Frame:
        let identity = `{module_name}:{owner}:{signature.name}:{signature.token.line}`
        let keys = types.keys()
        keys.sort()
        for key in keys:
            let actual = types.get(key, '')
            identity := `{identity}:{key}={actual}`
        let previous = self.contexts.get(identity)
        if previous is int64:
            return self.flow.frames.get(previous)
        let frame = self.flow.create(signature.name)
        self.contexts.set(identity, frame.index)
        let layout = self.classes.get(owner)
        self.names.set(frame.index, layout is ClassLayout ? `{layout.node.value}.{signature.name}` : signature.name)
        frame.declared_pure := signature.pure
        if (signature.asynchronous or signature.generator_element != '' or signature.c_import_name != '' or
            signature.blocking or signature.effects.len() > 0 or signature.native_intrinsic != '' or
            signature.generics.names.len() > 0 and not signature.pure and types.len() == 0):
            self.flow_failed := true
            return frame
        if owner != '':
            let receiver = self.flow.outside(AliasRoot { kind: 'parameter', frame: frame.index, owner: 'self' })
            frame.parameters.set('self', receiver)
            frame.scope.set('self', receiver)
        let enclosing = self.type_arguments
        self.type_arguments := types
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            if parameter.children.len() > 1:
                self.type_arguments := enclosing
                self.flow_failed := true
                return frame
            self.parameter(frame, parameter, self.resolved_type(signature.parameter_types.get(index), module_name), module_name)
        let previous_step = self.repeat()
        let saved_handlers = self.handled
        let saved_results = self.handles
        let saved_errors = self.caught
        self.handled := []
        self.handles := []
        self.caught := []
        if signature.name == 'new' and layout is ClassLayout:
            self.fill_fields(frame, layout, frame.scope.get('self', -1))
        self.scan_statements(frame, signature.body, module_name, true)
        self.handled := saved_handlers
        self.handles := saved_results
        self.caught := saved_errors
        self.flow.step := previous_step
        self.type_arguments := enclosing
        frame.done := true
        return frame

    fn repeat(self) -> int64:
        let previous = self.flow.step
        self.sequence_id += 1
        self.flow.step := self.sequence_id
        return previous

    fn fill_fields(self, frame: Frame, layout: ClassLayout, receiver: int64) -> None:
        # A constructor borrows whatever the initializers already put in
        # its fields. Effects of the initializers are checked at construction.
        for name in layout.order:
            let part = self.classes.get(name)
            if part is not ClassLayout:
                self.flow_failed := true
                return
            for field_name, field in part.fields:
                if not field.initialized:
                    continue
                let start = field.node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
                let initializer = field.node.children.get(start)
                let info = self.info(initializer, part.module_name)
                let cell: int64 = -1
                if info is Annotation and info.reference_module == '@static-field':
                    let owner = self.classes.get(info.reference_name)
                    if owner is ClassLayout:
                        let key = `{info.reference_name}.{info.variant}`
                        self.flow.variables.set(key, `static field '{owner.node.value}.{info.variant}'`)
                        cell := self.flow.outside(AliasRoot { kind: 'module', owner: key })
                else if info is Annotation and initializer.kind == 'Identifier':
                    let binding = self.binding(info.binding_index, part.module_name)
                    if binding is Binding and binding.scope == 'module':
                        let key = `{part.module_name}:{binding.name}`
                        self.flow.variables.set(key, `module variable '{binding.name}'`)
                        cell := self.flow.outside(AliasRoot { kind: 'module', owner: key })
                if cell >= 0:
                    let _ = self.flow.arena.join(self.flow.arena.field(receiver, field_name), cell)
                else if self.can_change(field.kind) and initializer.kind not in ['NoneLiteral', 'ListLiteral', 'SetLiteral', 'MapLiteral', 'ArrayLiteral', 'MatrixLiteral']:
                    self.flow_failed := true

    fn scan_statements(self, frame: Frame, nodes: list[Node], module_name: string, always: bool) -> None:
        for statement in nodes:
            if self.flow_failed:
                return
            let _ = self.scan_value(frame, statement, module_name, always)

    fn read_name(self, frame: Frame, node: Node, module_name: string) -> int64:
        let info = self.info(node, module_name)
        if info is Annotation:
            let global_value = self.binding(info.binding_index, module_name)
            if global_value is Binding and global_value.scope == 'module':
                let name = global_value.name
                let key = `{module_name}:{name}`
                self.flow.variables.set(key, `module variable '{name}'`)
                if (node.kind == 'ClassMemberAccess' and node.children.len() == 1 and
                    node.children.get(0).kind == 'CallExpression' and mutates_collection(node.children.get(0).value)):
                    return self.flow.outside(AliasRoot { kind: 'module', owner: key })
                if self.storage(global_value, node, false) is PurityFailure:
                    self.flow_failed := true
                    return -1
                return self.flow.outside(AliasRoot { kind: 'module', owner: key })
        let binding = self.variable(node, module_name)
        let value = self.lookup_cell(frame, binding)
        if value is int64:
            return value
        self.flow_failed := true
        return -1

    fn scan_value(self, frame: Frame, node: Node, module_name: string, always: bool = false) -> int64:
        if self.flow_failed:
            return -1
        let arena = self.flow.arena
        if node.kind in ['IntegerLiteral', 'FloatLiteral', 'ComplexLiteral', 'CharLiteral', 'ByteLiteral',
                         'StringLiteral', 'BooleanLiteral', 'NoneLiteral', 'TemplateText', 'BreakStatement', 'ContinueStatement']:
            return -1
        if node.kind in ['FunctionDeclaration', 'LambdaExpression']:
            return self.scan_closure(frame, node, module_name)
        if node.kind == 'Identifier':
            return self.read_name(frame, node, module_name)
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration']:
            let value: int64 = -1
            let index: int64 = node.children.len() > 0 and node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
            if index < node.children.len():
                value := self.scan_value(frame, node.children.get(index), module_name)
            if value < 0 and self.can_change(self.kind(node, module_name)):
                value := arena.make()
            if node.value != '_':
                self.bind_name(frame, node, value, module_name, true, always)
            return -1
        if node.kind in ['DestructuringDeclaration', 'DestructuringAssignment']:
            let value = self.scan_value(frame, node.children.get(0), module_name)
            self.bind_pattern(frame, node.children.get(1), value, module_name, node.kind == 'DestructuringDeclaration', always)
            return -1
        if node.kind == 'AssignmentExpression':
            let value: int64 = -1
            for index in 1..node.children.len():
                value := arena.join(value, self.scan_value(frame, node.children.get(index), module_name))
            if (node.token.kind not in ['=', ':='] and
                (self.kind(node, module_name).contains('Matrix[') or self.kind(node.children.get(0), module_name).contains('Matrix['))):
                value := arena.make(fresh=self.flow.step)
            self.assign(frame, node, value, module_name, always)
            return value
        if node.kind == 'ReturnStatement':
            for child in node.children:
                self.give(frame, self.scan_value(frame, child, module_name))
            return -1
        if node.kind in ['YieldStatement', 'YieldFromStatement']:
            if frame.yielded < 0:
                frame.yielded := arena.make()
            for child in node.children:
                let cell = self.scan_value(frame, child, module_name)
                if node.kind == 'YieldFromStatement' and cell >= 0:
                    cell := arena.field(cell, '*')
                let _ = arena.join(arena.field(frame.yielded, '*'), cell)
            return -1
        if node.kind == 'ForStatement':
            self.scan_for(frame, node, module_name)
            return -1
        if node.kind in ['MatchStatement', 'MatchExpression']:
            return self.scan_match(frame, node, module_name)
        if node.kind in ['TryExpression', 'TryStatement']:
            return self.scan_try(frame, node, module_name)
        if node.kind == 'HandleExpression':
            return self.scan_handle(frame, node, module_name)
        if node.kind in ['ResumeExpression', 'AbortExpression', 'PerformExpression']:
            return self.scan_transfer(frame, node, module_name)
        if node.kind == 'LoopStatement':
            let previous = self.repeat()
            self.scan_statements(frame, node.children, module_name, false)
            self.flow.step := previous
            return -1
        if node.kind in ['Block', 'IfStatement', 'ElseIfStatement', 'ElseStatement', 'ConditionalStatement',
                         'Condition', 'LoopCondition', 'AssertStatement', 'UnsafeBlock', 'RangeExpression']:
            self.scan_statements(frame, node.children, module_name, false)
            return -1
        if node.kind == 'MatrixLiteral':
            for child in node.children:
                if child.kind != 'MatrixShape':
                    let _ = self.scan_value(frame, child, module_name)
            return arena.make(fresh=self.flow.step)
        if node.kind in ['ListLiteral', 'ArrayLiteral', 'MapLiteral', 'SetLiteral', 'TupleLiteral']:
            let value = arena.make(fresh=self.flow.step)
            for index in 0..node.children.len():
                let child = node.children.get(index)
                let cell = self.scan_value(frame, child, module_name)
                let name = node.kind == 'TupleLiteral' ? `{index}` : '*'
                if node.kind == 'TupleLiteral':
                    self.copy_keys(frame, child, module_name, self.kind(child, module_name), cell)
                let _ = arena.join(arena.field(value, name), cell)
            if node.kind in ['MapLiteral', 'SetLiteral']:
                let unit = self.units.get(module_name)
                if unit is not ModuleExports or not self.structural(self.kind(node, module_name), unit, {}):
                    self.flow_failed := true
            return value
        if node.kind in ['IndexExpression', 'SpreadExpression']:
            let held = self.scan_value(frame, node.children.get(0), module_name)
            for index in 1..node.children.len():
                let _ = self.scan_value(frame, node.children.get(index), module_name)
            return held < 0 ? -1 : arena.field(held, '*')
        if node.kind in ['Parenthesized', 'NamedArgument']:
            return self.scan_value(frame, node.children.get(0), module_name)
        if node.kind in ['TernaryExpression', 'CoalesceExpression', 'MapEntry']:
            let value: int64 = -1
            for index in 0..node.children.len():
                let child = self.scan_value(frame, node.children.get(index), module_name)
                if index > 0 or node.kind != 'TernaryExpression':
                    value := arena.join(value, child)
            return value
        if node.kind in ['BinaryExpression', 'LogicalExpression', 'StringTemplate', 'CastExpression', 'UnaryExpression']:
            return self.scan_operator(frame, node, module_name)
        if node.kind in ['CallExpression', 'IndexedCall']:
            return self.scan_call(frame, node, module_name)
        if node.kind in ['ClassMemberAccess', 'ReceiverMember', 'SafeMemberExpression']:
            let direct = node.kind == 'ClassMemberAccess'
            let info = self.info(node, module_name)
            if (direct and info is Annotation and (info.reference_module in ['@bound-static', '@static-receiver'] or
                info.reference_module != '' and not info.reference_module.starts_with('@')) and
                node.children.len() == 1 and node.children.get(0).kind in ['CallExpression', 'IndexedCall']):
                return self.scan_call(frame, node.children.get(0), module_name, node)
            let held = direct ? self.read_name(frame, node, module_name) : self.scan_value(frame, node.children.get(0), module_name)
            return self.scan_member(frame, node.children.get(direct ? 0 : 1), held, module_name, node)
        self.flow_failed := true
        return -1
