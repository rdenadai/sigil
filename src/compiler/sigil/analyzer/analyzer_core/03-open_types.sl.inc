    # src/analyzer/open_types.py. An empty literal can take a type from a
    # sibling. Keep that slot distinct from Unknown in a partial Result.
    fn is_open(self, kind: string) -> bool:
        return kind.contains('@open')

    fn close_type(self, kind: string, other: string) -> string:
        if not self.is_open(kind) or kind == other or other == '@open':
            return kind
        if kind == '@open':
            return other
        let base = self.records.base(kind)
        let target = self.records.base(other)
        if kind == 'set[@open]' and target == 'map':
            return other
        let parts = self.records.arguments(kind)
        let given = self.records.arguments(other)
        if base == 'Option' and target != 'Option':
            return self.records.apply_type(base, [self.close_type(parts.get(0), other)])
        let repeated = base == 'tuple' and target == 'tuple...'
        if not repeated and (base != target or parts.len() != given.len()):
            return kind
        let closed: list[string] = []
        for index in 0..parts.len():
            closed.append(self.close_type(parts.get(index), given.get(repeated ? 0 : index)))
        return self.records.apply_type(base, closed)

    # Close compatible partial shapes first. Do not pick the first list in
    # a union, since a second list in a later arm may make it ambiguous.
    fn common_open_types(self, kinds: list[string]) -> list[string]:
        let waiting: list[string] = []
        let closed: list[string] = []
        for kind in kinds:
            if not self.is_open(kind):
                if kind != 'none':
                    closed.append(kind)
                continue
            let found = false
            for index in 0..waiting.len():
                let other = waiting.get(index)
                let merged = self.close_type(other, kind)
                if merged == self.close_type(kind, other):
                    waiting.set(index, merged)
                    found := true
                    break
            if not found:
                waiting.append(kind)
        for kind in waiting:
            if not self.is_open(kind):
                closed.append(kind)
        if closed.len() > 1:
            let joined = self.join_match_types(closed)
            if joined != '':
                return [joined]
        return closed

    fn fitting_open_types(self, kind: string, choices: list[string]) -> list[string]:
        let fitting: list[string] = []
        for choice in choices:
            let target = choice
            loop self.records.base(target) == 'Option':
                target := self.records.arguments(target).get(0)
            if self.records.base(target) == 'Union':
                for part in self.fitting_open_types(kind, self.records.arguments(target)):
                    if not fitting.contains(part):
                        fitting.append(part)
                continue
            let closed = self.close_type(kind, target)
            if not self.is_open(closed) and self.records.accepts(target, closed) and not fitting.contains(target):
                fitting.append(target)
        if fitting.len() > 1:
            let joined = self.join_match_types(fitting)
            if joined != '':
                return [joined]
        return fitting
