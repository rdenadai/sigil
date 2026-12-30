    fn fact_name(self, fact: Fact) -> string:
        let subject = self.flow.variables.get(fact.subject, fact.subject)
        let path = ', '.join(fact.path)
        return `{fact.kind} {subject} {path} {fact.method} {fact.condition} {fact.condition_method}`

    fn ordered_causes(self, fact: Fact, causes: list[Cause]) -> list[Cause]:
        let ordered: list[Cause] = []
        for cause in causes:
            let index: int64 = 0
            loop index < ordered.len() and not before(fact, cause, fact, ordered.get(index)):
                index += 1
            ordered.insert(index, cause)
        return ordered

    # A recursive edge can be the first explanation of a fact. Follow
    # alternate causes until a statement accounts for it without a call.
    fn chain(self, start: Cause, others: list[Cause]) -> list[Cause]:
        let pending: list[list[Cause]] = []
        for other in others:
            if other != start:
                pending.append([other])
        pending.append([start])
        let visited: list[Cause] = []
        let seen: map[string, list[Fact]] = {}
        loop pending.len() != 0:
            let path = pending.pop() ?? [start]
            let cause = path.get(path.len() - 1)
            if visited.contains(cause):
                continue
            visited.append(cause)
            if cause.callee == '':
                return path
            let unit = self.flow.frames.get(int64(cause.callee))
            let causes = self.ordered_causes(cause.fact, unit.facts.causes(cause.fact))
            if causes.len() == 0:
                return path
            let followed = seen.get(cause.callee, [])
            if followed.contains(cause.fact):
                continue
            followed.append(cause.fact)
            seen.set(cause.callee, followed)
            let index = causes.len()
            loop index > 0:
                index -= 1
                pending.append([...path, causes.get(index)])
        return [start]

    fn first_of(self, frame: Frame) -> int64:
        let facts = frame.facts
        let choice: int64 = -1
        for index in 0..facts.found.len():
            let fact = facts.found.get(index)
            if (not_effect(fact) or fact.kind in ['bound', 'promise'] or
                frame.name == 'new' and fact.kind == 'parameter' and fact.subject == 'self'):
                continue
            if fact.kind == 'read' and facts.found.contains(Fact { kind: 'GlobalWrite', subject: fact.subject }):
                continue
            if choice < 0:
                choice := index
                continue
            let other = facts.found.get(choice)
            let candidate = self.ordered_causes(fact, facts.reasons.get(index)).get(0)
            let previous = self.ordered_causes(other, facts.reasons.get(choice)).get(0)
            if (before(fact, candidate, other, previous) or
                not before(other, previous, fact, candidate) and self.fact_name(fact) < self.fact_name(other)):
                choice := index
        return choice

    fn mutable_part(self, kind: string, unit: ModuleExports, seen: set[string]) -> bool:
        if not self.can_change(kind) or not seen.add(kind):
            return false
        let family = unit.layouts.base(kind)
        if family == 'range':
            return false
        if family in ['Option', 'Result', 'Union', 'tuple', 'tuple...', 'any', 'all']:
            for part in unit.layouts.arguments(kind):
                if self.mutable_part(part, unit, seen):
                    return true
            return false
        let enumeration = unit.layouts.enum_type(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                let arguments = unit.layouts.variant_arguments(enumeration, variant, kind)
                if arguments is list[string]:
                    let record_name = enumeration.records.get(variant, '')
                    let part = unit.layouts.apply_type(record_name, arguments)
                    if self.mutable_part(part, unit, seen):
                        return true
            return false
        let layout = unit.layouts.get(kind)
        if layout is RecordLayout and unit.layouts.protocol_layout(kind) is not RecordLayout:
            let bindings = unit.layouts.bindings(layout, kind)
            for field in layout.fields:
                if not field.kind.starts_with('$') and self.mutable_part(unit.layouts.substitute(field.kind, bindings), unit, seen):
                    return true
            for argument in unit.layouts.arguments(kind):
                if self.mutable_part(argument, unit, seen):
                    return true
            return false
        return true
