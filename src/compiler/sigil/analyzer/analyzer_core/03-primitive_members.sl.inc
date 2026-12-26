    fn primitive_static_member(self, node: Node, kind: string, expected: string) -> string:
        let member = node.children.get(0)
        let name = member.value
        if name not in ['default', 'parse', 'lowest', 'highest']:
            self.error(member.token, 'E0362', `The type '{kind}' has no static method '{name}'`)
            return ''
        if name in ['lowest', 'highest'] and kind in ['bool', 'string']:
            self.error(member.token, 'E0362', `The type '{kind}' has no '{name}'`)
            return ''
        if member.kind != 'CallExpression':
            self.skip(member.token)
            return ''
        let parsing = name == 'parse'
        let parameter = Node('Parameter', 'text', member.token, [Node('TypeAnnotation', 'STRING', member.token, [])])
        let parameters = parsing ? [parameter] : []
        let kinds = parsing ? ['string'] : []
        let result = parsing ? self.records.apply_type('Result', [kind, 'string']) : kind
        let signature = Signature(name, member.token, parameters, kinds, result, [], self.empty_generics)
        let actual = self.call_signature(member, signature, expected)
        self.annotate(member, actual, '@primitive-static', kind)
        self.annotate(node, actual, '@primitive-static', kind)
        return actual
