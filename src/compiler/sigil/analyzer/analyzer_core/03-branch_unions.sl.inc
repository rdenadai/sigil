    fn join_disjoint_branches(self, kinds: list[string], token: Token) -> string:
        let parts = self.records.arguments(self.records.union_type(kinds))
        let remaining: list[string] = []
        for kind in parts:
            if kind == 'Unknown' or kind.contains('$'):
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
