    fn check_specialized_class_text(self, receiver: string, token: Token) -> bool:
        if self.records.arguments(receiver).len() == 0:
            return true
        let owner = self.records.root_method(receiver, 'to_string')
        if owner is not ClassLayout:
            return true
        let method = owner.methods.get('to_string')
        if method is not ClassMethod or method.derived != 'Stringable':
            return true
        for field in self.records.projected_derived_fields(receiver, owner):
            if field.open and not field.kind.contains('$'):
                let shown = self.records.shown(field.kind, source_types=true)
                if not self.check_composite_text(field.kind, token, 'E0300', `Cannot cast {shown} to string`, {}, generic_body=true):
                    return false
        return true

    fn composite_text_kind(self, kind: string) -> bool:
        let family = self.records.base(kind)
        return family in ['list', 'array', 'set', 'map', 'tuple', 'tuple...', 'Option', 'Result', 'Union'] or self.records.contains(kind) or self.records.enum_type(kind) is EnumLayout

    fn remember_text_evaluation(self, node: Node, kind: string) -> None:
        if self.module_name != '' and self.current_signature is Signature:
            self.text_evaluations.set(purity_site(node), kind)

    fn provided_text_member(self, node: Option[Node], receiver: string, member: Node, binding: int64) -> string:
        if receiver.contains('$'):
            self.defer_text_cast(receiver, member=true)
        else:
            let shown = self.records.shown(receiver, source_types=true)
            if not self.check_composite_text(receiver, member.token, 'E0307', `Type '{shown}' has no text`, {}):
                return ''
        if member.children.len() != 0:
            self.error(member.token, 'E0306', 'to_string expects no arguments')
            return ''
        self.remember_text_evaluation(member, receiver)
        self.annotate(member, 'string', '@provided-text', receiver)
        if node is Node:
            self.annotate(node, 'string', binding_index=binding)
        return 'string'

    fn displayed_text_effects(self, signature: Signature) -> string:
        let names: list[string] = []
        for required in signature.effects:
            let declaration = self.exports.effect_catalog.get(required)
            names.append(declaration is EffectOperations ? declaration.name : required)
        names.sort()
        return ', '.join(names)

    fn check_composite_text(self, kind: string, token: Token, code: string, message: string, seen: set[string],
                            field_path: string = '', generic_body: bool = false) -> bool:
        if not seen.add(kind):
            return true
        if self.records.is_callable_kind(kind):
            self.error(token, code, message, note=`{field_path}A function has no text`)
            return false
        if (self.records.base(kind) in ['Iterator', 'range', 'Task'] or
            self.records.junction(kind) and not self.records.junction_printable(kind)):
            let shown = self.records.shown(kind, source_types=true)
            self.error(token, code, message, note=`{field_path}{shown} values have no text`)
            return false
        let interface_layout = self.records.protocol_layout(kind)
        if interface_layout is RecordLayout:
            let method = interface_layout.methods.get('to_string')
            if method is ClassMethod and method.signature.effects.len() != 0:
                let effects = self.displayed_text_effects(method.signature)
                self.error(token, code, message, note=`'{interface_layout.source_name}.to_string' performs {effects}: call it and show its result`)
                return false
        let owner = self.records.root_method(kind, 'to_string')
        if owner is ClassLayout:
            let method = owner.methods.get('to_string')
            if method is ClassMethod:
                let description = `'{owner.node.value}.to_string'`
                let signature = method.signature
                if (method.is_static or signature.asynchronous or signature.generics.names.len() != 0 or
                    signature.parameters.len() != 0 or signature.return_type != 'string'):
                    self.error(token, code, message, note=`{field_path}{description} does not have the signature of a text method`,
                               help='Declare it as `fn to_string(self) -> string`')
                    return false
                let advice = generic_body ? 'a generic body cannot perform it' : 'only a variable of that type has a text'
                if signature.effects.len() != 0:
                    let effects = self.displayed_text_effects(signature)
                    self.error(token, code, message, note=`{field_path}{description} performs {effects}: {advice}`)
                    return false
                self.checked_methods.append(CheckedMethodUse(signature, token, code, message,
                    `{field_path}{description} performs Blocking: {advice}`))
            return true
        let layout = self.records.get(kind)
        if layout is RecordLayout:
            let bindings = self.records.bindings(layout, kind)
            for field in layout.fields:
                let name = `{field_path}Field '{layout.source_name}.{field.name}': `
                let part = self.records.substitute(field.kind, bindings)
                if not self.check_composite_text(part, token, code, message, seen, field_path=name, generic_body=generic_body):
                    return false
            return true
        let enumeration = self.records.enum_type(kind)
        if enumeration is EnumLayout:
            for name in enumeration.variants:
                let variant = enumeration.records.get(name, '')
                let applied = self.records.apply_type(variant, self.records.arguments(kind))
                if not self.check_composite_text(applied, token, code, message, seen, field_path=field_path, generic_body=generic_body):
                    return false
            return true
        let parts = self.records.arguments(kind)
        let count = self.records.base(kind) == 'array' ? 1 : parts.len()
        for index in 0..count:
            if not self.check_composite_text(parts.get(index), token, code, message, seen, field_path=field_path, generic_body=generic_body):
                return false
        return true
