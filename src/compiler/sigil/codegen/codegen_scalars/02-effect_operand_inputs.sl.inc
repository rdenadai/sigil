    fn suspension_input_call(self, node: Node) -> bool:
        if node.kind == 'LambdaExpression':
            # The closure is allocated now; its body only runs if invoked.
            let kind = self.node_kind(node)
            return callable_parts(kind).len() > 0 and self.suspension_type(kind)
        if node.kind == 'ReceiverMember' and node.children.len() == 2 and node.children.get(1).kind == 'ClassMemberAccess' and node.children.get(1).children.len() == 0:
            let value = node.children.get(0)
            return self.layouts.record_layout(self.node_kind(value)) is LoweredRecord and self.suspension_input_call(value)
        if node.kind in ['EffectWriteInput', 'EffectListSnapshot', 'EffectDefaultSlot'] or self.matrix_stage(node, 'get'):
            return true
        if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '' and info.variant != '' and self.layouts.enum_layout(self.node_kind(node)) is EnumLayout:
                return true
            if self.direct_module_operand(node):
                for argument in node.children.get(0).children:
                    if not self.suspension_input_call(argument):
                        return false
                return true
            let member = node.children.get(0)
            if member.kind == 'ClassMemberAccess' and member.children.len() == 0 and info is Annotation:
                return self.suspension_type(self.node_kind(node))
            if member.kind == 'CallExpression' and member.value == 'len' and member.children.len() == 0:
                let receiver = self.values.get(node.value)
                if receiver is StorageSlot and receiver.kind.starts_with('list['):
                    return true
        if node.kind in ['PerformExpression', 'HandleExpression', 'ResumeExpression', 'AbortExpression', 'TryExpression',
                         'IndexedCall', 'ReceiverMember', 'ClassMemberAccess', 'LambdaExpression']:
            return false
        if node.kind == 'CallExpression':
            let reference = self.kinds.get(key(node.kind, node.token, node.value))
            if reference is Annotation and reference.reference_module == '@new':
                if not self.suspension_constructor_input(node):
                    return false
            else:
                if reference is Annotation and reference.reference_module != '' and reference.reference_module != self.scope:
                    return false
                let target = self.signatures.get(qualified(self.scope, node.value))
                if target is Signature:
                    if user_effects(target) or target.asynchronous:
                        return false
                else if node.value not in ['print', 'complex', 'Ok', 'Err', 'int32', 'len']:
                    return false
        for child in node.children:
            if not self.suspension_input_call(child):
                return false
        return true
