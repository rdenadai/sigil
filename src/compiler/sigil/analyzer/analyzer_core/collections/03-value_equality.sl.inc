    fn hash_call(self, node: Node) -> string:
        if node.children.len() != 1 or node.children.get(0).kind == 'NamedArgument':
            self.error(node.token, 'E0306', 'hash expects exactly one value')
            return ''
        let operand = node.children.get(0)
        if operand.kind == 'SpreadExpression':
            self.error(node.token, 'E0381', 'hash cannot spread its argument')
            return ''
        if operand.kind == 'JunctionLiteral':
            self.error(node.token, 'E0305', 'A junction has no hash', help='Hash each of its values')
            return ''
        if (operand.kind == 'Identifier' and self.lookup(operand.value) < 0 and self.functions.get(operand.value) is None and
            self.imported_values.get(operand.value) is None and self.unresolved_name(operand.value)):
            self.error(node.token, 'E0361', `Undefined variable '{operand.value}'`)
            return ''
        let kind = self.expression_type(operand)
        if kind == '':
            return ''
        if self.records.junction(kind):
            self.error(node.token, 'E0305', 'A junction has no hash', help='Hash each of its values')
            return ''
        if not self.check_hashed_value(kind, node.token):
            return ''
        self.annotate(node, 'int64', '@provided-hash', kind)
        return 'int64'

    fn check_hashed_value(self, kind: string, token: Token) -> bool:
        # A function has a hash, though it cannot be a key of a map or an element of a set.
        if self.records.is_callable_kind(kind):
            return true
        let owner = self.records.root_method(kind, 'hash')
        if owner is ClassLayout:
            let method = owner.methods.get('hash')
            if method is ClassMethod and not self.check_derived_use(kind, owner, method, token):
                return false
        let issue = self.records.hash_issue(kind, token, 'Hashed value')
        if issue is AnalysisIssue:
            let _ = self.annotation_issue(issue)
            return false
        let signature = self.current_signature
        if signature is Signature and kind.contains('$') and not signature.hash_uses.contains(kind):
            signature.hash_uses.append(kind)
        return true

    fn equality_member(self, member: Node, receiver: string) -> string:
        let hashing = member.value == 'hash'
        let parameters = hashing ? [] : [Node('Parameter', 'other', member.token, [])]
        let types = hashing ? [] : [receiver]
        let result_kind = hashing ? 'int64' : 'bool'
        let signature = Signature(member.value, member.token, parameters, types, result_kind, [], self.empty_generics)
        signature.native_intrinsic := member.value
        if hashing:
            if not self.check_hashed_value(receiver, member.token):
                return ''
        else if not self.supports_comparing_tasks(receiver, member.token) or not self.require_equality(receiver, member.token):
            return ''
        let spread = not hashing and member.children.len() == 1 and member.children.get(0).kind == 'SpreadExpression'
        let result = spread ? self.single_operand_spread(member, receiver, signature) : self.call_signature(member, signature, '')
        self.annotate(member, result, hashing ? '@provided-hash' : '@provided-equals', receiver)
        return result
