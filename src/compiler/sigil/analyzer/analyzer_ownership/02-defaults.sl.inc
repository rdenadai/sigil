    # An omitted argument runs in the declaration's namespace, after every
    # explicit argument. Only parameters that carry an owned value may see
    # the caller's places. Diagnostics belong to the invoking expression.
    fn at_call(self, value: Node, names: map[string, string], site: Token) -> Node:
        let children: list[Node] = []
        for part in value.children:
            children.append(self.at_call(part, names, site))
        let name = value.value
        if value.kind in ['Identifier', 'ClassMemberAccess']:
            name := names.get(name, '')
        return Node(value.kind, name, site, children)

    fn defaults(self, call: Node, target: Signature, arguments: list[Node], ready: list[Node], receiver: string) -> list[Node]:
        let extra: list[Node] = []
        if arguments.len() >= target.parameters.len():
            return extra
        let supplied: set[string] = {}
        let names: map[string, string] = {}
        if receiver != '':
            names.set('self', receiver)
        let index: int64 = 0
        for argument in arguments:
            let name = argument.kind == 'NamedArgument' ? argument.value : target.parameters.get(index).value
            index += 1
            supplied.add(name)
            let passed = self.passed(argument)
            if passed.len() > 0:
                names.set(name, passed.get(0).value)
        if names.len() == 0:
            return extra
        for parameter in target.parameters:
            if supplied.contains(parameter.value) or parameter.children.len() != 2:
                continue
            let key = purity_site(parameter)
            if self.evaluating.contains(key):
                self.unknown(call.token)
                return extra
            self.evaluating.add(key)
            let value = self.at_call(parameter.children.get(1), names, call.token)
            self.expression(value, 'read')
            self.evaluating.remove(key)
            if self.result.issue is not None or self.result.unsupported is not None:
                return extra
            let passed = self.passed(value)
            if passed.len() > 0:
                names.set(parameter.value, passed.get(0).value)
            for variable in passed:
                ready.append(variable)
            extra.append(Node('NamedArgument', parameter.value, call.token, [value]))
        return extra
