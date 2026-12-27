    fn publish_readonly_lists(self, nodes: list[Node]) -> None:
        if not self.capture_types and not self.capture_purity:
            return
        let private_lists: set[string] = {}
        for node in nodes:
            if node.kind != 'ConstantDeclaration' or node.children.len() == 0 or self.exports.values.get(node.value) is not None:
                continue
            let index = self.module_names.get(node.value, -1)
            if index < 0:
                continue
            let kind = self.bindings.get(index).type_name
            if self.records.base(kind) != 'list' or not text_scalar(self.records.arguments(kind).get(0)):
                continue
            let initializer = node.children.get(node.children.len() - 1)
            if initializer.kind != 'ListLiteral':
                continue
            let all_literals = true
            for item in initializer.children:
                if item.kind not in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'ByteLiteral', 'CharLiteral', 'StringLiteral']:
                    all_literals := false
            if all_literals:
                private_lists.add(node.value)
        for value in self.exports.values.values():
            let _ = private_lists.remove(value.name)
        for node in nodes:
            self.forget_escaped_lists(node, private_lists)
        for node in self.generated_functions:
            self.forget_escaped_lists(node, private_lists)
        self.exports.private_readonly_lists := private_lists

    fn forget_escaped_lists(self, node: Node, private_lists: set[string]) -> None:
        if private_lists.len() == 0:
            return
        if private_lists.contains(node.value):
            if node.kind == 'Identifier':
                let _ = private_lists.remove(node.value)
            else if node.kind == 'ClassMemberAccess':
                if (node.children.len() != 1 or node.children.get(0).kind != 'CallExpression' or
                    node.children.get(0).value not in ['len', 'contains', 'get']):
                    let _ = private_lists.remove(node.value)
        for child in node.children:
            self.forget_escaped_lists(child, private_lists)
