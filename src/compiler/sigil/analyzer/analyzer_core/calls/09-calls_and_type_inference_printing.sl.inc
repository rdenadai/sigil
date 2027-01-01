    fn validate_print_uses(self, signature: Signature, bindings: map[string, string], token: Token) -> bool:
        for kind in signature.text_members:
            let receiver = self.records.substitute(kind, bindings)
            if receiver.contains('$'):
                self.defer_text_cast(receiver, member=true)
            else:
                let shown = self.records.shown(receiver, source_types=true)
                if not self.check_composite_text(receiver, token, 'E0307', `Type '{shown}' has no text`, {}, generic_body=true):
                    return false
        for kind in signature.text_casts:
            let cast = self.records.substitute(kind, bindings)
            if not cast.contains('$') and (self.records.holds_task(cast) or self.holds_cursor(cast) or self.records.contains_callable(cast)):
                let note = self.records.contains_callable(cast) ? 'A function has no text' : ''
                self.error(token, 'E0300', `Cannot cast {self.records.shown(cast)} to string`, note=note)
                return false
            let caller = self.current_signature
            if caller is Signature and cast.contains('$') and not caller.text_casts.contains(cast):
                caller.text_casts.append(cast)
        for kind in signature.print_uses:
            let printed = self.records.substitute(kind, bindings)
            if self.records.holds_task(printed) or self.holds_cursor(printed):
                let anchor = self.annotated_classes.get(signature.class_instantiation, token)
                self.reject_print_use(printed, anchor)
                return false
            if self.records.junction(printed) and not self.records.junction_printable(printed):
                self.error(token, 'E0382', `print does not support junction member type in '{self.records.shown(printed, source_types=true)}'`)
                return false
            if not printed.contains('$') and self.records.contains_class(printed):
                let shown = self.records.shown(printed, source_types=true)
                if not self.check_composite_text(printed, token, 'E0307', `print does not support argument type '{shown}'`, {}, generic_body=true):
                    return false
            self.remember_print_use(printed)
        return true

    fn validate_annotated_class_prints(self) -> None:
        for receiver in self.annotated_classes.keys():
            let layout = self.classes.get(self.records.base(receiver))
            let token = self.annotated_classes.get(receiver)
            if layout is not ClassLayout or token is not Token:
                continue
            for name in layout.order:
                let owner = self.classes.get(name)
                if owner is not ClassLayout:
                    continue
                let bindings = self.records.class_bindings(self.records.class_as(receiver, owner.name))
                for item in owner.methods.values():
                    for kind in item.signature.print_uses:
                        let printed = self.records.substitute(kind, bindings)
                        if not printed.contains('$') and self.holds_cursor(printed):
                            self.reject_print_use(printed, token)
                            return

    fn reject_print_use(self, kind: string, token: Token) -> None:
        let message = `print does not support argument type '{self.records.shown(kind, source_types=true)}'`
        if self.check_composite_text(kind, token, 'E0307', message, {}, generic_body=true):
            self.error(token, 'E0307', message)

    fn remember_print_use(self, kind: string) -> None:
        let signature = self.current_signature
        if signature is Signature and kind.contains('$') and not signature.print_uses.contains(kind):
            signature.print_uses.append(kind)

    fn capture_specialized_call(self, node: Node, positions: list[int64], arguments: list[string],
                          types: list[string], substitutions: map[string, string]) -> None:
        let bindings: list[string] = []
        for key in substitutions.keys():
            bindings.append(key.slice(1, key.len()))
            bindings.append(substitutions.get(key, ''))
        self.specialized_calls.append(SpecializedCall { kind: node.kind, token: node.token, value: node.value,
                                                                positions: positions, arguments: arguments, types: types,
                                                                bindings: bindings })

    fn holds_cursor(self, kind: string) -> bool:
        if self.records.base(kind) in ['range', 'Iterator']:
            return true
        if self.records.base(kind) not in ['list', 'array', 'tuple', 'set', 'map']:
            return false
        for part in self.records.arguments(kind):
            if self.holds_cursor(part):
                return true
        return false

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
                    `'{self.records.shown(kind, source_types=true)}.to_string' performs {', '.join(effects)}, so its value needs a name`,
                    help='Assign the value to a variable first')
            else:
                let _ = self.require_call_effects(signature.effects, node.token)
            return true
        self.track_blocking_call(node, method.signature)
        if node.kind not in ['Identifier', 'ClassMemberAccess']:
            self.checked_methods.append(CheckedMethodUse(method.signature, node.token, 'E0307',
                `'{self.records.shown(kind, source_types=true)}.to_string' performs Blocking, so its value needs a name`))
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
                if not self.expand_spread(child, arguments):
                    return ''
                loop anchors.len() < arguments.len():
                    anchors.append(child.token)
            else:
                arguments.append(child)
                anchors.append(child.token)
        if arguments.len() == 0:
            self.error(node.token, 'E0306', `print expects at least 1 argument(s), got 0`, help='Provide 1 arguments')
            return ''
        for index in 0..arguments.len():
            if self.print_argument(node, arguments.get(index), anchors.get(index)) == '':
                return ''
        return 'none'

    fn print_argument(self, node: Node, value: Node, anchor: Token) -> string:
        if value.kind == 'NamedArgument' or value.kind == 'SpreadExpression':
            self.skip(value.token)
            return ''
        let first_variant = self.open_variants.len()
        let kind = self.expression_type(value)
        if self.records.has_open_enum(kind):
            if first_variant < self.open_variants.len():
                let opened = self.open_variants.get(first_variant)
                self.error(opened.token, 'E0373', `Cannot infer the type of '{opened.label}'`, help=opened.advice)
            else:
                self.skip(value.token)
            return ''
        self.remember_print_use(kind)
        if self.records.junction(kind) and not kind.contains('$') and not self.records.junction_printable(kind):
            let items = self.records.arguments(kind).len() > 0 and self.records.base(self.records.arguments(kind).get(0)) in ['list', 'array', 'set', 'tuple...']
            let reduction = self.records.base(kind) == 'all' ? 'every' : 'some'
            self.error(node.token, 'E0382', `print does not support junction member type in '{self.records.shown(kind, source_types=true)}'`,
                       help=items ? `any(...) and all(...) build junctions. To test the items of a collection, use {reduction}(items)` : '')
            return ''
        if kind == 'none' and gives_no_value(value):
            self.error(anchor, 'E0307', `print does not support argument type 'none'`,
                       note='A call that returns None gives no value')
            return ''
        if self.class_text_operand(value, kind):
            return 'none'
        if (not self.printable_junctions(kind) or kind == 'ellipsis' or
                is_c_pointer(kind) and not self.records.contains(kind) or
                self.records.contains_callable(kind) or self.records.holds_task(kind) or self.holds_cursor(kind)):
            let label = self.method_value_label(value, self.records.shown(kind, source_types=true))
            let message = `print does not support argument type '{label}'`
            if self.method_value_reads.get(purity_site(value)) is string:
                self.error(anchor, 'E0307', message, note='A function has no text', help=self.method_call_help(value))
                return ''
            if self.check_composite_text(kind, anchor, 'E0307', message, {}):
                self.error(anchor, 'E0307', message, note=kind in ['cstring', 'ellipsis'] ? `{kind} values have no text` : '')
            return ''
        if self.records.contains_class(kind) or self.records.protocol_layout(kind) is RecordLayout:
            let shown = self.records.shown(kind, source_types=true)
            if not self.check_composite_text(kind, anchor, 'E0307', `print does not support argument type '{shown}'`, {}):
                return ''
        if kind == 'none' and not self.names_place(value):
            self.error(anchor, 'E0307', `print does not support argument type 'none'`,
                       note='A call that returns None gives no value', help=self.method_call_help(value))
            return ''
        return kind == '' ? '' : 'none'

    # Whether a value of type None is a variable, a field or `None`, and not what a call gives.
    fn names_place(self, value: Node) -> bool:
        if value.kind == 'ClassMemberAccess' and value.children.len() > 0:
            return self.names_place(value.children.get(0))
        return value.kind in ['Identifier', 'ClassMemberAccess', 'NoneLiteral']

    fn printable_junctions(self, kind: string) -> bool:
        if kind == JSON_TYPE:
            return true
        if self.records.junction(kind):
            return self.records.junction_printable(kind)
        for part in self.records.arguments(kind):
            if not self.printable_junctions(part):
                return false
        return true
