    fn bound_names(self, node: Node) -> list[Node]:
        let names: list[Node] = []
        let pending = [node]
        loop pending.len() > 0:
            let part = pending.pop()
            if part is not Node:
                break
            if part.kind in ['Identifier', 'IdentifierPattern', 'BindingPattern', 'RestPattern'] and part.value != '_':
                names.append(part)
            for child in part.children:
                pending.append(child)
        return names

    fn binds_whole(self, pattern: Node) -> bool:
        if pattern.kind in ['Identifier', 'IdentifierPattern', 'BindingPattern']:
            return pattern.value != '_'
        if pattern.kind in ['TypePattern', 'OrPattern']:
            for child in pattern.children:
                if self.binds_whole(child):
                    return true
        return false

    fn side_by_side(self, source: Node, pattern: Node) -> bool:
        if source.kind != 'TupleLiteral' or pattern.kind != 'TuplePattern' or source.children.len() != pattern.children.len():
            return false
        for child in source.children:
            if child.kind == 'SpreadExpression':
                return false
        for child in pattern.children:
            if child.kind == 'RestPattern':
                return false
        return true

    fn second_names(self, source: Node, pattern: Node, site: Node) -> None:
        if self.side_by_side(source, pattern):
            for index in 0..source.children.len():
                self.second_names(source.children.get(index), pattern.children.get(index), site)
            return
        if self.bound_names(pattern).len() == 0:
            return
        if self.binds_whole(pattern) or site.token == source.token:
            for variable in self.passed(source):
                self.use(Node('Identifier', variable.value, site.token, []), 'alias')
        self.stored_names(source, site, false)

    fn stored_names(self, source: Node, site: Node, inside: bool) -> None:
        if source.kind == 'Identifier' and inside:
            self.use(Node('Identifier', source.value, site.token, []), 'alias')
            return
        let is_literal = source.kind in ['TupleLiteral', 'MapLiteral', 'ListLiteral', 'ArrayLiteral', 'SetLiteral', 'RecordLiteral', 'MatrixLiteral', 'MapEntry']
        let wrapper = source.kind == 'CallExpression' and source.value in ['Ok', 'Err']
        if is_literal or wrapper or source.kind in ['Parenthesized', 'NamedArgument', 'TryExpression', 'CoalesceExpression', 'CastExpression']:
            for child in source.children:
                self.stored_names(child, site, inside or is_literal or wrapper)
        else if source.kind == 'TernaryExpression':
            self.stored_names(source.children.get(1), site, inside)
            self.stored_names(source.children.get(2), site, inside)

    fn taken_apart(self, source: Node, pattern: Node) -> None:
        if self.side_by_side(source, pattern):
            for index in 0..source.children.len():
                self.taken_apart(source.children.get(index), pattern.children.get(index))
        else if self.binds_whole(pattern):
            self.expression(source, 'alias')
        else:
            self.expression(source, 'part')
            self.second_names(source, pattern, source)

    fn assign_name(self, target: Node, node: Node) -> None:
        self.use(target, 'read')
        let place = self.places.get(target.value)
        if place is OwnedPlace:
            self.problem(place, node.token, 'E0395', `is {place.word} and cannot get another value`)

    fn match_paths(self, node: Node, signature: Option[Signature] = None, position: string = 'read') -> bool:
        let subject = node.children.get(0)
        self.expression(subject, 'part')
        let paths: list[OwnershipPath] = []
        for index in 1..node.children.len():
            let arm = node.children.get(index)
            let pattern = arm.children.get(0)
            self.second_names(subject, pattern, pattern)
            let names = self.local_names
            self.local_names := {}
            for name in names:
                self.local_names.add(name)
            let hidden: map[string, OwnedPlace] = {}
            for bound in self.bound_names(pattern):
                self.local_names.add(bound.value)
                let place = self.places.remove(bound.value)
                if place is OwnedPlace:
                    hidden.set(bound.value, place)
                    self.places.set(self.hidden_key(place), place)
            let text = self.literal_result_pattern(pattern)
            let reason = text == '' ? 'when the match takes this arm' : ''.join(['when the match takes `', text, '`'])
            let body = arm.children.get(arm.children.len() - 1)
            let unmatched = self.snapshot(self.places)
            if arm.children.len() == 3:
                self.expression(arm.children.get(1), 'read')
            let before = self.snapshot(self.places)
            let path: Option[OwnershipPath] = None
            if signature is Signature:
                let contents = body.kind == 'Block' ? body.children : [body]
                path := self.branch(contents, signature, before, arm.token, reason)
            else:
                self.expression(body, position)
                path := OwnershipPath(self.snapshot(self.places), arm.token, reason)
            self.local_names := names
            for place in hidden.values():
                let key = self.hidden_key(place)
                before.set(place.name, before.remove(key) ?? place)
                unmatched.set(place.name, unmatched.remove(key) ?? place)
                if path is OwnershipPath:
                    path.places.set(place.name, path.places.remove(key) ?? place)
            if path is OwnershipPath:
                paths.append(path)
            self.places := before
            if arm.children.len() == 3 and not irrefutable(pattern):
                let guard = arm.children.get(1).token
                let skipped = text == '' ? 'when the value does not match the pattern' : ''.join(['when the value does not match `', text, '`'])
                let _ = self.merge_paths([OwnershipPath(before, guard, 'when the guard is false'), OwnershipPath(unmatched, guard, skipped)])
            if self.result.unsupported is not None:
                return false
        return self.merge_paths(paths)
