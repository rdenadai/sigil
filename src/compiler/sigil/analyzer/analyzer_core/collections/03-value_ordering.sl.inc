    fn provided_compare(self, member: Node, receiver: string) -> string:
        let parameter = Node('Parameter', 'other', member.token, [])
        let signature = Signature('compare', member.token, [parameter], [receiver], 'int32', [], self.empty_generics)
        signature.native_intrinsic := 'compare'
        let spread = member.children.len() == 1 and member.children.get(0).kind == 'SpreadExpression'
        let result = spread ? self.single_operand_spread(member, receiver, signature) : self.call_signature(member, signature, '')
        if result != '':
            let shown = self.records.shown(receiver, source_types=true)
            self.check_order_effects(receiver, member.token, 'E0362', `Type '{shown}' has no members`)
        self.annotate(member, result, '@provided-compare', receiver)
        return result

    fn single_operand_spread(self, member: Node, receiver: string, signature: Signature) -> string:
        let spread = member.children.get(0)
        let spread_kind = self.expression_type(spread.children.get(0))
        if spread_kind == '':
            return ''
        if self.records.base(spread_kind) != 'tuple':
            self.error(spread.token, 'E0300', 'Call spread requires a fixed tuple')
            return ''
        let kinds = self.records.arguments(spread_kind)
        if kinds.len() != 1:
            self.arity_error(member, signature, kinds.len())
            return ''
        let kind = kinds.get(0)
        if not self.records.accepts(receiver, kind):
            let wanted = self.records.shown(receiver, source_types=true)
            let actual = self.records.shown(kind, source_types=true)
            self.error(spread.token, 'E0307', `Argument 1 expects {wanted}, got {actual}`,
                       note=`Parameter 'other' is declared as {wanted}`, help=`Pass a value of type {wanted}`)
            return ''
        return signature.return_type

    fn ordered_comparison(self, token: Token, kind: string) -> string:
        let shown = self.records.shown(kind, source_types=true)
        let message = `Cannot compare {shown} with {shown}`
        let problem = self.records.order_problem(kind, self.active_generics)
        if problem is OrderProblem:
            self.error(token, 'E0300', message, note=problem.note, help=problem.help)
            return ''
        self.check_order_effects(kind, token, 'E0300', message)
        return 'bool'

    fn check_order_effects(self, kind: string, token: Token, code: string, message: string, seen: set[string] = {}) -> None:
        if self.records.base(kind) in ['tuple', 'tuple...']:
            for part in self.records.arguments(kind):
                self.check_order_effects(part, token, code, message, seen)
        else:
            let owner = self.records.root_method(kind, 'compare')
            if owner is ClassLayout and seen.add(owner.name):
                let method = owner.methods.get('compare')
                if method is ClassMethod:
                    let note = code == 'E0362' ? '' :
                               `'{owner.node.value}.compare' performs Blocking, and the runtime calls it where no handler can run`
                    let help = code == 'E0362' ? '' : 'Declare `fn compare(self, other: Self) -> int32`, or compare with a method of another name'
                    self.checked_methods.append(CheckedMethodUse(method.signature, token, code, message, note, help))
