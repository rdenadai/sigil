    fn publish_readonly_lists(self, nodes: list[Node]) -> None:
        if not self.capture_types and not self.capture_purity:
            return
        let lengths: set[string] = {}
        let private_lists: set[string] = {}
        for node in nodes:
            if node.kind != 'ConstantDeclaration' or node.children.len() == 0 or self.exports.values.get(node.value) is not None:
                continue
            let index = self.module_names.get(node.value, -1)
            if index < 0:
                continue
            let kind = self.bindings.get(index).type_name
            if self.records.base(kind) != 'list':
                continue
            let initializer = node.children.get(node.children.len() - 1)
            if initializer.kind != 'ListLiteral':
                continue
            lengths.add(node.value)
            let all_literals = text_scalar(self.records.arguments(kind).get(0))
            for item in initializer.children:
                if item.kind not in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'ByteLiteral', 'CharLiteral', 'StringLiteral']:
                    all_literals := false
            if all_literals:
                private_lists.add(node.value)
        for value in self.exports.values.values():
            let _ = private_lists.remove(value.name)
            let _ = lengths.remove(value.name)
        for node in nodes:
            self.forget_escaped_lists(node, private_lists, lengths)
        for node in self.generated_functions:
            self.forget_escaped_lists(node, private_lists, lengths)
        self.exports.private_readonly_lists := private_lists
        self.exports.stable_list_lengths := lengths

    # A list can contain mutable objects while its length is still stable.
    # Prove only direct reads through ordinary list parameters, never calls
    # through aliases, foreign functions, or dynamically selected methods.
    fn reads_only_items(self, node: Node, name: string) -> bool:
        if node.value == name:
            if node.kind == 'Identifier':
                return false
            if node.kind == 'ClassMemberAccess' and (node.children.len() != 1 or
                node.children.get(0).kind != 'CallExpression' or node.children.get(0).value not in ['len', 'get']):
                return false
        for index in 0..node.children.len():
            let child = node.children.get(index)
            if node.kind == 'ForStatement' and index == 1 and child.kind == 'Identifier':
                continue
            if not self.reads_only_items(child, name):
                return false
        return true

    fn observes_list(self, call: Node) -> bool:
        if call.kind != 'CallExpression' or call.children.len() != 1:
            return false
        let resolved = false
        for info in self.annotations:
            if info.kind == call.kind and info.token == call.token and info.value == call.value:
                if (info.binding_index >= 0 or info.reference_module != '' and
                    (info.reference_module != self.module_name or info.reference_name != call.value)):
                    return false
                resolved := true
        if not resolved:
            return false
        let index = self.functions.get(call.value, -1)
        if index < 0:
            return call.value == 'print'
        let signature = self.signatures.get(index)
        if (signature.parameters.len() != 1 or signature.body.len() == 0 or
            self.records.base(signature.parameter_types.get(0)) != 'list'):
            return false
        for statement in signature.body:
            if not self.reads_only_items(statement, signature.parameters.get(0).value):
                return false
        return true

    fn forget_escaped_lists(self, node: Node, private_lists: set[string], lengths: set[string]) -> None:
        if private_lists.len() == 0 and lengths.len() == 0:
            return
        if private_lists.contains(node.value) or lengths.contains(node.value):
            if (node.kind == 'Identifier' or node.kind == 'ClassMemberAccess' and
                (node.children.len() != 1 or node.children.get(0).kind != 'CallExpression' or
                 node.children.get(0).value not in ['len', 'contains', 'get'])):
                let _ = private_lists.remove(node.value)
                let _ = lengths.remove(node.value)
        for child in node.children:
            if child.kind == 'Identifier' and lengths.contains(child.value) and self.observes_list(node):
                let _ = private_lists.remove(child.value)
                continue
            self.forget_escaped_lists(child, private_lists, lengths)
