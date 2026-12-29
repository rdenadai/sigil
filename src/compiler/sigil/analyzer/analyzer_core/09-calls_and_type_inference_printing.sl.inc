    fn class_text_operand(self, node: Node, kind: string) -> bool:
        let layout = self.classes.get(self.records.base(kind))
        if layout is not ClassLayout:
            return false
        let owner = self.find_class_owner(layout, 'to_string', true)
        if owner is not ClassLayout:
            return true
        let method = owner.methods.get('to_string')
        if method is not ClassMethod:
            return false
        let signature = method.signature
        if (method.is_static or signature.asynchronous or signature.generics.names.len() != 0 or
            signature.parameter_types.len() != 0 or signature.return_type != 'string'):
            return false
        if signature.effects.len() != 0:
            if node.kind not in ['Identifier', 'ClassMemberAccess']:
                let effects: list[string] = []
                for required in signature.effects:
                    let definition = self.exports.effect_catalog.get(required)
                    effects.append(definition is EffectOperations ? definition.name : required)
                effects.sort()
                self.error(node.token, 'E0307',
                    `'{self.records.shown(kind)}.to_string' performs {', '.join(effects)}, so its value needs a name`,
                    help='Assign the value to a variable first')
            else:
                let _ = self.require_call_effects(signature.effects, node.token)
            return true
        self.track_blocking_call(node, method.signature)
        if node.kind not in ['Identifier', 'ClassMemberAccess']:
            self.checked_methods.append(CheckedMethodUse(method.signature, node.token, 'E0307',
                `'{self.records.shown(kind)}.to_string' performs Blocking, so its value needs a name`))
        else:
            self.class_text_uses.append(ClassTextUse(node, method.signature, kind))
        return true

    fn expand_spread(self, argument: Node, arguments: list[Node], unary: string = '') -> bool:
        let source = argument.children.get(0)
        let before = arguments.len()
        if source.kind == 'TupleLiteral':
            for item in source.children:
                arguments.append(item)
        else:
            let kind = refinement_storage(self.expression_type(source))
            if kind == '':
                return false
            if self.records.base(kind) not in ['tuple', 'Entry']:
                self.error(argument.token, 'E0300', 'Call spread requires a fixed tuple')
                return false
            for part in self.records.arguments(kind):
                arguments.append(Node('TupleCallPart', part, argument.token, []))
        if unary != '' and arguments.len() != before + 1:
            self.error(argument.token, 'E0300', `{unary} spread requires a one-element tuple`)
            return false
        return true

    fn print_type(self, node: Node) -> string:
        let arguments: list[Node] = []
        let anchors: list[Token] = []
        for child in node.children:
            if child.kind == 'SpreadExpression':
                if not self.expand_spread(child, arguments, node.children.len() == 1 ? 'print' : ''):
                    return ''
                loop anchors.len() < arguments.len():
                    anchors.append(child.token)
            else:
                arguments.append(child)
                anchors.append(child.token)
        if arguments.len() != 1:
            self.error(node.token, 'E0306', `print expects 1 argument(s), got {arguments.len()}`)
            return ''
        let value = arguments.get(0)
        if value.kind == 'NamedArgument' or value.kind == 'SpreadExpression':
            self.skip(value.token)
            return ''
        let first_variant = self.open_variants.len()
        let kind = self.expression_type(value)
        if self.records.has_open_enum(kind):
            if first_variant < self.open_variants.len():
                let opened = self.open_variants.get(first_variant)
                self.error(opened.token, 'E0373', `Cannot infer the type of '{opened.label}'`)
            else:
                self.skip(value.token)
            return ''
        self.remember_print_use(kind)
        if self.records.junction(kind) and not kind.contains('$') and not self.records.junction_printable(kind):
            self.error(node.token, 'E0382', `print does not support junction member type in '{self.records.shown(kind)}'`)
            return ''
        if self.class_text_operand(value, kind):
            return 'none'
        let payload = self.records.base(kind) == 'Option' ? self.records.arguments(kind).get(0) : ''
        let printable_option = self.records.junction(payload) and self.records.junction_printable(payload)
        if (not printable_option and not self.records.junction(kind) and self.records.contains_junction(kind) or
                is_c_pointer(kind) and not self.records.contains(kind) or
                self.records.contains_callable(kind) or self.records.holds_task(kind) or self.holds_cursor(kind)):
            self.error(anchors.get(0), 'E0307', `print does not support argument type '{self.records.shown(kind)}'`)
            return ''
        if self.records.contains_class(kind):
            let shown = self.records.shown(kind, source_types=true)
            if not self.check_composite_text(kind, anchors.get(0), 'E0307', `print does not support argument type '{shown}'`, {}):
                return ''
        return kind == '' ? '' : 'none'
