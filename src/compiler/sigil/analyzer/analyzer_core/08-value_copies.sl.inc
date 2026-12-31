    fn clone_call(self, node: Node) -> string:
        if node.children.len() != 1 or node.children.get(0).kind == 'NamedArgument':
            self.error(node.token, 'E0306', 'clone expects exactly one value')
            return ''
        let value = node.children.get(0)
        if value.kind == 'SpreadExpression':
            self.error(node.token, 'E0381', 'clone cannot spread its argument')
            return ''
        if (value.kind == 'Identifier' and self.lookup(value.value) < 0 and self.functions.get(value.value) is None and
            self.imported_values.get(value.value) is None and self.unresolved_name(value.value)):
            self.error(node.token, 'E0361', `Undefined variable '{value.value}'`)
            return ''
        let kind = self.expression_type(value)
        if kind == '':
            return ''
        if self.records.junction(kind):
            self.error(node.token, 'E0305', 'A junction has no copy', help='Clone each of its values')
            return ''
        let result = self.check_clone(kind, node.token)
        self.annotate(node, result, '@provided-clone')
        return result

    fn clone_member(self, node: Node, receiver: string, member: Node, binding: int64) -> string:
        if member.children.len() != 0:
            self.error(member.token, 'E0306', 'clone expects no arguments')
            return ''
        let result = self.check_clone(receiver, member.token)
        self.annotate(member, result, '@provided-clone', receiver)
        self.annotate(node, result, binding_index=binding)
        return result

    fn check_clone(self, kind: string, token: Token) -> string:
        let problem = self.records.clone_problem(kind, self.active_generics)
        if problem is CloneProblem:
            let shown = self.records.shown(kind, source_types=true)
            let derived_class = problem.derived_field and self.classes.get(self.records.base(kind)) is ClassLayout
            let message = derived_class ? `'{shown}' has no 'clone'` : `Cannot clone a value of type {shown}`
            self.error(token, 'E0305', message, note=problem.note, help=problem.help)
            return ''
        return kind
