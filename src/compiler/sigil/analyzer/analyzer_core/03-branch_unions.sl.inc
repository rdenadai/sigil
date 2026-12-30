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

    fn join_disjoint_branches(self, kinds: list[string], token: Token) -> string:
        let parts = self.records.arguments(self.records.union_type(kinds))
        let remaining: list[string] = []
        for kind in parts:
            if kind == 'Unknown':
                self.skip(token)
                return ''
            let covered = false
            for other in parts:
                let rounded = kind == 'int32' and other == 'float32' or kind == 'int64' and other == 'float64'
                if kind != other and not rounded and self.records.accepts(other, kind) and not self.records.accepts(kind, other):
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
