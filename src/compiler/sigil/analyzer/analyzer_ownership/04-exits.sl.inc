    # ownership/paths.py. A destination is the active loop depth, or -1
    # for a function exit. Failure paths stop at the nearest live catch.
    fn travel(self, path: OwnershipPath, destination: int64, failure: bool, again: bool) -> None:
        let index = self.tries.len()
        loop index > 0:
            index -= 1
            let frame = self.tries.get(index)
            if destination > frame.loop_depth:
                break
            if not (failure and frame.catches) and not frame.cleans:
                continue
            self.check_leaving(path, frame.before)
            if failure and frame.catches:
                frame.failures.append(path)
            else:
                frame.leaving.append(OwnedExit(path, destination, failure, again))
            return
        if destination < 0:
            self.check_leaving(path, {})
            return
        let cycle = self.loops.get(destination - 1)
        self.check_leaving(path, cycle.outer)
        if again:
            cycle.turns.append(path)
        else:
            cycle.breaks.append(path)

    fn check_leaving(self, path: OwnershipPath, outer: map[string, OwnedPlace]) -> None:
        let remaining: map[string, OwnedPlace] = {}
        for place in path.places.values():
            let key = self.outside_key(place, outer)
            if key == '':
                if place.ended is None or place.held:
                    self.report_unfinished(place, path.token, path.reason)
            else:
                remaining.set(key, place)
        path.places := remaining

    fn catches_all(self, pattern: Node) -> bool:
        if pattern.kind in ['Identifier', 'IdentifierPattern', 'WildcardPattern']:
            return true
        if pattern.kind in ['BindingPattern', 'OrPattern'] or pattern.kind == 'ResultPattern' and pattern.value == 'Err':
            for child in pattern.children:
                if self.catches_all(child):
                    return true
        return false

    fn try_statement(self, node: Node, signature: Signature) -> bool:
        let frame = OwnedTry(self.snapshot(self.places), self.loops.len())
        let cleanup: Option[Node] = None
        for clause in node.children:
            if clause.kind == 'CatchClause':
                frame.catches := true
            if clause.kind == 'FinallyClause':
                frame.cleans := true
                cleanup := clause
        self.tries.append(frame)
        let paths: list[OwnershipPath] = []
        let body = self.branch(node.children.get(0).children, signature, frame.before, node.token, 'when the `try` block ends')
        if body is OwnershipPath:
            paths.append(body)
        if frame.catches:
            frame.catches := false
            let caught = frame.before
            if frame.failures.len() > 0 and self.merge_paths(frame.failures):
                caught := self.snapshot(self.places)
            let exhaustive = false
            for clause in node.children:
                if clause.kind != 'CatchClause':
                    continue
                exhaustive := exhaustive or clause.children.len() == 1 or self.catches_all(clause.children.get(0))
                let statements = clause.children.get(clause.children.len() - 1).children
                let bound: list[Node] = clause.children.len() == 1 ? [] : self.bound_names(clause.children.get(0))
                let anchor = statements.len() == 0 ? clause.token : statements.get(0).token
                if statements.len() > 0 and statements.get(0).kind == 'OwnedDeclaration':
                    anchor := statements.get(0).children.get(0).token
                let handled = self.branch(statements, signature, caught, anchor, 'when an error is caught', bound=bound)
                if handled is OwnershipPath:
                    paths.append(handled)
            if frame.failures.len() > 0 and not exhaustive:
                self.travel(OwnershipPath(caught, node.token, 'when no `catch` takes the error'), -1, false, false)
        let reaches_end = self.merge_paths(paths)
        self.tries.pop()
        if cleanup is not Node:
            return reaches_end
        return self.clean(cleanup, signature, frame, reaches_end)

    # Visit finally only once. Propagate the marks it changes to each exit,
    # leaving all other marks specific to the path that entered it.
    fn clean(self, clause: Node, signature: Signature, frame: OwnedTry, reaches_end: bool) -> bool:
        if not reaches_end and frame.leaving.len() == 0:
            return false
        let ended = self.places
        let before = self.snapshot(reaches_end ? ended : frame.leaving.get(0).path.places)
        for item in frame.leaving:
            for key, place in item.path.places:
                let previous = before.get(key)
                if place.ended is not None and (previous is not OwnedPlace or previous.ended is None or
                    previous.held and (not place.held or place.held_depth < previous.held_depth)):
                    before.set(key, place)
        let after = self.branch(clause.children, signature, before, clause.token, 'when the `finally` block ends')
        if after is not OwnershipPath:
            return false
        for key, place in after.places:
            let prior = before.get(key)
            if prior is OwnedPlace and (prior.ended != place.ended or prior.held_depth != place.held_depth):
                if reaches_end:
                    ended.set(key, place)
                for item in frame.leaving:
                    item.path.places.set(key, place)
        for item in frame.leaving:
            self.travel(item.path, item.destination, item.failure, item.again)
        self.places := ended
        return reaches_end
