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
                if not self.check_composite_text(field.kind, token, 'E0300', `Cannot cast {shown} to string`, {}):
                    return false
        return true

    fn check_composite_text(self, kind: string, token: Token, code: string, message: string, seen: set[string]) -> bool:
        if not seen.add(kind):
            return true
        if self.records.is_callable_kind(kind):
            self.error(token, code, message, note='A function has no text')
            return false
        if self.records.base(kind) in ['Iterator', 'range', 'Task']:
            let shown = self.records.shown(kind, source_types=true)
            self.error(token, code, message, note=`{shown} values have no text`)
            return false
        let owner = self.records.root_method(kind, 'to_string')
        if owner is ClassLayout:
            let method = owner.methods.get('to_string')
            if method is ClassMethod:
                let description = `'{owner.node.value}.to_string'`
                let signature = method.signature
                if (method.is_static or signature.asynchronous or signature.generics.names.len() != 0 or
                    signature.parameters.len() != 0 or signature.return_type != 'string'):
                    self.error(token, code, message, note=`{description} does not have the signature of a text method`,
                               help='Declare it as `fn to_string(self) -> string`')
                    return false
                let advice = code == 'E0300' ? 'a generic body cannot perform it' : 'only a variable of that type has a text'
                if signature.effects.len() != 0:
                    let effects = ', '.join(signature.effects)
                    self.error(token, code, message, note=`{description} performs {effects}: {advice}`)
                    return false
                self.checked_methods.append(CheckedMethodUse(signature, token, code, message,
                    `{description} performs Blocking: {advice}`))
            return true
        for part in self.records.arguments(kind):
            if not self.check_composite_text(part, token, code, message, seen):
                return false
        return true
