    fn effect_identity(self, name: string) -> string:
        let known = self.catalog.get(name)
        return known is EffectOperations ? known.canonical : name

    fn performed(self, token: Token, name: string) -> None:
        if name == 'Blocking':
            return
        let identity = self.effect_identity(name)
        let required: list[string] = []
        let display = name
        for definition in self.catalog.values():
            if definition.canonical == identity:
                display := definition.name
                for operation in definition.operations.keys():
                    required.append(operation)
                break
        let text = ''.join(['a call that performs `', display, '`'])
        self.hold_for(token, text, identity, required)

    # The outermost handler needed to cover the operation set determines
    # the point at which the continuation can no longer run twice.
    fn hold_for(self, token: Token, text: string, name: string, operations: list[string]) -> None:
        let pending = operations
        let depth = self.handlers.len()
        loop depth > 0 and pending.len() > 0:
            depth -= 1
            let covered = self.handlers.get(depth).operations.get(name)
            let remaining: list[string] = []
            for operation in pending:
                if covered is None or not (covered ?? {}).contains(operation):
                    remaining.append(operation)
            if remaining.len() == 0:
                self.hold(token, text, depth)
                return
            pending := remaining
        self.outward.append((token, text, name, pending))
        self.hold(token, text)

    fn handle_expression(self, node: Node, position: string) -> None:
        let coverage = HandlerCoverage()
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            let reference = clause.children.get(clause.children.len() - 2)
            let _ = coverage.add(self.effect_identity(reference.value), reference.children.get(0).value)
        self.handlers.append(coverage)
        self.expression(node.children.get(0), position)
        self.handlers.pop()
        for place in self.places.values():
            if place.held and place.held_depth == self.handlers.len():
                place.held := false
                place.held_depth := -1
                place.reason := ''
                place.ended := None
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            let inner = self.nested_walker()
            for parameter in clause.children.get(clause.children.len() - 1).children:
                inner.local_names.add(parameter.value)
            let body: list[Node] = []
            let count = clause.children.len() - 2
            for offset in 0..count:
                body.append(clause.children.get(offset))
            let handler = Signature('<handler>', clause.token, [], [], 'none', body, GenericParameters())
            let checked = inner.run(handler)
            self.include_nested(checked)
            if checked.unsupported is not None:
                return
            for (token, text, name, operations) in inner.outward:
                self.hold_for(token, text, name, operations)

    fn nested_walker(self) -> OwnershipWalker:
        let inner = OwnershipWalker(self.finishers, self.bindings, self.scope, self.records, self.builtin_clone,
                                    self.member_receivers, self.iterator_sites, self.catalog, self.distributed_calls)
        inner.enclosing := self.snapshot(self.enclosing)
        for key, place in self.places:
            if key == place.name:
                inner.enclosing.set(place.name, place)
        for name in self.local_names:
            if self.places.get(name) is None:
                inner.enclosing.remove(name)
                inner.local_names.add(name)
        return inner
