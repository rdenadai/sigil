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
        frame.capture_floor := signature.capture_floor
        frame.asynchronous := signature.asynchronous
        frame.required_effects := signature.effects
        if (signature.c_import_name != '' or
            signature.effects.contains('Blocking') or signature.native_intrinsic != '' or
            not self.collecting_writers and signature.generics.names.len() > 0 and not signature.pure and types.len() == 0 and
            not (self.checking_override and frame.index == 0)):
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
            if parameter.children.len() > 1 and self.collecting_writers:
                # A default has its own effects, but a write to the
                # parameter may change the module value it returns.
                let initial = self.flow.create(parameter.value)
                initial.around := frame.index
                let argument = parameter.children.get(parameter.children.len() - 1)
                let value = self.scan_value(initial, argument, module_name)
                self.give(initial, value)
                initial.done := true
                if value >= 0:
                    let defaults = self.default_values.get(frame.index, {})
                    defaults.set(parameter.value, value)
                    self.default_values.set(frame.index, defaults)
            self.parameter(frame, parameter, self.resolved_type(signature.parameter_types.get(index), module_name), module_name)
        let previous_step = self.repeat()
        let saved_handlers = self.handled
        let saved_results = self.handles
        let saved_errors = self.caught
        self.handled := []
        self.handles := []
        self.caught := []
        if signature.name == 'new' and layout is ClassLayout:
            self.constructor_owners.set(frame.index, owner)
            let receiver = frame.scope.get('self', -1)
            self.fill_fields(frame, layout, receiver)
            if layout.bases.len() > 0:
                let explicit = false
                for statement in signature.body:
                    if statement.kind != 'ContractClause':
                        explicit := statement.kind == 'CallExpression' and statement.value == 'super'
                        break
                if not explicit:
                    let site = Node('CallExpression', 'super', signature.token, [])
                    let kind = self.resolved_type(layout.self_kind, module_name)
                    self.call_parents(frame, site, module_name, layout, kind, receiver, [], {})
        self.scan_statements(frame, signature.body, module_name, true)
        # Ownership ends even if the body only reads its argument. An
        # overriding method inherits the mark from the declaring class.
        let finished = signature.finish_parameter
        if layout is ClassLayout and finished == '':
            for ancestor in layout.order:
                let parent = self.classes.get(ancestor)
                if parent is ClassLayout:
                    let method = parent.methods.get(signature.name)
                    if method is ClassMethod and method.signature.finish_parameter == 'self':
                        finished := 'self'
                        break
        if finished != '':
            let site = Node('FunctionDeclaration', signature.name, signature.token, [])
            frame.facts.add(Fact { kind: 'parameter', subject: finished }, self.reason(site, module_name, 'finishes it'))
        self.handled := saved_handlers
        self.handles := saved_results
        self.caught := saved_errors
        self.flow.step := previous_step
        self.type_arguments := enclosing
        frame.done := true
        if frame.again >= 0:
            for result in frame.results(self.flow.arena):
                let _ = self.flow.arena.join(frame.again, result)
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
                else if info is Annotation and info.reference_module == '@new':
                    # Link a fresh nested object's aliases without counting
                    # its initializer as part of a pure constructor body.
                    let key = `{part.name}.{field_name}`
                    if not self.active_defaults.add(key):
                        self.flow_failed := true
                        return
                    let fields = self.flow.create(key)
                    cell := self.scan_value(fields, initializer, part.module_name)
                    fields.done := true
                    let _ = self.active_defaults.remove(key)
                if cell >= 0:
                    let _ = self.flow.arena.join(self.flow.arena.field(receiver, field_name), cell)
                else if self.can_change(field.kind) and initializer.kind not in ['NoneLiteral', 'ListLiteral', 'SetLiteral', 'MapLiteral', 'ArrayLiteral', 'MatrixLiteral']:
                    self.flow_failed := true

    fn scan_statements(self, frame: Frame, nodes: list[Node], module_name: string, always: bool) -> None:
        for statement in nodes:
            if self.flow_failed:
                return
            # Clauses have their own purity requests and run at the call
            # boundary, outside the function's parameter and result aliases.
            if statement.kind != 'ContractClause':
                let _ = self.scan_value(frame, statement, module_name, always)

    fn read_name(self, frame: Frame, node: Node, module_name: string, writing: bool = false) -> int64:
        let info = self.info(node, module_name)
        if info is Annotation:
            if (node.kind == 'Identifier' and info.binding_index < 0 and info.reference_module != ''
                and not info.reference_module.starts_with('@')):
                let source = self.units.get(info.reference_module)
                if source is ModuleExports:
                    let signature = source.proof_functions.get(info.reference_name)
                    if signature is Signature:
                        let callee = self.scan_body(signature, info.reference_module, '')
                        let key = `{callee.index}`
                        let names: list[string] = []
                        for parameter in signature.parameters:
                            names.append(parameter.value)
                        # A variable can select another callee on the next loop turn.
                        # Settle every target before treating a fresh write as local.
                        self.flow.has_closures := true
                        self.flow.functions.set(key, callee.index)
                        self.parameters.set(key, names)
                        return self.flow.arena.of_function(key)
            let global_value = self.binding(info.binding_index, module_name)
            if global_value is Binding and global_value.scope == 'module':
                let name = global_value.name
                let key = `{module_name}:{name}`
                self.flow.variables.set(key, `module variable '{name}'`)
                if writing or (node.kind == 'ClassMemberAccess' and node.children.len() == 1 and
                    node.children.get(0).kind == 'CallExpression' and mutates_collection(node.children.get(0).value)):
                    return self.flow.outside(AliasRoot { kind: 'module', owner: key })
                let problem = self.storage(global_value, node, false)
                if self.collecting_writers or problem is PurityFailure:
                    if not global_value.mutable:
                        self.constants.add(key)
                    let read = self.reason(node, module_name, `reads the module variable '{name}'`)
                    frame.facts.add(Fact { kind: 'read', subject: key }, read)
                return self.flow.outside(AliasRoot { kind: 'module', owner: key })
            # A separate check of a nested function has no enclosing
            # frame. Remember each borrowed outer binding by its symbol ID.
            if global_value is Binding and info.binding_index >= 0 and info.binding_index < frame.capture_floor:
                if not self.can_change(global_value.type_name):
                    return -1
                let key = `{info.binding_index}`
                let existing = frame.scope.get(key)
                if existing is int64:
                    return existing
                let cell = self.flow.arena.make()
                frame.captured.append(cell)
                frame.scope.set(key, cell)
                return cell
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
        if node.kind == 'SourceEnd':
            return -1
        if (node.kind == 'CustomNumericLiteral' or node.kind == 'UnaryExpression' and node.token.kind == '-' and
            node.children.get(0).kind == 'CustomNumericLiteral'):
            let unit = self.units.get(module_name)
            if unit is ModuleExports:
                let expanded = unit.numeric_expansions.get(`{node.token.line}:{node.token.column}`)
                if expanded is Node:
                    let previous = self.literal_site
                    self.literal_site := node
                    let result = self.scan_value(frame, expanded.children.get(0), module_name, always)
                    self.literal_site := previous
                    return result
            self.flow_failed := true
            return -1
        if node.kind == 'ComptimeExpression':
            # The runtime receives a fresh embedded value. Its operand has
            # separate read checks and does not run inside this flow graph.
            return self.can_change(self.kind(node, module_name)) ? arena.make() : -1
        if node.kind in ['IntegerLiteral', 'FloatLiteral', 'ComplexLiteral', 'CharLiteral', 'ByteLiteral',
                         'StringLiteral', 'BooleanLiteral', 'NoneLiteral', 'TemplateText', 'BreakStatement', 'ContinueStatement']:
            return -1
        if node.kind in ['FunctionDeclaration', 'LambdaExpression']:
            return self.scan_closure(frame, node, module_name)
        if node.kind == 'Identifier':
            return self.read_name(frame, node, module_name)
        if node.kind == 'DecoratorValue':
            # The first child is a type. Evaluating the second produces
            # the decorator applied when the local declaration is reached.
            return self.scan_value(frame, node.children.get(1), module_name, always)
        if node.kind == 'OwnedDeclaration':
            return self.scan_value(frame, node.children.get(0), module_name, always)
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
        if node.kind == 'PipeExpression' and node.children.len() == 2:
            let info = self.info(node, module_name)
            let operation = node.children.get(1)
            let source = self.scan_value(frame, node.children.get(0), module_name)
            if info is Annotation and info.reference_module == '@pipe-call' and operation.kind == 'CallExpression':
                let arguments = self.arguments(frame, operation, module_name)
                if info.reference_name in ['take', 'skip']:
                    return source
                if info.reference_name in ['transform', 'filter', 'each', 'reduce']:
                    let values = [source, ...arguments]
                    return self.scan_stage(frame, node, operation, node.children.get(0), module_name, values)
            self.flow_failed := true
            return -1
        if node.kind == 'RecordLiteral':
            return self.scan_record(frame, node, module_name)
        if node.kind == 'MatrixLiteral':
            for child in node.children:
                if child.kind != 'MatrixShape':
                    let _ = self.scan_value(frame, child, module_name)
            return arena.make(fresh=self.flow.step)
        if node.kind in ['ListLiteral', 'ArrayLiteral', 'MapLiteral', 'SetLiteral', 'TupleLiteral', 'JunctionLiteral']:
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
                if unit is not ModuleExports:
                    self.flow_failed := true
                    return -1
                let key = self.key_type(self.kind(node, module_name), unit)
                if key == '':
                    self.flow_failed := true
                else if node.children.len() > 0:
                    let key_cell = arena.field(value, '*')
                    self.look_up(frame, node, module_name, key, key_cell, key_cell)
            return value
        if node.kind in ['IndexExpression', 'SpreadExpression']:
            let source = node.children.get(0)
            let held = self.scan_value(frame, source, module_name)
            if node.kind == 'SpreadExpression':
                let kind = self.kind(source, module_name)
                let unit = self.units.get(module_name)
                if unit is ModuleExports and self.classes.get(unit.layouts.base(kind)) is ClassLayout:
                    held := self.virtual_call(frame, source, module_name, kind, 'iter', [held])
                else if held >= 0 and unit is ModuleExports and unit.layouts.base(kind) == 'Iterator':
                    self.consume(frame, source, held, module_name)
            for index in 1..node.children.len():
                let _ = self.scan_value(frame, node.children.get(index), module_name)
            return held < 0 ? -1 : arena.field(held, '*')
        if node.kind in ['Parenthesized', 'NamedArgument', 'AwaitExpression', 'VerifiedRefinement']:
            return self.scan_value(frame, node.children.get(0), module_name)
        if node.kind in ['TernaryExpression', 'CoalesceExpression', 'MapEntry']:
            let value: int64 = -1
            for index in 0..node.children.len():
                let child = self.scan_value(frame, node.children.get(index), module_name)
                if index > 0 or node.kind != 'TernaryExpression':
                    value := arena.join(value, child)
            return value
        if node.kind == 'ChainedComparisonExpression':
            let operators = node.children.get(0).children
            let operands = node.children.get(1).children
            let cells: list[int64] = []
            let kinds: list[string] = []
            for operand in operands:
                cells.append(self.scan_value(frame, operand, module_name))
                kinds.append(self.kind(operand, module_name))
            for index in 0..operators.len():
                self.compare_operands(frame, node, module_name, operators.get(index).token.kind,
                                      kinds.get(index), kinds.get(index + 1), cells.get(index), cells.get(index + 1))
            return -1
        if node.kind in ['BinaryExpression', 'LogicalExpression', 'StringTemplate', 'CastExpression', 'UnaryExpression']:
            return self.scan_operator(frame, node, module_name)
        if node.kind == 'AssertMatchesCall':
            let operand = node.children.get(0)
            let value = self.scan_value(frame, operand, module_name)
            let _ = self.operate(frame, operand, module_name, self.kind(operand, module_name), 'to_string', [value])
            return -1
        if node.kind in ['CallExpression', 'IndexedCall']:
            return self.scan_call(frame, node, module_name)
        let operation = self.info(node, module_name)
        if operation is Annotation and operation.reference_module in ['@static-field', '@static-chain']:
            let cell = self.static_storage(frame, operation, node, module_name, false)
            if operation.reference_module == '@static-field':
                return self.can_change(operation.inferred) ? cell : -1
            let storage = node.children.get(0)
            if storage.children.len() != 1:
                self.flow_failed := true
                return -1
            return self.scan_member(frame, storage.children.get(0), cell, module_name, node)
        if operation is Annotation and operation.reference_module == '@primitive-static':
            let member = node.children.get(0)
            let _ = self.arguments(frame, member, module_name)
            return -1
        if operation is Annotation and operation.reference_module == '@aggregate-default':
            return self.scan_default(frame, node, module_name, self.resolved_type(operation.inferred, module_name))
        if node.kind in ['ClassMemberAccess', 'ReceiverMember', 'SafeMemberExpression']:
            let direct = node.kind == 'ClassMemberAccess'
            let info = self.info(node, module_name)
            if (direct and info is Annotation and (info.reference_module in ['@bound-static', '@static-receiver'] or
                info.reference_module != '' and not info.reference_module.starts_with('@')) and
                node.children.len() == 1 and node.children.get(0).kind in ['CallExpression', 'IndexedCall']):
                return self.scan_call(frame, node.children.get(0), module_name, node)
            let held = direct and node.value == 'super' ? frame.scope.get('self', -1) :
                       (direct ? self.read_name(frame, node, module_name) : self.scan_value(frame, node.children.get(0), module_name))
            let result = self.scan_member(frame, node.children.get(direct ? 0 : 1), held, module_name, node)
            return info is Annotation and not self.can_change(info.inferred) ? -1 : result
        self.flow_failed := true
        return -1

    fn scan_record(self, frame: Frame, node: Node, module_name: string) -> int64:
        let unit = self.units.get(module_name)
        let info = self.info(node, module_name)
        if unit is not ModuleExports or info is not Annotation:
            self.flow_failed := true
            return -1
        let kind = self.resolved_type(info.inferred, module_name)
        let enumeration = unit.layouts.enum_type(kind)
        if enumeration is EnumLayout:
            kind := enumeration.records.get(info.variant, '')
        let layout = unit.layouts.get(kind)
        if layout is not RecordLayout:
            self.flow_failed := true
            return -1
        let arena = self.flow.arena
        let result = arena.make(fresh=self.flow.step)
        let supplied: set[string] = {}
        let spread = false
        for child in node.children:
            if child.kind == 'SpreadExpression':
                spread := true
                let _ = arena.join(result, self.scan_value(frame, child.children.get(0), module_name))
            else if child.kind == 'NamedArgument':
                supplied.add(child.value)
                let value = self.scan_value(frame, child.children.get(0), module_name)
                let _ = arena.join(arena.field(result, child.value), value)
            else:
                self.flow_failed := true
        if not spread:
            self.declared_defaults(frame, node, module_name, kind, layout, result, supplied)
        return result
