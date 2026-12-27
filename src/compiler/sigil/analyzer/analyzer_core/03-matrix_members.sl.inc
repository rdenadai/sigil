    fn matrix_member(self, node: Node, receiver: string, member: Node, binding: int64) -> string:
        let name = member.value
        let element = self.records.arguments(receiver).get(0)
        let indices = self.records.apply_type('list', ['int64'])
        let names: list[string] = []
        let types: list[string] = []
        let returns = receiver
        if name in ['rank', 'size']:
            returns := 'int64'
        else if name == 'dtype':
            returns := 'string'
        else if name == 'shape':
            returns := indices
        else if name == 'get':
            names := ['indices']
            types := [indices]
            returns := element
        else if name == 'set':
            if binding >= 0 and not self.bindings.get(binding).mutable:
                self.error(node.token, 'E0366', `Cannot mutate constant Matrix '{self.bindings.get(binding).name}'`)
                return ''
            names := ['indices', 'value']
            types := [indices, element]
            returns := 'none'
        else if name in ['reshape', 'permute_axes']:
            names := [name == 'reshape' ? 'shape' : 'axes']
            types := [indices]
        else if name in ['squeeze', 'expand_dims', 'flip']:
            names := ['axis']
            types := ['int64']
        else if name == 'repeat':
            names := ['count', 'axis']
            types := ['int64', 'int64']
        else if name == 'nonzero':
            returns := self.records.apply_type('Matrix', ['int64'])
        else if name == 'len':
            self.error(member.token, 'E0362', `Unknown matrix member 'len'`,
                       help='Use `m.size()` for the number of elements, or `m.shape()` for the dimensions')
            return ''
        else if name not in ['copy', 'transpose', 'diagonal']:
            self.skip(member.token)
            return ''
        let label = `matrix.{name}`
        if names.len() == 0 and member.children.len() != 0 and member.children.get(0).kind != 'TypeArguments':
            self.error(member.token, 'E0306', `{label} expects no arguments`)
            return ''
        let parameters: list[Node] = []
        for parameter in names:
            parameters.append(Node('Parameter', parameter, member.token, [Node('TypeAnnotation', '', member.token, [])]))
        let signature = Signature(label, member.token, parameters, types, returns, [], self.empty_generics)
        let result = self.call_signature(member, signature, '')
        self.annotate(member, result, '@matrix-member', receiver)
        self.annotate(node, result, binding_index=binding)
        return result
