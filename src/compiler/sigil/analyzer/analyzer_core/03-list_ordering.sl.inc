    fn sort_key_type(self, argument: Node, element: string) -> string:
        let key = collection_argument(argument)
        if key.kind == 'LambdaExpression' and key.children.get(0).children.len() != 1:
            self.error(argument.token, 'E0307', `list.sort expects a function with one parameter as 'by'`)
            return ''
        if key.kind == 'Identifier' and self.lookup(key.value) < 0:
            let index = self.functions.get(key.value, -1)
            let signature = index < 0 ? self.imported_functions.get(key.value) : self.signatures.get(index)
            if signature is Signature:
                if signature.effects.len() > 0:
                    self.error(argument.token, 'E0375', `list.sort needs a 'by' without effects`)
                    return ''
                self.checked_methods.append(CheckedMethodUse(signature, argument.token, 'E0375', `list.sort needs a 'by' without effects`))
        let expected = self.records.apply_type('Callable', [element, ''])
        let callback = self.expression_type(key, expected)
        if callback == '':
            return ''
        let parts = self.records.arguments(callback)
        if not self.records.is_callable_kind(callback) or parts.len() != 2:
            self.error(argument.token, 'E0307', `list.sort expects a function with one parameter as 'by'`)
            return ''
        if callable_effects(callback).len() != 0:
            self.error(argument.token, 'E0375', `list.sort needs a 'by' without effects`)
            return ''
        if parts.get(0) != element:
            let wanted = self.records.apply_type('Callable', [element, parts.get(1)])
            self.error(argument.token, 'E0307', `Argument 1 expects {self.records.shown(wanted)}, got {self.records.shown(callback)}`)
            return ''
        return parts.get(1)

    fn list_sort(self, node: Node, member: Node, receiver: string, element: string, binding: int64) -> string:
        return match sort_arguments(member):
            Ok(arguments) => self.check_list_sort(node, member, receiver, element, binding, arguments)
            Err(issue) => self.annotation_issue(issue)

    fn check_list_sort(self, node: Node, member: Node, receiver: string, element: string, binding: int64,
                       arguments: SortArguments) -> string:
        let callback = arguments.callback
        let key = callback is Node ? self.sort_key_type(callback, element) : element
        if key == '':
            return ''
        let kind = self.records.shown(key)
        let message = callback is Node ? `list.sort cannot order by type {kind}` : `list.sort does not support element type {kind}`
        if not self.check_list_order(key, member.token, message):
            return ''
        let descending = arguments.descending
        if descending is Node:
            let value = collection_argument(descending)
            let actual = self.expression_type(value, 'bool')
            if actual == '':
                return ''
            if not self.can_store('bool', actual, value):
                let position = callback is Node ? 2 : 1
                self.error(value.token, 'E0307', `Argument {position} expects bool, got {self.records.shown(actual)}`)
                return ''
        self.annotate(member, 'none', '@collection', receiver, variant='sort')
        self.annotate(node, 'none', binding_index=binding)
        return 'none'

    fn list_search(self, node: Node, member: Node, receiver: string, element: string, binding: int64) -> string:
        let message = `list.search does not support element type {self.records.shown(element)}`
        if not self.check_list_order(element, member.token, message):
            return ''
        let value = Node('Parameter', 'value', member.token, [Node('TypeAnnotation', '', member.token, [])])
        let option = self.records.apply_type('Option', ['int64'])
        let signature = Signature('list.search', member.token, [value], [element], option, [], self.empty_generics)
        let result = self.call_signature(member, signature, '')
        self.annotate(member, result, '@collection', receiver, variant='search')
        self.annotate(node, result, binding_index=binding)
        return result

    fn check_list_order(self, kind: string, token: Token, message: string) -> bool:
        let problem = self.records.order_problem(kind, self.active_generics)
        if problem is OrderProblem:
            if kind.contains('$'):
                self.skip(token)
            else:
                self.error(token, 'E0300', message, note=problem.note, help=problem.help)
            return false
        self.check_order_effects(kind, token, 'E0300', message)
        return true
