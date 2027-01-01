    fn matrix_member(self, node: Node, receiver: string, member: Node, binding: int64, expected: string) -> string:
        let name = member.value
        let element = self.records.arguments(receiver).get(0)
        if not self.matrix_elements_valid(name, element, matrix_method_requirement(name), member.token):
            return ''
        if name == 'negate' and element == 'byte':
            self.error(member.token, 'E0300', 'matrix.negate needs signed numbers, not Matrix[byte]',
                       help='Convert the matrix first, as in `try m.convert[int32]()`')
            return ''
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
        else if name in ['matmul', 'both', 'either']:
            names := ['other']
            types := [receiver]
            if name == 'matmul':
                returns := self.records.apply_type('Matrix', [matrix_product_element(element)])
        else if name == 'searchsorted':
            names := ['values']
            types := [receiver]
            returns := self.records.apply_type('Matrix', ['int64'])
        else if name == 'clip':
            names := ['lower', 'upper']
            types := [element, element]
        else if name == 'pow':
            names := ['exponent']
            types := [element]
        else if name in ['cumsum', 'cumprod', 'sort', 'argsort']:
            names := ['axis']
            types := ['int64']
            if name == 'argsort':
                returns := self.records.apply_type('Matrix', ['int64'])
            else if name != 'sort':
                returns := self.records.apply_type('Matrix', [matrix_reduction_element(name, element)])
        else if matrix_is_reduction(name):
            let scalar = matrix_reduction_element(name, element)
            returns := scalar
            if member.children.len() != 0:
                names := ['axis']
                types := ['int64']
                returns := self.records.apply_type('Matrix', [scalar])
        else if name in ['std', 'var', 'median', 'quantile']:
            let optional = name == 'quantile' ? ['part', 'axis'] : name == 'median' ? ['axis'] : ['axis', 'ddof']
            names := self.matrix_optional_arguments(member, optional, name == 'quantile')
            for part in names:
                types.append(part == 'part' ? 'float64' : 'int64')
            let scalar = matrix_reduction_element(name, element)
            returns := names.contains('axis') ? self.records.apply_type('Matrix', [scalar]) : scalar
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
                           'The element types of a matrix are bool, byte, int8, int32, int64, float32, float64'
                self.error(member.token, 'E0307', `matrix.convert cannot turn {element} into {target}`, help=help)
                return ''
            returns := self.matrix_result(member, self.records.apply_type('Matrix', [target]))
            invocation := Node(member.kind, name, member.token, arguments)
        else if name in ['to_list', 'to_flat_list', 'to_rows']:
            let flat = self.records.apply_type('list', [element])
            let payload = name == 'to_rows' ? self.records.apply_type('list', [flat]) : flat
            returns := self.matrix_result(member, payload)
        else if name in ['to_array', 'to_nested']:
            let payload = self.matrix_collection_target(member, element, expected)
            if payload == '':
                return ''
            returns := self.matrix_result(member, payload)
        else if name == 'len':
            self.error(member.token, 'E0362', `Unknown matrix member 'len'`,
                       help='Use `len(m)` for the number of rows, `m.size()` for the number of elements, or `m.shape()`')
            return ''
        else if name not in ['copy', 'transpose', 'diagonal', 'abs', 'negate', 'unique', 'negated'] and not matrix_is_elementwise(name):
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
        if name == 'matmul' and node.kind == 'ReceiverMember' and member.children.len() == 1:
            let operands = [node.children.get(0), collection_argument(member.children.get(0))]
            if not self.check_matrix_shapes(member, operands, [true, true], true):
                return ''
        self.annotate(member, result, '@matrix-member', receiver, variant=','.join(names))
        self.annotate(node, result, binding_index=binding)
        return result

    fn matrix_optional_arguments(self, member: Node, optional: list[string], require_part: bool) -> list[string]:
        let named: set[string] = {}
        let positional: int64 = 0
        for argument in member.children:
            if argument.kind == 'NamedArgument':
                named.add(argument.value)
            else if argument.kind != 'TypeArguments':
                positional += 1
        let choices: list[string] = []
        for index in 0..optional.len():
            let part = optional.get(index)
            if index < positional or named.contains(part) or require_part and part == 'part':
                choices.append(part)
        return choices

    fn matrix_collection_target(self, member: Node, element: string, expected: string) -> string:
        let array_only = member.value == 'to_array'
        let shape = array_only ? `array[{element}, 3]` : `list[list[{element}]]`
        let example = ''.join(['`let values: ', shape, ' = try m.', member.value, '()`'])
        let candidate = expected
        loop self.records.base(candidate) in ['Option', 'Result']:
            candidate := self.records.arguments(candidate).get(0)
        let choices = self.records.base(candidate) == 'Union' ? self.records.arguments(candidate) : [candidate]
        let target = ''
        for option in choices:
            let family = self.records.base(option)
            if family == 'array' or not array_only and family == 'list':
                if target != '':
                    target := ''
                    break
                target := option
        if target == '':
            self.error(member.token, 'E0373', `matrix.{member.value} needs an expected type`,
                       help=`Declare the type of the result, as in {example}`)
            return ''
        let leaf = target
        loop self.records.base(leaf) in ['array', 'list']:
            if array_only and self.records.base(leaf) != 'array':
                self.error(member.token, 'E0307', `matrix.to_array gives arrays, not {self.records.shown(target)}`,
                           help='Use `to_nested` for a type that has lists in it')
                return ''
            leaf := self.records.arguments(leaf).get(0)
        if leaf != element:
            self.error(member.token, 'E0307', `matrix.{member.value} gives values of type {element}, not {self.records.shown(target)}`,
                       help=`Declare the element type of the matrix, as in {example}`)
            return ''
        return target

    fn matrix_result(self, member: Node, payload: string) -> string:
        let matrix = self.modules.get('std.numbers.matrix')
        if matrix is ModuleExports:
            self.records.import_type(MATRIX_ERROR_KIND, matrix.layouts)
        if not self.records.contains(MATRIX_ERROR_KIND):
            self.skip(member.token)
            return ''
        return self.records.apply_type('Result', [payload, MATRIX_ERROR_KIND])
