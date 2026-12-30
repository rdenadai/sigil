    # A local function can recurse into its enclosing top-level function.
    # A lambda can outlive that call, so it starts a separate recursion.
    recursive_enclosing: Option[Signature] = None

    fn enable_recursion_checks(self) -> None:
        for signature in self.signatures:
            for clause in leading_contracts(signature.body):
                if clause.value == 'decreases':
                    self.check_recursion := true
                    if signature.name.starts_with('.decorator.'):
                        self.error(clause.token, 'E0400', 'A decorated function takes no `decreases`',
                                   help='Move the recursion to a function at the top of the file, and call it here')
                        return
                    if signature.name == 'main' or signature.class_callable:
                        continue
                    # A lambda may run after its enclosing function has
                    # returned. Only a call in the current body can enter
                    # its recursion group. Reject a body with none before
                    # inferring unrelated lambdas and their parameters.
                    if not self.possible_recursive_calls(signature.body):
                        self.non_recursive_measure(signature, clause)
                        return

    fn possible_recursive_calls(self, body: list[Node]) -> bool:
        let pending: list[Node] = [...body]
        loop pending.len() > 0:
            let node = pending.pop()
            if node is not Node or node.kind in ['ContractClause', 'LambdaExpression']:
                continue
            if node.kind == 'CallExpression':
                return true
            for child in node.children:
                pending.append(child)
        return false

    fn non_recursive_measure(self, signature: Signature, clause: Node) -> None:
        let tick = '`'
        self.error(clause.token, 'E0433', `'{signature.name}' has a {tick}decreases{tick} and does not call itself`,
                   note='Only a call that names the function counts, not one through a value, a method, a pipe, or a lambda',
                   help='Remove the clause')

    fn own_routine(self, signature: Signature) -> bool:
        let index = self.functions.get(signature.name, -1)
        return index >= 0 and self.signatures.get(index) == signature

    fn track_recursive_call(self, node: Node, callee: Signature) -> None:
        let caller = self.current_signature
        if self.recursive_enclosing is not None:
            caller := self.recursive_enclosing
        if caller is not Signature or self.lambda_depth != 0 or self.checking_default or self.contract_depth != 0:
            return
        if not self.own_routine(caller) or not self.own_routine(callee):
            return
        let targets = self.direct_calls.get(caller.name, {})
        if not targets.contains(callee.name):
            targets.set(callee.name, node.token)
            self.direct_calls.set(caller.name, targets)

    fn check_recursive_measure(self, clause: Node) -> None:
        let signature = self.current_signature
        let tick = '`'
        if signature is not Signature:
            self.skip(clause.token)
            return
        if signature.name == 'main':
            self.error(clause.token, 'E0400', '`main` has no caller, so it takes no contract')
            return
        if signature.class_callable:
            self.error(clause.token, 'E0400', `A method takes no {tick}decreases{tick}`)
            return
        if signature.recursive_measure is Node:
            self.error(clause.token, 'E0400', `A function takes one {tick}decreases{tick}`)
            return
        let expression = clause.children.get(0)
        if self.loop_contract_exit(expression) is Node:
            self.error(clause.token, 'E0400', `A function's {tick}decreases{tick} cannot change values or leave the expression`)
            return
        let kind = self.expression_type(expression)
        if kind == '':
            return
        if not integer_type(refinement_storage(kind)):
            self.error(clause.token, 'E0300', `{tick}decreases{tick} needs an integer, got {kind}`)
            return
        signature.recursive_measure := clause
        self.defer_contract_proof(clause)

    fn reachable_calls(self, name: string) -> set[string]:
        let seen: set[string] = {}
        let pending = [name]
        loop pending.len() > 0:
            let caller = pending.pop() ?? ''
            let called = self.direct_calls.get(caller)
            if called is map[string, Token]:
                for target in called.keys():
                    if seen.add(target):
                        pending.append(target)
        return seen

    fn check_measured_cycles(self) -> None:
        if not self.check_recursion:
            return
        let tick = '`'
        for signature in self.signatures:
            let clause = signature.recursive_measure
            if clause is not Node or signature.measure_group != '':
                continue
            let reachable = self.reachable_calls(signature.name)
            if not reachable.contains(signature.name):
                self.non_recursive_measure(signature, clause)
                continue
            let members: list[string] = []
            for name in reachable:
                if self.reachable_calls(name).contains(signature.name):
                    members.append(name)
            members.sort()
            let group = `{self.module_name}:{','.join(members)}`
            for name in members:
                let member = self.signatures.get(self.functions.get(name, 0))
                if member.recursive_measure is None:
                    self.error(member.token, 'E0432', `'{name}' needs a {tick}decreases{tick} too`,
                               note=`'{signature.name}' has one, and the two functions call each other`,
                               help='Give it a value that can be compared with the other one, and that gets smaller in each call')
                member.measure_group := group
