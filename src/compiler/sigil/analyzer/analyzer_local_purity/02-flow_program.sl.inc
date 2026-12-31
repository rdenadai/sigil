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
            if fact.kind == 'read' and (self.collecting_writers and self.writers.get(fact.subject) is None or
                facts.found.contains(Fact { kind: 'GlobalWrite', subject: fact.subject })):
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

    # A later importer can write through an alias returned by a function.
    # Scan the closed program before deciding whether a module read is pure.
    pub fn solve_reads(self, pending: list[PendingRead], home: string) -> None:
        self.collecting_writers := true
        let readers: list[Frame] = []
        for read in pending:
            readers.append(self.scan_body(read.signature, home, read.owner))
        for name, unit in self.units:
            if name.starts_with('std.') and name != home:
                continue
            for signature in unit.proof_functions.values():
                # Foreign bodies have no Sigil globals. Calls still account
                # for escapes of any arguments in scan_native.
                if signature.c_import_name != '' or signature.native_intrinsic != '':
                    continue
                let _ = self.scan_body(signature, name, '')
            for owner in unit.class_catalog.values():
                if owner.module_name != name:
                    continue
                for method in owner.methods.values():
                    if not method.is_abstract and method.derived == '':
                        let _ = self.scan_body(method.signature, name, owner.name)
            let initialization = self.flow.create('<module>')
            for node in unit.proof_initializers:
                if node.kind == 'DestructuringDeclaration':
                    let _ = self.scan_value(initialization, node, name)
                    continue
                if node.kind not in ['VariableDeclaration', 'ConstantDeclaration']:
                    self.flow_failed := true
                    return
                if node.children.len() == 0:
                    continue
                let last = node.children.get(node.children.len() - 1)
                if last.kind != 'TypeAnnotation':
                    let value = self.scan_value(initialization, last, name)
                    if value >= 0:
                        let cell = self.flow.outside(AliasRoot { kind: 'module', owner: `{name}:{node.value}` })
                        let _ = self.flow.arena.join(cell, value)
            initialization.done := true
            if self.flow_failed:
                return
        self.finish_flow()
        if self.flow_failed:
            return
        self.find_writers()
        for index in 0..pending.len():
            let frame = readers.get(index)
            for fact in frame.facts.found:
                if fact.kind == 'read':
                    let read = pending.get(index)
                    read.result := self.first_impurity(frame)
                    break

    fn find_writers(self) -> None:
        # Include a change through a default even when no call in this
        # module happens to omit that parameter.
        for index, defaults in self.default_values:
            let frame = self.flow.frames.get(index)
            for fact in frame.facts.found.clone():
                if fact.kind not in ['parameter', 'leak']:
                    continue
                let value = defaults.get(fact.subject)
                if value is int64:
                    for root in self.flow.roots_of(value):
                        if root.kind == 'module':
                            let write = Fact { kind: 'GlobalWrite', subject: root.owner }
                            for cause in frame.facts.causes(fact):
                                frame.facts.add(write, cause)
        # Close the alias relation before assigning a writer to each group.
        let aliases = self.flow.module_aliases()
        for category in ['GlobalWrite', 'escape']:
            for frame in self.flow.frames:
                for fact in frame.facts.found:
                    if fact.kind != category or self.writers.get(fact.subject) is Cause:
                        continue
                    let reasons = frame.facts.causes(fact)
                    for cause in self.ordered_causes(fact, reasons):
                        if cause.fact == fact:
                            continue
                        let path = self.chain(cause, reasons)
                        # When a callback keeps a reference the transfer is
                        # the first point the module can no longer trust it.
                        let writer = cause.fact.kind in ['leak', 'late'] ? cause : path.get(path.len() - 1)
                        let names: set[string] = {}
                        names.add(fact.subject)
                        let count: int64 = -1
                        loop count != names.len():
                            count := names.len()
                            for pair in aliases:
                                if names.contains(pair.left) or names.contains(pair.right):
                                    names.add(pair.left)
                                    names.add(pair.right)
                        for name in names:
                            self.writers.set(name, writer)
                        break

    pub fn writes_storage(self, module_name: string, name: string) -> bool:
        return self.writers.contains(`{module_name}:{name}`)
