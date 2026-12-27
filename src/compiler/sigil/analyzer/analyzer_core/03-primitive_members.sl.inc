    fn primitive_static_member(self, node: Node, kind: string, expected: string) -> string:
        let member = node.children.get(0)
        let name = member.value
        if name == 'from_json':
            let library = self.modules.get(JSON_MODULE)
            if library is ModuleExports:
                let reader = library.proof_functions.get(self.records.builtin_json_reader(kind))
                if reader is Signature:
                    self.import_signature_types(reader, library.layouts)
                    if member.kind == 'CallExpression':
                        let result = self.call_signature(member, reader, expected)
                        self.annotate(member, result, JSON_MODULE, reader.name)
                        self.annotate(node, result, JSON_MODULE, reader.name)
                        return result
                    if member.kind == 'ClassMemberAccess' and member.children.len() == 0:
                        return self.named_function_value(node, reader)
        if name not in ['default', 'parse', 'lowest', 'highest']:
            self.error(member.token, 'E0362', `The type '{kind}' has no static method '{name}'`)
            return ''
        if name in ['lowest', 'highest'] and kind in ['bool', 'string']:
            self.error(member.token, 'E0362', `The type '{kind}' has no '{name}'`)
            return ''
        let parsing = name == 'parse'
        let parameter = Node('Parameter', 'text', member.token, [Node('TypeAnnotation', 'STRING', member.token, [])])
        let parameters = parsing ? [parameter] : []
        let kinds = parsing ? ['string'] : []
        let result = parsing ? self.records.apply_type('Result', [kind, 'string']) : kind
        if member.kind != 'CallExpression':
            if member.kind != 'ClassMemberAccess' or member.children.len() != 0:
                self.skip(member.token)
                return ''
            let callable_kind = self.records.apply_type('Callable', [...kinds, result])
            self.method_value_reads.set(purity_site(node), member.value)
            self.annotate(node, callable_kind, '@primitive-method-value', kind)
            return callable_kind
        let signature = Signature(name, member.token, parameters, kinds, result, [], self.empty_generics)
        let actual = self.call_signature(member, signature, expected)
        self.annotate(member, actual, '@primitive-static', kind)
        self.annotate(node, actual, '@primitive-static', kind)
        return actual
