    fn check_lemma_call(self, call: Node, signature: Signature, origin: Option[Node]) -> bool:
        let statement = self.current_statement
        let site = origin ?? call
        if (self.scope == '' or statement is not Node or constant_site(statement) != constant_site(site) or
            statement.kind not in ['CallExpression', 'ClassMemberAccess']):
            self.error(call.token, 'E0436', `The call of the lemma '{signature.name}' is not a statement of its own`,
                       help='Write it on a line of a function, before the code that needs what it proves')
            return false
        for argument in call.children:
            if argument.kind == 'TypeArguments':
                continue
            let value = argument.kind in ['NamedArgument', 'SpreadExpression'] ? argument.children.get(0) : argument
            let blocked = self.loop_contract_exit(value)
            if blocked is Node:
                let forbidden = self.exit_keyword(blocked)
                let tick = '`'
                self.error(blocked.token, 'E0436',
                           `The call of the lemma '{signature.name}' never runs, so {tick}{forbidden}{tick} cannot be in it`,
                           help='Do this work before the call, and give the lemma the value')
                return false
            let mutation = self.lemma_argument_write(value)
            if mutation is Node:
                let target = mutation.children.get(0).value
                let what = target == '' ? 'a variable' : `the variable '{target}'`
                self.error(mutation.token, 'E0392', `The call of the lemma '{signature.name}' never runs, but it changes {what}`,
                           help='Do this work before the call, and give the lemma the value')
                return false
            self.lemma_arguments.append(LemmaArgument(signature.name, value))
        self.capture_purity := true
        self.erased_lemma_statements.add(constant_site(statement))
        return true

    fn lemma_argument_write(self, node: Node) -> Option[Node]:
        if node.kind == 'AssignmentExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
            return node
        for child in node.children:
            let write = self.lemma_argument_write(child)
            if write is Node:
                return write
        return None

    fn check_lemma_arguments(self) -> None:
        if self.lemma_arguments.len() == 0:
            return
        let values: list[Node] = []
        for argument in self.lemma_arguments:
            values.append(argument.value)
        let failures = prove_contract_conditions(values, self.module_name, self.exports, self.modules)
        for index in 0..failures.len():
            let failure = failures.get(index)
            if failure is not PurityFailure:
                continue
            if failure.description == '':
                self.skip(failure.token)
                continue
            let subject = self.lemma_arguments.get(index).subject
            let description = failure.code == 'E0391' ? 'changes a value of the function around it' : failure.description
            self.error(failure.token, failure.code == '' ? 'E0390' : failure.code, `The call of the lemma '{subject}' never runs, but it {description}`,
                       note=failure.note, help='Do this work before the call, and give the lemma the value')
