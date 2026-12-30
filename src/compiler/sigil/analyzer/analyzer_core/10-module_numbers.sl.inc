    fn declare_members_in_order(self, nodes: list[Node]) -> None:
        if self.class_order.len() == 0:
            return
        # Members can name a preceding constant in an array length, even if
        # a function above the class constructs it. Keep the signature pass
        # independent so a later constant cannot leak into an earlier function.
        let imported = self.module_numbers
        self.module_numbers := {}
        for name, number in imported:
            self.module_numbers.set(name, number)
        self.signature_phase := true
        let index: int64 = 0
        for node in nodes:
            if node.kind == 'ConstantDeclaration' and node.children.len() > 0:
                self.remember_module_number(node.value, node.children.get(node.children.len() - 1))
            else if node.kind == 'DestructuringDeclaration' and node.value == 'const':
                self.remember_module_tuple(node.children.get(1), node.children.get(0))
            else if node.kind == 'ClassDeclaration':
                if index < self.class_order.len() and self.class_order.get(index).node is node:
                    self.declare_class_members(self.class_order.get(index))
                    index += 1
        self.signature_phase := false
        self.module_numbers := imported

    # During registration only initializers preceding the signature have run.
    # Function bodies use their own snapshot of visible bindings instead.
    fn remember_module_number(self, name: string, value: Option[Node]) -> None:
        if name == '_':
            return
        self.module_number_names.add(name)
        if self.deferred_comptime and value is Node and self.pending_integer(value):
            self.pending_module_values.add(name)
        if value is Node:
            let number = self.integer_constant(value)
            if number is int64:
                self.module_numbers.set(name, number)
                return
        let _ = self.module_numbers.remove(name)

    fn remember_module_tuple(self, pattern: Node, value: Option[Node]) -> None:
        if pattern.kind in ['IdentifierPattern', 'ShorthandPattern']:
            self.remember_module_number(pattern.value, value)
        else if pattern.kind == 'TuplePattern':
            for index in 0..pattern.children.len():
                let item = (value is Node and value.kind == 'TupleLiteral' and index < value.children.len() ?
                            value.children.get(index) : None)
                self.remember_module_tuple(pattern.children.get(index), item)

    fn invalidate_module_number(self, name: string) -> None:
        let _ = self.module_numbers.remove(name)
        let imported = self.imported_values.get(name)
        if imported is Binding:
            for alias, binding in self.imported_values:
                if binding.module_name == imported.module_name and binding.name == imported.name:
                    let _ = self.module_numbers.remove(alias)

    fn collect_initializer_writes(self, node: Node, written: set[string], locals: set[string],
                                   callable_body: bool = false, target_pattern: bool = false) -> bool:
        if node.kind == 'LambdaExpression' and not callable_body:
            return false
        if target_pattern and node.kind in ['IdentifierPattern', 'ShorthandPattern', 'RestPattern']:
            written.add(node.value)
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration', 'Parameter']:
            locals.add(node.value)
        if (node.kind == 'AssignmentExpression' or node.token.kind in ['++', '--']) and node.children.len() != 0:
            let target = node.children.get(0)
            if target.kind == 'Identifier':
                written.add(target.value)
        let calls = node.kind in ['CallExpression', 'ClassMemberAccess', 'SafeMemberExpression', 'PipeExpression']
        for index in 0..node.children.len():
            let pattern = target_pattern or node.kind == 'DestructuringAssignment' and index == 1
            if self.collect_initializer_writes(node.children.get(index), written, locals, callable_body, pattern):
                calls := true
        return calls

    fn collect_callable_writes(self, nodes: list[Node], invoked: set[string]) -> None:
        for node in nodes:
            if node.kind in ['FunctionDeclaration', 'ClassMethod', 'LambdaExpression']:
                let written: set[string] = {}
                let locals: set[string] = {}
                let _ = self.collect_initializer_writes(node, written, locals, callable_body=true)
                for name in written:
                    if not locals.contains(name):
                        invoked.add(name)
            self.collect_callable_writes(node.children, invoked)

    fn track_module_numbers(self, node: Node, nodes: list[Node], invoked: set[string], scanned: bool) -> bool:
        if node.kind in ['ExternDeclaration', 'ClassDeclaration', 'RecordDeclaration', 'EnumDeclaration', 'ProtocolDeclaration', 'EffectDeclaration']:
            return scanned
        let written: set[string] = {}
        let calls = self.collect_initializer_writes(node, written, {})
        # Only scan function bodies if an initializer may indirectly overwrite a known value.
        let checked = scanned
        if calls and self.module_numbers.len() != 0:
            if not checked:
                self.collect_callable_writes(nodes, invoked)
                checked := true
            for name in invoked:
                self.invalidate_module_number(name)
        for name in written:
            self.invalidate_module_number(name)
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration'] and node.children.len() > 0:
            let value = node.children.get(node.children.len() - 1)
            self.remember_module_number(node.value, value)
            if node.kind == 'ConstantDeclaration' and node.value != '_':
                if value.kind == 'ComptimeExpression':
                    let known = self.signature_constant(value)
                    if known is ConstantValue:
                        self.signature_constants.set(node.value, known)
                        if integer_type(known.kind):
                            self.module_numbers.set(node.value, known.number)
                else if value.kind == 'IntegerLiteral':
                    let number = integer_literal(value.value)
                    if number is int64:
                        self.signature_constants.set(node.value, ConstantValue(fits_int32(number) ? 'int32' : 'int64', number))
                if value.kind == 'StringLiteral':
                    self.contract_argument(self.contract_constants, node.value, 'string', value)
                else if value.kind == 'IntegerLiteral':
                    self.contract_argument(self.contract_constants, node.value, 'int64', value)
        else if node.kind == 'DestructuringDeclaration':
            self.remember_module_tuple(node.children.get(1), node.children.get(0))
            if node.value == 'const' and node.children.get(0).kind == 'ComptimeExpression':
                if self.deferred_comptime:
                    self.pending_pattern(node.children.get(1), node.children.get(0), self.pending_module_values)
                let known = self.signature_constant(node.children.get(0))
                if known is ConstantValue:
                    self.comptime_pattern_integers(node.children.get(1), known, self.module_numbers)
        return checked

    fn has_array_length(self, node: Node) -> bool:
        if node.kind == 'ArrayLength':
            return true
        for child in node.children:
            if self.has_array_length(child):
                return true
        return false

    # A field dimension can depend on a preceding comptime call. Keep its
    # nominal declaration early, then resolve fields in the signature pass.
    fn record_needs_lengths(self, node: Node) -> bool:
        if node.kind != 'RecordDeclaration':
            return false
        for field in node.children:
            if field.kind == 'RecordField' and field.children.len() > 0 and self.has_array_length(field.children.get(0)):
                return true
        return false

    fn signature_needs_lengths(self, item: Node) -> bool:
        if item.kind not in ['MainDeclaration', 'FunctionDeclaration', 'ExternWrapper']:
            return false
        let node = item.kind == 'ExternWrapper' ? item.children.get(item.children.len() - 1) : item
        return (node.children.len() >= 2 and node.children.get(0).kind == 'Parameters' and
                (self.has_array_length(node.children.get(0)) or self.has_array_length(node.children.get(1))))

    fn register_with_lengths(self, node: Node, final_numbers: map[string, int64]) -> None:
        # A signature's source-order snapshot wins over the completed module.
        # The fallback must not affect later initializers or type aliases.
        let previous = self.module_numbers
        if final_numbers.len() != 0 and self.signature_needs_lengths(node):
            self.module_numbers := {}
            for name, number in final_numbers:
                self.module_numbers.set(name, number)
            for name, number in previous:
                self.module_numbers.set(name, number)
        if node.kind == 'ExternWrapper':
            self.register_extern(node)
        else:
            self.register(node)
        self.module_numbers := previous

    fn resolve_declaration_lengths(self, nodes: list[Node]) -> map[string, int64]:
        # Layouts expand aliases in order. Function signatures additionally
        # see final module constants, as in the predeclaration pass.
        let last: int64 = -1
        for index in 0..nodes.len():
            let item = nodes.get(index)
            if self.signature_needs_lengths(item):
                last := nodes.len() - 1
                break
            if item.kind == 'TypeAliasDeclaration' and self.has_array_length(item):
                last := index
        if last < 0:
            return {}
        let imported = self.module_numbers
        let names = self.module_number_names
        let pending = self.pending_module_values
        let constants = self.signature_constants
        let contracts = self.contract_constants
        self.module_numbers := {}
        for name, number in imported:
            self.module_numbers.set(name, number)
        self.module_number_names := self.copy_fields(names)
        self.pending_module_values := self.copy_fields(pending)
        self.signature_constants := {}
        for name, value in constants:
            self.signature_constants.set(name, value)
        self.contract_constants := {}
        self.signature_phase := true
        let invoked: set[string] = {}
        let scanned = false
        for index in 0..(last + 1):
            let item = nodes.get(index)
            if item.kind == 'TypeAliasDeclaration':
                let target = self.resolve_array_lengths(item.children.get(0))
                if target is not item.children.get(0):
                    self.records.declare_alias(Node(item.kind, item.value, item.token, [target]))
            else if item.kind not in ['FunctionDeclaration', 'MainDeclaration', 'ExternWrapper']:
                scanned := self.track_module_numbers(item, nodes, invoked, scanned)
        let final_numbers = self.module_numbers
        self.signature_phase := false
        self.module_numbers := imported
        self.module_number_names := names
        self.pending_module_values := pending
        self.signature_constants := constants
        self.contract_constants := contracts
        return final_numbers
