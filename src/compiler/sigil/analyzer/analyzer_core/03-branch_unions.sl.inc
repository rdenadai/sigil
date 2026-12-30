    # A protocol value has no concrete tag to retain inside a new union.
    # When a destination is known, box each branch independently instead.
    fn protocol_choice(self, expected: string, values: list[Node], kinds: list[string]) -> bool:
        let optional = self.records.base(expected) == 'Option'
        let payload = optional ? self.records.arguments(expected).get(0) : expected
        if expected == '' or self.records.protocol_layout(payload) is None or values.len() != kinds.len():
            return false
        let erased = false
        for kind in kinds:
            if kind == '' or kind == 'none':
                return false
            if optional and kind == expected or self.records.protocol_layout(kind) is RecordLayout:
                erased := true
        if not erased:
            return false
        for index in 0..kinds.len():
            if not self.can_store(expected, kinds.get(index), values.get(index)):
                return false
        return true

    # Assignment may round an integer. A branch join must preserve that
    # alternative even when the conversion happens inside another value.
    fn branch_rounds(self, kind: string, target: string) -> bool:
        if kind == target:
            return false
        let pending: list[tuple[string, string]] = [(kind, target)]
        loop pending.len() > 0:
            let (source, destination) = pending.get(pending.len() - 1)
            let _ = pending.pop()
            if source == destination:
                continue
            if source == 'int32' and destination == 'float32' or source == 'int64' and destination == 'float64':
                return true
            let wanted = self.records.base(destination)
            let given = self.records.base(source)
            if wanted == 'Option':
                let payload = given == 'Option' ? self.records.arguments(source).get(0) : source
                pending.append((payload, self.records.arguments(destination).get(0)))
            else if wanted in ['list', 'set', 'array'] and given == wanted:
                pending.append((self.records.arguments(source).get(0), self.records.arguments(destination).get(0)))
            else if wanted == 'map' and given == 'map' or wanted in ['tuple', 'tuple...'] and given in ['tuple', 'tuple...']:
                let values = self.records.arguments(source)
                let places = self.records.arguments(destination)
                for index in 0..values.len():
                    pending.append((values.get(index), places.get(wanted == 'tuple...' ? 0 : index)))
        return false

    fn branch_accepts(self, target: string, source: string) -> bool:
        if target == source:
            return true
        # Earlier siblings may already have formed a union. Each incoming
        # alternative needs at least one exact destination among its members.
        if self.records.base(source) == 'Union':
            for member in self.records.arguments(source):
                if not self.branch_accepts(target, member):
                    return false
            return true
        if self.records.base(target) == 'Union':
            for member in self.records.arguments(target):
                if self.branch_accepts(member, source):
                    return true
            return false
        return self.records.accepts(target, source) and not self.branch_rounds(source, target)

    fn join_disjoint_branches(self, kinds: list[string], token: Token) -> string:
        let parts = self.records.arguments(self.records.union_type(kinds))
        let remaining: list[string] = []
        for kind in parts:
            if kind == 'Unknown':
                self.skip(token)
                return ''
            let covered = false
            for other in parts:
                if (kind != other and self.records.accepts(other, kind) and not self.records.accepts(kind, other)
                    and not self.branch_rounds(kind, other)):
                    covered := true
                    break
            if not covered and kind.contains('?'):
                for other in parts:
                    if not other.contains('?') and self.records.same_extent_type(kind, other):
                        covered := true
            if not covered:
                remaining.append(kind)
        if remaining.len() == 1:
            return remaining.get(0)
        let result = self.records.union_type(remaining)
        let issue = self.records.union_issue(result, token)
        return issue is AnalysisIssue ? self.annotation_issue(issue) : result

    fn choice_arm_context(self, arm: Node, expected: string, hint: string) -> string:
        if hint != '':
            return hint
        if self.contextual_match(arm):
            return expected
        if self.records.base(expected) == 'Union' and arm.kind in ['ListLiteral', 'ArrayLiteral', 'MapLiteral', 'SetLiteral', 'TupleLiteral', 'RecordLiteral']:
            return expected
        return ''
