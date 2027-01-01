    fn suspended_operand_bindings(self, value: Node, operation: string, pending: list[Node],
                                  placeholders: list[string]) -> Option[Node]:
        if value.children.len() < 2 or self.count_effect_requests([value], operation) < 2:
            return None
        if value.kind == 'CallExpression':
            let callee = self.signatures.get(qualified(self.scope, value.value))
            if (callee is not Signature or user_effects(callee) or callee.asynchronous or callee.generics.names.len() != 0 or
                callee.parameters.len() != value.children.len()):
                return None
        let parts: list[Node] = []
        for child in value.children:
            if value.kind == 'StringTemplate':
                if child.kind == 'TemplateText':
                    parts.append(child)
                    continue
                # Deferring conversion of a mutable object would change
                # what the template observes after the next operation.
                if child.kind != 'PerformExpression' or self.node_kind(child) != 'string':
                    return None
            let kind = self.node_kind(child)
            if (child.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments'] or not self.suspension_type(kind) or
                self.count_effect_requests([child], operation) != 1):
                return None
            parts.append(self.stage_binding(child, kind, pending, placeholders))
        return Node(value.kind, value.value, value.token, parts)

    # Expanding declarations only inside the same module preserves the
    # identities of the operations referenced by nested field defaults.
    fn explicit_record_defaults(self, node: Node, active: set[string]) -> Node:
        if node.kind != 'RecordLiteral':
            return node
        let kind = self.node_kind(node)
        let declaration = self.kinds.get(key(node.kind, node.token, node.value))
        let enumeration = self.layouts.enum_layout(kind)
        if declaration is Annotation and declaration.variant != '' and enumeration is EnumLayout:
            kind := enumeration.records.get(declaration.variant, '')
        let layout = self.layouts.record_layout(kind)
        if layout is not LoweredRecord or layout.scope != self.scope or active.contains(kind):
            return node
        let nested = active.clone()
        nested.add(kind)
        let fields: list[Node] = []
        let supplied: set[string] = {}
        for field in node.children:
            if field.kind == 'TypeArguments':
                continue
            if field.kind != 'NamedArgument' or field.children.len() != 1:
                return node
            let value = self.explicit_record_defaults(field.children.get(0), nested)
            fields.append(Node(field.kind, field.value, field.token, [value]))
            supplied.add(field.value)
        for field in layout.fields:
            if supplied.contains(field.name):
                continue
            let initial = layout.defaults.get(field.name)
            if initial is not Node:
                return node
            let value = self.explicit_record_defaults(initial, nested)
            if value.kind not in ['RecordLiteral', 'PerformExpression'] and not self.stage_literal(value, {}):
                return node
            fields.append(Node('NamedArgument', field.name, initial.token, [value]))
        return Node(node.kind, node.value, node.token, fields)

    fn stable_field_input(self, expression: Node) -> bool:
        if expression.kind == 'ClassMemberAccess':
            return (expression.children.len() == 1 and expression.children.get(0).kind == 'ClassMemberAccess' and
                    expression.children.get(0).children.len() == 0)
        if expression.kind == 'BinaryExpression':
            return self.stable_field_input(expression.children.get(0)) and self.stable_field_input(expression.children.get(1))
        return expression.kind == 'Identifier' or self.stage_literal(expression, {})

    # A module function has no evaluated receiver. Its arguments are eager,
    # unlike a safe call, and specializations keep the original call token.
    fn direct_module_operand(self, node: Node) -> bool:
        if node.kind != 'ClassMemberAccess' or node.children.len() != 1:
            return false
        let call = node.children.get(0)
        if call.kind != 'CallExpression':
            return false
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is not Annotation or info.reference_module == '' or info.reference_module.starts_with('@'):
            return false
        let target = self.signatures.get(qualified(info.reference_module, info.reference_name))
        return (target is Signature and target.name == call.value and not target.asynchronous and not user_effects(target) and
                target.parameters.len() == call.children.len())

    fn stage_module_operands(self, node: Node, operation: string, pending: list[Node],
                             placeholders: list[string]) -> Option[Node]:
        let aggregate = node.kind in ['ListLiteral', 'ArrayLiteral', 'TupleLiteral']
        if not aggregate and not self.direct_module_operand(node):
            return None
        let call = aggregate ? node : node.children.get(0)
        let parts: list[Node] = []
        let remaining = self.count_effect_requests(call.children, operation)
        for child in call.children:
            # The suffix belongs to the continuation, even when it contains
            # calls that cannot be evaluated while assembling the frame.
            if remaining == 0:
                parts.append(child)
                continue
            let kind = self.node_kind(child)
            if child.kind in ['TypeArguments', 'NamedArgument', 'SpreadExpression'] or not self.suspension_type(kind):
                return None
            let value = child
            let requests = self.count_effect_requests([child], operation)
            if child.kind == 'PerformExpression':
                if child.children.len() != 1 or self.effect_key(child.children.get(0)) != operation:
                    return None
            else if requests > 0:
                let inner = self.stage_module_operands(child, operation, pending, placeholders)
                if inner is not Node:
                    return None
                value := inner
            else if not self.suspension_input_call(child):
                return None
            remaining -= requests
            if remaining == 0 and child.kind != 'PerformExpression':
                parts.append(value)
            else:
                parts.append(self.stage_binding(value, kind, pending, placeholders))
        let invocation = Node(call.kind, call.value, call.token, parts)
        return aggregate ? invocation : Node(node.kind, node.value, node.token, [invocation])
