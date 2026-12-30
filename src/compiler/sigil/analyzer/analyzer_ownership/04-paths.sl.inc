    fn binding_kind(self, declaration: Node) -> string:
        for binding in self.bindings:
            if binding.name == declaration.value and binding.scope == self.scope and binding.token.line == declaration.token.line and binding.token.column == declaration.token.column:
                return binding.type_name
        return ''

    fn report_unfinished(self, place: OwnedPlace, token: Token, ending: string, suspended: bool = false) -> None:
        if place.word != 'linear':
            return
        let names = self.finishing_methods(place.kind)
        for accessible in self.finishers.keys():
            let signature = self.finishers.get(accessible)
            if signature is not Signature or self.local_names.contains(accessible.split('.').get(0)):
                continue
            if signature.finish_parameter != '':
                for index in 0..signature.parameters.len():
                    if signature.parameters.get(index).value == signature.finish_parameter and signature.parameter_types.get(index) == place.kind and not names.contains(accessible):
                        names.append(accessible)
        let shown = self.records.shown(place.kind, source_types=true)
        let help = ''.join(['Nothing with @finishes ends a value of ', shown, ', so a plain `let` fits; or return it or store it'])
        if names.len() != 0:
            help := `Call {self.listed(names)}, return it, or store it in another value`
        else if place.kind.starts_with('$'):
            help := 'Call a method or a function with @finishes, return it, or store it in another value'
        else if self.records.base(place.kind) in ['Option', 'Union']:
            help := self.member_advice(place)
        if place.given_to != '':
            let owner = place.given_to
            let call = `{owner}({place.name})`
            help := ''.join([help, '. To give it to ', owner, ', call a function with @finishes(', place.name, ') that returns `', call, '`'])
        self.problem(place, token, 'E0394', `is not finished {ending}`, help=help, suspended=suspended)

    fn check_exit(self, token: Token, function_name: string, returned: bool) -> None:
        let ending = returned ? 'when this `return` leaves the function' : ''.join(['at the end of `', function_name, '`'])
        if function_name == '<handler>' and not returned:
            ending := 'at the end of this function'
        for place in self.places.values():
            if place.ended is None or place.held:
                self.report_unfinished(place, returned ? token : place.declared, ending)

    fn snapshot(self, source: map[string, OwnedPlace]) -> map[string, OwnedPlace]:
        let next: map[string, OwnedPlace] = {}
        for name in source.keys():
            let current = source.get(name)
            if current is OwnedPlace:
                let copied = OwnedPlace(current.name, current.kind, current.word, current.declared)
                copied.given_to := current.given_to
                copied.ended := current.ended
                copied.reason := current.reason
                copied.held := current.held
                copied.held_depth := current.held_depth
                next.set(name, copied)
        return next

    fn body(self, statements: list[Node], signature: Signature) -> bool:
        for node in statements:
            if self.result.unsupported is not None:
                return false
            if not self.statement(node, signature):
                return false
        return self.result.unsupported is None

    fn condition_name(self, condition: Node) -> string:
        return condition.kind == 'Identifier' ? ''.join(['`', condition.value, '`']) : 'this condition'

    # A shadowed declaration remains subject to exits, holds and finally.
    # Retain it under a key no source identifier can have until scope exit.
    fn hidden_key(self, place: OwnedPlace) -> string:
        return `@{place.name}:{place.declared.line}:{place.declared.column}`

    fn bind_name(self, name: string) -> None:
        let outer = self.places.remove(name)
        if outer is OwnedPlace:
            self.places.set(self.hidden_key(outer), outer)
        self.local_names.add(name)

    fn outside_key(self, place: OwnedPlace, outer: map[string, OwnedPlace]) -> string:
        let named = outer.get(place.name)
        if named is OwnedPlace and named.declared == place.declared:
            return place.name
        let hidden = self.hidden_key(place)
        return outer.contains(hidden) ? hidden : ''

    fn branch(self, statements: list[Node], signature: Signature, before: map[string, OwnedPlace],
              token: Token, reason: string, bound: list[Node] = []) -> Option[OwnershipPath]:
        self.places := self.snapshot(before)
        let names = self.local_names
        let scoped: set[string] = {}
        for name in names:
            scoped.add(name)
        self.local_names := scoped
        for binding in bound:
            self.bind_name(binding.value)
        let reaches_end = self.body(statements, signature)
        self.local_names := names
        if not reaches_end:
            return None
        let after: map[string, OwnedPlace] = {}
        for place in self.places.values():
            let key = self.outside_key(place, before)
            if key == '':
                if place.ended is None or place.held:
                    self.report_unfinished(place, place.declared, 'at the end of its block')
            else:
                after.set(key, place)
        return OwnershipPath(after, token, reason)

    fn conditional(self, node: Node, signature: Signature) -> bool:
        let paths: list[OwnershipPath] = []
        let next = self.snapshot(self.places)
        let has_else = false
        let otherwise = 'when no condition of this `if` is true'
        for arm in node.children:
            self.places := self.snapshot(next)
            let suffix = 'when this `else` runs'
            let body = arm.children
            if arm.kind == 'ElseStatement':
                has_else := true
            else:
                let condition = arm.children.get(0)
                self.expression(condition, 'read')
                next := self.snapshot(self.places)
                let name = self.condition_name(condition)
                suffix := `when {name} is true`
                if node.children.len() == 1:
                    otherwise := `when {name} is false`
                body := arm.children.get(1).children
            let path = self.branch(body, signature, next, arm.token, suffix)
            if path is OwnershipPath:
                paths.append(path)
            if self.result.unsupported is not None:
                return false
        if not has_else:
            paths.append(OwnershipPath(next, node.children.get(node.children.len() - 1).token, otherwise))
        return self.merge_paths(paths)

    fn literal_result_pattern(self, node: Node) -> string:
        if node.kind == 'WildcardPattern':
            return '_'
        if node.kind == 'NoneLiteral':
            return 'None'
        if node.kind in ['IntegerLiteral', 'BooleanLiteral', 'IdentifierPattern']:
            return node.value
        if node.kind == 'ResultPattern' and node.children.len() == 1:
            let payload = self.literal_result_pattern(node.children.get(0))
            return payload == '' ? '' : `{node.value}({payload})`
        return ''

    fn merge_paths(self, paths: list[OwnershipPath]) -> bool:
        if paths.len() == 0:
            return false
        self.places := self.snapshot(paths.get(0).places)
        for name in self.places.keys():
            let joined = self.places.get(name)
            if joined is not OwnedPlace:
                continue
            let open: Option[OwnershipPath] = None
            for path in paths:
                let place = path.places.get(name)
                if place is OwnedPlace:
                    if (place.ended is None or place.held) and open is None:
                        open := path
                    # A finished value dominates a held value, otherwise the
                    # outermost handler determines when the hold is released.
                    if place.ended is not None and (joined.ended is None or
                        joined.held and (not place.held or place.held_depth < joined.held_depth)):
                        joined.ended := place.ended
                        joined.reason := place.reason
                        joined.held := place.held
                        joined.held_depth := place.held_depth
            if joined.ended is not None and not joined.held and open is OwnershipPath:
                self.report_unfinished(joined, open.token, open.reason)
        return self.result.unsupported is None

    fn exit_inner_loop(self, node: Node) -> bool:
        if self.loops.len() == 0:
            self.unknown(node.token)
            return false
        let repeats = node.kind == 'ContinueStatement'
        let reason = repeats ? 'when this `continue` runs' : 'when this `break` runs'
        self.travel(OwnershipPath(self.snapshot(self.places), node.token, reason), self.loops.len(), false, repeats)
        return false

    fn repeat_loop(self, node: Node, signature: Signature) -> bool:
        let bounded = node.kind == 'ForStatement'
        let body = node.children.get(bounded ? 2 : 1).children
        let condition = bounded ? [] : node.children.get(0).children
        let targets: list[Node] = bounded ? self.bound_names(node.children.get(0)) : []
        if bounded:
            let source = node.children.get(1)
            self.expression(source, 'part')
            if targets.len() > 0:
                self.stored_names(source, source, false)
            if self.result.unsupported is not None:
                return false
            if self.iterator_sites.contains(purity_site(node)):
                # A cursor error can reach the nearest catch or escape the function.
                self.fail(node, 'the iterator of this loop')
                self.travel(OwnershipPath(self.snapshot(self.places), node.token, 'when the iterator of this loop fails'), -1, false, false)
        let first = self.snapshot(self.places)
        let cycle = OwnershipLoop(first)
        self.loops.append(cycle)
        if condition.len() != 0:
            self.expression(condition.get(0), 'read')
        let entry = self.snapshot(self.places)
        let path = self.branch(body, signature, entry, node.token, 'when a turn of the loop ends', bound=targets)
        let _ = self.loops.pop()
        if path is OwnershipPath:
            cycle.turns.insert(0, path)
        if self.result.unsupported is not None:
            return false
        let optional = bounded or condition.len() > 0
        if optional:
            cycle.breaks.insert(0, OwnershipPath(entry, node.token, 'when the loop ends'))
        # A loop can turn either by reaching its end or via continue.
        # Join these marks without requiring the paths to agree. A broken
        # obligation for one declaration does not end control flow.
        let turns: map[string, OwnedPlace] = {}
        for turn in cycle.turns:
            for key, place in turn.places:
                let original = first.get(key)
                if original is not OwnedPlace or original.ended is not None or place.ended is None:
                    continue
                let prior = turns.get(key)
                if prior is not OwnedPlace or prior.held and (not place.held or place.held_depth < prior.held_depth):
                    turns.set(key, place)
        for key, place in turns:
            let ended = place.ended
            if ended is not Token:
                continue
            if not place.held:
                let witness = OwnedPlace(place.name, place.kind, place.word, place.declared)
                self.problem(witness, ended, 'E0395', `is {place.reason} in a loop that can run again`)
                continue
            let read = cycle.reads.get(key)
            if read is Token:
                self.problem(place, read, 'E0395', `cannot be used in the next turn of the loop after {place.reason}`)
            if optional:
                cycle.breaks.get(0).places.set(key, place)
        return self.merge_paths(cycle.breaks)
