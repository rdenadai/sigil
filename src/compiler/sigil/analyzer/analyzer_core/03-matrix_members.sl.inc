    fn matrix_member(self, node: Node, receiver: string, member: Node, binding: int64) -> string:
        let name = member.value
        let element = self.records.arguments(receiver).get(0)
        let indices = self.records.apply_type('list', ['int64'])
        let names: list[string] = []
        let types: list[string] = []
        let returns = receiver
        let invocation = member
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
        else if name == 'convert':
            let arguments: list[Node] = []
            let written: list[Node] = []
            for child in member.children:
                if child.kind == 'TypeArguments':
                    written := child.children
                else:
                    arguments.append(child)
            if written.len() != 1:
                self.error(member.token, 'E0372', 'matrix.convert needs the new element type',
                           help='Write it in brackets, as in `try m.convert[float64]()`')
                return ''
            let target = self.annotation(written.get(0))
            if target == '':
                return ''
            if not matrix_element(target) or target == 'bool' and element != 'bool':
                let help = target == 'bool' ? 'Use `matrix.not_equal(m, 0)` for a mask of numbers' :
                           'The element types of a matrix are bool, int8, int32, int64, float32, float64'
                self.error(member.token, 'E0307', `matrix.convert cannot turn {element} into {target}`, help=help)
                return ''
            returns := self.matrix_result(member, self.records.apply_type('Matrix', [target]))
            invocation := Node(member.kind, name, member.token, arguments)
        else if name in ['to_list', 'to_flat_list', 'to_rows']:
            let flat = self.records.apply_type('list', [element])
            let payload = name == 'to_rows' ? self.records.apply_type('list', [flat]) : flat
            returns := self.matrix_result(member, payload)
        else if name == 'len':
            self.error(member.token, 'E0362', `Unknown matrix member 'len'`,
                       help='Use `m.size()` for the number of elements, or `m.shape()` for the dimensions')
            return ''
        else if name not in ['copy', 'transpose', 'diagonal']:
            self.skip(member.token)
            return ''
        let label = `matrix.{name}`
        if returns == '':
            return ''
        if names.len() == 0 and invocation.children.len() != 0 and invocation.children.get(0).kind != 'TypeArguments':
            self.error(member.token, 'E0306', `{label} expects no arguments`)
            return ''
        let parameters: list[Node] = []
        for parameter in names:
            parameters.append(Node('Parameter', parameter, member.token, [Node('TypeAnnotation', '', member.token, [])]))
        let signature = Signature(label, member.token, parameters, types, returns, [], self.empty_generics)
        let result = self.call_signature(invocation, signature, '')
        self.annotate(member, result, '@matrix-member', receiver)
        self.annotate(node, result, binding_index=binding)
        return result

    fn matrix_result(self, member: Node, payload: string) -> string:
        let matrix = self.modules.get('std.numbers.matrix')
        if matrix is ModuleExports:
            self.records.import_type(MATRIX_ERROR_KIND, matrix.layouts)
        if not self.records.contains(MATRIX_ERROR_KIND):
            self.skip(member.token)
            return ''
        return self.records.apply_type('Result', [payload, MATRIX_ERROR_KIND])
