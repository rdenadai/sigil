    # A constructor may suspend between field writes. The allocation and
    # field defaults belong to its entry, not to the resumed continuation.
    # As with an instance method, snapshots share the original receiver.
    fn handle_constructor_suspension(self, node: Node, clause: Node, output: string,
                                     placeholders: list[string], projection: Option[Node] = None) -> Result[Operand, CodegenError]:
        let kind = projection is Node ? self.node_kind(node.children.get(0)) : output
        let layout = self.layouts.object_layout(kind)
        if layout is not LoweredClass or layout.source.module_name != self.scope:
            return Err(unsupported(clause))
        let constructor = layout.source.methods.get('new')
        if constructor is not ClassMethod or not constructor.available:
            return Err(unsupported(clause))
        let signature = constructor.signature
        let subject = node.children.get(0)
        let supplied: int64 = 0
        for index in 0..subject.children.len():
            let argument = subject.children.get(index)
            if argument.kind == 'TypeArguments' or (subject.kind == 'IndexedCall' and index == subject.children.len() - 1):
                continue
            if not self.suspension_input_call(argument):
                return Err(unsupported(argument))
            supplied += 1
        if supplied != signature.parameters.len():
            return Err(unsupported(subject))
        let target = clause.children.get(clause.children.len() - 2)
        let operation = self.effect_key(target)
        let prefix: list[Node] = []
        let remainder: list[Node] = []
        let request: Option[Node] = None
        let commands = try self.constructor_commands(layout, constructor, placeholders)
        if node.children.len() > 2:
            commands := self.inline_literal_answers(node, clause, commands)
        let returned = Node('Identifier', 'self', signature.token, [])
        if projection is Node:
            returned := Node(projection.kind, 'self', projection.token, projection.children)
        let result = Node('ReturnStatement', 'RETURN', signature.token, [returned])
        let saved: list[Node] = []
        let kinds = [kind, ...signature.parameter_types]
        for command in commands:
            let statement = command
            if statement.kind == 'ConditionalStatement' and statement.children.len() == 1 and request is None:
                let branch = statement.children.get(0)
                if branch.kind != 'IfStatement' or branch.children.len() != 2:
                    return Err(unsupported(statement))
                let test = branch.children.get(0)
                let block = branch.children.get(1)
                if (test.kind != 'PerformExpression' or block.children.len() != 1 or
                    block.children.get(0).kind != 'ReturnStatement' or block.children.get(0).children.len() != 0):
                    return Err(unsupported(statement))
                request := test
                let exit = Node(block.kind, block.value, block.token, [result])
                let checked = Node(branch.kind, branch.value, branch.token, [test, exit])
                remainder.append(Node(statement.kind, statement.value, statement.token, [checked]))
                continue
            let declaration = statement.kind in ['VariableDeclaration', 'ConstantDeclaration']
            let value = statement
            if statement.kind == 'AssignmentExpression' and statement.children.len() == 2:
                let field = statement.children.get(0)
                if field.kind != 'ClassMemberAccess' or field.value != 'self' or field.children.len() != 1:
                    return Err(unsupported(field))
                value := statement.children.get(1)
            else if declaration and statement.children.len() > 0:
                value := statement.children.get(statement.children.len() - 1)
            else if statement.kind != 'CallExpression' or statement.value != 'print':
                return Err(unsupported(statement))
            if request is None and self.count_effect_requests([value], operation) != 0:
                if value.kind == 'PerformExpression':
                    request := value
                else:
                    let stage = self.capture_expression_prefix(statement, value, saved, kinds)
                    if stage is not EffectAppendStage:
                        return Err(unsupported(statement))
                    request := stage.request
                    statement := stage.statement
            else if not self.constructor_input(value):
                return Err(unsupported(value))
            if request is None:
                prefix.append(statement)
                if declaration:
                    saved.append(statement)
                    kinds.append(self.node_kind(statement))
            else:
                remainder.append(statement)
        if request is not Node or self.count_effect_requests(commands, operation) != 1:
            return Err(unsupported(clause))
        let receiver = Node('Parameter', 'self', signature.token, [])
        let id = key(returned.kind, returned.token, returned.value)
        if self.kinds.get(id) is not None:
            return Err(unsupported(subject))
        self.kinds.set(id, Annotation { kind: returned.kind, value: returned.value, token: returned.token, inferred: output })
        placeholders.append(id)
        remainder.append(result)
        let entry = Signature('@new', signature.token, [receiver, ...signature.parameters],
                              [kind, ...signature.parameter_types], output, signature.body, signature.generics)
        entry.module_name := self.scope
        entry.effects := signature.effects
        let provider = self.suspension_emitter(None)
        provider.substitutions := layout.bindings
        let contract = try self.effect_operation(target)
        let frame = EffectSuspension(entry, contract, request, [], prefix, saved, 0, remainder, kinds, None)
        return self.emit_suspension(node, clause, output, frame, provider=provider)

    fn constructor_input(self, node: Node) -> bool:
        if self.suspension_input_call(node) or self.suspension_prefix_expression(node):
            return true
        if node.kind == 'ClassMemberAccess' and node.value == 'self' and node.children.len() == 1:
            let field = node.children.get(0)
            return field.kind == 'ClassMemberAccess' and field.children.len() == 0
        if node.kind == 'StringTemplate':
            for part in node.children:
                if not self.constructor_input(part):
                    return false
            return true
        if node.kind == 'BinaryExpression':
            return self.constructor_input(node.children.get(0)) and self.constructor_input(node.children.get(1))
        if node.kind == 'CallExpression' and node.value == 'print' and node.children.len() == 1:
            return self.signatures.get(qualified(self.scope, 'print')) is None and self.constructor_input(node.children.get(0))
        return false

    # A zero-argument wrapper may immediately project a field from the
    # newly allocated receiver. The constructor owns the frame while the
    # wrapper determines the result observed on each return path.
    fn projects_constructor(self, entry: Signature) -> bool:
        if (entry.parameters.len() != 0 or entry.body.len() != 2 or entry.measure_group != '' or
            entry.generics.names.len() != 0 or entry.asynchronous or entry.module_name != self.scope):
            return false
        let binding = entry.body.get(0)
        let returned = entry.body.get(1)
        if (binding.kind != 'VariableDeclaration' or binding.children.len() != 1 or
            returned.kind != 'ReturnStatement' or returned.children.len() != 1):
            return false
        let call = binding.children.get(0)
        let read = returned.children.get(0)
        if (call.kind != 'CallExpression' or read.kind != 'ClassMemberAccess' or read.value != binding.value or
            read.children.len() != 1 or read.children.get(0).kind != 'ClassMemberAccess' or
            read.children.get(0).children.len() != 0 or self.node_kind(read) != entry.return_type):
            return false
        let info = self.kinds.get(key(call.kind, call.token, call.value))
        let owner = self.layouts.object_layout(self.node_kind(call))
        if info is not Annotation or info.reference_module != '@new' or owner is not LoweredClass:
            return false
        let constructor = owner.source.methods.get('new')
        return constructor is ClassMethod and user_effects(constructor.signature)
