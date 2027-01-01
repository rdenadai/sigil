    # The subset of contents which supplies the value itself, rather than
    # a value held inside a literal or an Ok/Err wrapper.
    fn passed(self, value: Node) -> list[Node]:
        let found: list[Node] = []
        let pending = [value]
        loop pending.len() > 0:
            let part = pending.pop()
            if part is not Node:
                break
            if part.kind == 'Identifier':
                if self.places.get(part.value) is not None:
                    found.append(part)
            else if part.kind == 'TernaryExpression':
                pending.append(part.children.get(1))
                pending.append(part.children.get(2))
            else if part.kind in ['MatchExpression', 'MatchStatement']:
                for index in 1..part.children.len():
                    let arm = part.children.get(index)
                    pending.append(arm.children.get(arm.children.len() - 1))
            else if part.kind == 'HandleExpression':
                pending.append(part.children.get(0))
            else if (part.kind in ['CoalesceExpression', 'CastExpression', 'TryExpression', 'NamedArgument', 'Parenthesized'] or
                     part.kind == 'CallExpression' and part.value in ['min', 'max', 'abs', 'spawn']):
                for child in part.children:
                    pending.append(child)
        return found

    # The call or operator uses earlier operands after the last one is ready.
    fn together(self, values: list[Node], position: string = 'read', call: Option[Node] = None,
                target: Option[Signature] = None, receiver: string = '') -> None:
        let ready: list[Node] = []
        for value in values:
            self.expression(value, position)
            for variable in self.passed(value):
                let place = self.places.get(variable.value)
                if place is OwnedPlace and place.ended is None:
                    ready.append(Node(variable.kind, variable.value, value.token, []))
        if call is Node and target is Signature:
            for omitted in self.defaults(call, target, values, ready, receiver):
                values.append(omitted)
        for variable in ready:
            let place = self.places.get(variable.value)
            if place is OwnedPlace and place.ended is not None:
                self.use(variable, 'read')

    fn distributed_finish(self, place: OwnedPlace, call: Node) -> bool:
        if not self.distributed_calls.contains(purity_site(call)):
            return false
        let message = ''.join(['would be finished by `', call.value, '` once for each member of the junction'])
        let advice = ''.join(['Evaluate the junction first, or loop over its values, and then call `', call.value, '` with one value'])
        self.problem(place, call.token, 'E0395', message, help=advice)
        return true

    fn call(self, node: Node, position: string, qualified: string = '') -> None:
        let target = self.local_names.contains(node.value) ? None : self.finishers.get(node.value)
        if qualified != '':
            target := self.finishers.get(qualified)
        if node.value == 'clone' and self.builtin_clone and target is None and not self.local_names.contains('clone') and node.children.len() == 1:
            let value = node.children.get(0)
            loop value.kind == 'Parenthesized' and value.children.len() == 1:
                value := value.children.get(0)
            if value.kind == 'Identifier':
                let place = self.places.get(value.value)
                if place is OwnedPlace:
                    self.use(value, 'read')
                    self.problem(place, node.token, 'E0395', `is {place.word} and cannot have a copy`)
                    return
        if target is None and not self.local_names.contains(node.value):
            if node.value in ['min', 'max', 'abs', 'spawn', 'Ok', 'Err']:
                let previous = self.running
                if node.value == 'spawn' and node.children.len() > 0:
                    self.running := node.children.get(0)
                let wrapped = node.value in ['Ok', 'Err']
                let role = position == 'part' ? 'part' : 'store'
                self.together(node.children, wrapped ? role : position)
                self.running := previous
                return
        if qualified == '' and self.places.get(node.value) is not None:
            self.use(node, 'read')
        let arguments: list[Node] = []
        for child in node.children:
            if child.kind != 'TypeArguments':
                arguments.append(child)
        self.together(arguments, call=node, target=target)
        if self.records.class_types.contains(node.value) and not self.local_names.contains(node.value):
            for argument in arguments:
                for variable in self.passed(argument):
                    let passed = self.places.get(variable.value)
                    if passed is OwnedPlace:
                        passed.given_to := node.value
        if target is Signature and target.finish_parameter != '':
            let index: int64 = 0
            for child in arguments:
                let named = child.kind == 'NamedArgument'
                let parameter = named ? child.value : index < target.parameters.len() ? target.parameters.get(index).value : ''
                if not named:
                    index += 1
                if parameter != target.finish_parameter:
                    continue
                let value = named ? child.children.get(0) : child
                loop value.kind == 'Parenthesized':
                    value := value.children.get(0)
                if value.kind != 'Identifier':
                    for variable in self.passed(value):
                        let place = self.places.get(variable.value)
                        if place is OwnedPlace:
                            let text = ''.join(['may be finished by `', node.value, '` here: call `', node.value, '` on the variable itself'])
                            self.problem(place, value.token, 'E0395', text)
                    continue
                let place = self.places.get(value.value)
                if place is OwnedPlace and place.ended is None:
                    if self.distributed_finish(place, node):
                        return
                    let running = self.running
                    if target.asynchronous and (running is not Node or running.token != node.token):
                        let text = ''.join(['is finished by `', node.value, '` only when the call runs: write `await` or `spawn` before the call'])
                        self.problem(place, node.token, 'E0395', text)
                        return
                    place.ended := node.token
                    place.reason := ''.join(['finished by `', node.value, '`'])

        if target is Signature:
            for performed in target.effects:
                self.performed(node.token, performed)

    fn hold(self, token: Token, reason: string, depth: int64 = -1) -> None:
        if self.result.unsupported is not None:
            return
        for place in self.places.values():
            if place.ended is not None and (not place.held or place.held_depth <= depth):
                continue
            if place.word == 'linear' and depth < 0:
                self.report_unfinished(place, token, `before {reason}`, suspended=true)
            else:
                place.held := true
                place.held_depth := depth
                place.ended := token
                place.reason := reason

    fn owned_protocols(self, kind: string) -> list[RecordLayout]:
        let protocols: list[RecordLayout] = []
        let bounds = kind.starts_with('$') ? self.active_generics.bounds.get(kind.slice(1, kind.len()), []) : [kind]
        for bound in bounds:
            let required = self.records.protocol_layout(bound)
            if required is RecordLayout:
                protocols.append(required)
        return protocols

    fn owned_method(self, place: OwnedPlace, method: string) -> Option[Signature]:
        let selected: Option[Signature] = None
        let layout = self.records.class_layouts.get(self.records.base(place.kind))
        if layout is ClassLayout:
            for ancestor in layout.order:
                let owner = self.records.class_layouts.get(ancestor)
                if owner is ClassLayout:
                    let candidate = owner.methods.get(method)
                    if candidate is ClassMethod:
                        if candidate.signature.finish_parameter == 'self':
                            return candidate.signature
                        if selected is None:
                            selected := candidate.signature
        for required in self.owned_protocols(place.kind):
            let candidate = required.methods.get(method)
            if candidate is ClassMethod:
                if candidate.signature.finish_parameter == 'self':
                    return candidate.signature
                if selected is None:
                    selected := candidate.signature
        return selected

    fn safe_member(self, node: Node) -> None:
        let receiver = node.children.get(0)
        let selector = node.children.get(1)
        self.expression(receiver, 'read')
        let before = self.snapshot(self.places)
        let variable = receiver.kind == 'Identifier' ? self.places.get(receiver.value) : None
        if variable is OwnedPlace and self.records.base(variable.kind) == 'Option':
            let inner = self.records.arguments(variable.kind).get(0)
            self.read_member(Node('ClassMemberAccess', receiver.value, receiver.token, [selector]), optional_kind=inner)
            # A missing receiver has nothing to finish. Only argument moves
            # can differ between the two paths.
            let after = self.places.get(receiver.value)
            if after is OwnedPlace:
                before.set(receiver.value, after)
        else if selector.kind == 'CallExpression':
            self.together(selector.children)
        else if selector.children.len() != 0:
            self.unknown(selector.token)
            return
        let absent = OwnershipPath(before, node.token, 'when the value before `?.` is None')
        let present = OwnershipPath(self.places, node.token, 'when it is not None')
        let _ = self.merge_paths([absent, present])

    fn stores_argument(self, family: string, name: string) -> bool:
        return (family == 'list' and name in ['append', 'insert', 'set'] or family == 'set' and name == 'add' or
                family in ['array', 'map'] and name == 'set')

    # A receiver without an ownership mark can still store a linear
    # argument or run a default which consumes it.
    fn indirect_member(self, member: Node) -> None:
        let kind = self.member_receivers.get(purity_site(member), '')
        let target = self.owned_method(OwnedPlace('', kind, '', member.token), member.value)
        let arguments: list[Node] = []
        for child in member.children:
            if child.kind != 'TypeArguments':
                arguments.append(child)
        let storing = self.stores_argument(self.records.base(kind), member.value)
        self.together(arguments, storing ? 'store' : 'read', call=member, target=target)
        if target is Signature:
            for performed in target.effects:
                self.performed(member.token, performed)

    fn read_member(self, node: Node, optional_kind: string = '') -> None:
        self.use(node, 'read')
        if node.children.len() != 1:
            self.unknown(node.token)
            return
        let member = node.children.get(0)
        let namespace = node.value
        let direct = true
        loop member.kind != 'CallExpression':
            if member.children.len() == 0:
                return
            namespace := `{namespace}.{member.value}`
            direct := false
            member := member.children.get(0)
        let place = self.places.get(node.value)
        if place is not OwnedPlace:
            let key = `{namespace}.{member.value}`
            if not self.local_names.contains(node.value) and self.finishers.contains(key):
                let previous = self.running
                if previous is Node and previous.token == node.token:
                    self.running := member
                self.call(member, 'read', qualified=key)
                self.running := previous
            else:
                self.indirect_member(member)
            return
        if not direct:
            self.indirect_member(member)
            return
        let selected = optional_kind == '' ? place : OwnedPlace(place.name, optional_kind, place.word, place.declared)
        let family = self.records.base(selected.kind)
        let builtin = family in ['list', 'set', 'array', 'map']
        let storing = self.stores_argument(family, member.value)
        let method = self.owned_method(selected, member.value)
        let arguments: list[Node] = []
        for child in member.children:
            if child.kind != 'TypeArguments':
                arguments.append(child)
        self.together(arguments, storing ? 'store' : 'read', call=member, target=method, receiver=node.value)
        let receiver = self.places.get(node.value)
        if receiver is not OwnedPlace:
            return
        if receiver.ended is not None:
            # The receiver is needed when the last written argument is
            # ready. Omitted defaults are evaluated at the method token.
            let count = member.children.len()
            let anchor = count == 0 ? member.token : member.children.get(count - 1).token
            self.use(Node('Identifier', node.value, anchor, []), 'read')
            return
        if member.value == 'clone' and (builtin or self.records.has_core_method(selected.kind, 'clone')):
            self.problem(place, node.token, 'E0395', `is {place.word} and cannot have a copy`)
            return
        if builtin:
            return
        if method is not Signature:
            return
        if method.finish_parameter == 'self':
            if self.distributed_finish(receiver, member):
                return
            let running = self.running
            if method.asynchronous and (running is not Node or running.token != node.token):
                let text = ''.join(['is finished by `', member.value, '` only when the call runs: write `await` or `spawn` before the call'])
                self.problem(receiver, member.token, 'E0395', text)
                return
            receiver.ended := member.token
            receiver.reason := ''.join(['finished by `', member.value, '`'])
        for performed in method.effects:
            self.performed(member.token, performed)

    fn pipe_expression(self, node: Node, position: string) -> None:
        let left = node.children.get(0)
        let right = node.children.get(1)
        let member = right.kind == 'ClassMemberAccess' or right.kind == 'IndexedCall' and right.children.len() == 1 or (
            right.kind == 'ReceiverMember' and right.children.get(0).kind == 'IndexExpression' and
            right.children.get(1).kind == 'ClassMemberAccess' and right.children.get(1).children.len() == 0)
        let lowered = member or right.kind in ['Identifier', 'CallExpression'] ?
            lower_pipe_stage(right, left, member ? right.token : node.token) : replace_pipe_placeholder(right, left)
        let previous = self.running
        if previous is Node and previous.token == node.token:
            self.running := lowered
        self.expression(lowered, position)
        self.running := previous
