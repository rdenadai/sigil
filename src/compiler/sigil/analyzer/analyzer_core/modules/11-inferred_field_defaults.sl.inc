    # A field with no type takes the type of its default. A default that is no literal can use functions, constants
    # and other records, so its record or enum is defined after the signatures of the functions.
    fn has_inferred_default(self, node: Node) -> bool:
        for member in node.children:
            if member.kind == 'RecordField' and member.children.len() == 1:
                let first = member.children.get(0)
                if first.kind != 'TypeAnnotation' and not self.literal_field_default(first):
                    return true
        return false

    fn record_needs_inference(self, node: Node) -> bool:
        if node.kind == 'RecordDeclaration':
            return self.has_inferred_default(node)
        if node.kind != 'EnumDeclaration':
            return false
        for index in 1..node.children.len():
            if self.has_inferred_default(node.children.get(index)):
                return true
        return false

    # Such a record is also defined late when the length of a field needs compile time evaluation.
    fn record_is_delayed(self, node: Node) -> bool:
        return self.record_needs_lengths(node) or self.record_needs_inference(node)

    fn define_inferred_records(self, nodes: list[Node]) -> None:
        let pending: map[string, int64] = {}
        for index in 0..nodes.len():
            if self.record_needs_inference(nodes.get(index)):
                pending.set(nodes.get(index).value, index)
        let active: set[string] = {}
        for node in nodes:
            if pending.get(node.value) is not None:
                self.define_inferred_record(node.value, nodes, pending, active)

    # The records that a default builds come first, as the reference orders them.
    fn define_inferred_record(self, name: string, nodes: list[Node], pending: map[string, int64],
                              active: set[string]) -> None:
        let index = pending.get(name, -1)
        if index < 0:
            return
        let node = nodes.get(index)
        if not active.add(name):
            self.error(node.token, 'E0379', `Recursive record field involving '{name}'`)
            return
        let used: list[string] = []
        if node.kind == 'EnumDeclaration':
            for position in 1..node.children.len():
                self.field_default_names(node.children.get(position), name, used)
        else:
            self.field_default_names(node, name, used)
        for other in used:
            self.define_inferred_record(other, nodes, pending, active)
        if pending.get(name) is None:
            return
        let declared = self.bind_earlier_values(nodes, index, used)
        if node.kind == 'EnumDeclaration':
            self.define_enum(node)
        else:
            let layout = self.records.get(name)
            if layout is RecordLayout:
                self.define_record(node, layout)
        for value in declared:
            let _ = self.module_names.remove(value)
        let _ = pending.remove(name)

    fn field_default_names(self, node: Node, owner: string, found: list[string]) -> None:
        for member in node.children:
            if member.kind == 'RecordField' and member.children.len() != 0:
                let value = member.children.get(member.children.len() - 1)
                if value.kind != 'TypeAnnotation':
                    self.default_names(value, owner, found)

    # The names that a default uses. Only a literal of its own record makes a record need itself: `Color.Red` of the
    # same enum does not.
    fn default_names(self, node: Node, owner: string, found: list[string]) -> None:
        if node.kind in ['Identifier', 'RecordLiteral', 'ClassMemberAccess', 'CallExpression']:
            let name = node.value.split('.').get(0)
            if name != owner or node.kind == 'RecordLiteral':
                found.append(name)
        for child in node.children:
            self.default_names(child, owner, found)

    # A default sees the module values that are declared above its record. Bind them to type it, and return their
    # names: the walk of the module declares them again, and reports their errors.
    fn bind_earlier_values(self, nodes: list[Node], index: int64, used: list[string]) -> list[string]:
        let needed = false
        for name in used:
            if self.module_number_names.contains(name):
                needed := true
        let declared: list[string] = []
        if not needed:
            return declared
        let before: set[string] = {}
        for name in self.module_names.keys():
            before.add(name)
        let errors = self.errors.len()
        for position in 0..index:
            let earlier = nodes.get(position)
            if earlier.kind in ['VariableDeclaration', 'ConstantDeclaration', 'DestructuringDeclaration']:
                let _ = self.statement(earlier)
        loop self.errors.len() > errors:
            let _ = self.errors.pop()
        for name in self.module_names.keys():
            if not before.contains(name):
                declared.append(name)
        return declared

    # The declared return of the initializer of an inferred field is the type that its default has.
    fn type_inferred_initializers(self) -> None:
        for name, kind in self.inferred_initializers:
            let index = self.functions.get(name, -1)
            if index >= 0:
                self.signatures.get(index).return_type := kind

    # A default also needs itself when the functions that it calls build its record without the field, whatever
    # happens in them. A build in a branch can end, so only what always runs makes an edge.
    fn link_defaults_through_calls(self, nodes: list[Node]) -> None:
        let routines: map[string, Node] = {}
        for node in nodes:
            if node.kind != 'FunctionDeclaration':
                continue
            let index = self.functions.get(node.value, -1)
            if index < 0:
                continue
            let signature = self.signatures.get(index)
            # A call of an async function or of a generator does not run its body.
            if not signature.asynchronous and signature.generator_element == '':
                routines.set(node.value, node)
        for layout in self.records.ordered:
            for name, initializer in layout.defaults:
                let built: list[string] = []
                let called: set[string] = {}
                self.evaluated_defaults(initializer, routines, called, built)
                if built.len() == 0:
                    continue
                let source = self.record_initializer_name(layout, name)
                let dependencies = self.initializer_dependencies.get(source, [])
                for target in built:
                    dependencies.append(target)
                self.initializer_dependencies.set(source, dependencies)

    # Add to `built` the defaults that evaluating `node` always evaluates.
    fn evaluated_defaults(self, node: Node, routines: map[string, Node], called: set[string],
                          built: list[string]) -> None:
        if node.kind in ['LambdaExpression', 'FunctionDeclaration', 'HandleExpression']:
            return
        if node.kind == 'ConditionalStatement':
            self.evaluated_defaults(node.children.get(0).children.get(0), routines, called, built)
        else if node.kind in ['TernaryExpression', 'MatchExpression', 'MatchStatement', 'LogicalExpression',
                              'CoalesceExpression', 'LoopStatement']:
            self.evaluated_defaults(node.children.get(0), routines, called, built)
        else if node.kind == 'ForStatement':
            self.evaluated_defaults(node.children.get(1), routines, called, built)
        else if node.kind == 'TryStatement':
            self.evaluated_defaults(node.children.get(0), routines, called, built)
        else if node.kind in ['Block', 'UnsafeBlock']:
            for statement in node.children:
                self.evaluated_defaults(statement, routines, called, built)
                if self.may_leave(statement):
                    break
        else:
            for child in node.children:
                self.evaluated_defaults(child, routines, called, built)
            if node.kind == 'RecordLiteral':
                self.omitted_defaults(node, built)
            else if node.kind == 'CallExpression':
                let routine = routines.get(node.value)
                if routine is Node and called.add(node.value):
                    for part in routine.children:
                        if part.kind == 'Block':
                            self.evaluated_defaults(part, routines, called, built)

    fn may_leave(self, node: Node) -> bool:
        if node.kind in ['LambdaExpression', 'FunctionDeclaration']:
            return false
        if node.kind in ['ReturnStatement', 'BreakStatement', 'ContinueStatement', 'TryExpression', 'PerformExpression']:
            return true
        for child in node.children:
            if self.may_leave(child):
                return true
        return false

    fn omitted_defaults(self, value: Node, built: list[string]) -> None:
        let layout = self.records.get(value.value)
        if layout is not RecordLayout:
            return
        let supplied: set[string] = {}
        for child in value.children:
            if child.kind == 'SpreadExpression':
                return
            supplied.add(child.value)
        for field in layout.fields:
            if field.has_default and not supplied.contains(field.name):
                built.append(self.record_initializer_name(layout, field.name))
