    fn check_record_boxing(self, concrete: string, target: string, anchor: Token, specialized: bool = false) -> bool:
        if (specialized and target == CORE_STRINGABLE and not concrete.contains('$') and
            self.records.get(concrete) is None and self.classes.get(self.records.base(concrete)) is None and
            concrete != target and self.records.value_conformance(concrete, target, self.active_generics) == '' and
            not self.records.extends_protocol(concrete, target)):
            let issue = self.unboxed_protocol_issue(self.records.shown(concrete, source_types=true), 'Stringable', anchor)
            let _ = self.annotation_issue(issue)
            return false
        if self.records.get(concrete) is RecordLayout and not concrete.contains('$'):
            let requirement = self.records.protocol_layout(target)
            if requirement is RecordLayout:
                let name = requirement.source_name
                if name in ['Addable', 'Subtractable', 'Negatable'] and self.records.core_bound_visible(name):
                    if self.records.value_conformance(concrete, name, self.active_generics) == '':
                        let value = self.records.shown(concrete, source_types=true)
                        self.error(anchor, 'E0305', `A value of type {value} cannot become a value of protocol '{name}'`,
                                   note='Two protocol values can have different types, so their protocol gives no arithmetic',
                                   help=`Take the value with a type parameter: [T: {name}]`)
                        return false
        if self.records.get(concrete) is RecordLayout and self.records.holds_task(concrete):
            let shape = target.starts_with('.row.') ? 'row type' : 'protocol'
            let actual = self.records.shown(concrete, source_types=true)
            let wanted = self.records.shown(target, source_types=true)
            self.error(anchor, 'E0300', `Record '{actual}' holds a Task, so it cannot become a value of {shape} '{wanted}'`,
                       note='Protocol and row values compare and hash the record they hold, and Task values have no ==',
                       help='Keep the record type, or keep the Task outside the record')
            return false
        return true

    fn protocol_value_issue(self, concrete: string, target: string, generics: GenericParameters, token: Token) -> Option[AnalysisIssue]:
        if target.starts_with('.row.'):
            let row = self.records.protocol_layout(target)
            if row is RecordLayout:
                return self.records.row_problem(concrete, row, token)
        if self.records.base(concrete) == 'Union':
            for member in self.records.arguments(concrete):
                let issue = self.protocol_value_issue(member, target, generics, token)
                if issue is AnalysisIssue:
                    return issue
            return None
        if target == CORE_STRINGABLE and (numeric_type(concrete) or concrete in ['bool', 'char', 'string', 'none'] or
                                          self.records.enum_type(concrete) is EnumLayout or
                                          self.records.protocol_layout(concrete) is not None and not self.records.extends_protocol(concrete, target)):
            return self.unboxed_protocol_issue(self.records.shown(concrete, source_types=true), 'Stringable', token)
        if (target == CORE_COMPARABLE and self.classes.get(self.records.base(concrete)) is None and
            self.records.get(self.records.base(concrete)) is None and self.records.orderable(concrete, generics)):
            return self.unboxed_protocol_issue(self.records.shown(concrete, source_types=true), 'Comparable', token)
        if target in [CORE_EQUATABLE, CORE_HASHABLE]:
            let protocol_name = target == CORE_HASHABLE ? 'Hashable' : 'Equatable'
            let base = self.records.base(concrete)
            let class_layout = self.classes.get(base)
            if class_layout is ClassLayout:
                if self.records.root_method(concrete, 'equals') is None:
                    let declaration = '`fn equals(self, other: Self) -> bool`'
                    return AnalysisIssue { token: token, code: 'E0305', message: `Protocol 'Equatable' requires method 'equals'`,
                                           help: `Declare {declaration} in '{class_layout.node.value}'` }
                if target == CORE_HASHABLE and self.records.root_method(concrete, 'hash') is None:
                    let declaration = '`fn hash(self) -> int64`'
                    return AnalysisIssue { token: token, code: 'E0305', message: `Protocol 'Hashable' requires method 'hash'`,
                                           help: `Declare {declaration} in '{class_layout.node.value}'` }
            else if self.records.get(concrete) is None and self.records.protocol_layout(concrete) is None:
                let name = self.records.shown(concrete, source_types=true)
                let conforms = (self.records.equatable_value(concrete) and
                                (target == CORE_EQUATABLE or self.records.hashable(concrete, generics, 0)))
                if conforms:
                    return self.unboxed_protocol_issue(name, protocol_name, token)
                return AnalysisIssue { token: token, code: 'E0305', message: `Type '{name}' does not conform to protocol '{protocol_name}'`,
                                       help: `Provide a type that satisfies protocol '{protocol_name}'` }
        let element = self.records.builtin_collection_bound(concrete, self.records.base(target))
        if element != '' and self.records.arguments(target) == [element]:
            return self.unboxed_protocol_issue(self.records.shown(concrete, source_types=true),
                                               self.records.shown(target, source_types=true), token)
        let notes: list[string] = []
        let failure = self.records.value_conformance(concrete, target, generics, notes)
        if failure != '':
            if failure.starts_with('Type ') and failure.contains(' does not conform to protocol ') and self.records.protocol_layout(concrete) is RecordLayout:
                let name = self.records.shown(target, source_types=true)
                return AnalysisIssue { token: token, code: 'E0305', message: failure, help: `Provide a type that satisfies protocol '{name}'` }
            if failure == `Protocol 'Comparable' requires method 'compare'`:
                let actual = self.records.shown(concrete, source_types=true)
                let declaration = '`fn compare(self, other: Self) -> int32`'
                return AnalysisIssue { token: token, code: 'E0305', message: failure, help: `Declare {declaration} in '{actual}'` }
            if target in ['Cloneable', 'sigil_module_3_std_8_language_4_core___Cloneable']:
                let problem = self.records.clone_problem(concrete, generics)
                if problem is CloneProblem and problem.derived_field:
                    let name = self.records.shown(concrete, source_types=true)
                    return AnalysisIssue { token: token, code: 'E0305', message: `'{name}' has no 'clone'`,
                                           note: problem.note, help: problem.help }
            return AnalysisIssue { token: token, code: 'E0305', message: failure, note: notes.get(0, '') }
        let interface_layout = self.records.protocol_layout(target)
        if (interface_layout is RecordLayout and self.classes.get(self.records.base(concrete)) is None and
            self.records.get(concrete) is None and self.records.protocol_layout(concrete) is None and
            self.records.provides_instance_requirements(concrete, interface_layout, generics)):
            return self.unboxed_protocol_issue(self.records.shown(concrete, source_types=true), interface_layout.source_name, token)
        return None

    fn unboxed_protocol_issue(self, name: string, protocol_name: string, token: Token) -> AnalysisIssue:
        return AnalysisIssue { token: token, code: 'E0305',
            message: `A value of type {name} cannot become a value of protocol '{protocol_name}'`,
            note: `{name} conforms to '{protocol_name}' as a bound only: a protocol value holds an object or a record`,
            help: `Take the value with a type parameter: [T: {protocol_name}]` }

    # A protocol call can reach the concrete class or an override.
    # class_order contains only declarations of the current module.
    fn pure_dispatch_targets(self, base: ClassLayout) -> list[ClassLayout]:
        let targets = [base]
        let seen: set[string] = {base.name}
        for layout in self.class_order:
            if layout.order.contains(base.name) and seen.add(layout.name):
                targets.append(layout)
        for layout in self.classes.values():
            if layout.order.contains(base.name) and seen.add(layout.name):
                targets.append(layout)
        return targets

    fn witness_note(self, owner: ClassLayout, home: ModuleExports, name: string, failure: PurityFailure) -> string:
        let place = `line {failure.token.line}`
        if owner.module_name != self.module_name:
            let path = home.source_filename.split('/')
            place := `{path.get(path.len() - 1)}:{failure.token.line}`
        if failure.note != '':
            place := `{place}; {failure.note}`
        return `See {place}. A pure function is needed because the protocol declares '{name}' pure`

    fn place_union_protocol(self, node: Node, concrete: string, target: string,
                            interface_layout: RecordLayout, anchor: Token, checked: bool) -> None:
        for member in self.records.arguments(concrete):
            let before = self.errors.len()
            self.place_protocol(node, member, target, interface_layout, anchor, checked)
            if self.errors.len() > before:
                let issue = self.errors.get(before)
                let detail = `{self.records.shown(member, source_types=true)} is a member of {self.records.shown(concrete, source_types=true)}`
                let note = issue.note == '' ? detail : `{issue.note}. {detail}`
                self.errors.set(before, AnalysisIssue { ...issue, note: note })
            if self.errors.len() != 0 or self.unsupported is not None:
                return
