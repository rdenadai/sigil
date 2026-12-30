    pub fn declare_refinement(self, node: Node, canonical: string) -> None:
        self.refinement_declarations.set(node.value, RefinementLayout(node, canonical))

    fn resolve_refinement(self, layout: RefinementLayout, declared: Result[string, AnalysisIssue]) -> Result[string, AnalysisIssue]:
        let base = try declared
        let storage = refinement_storage(base)
        let forbidden = self.changing_refinement_part(storage)
        if forbidden != '':
            let note = forbidden == storage ? '' : `The part '{self.shown(forbidden, source_types=true)}' cannot be in it`
            return Err(AnalysisIssue { token: layout.node.children.get(0).token, code: 'E0400',
                message: `A refinement cannot have the base '{self.shown(base, source_types=true)}'`, note: note,
                help: 'Use a number, a bool, a char, a string, a tuple, a record, or another refinement: the check has to stay true, so the value cannot change' })
        let kind = refinement_name(storage, layout.canonical)
        layout.kind := kind
        layout.parent := base.starts_with('.refined.') ? base : ''
        self.refinements.set(kind, layout)
        return Ok(kind)

    fn changing_refinement_part(self, kind: string) -> string:
        let storage = refinement_storage(kind)
        if storage != 'complex' and (numeric_type(storage) or storage in ['bool', 'char', 'string']):
            return ''
        if self.base(storage) in ['tuple', 'tuple...']:
            for item in self.arguments(storage):
                let changing = self.changing_refinement_part(item)
                if changing != '':
                    return changing
            return ''
        # The same deep snapshot used for every record value protects its refinement predicate.
        return self.contains(storage) and self.owner_of_variant(self.base(storage)) is None ? '' : storage

    # Comparing two lists only borrows their elements. It does not expose
    # the mutable storage through a less restrictive type.
    pub fn same_list_storage(self, left: string, right: string) -> bool:
        if self.base(left) != 'list' or self.base(right) != 'list':
            return false
        return refinement_storage(self.arguments(left).get(0)) == refinement_storage(self.arguments(right).get(0))

    pub fn widens_refined_record(self, target: string, actual: string) -> bool:
        if self.base(target) != self.base(actual):
            return false
        let layout = self.get(actual)
        if layout is not RecordLayout or layout.generics.names.len() == 0:
            return false
        let source = self.arguments(actual)
        let dest = self.arguments(target)
        if source.len() != layout.generics.names.len() or dest.len() != source.len():
            return false
        for index in 0..source.len():
            let arg = source.get(index)
            if dest.get(index) != arg and dest.get(index) != refinement_storage(arg):
                return false
        # Do not expose a mutable container of refined values as its wider type.
        let before = self.bindings(layout, actual)
        let after = self.bindings(layout, target)
        for field in layout.fields:
            let original = self.substitute(field.kind, before)
            let wanted = self.substitute(field.kind, after)
            if original != wanted and (field.mutable or refinement_storage(original) != wanted):
                return false
        return true

    pub fn named_refinement(self, name: string) -> Option[RefinementLayout]:
        if not self.named_type(name):
            return None
        let resolved = match self.alias_type(name):
            Ok(kind) => kind
            Err(_) => ''
        return self.refinements.get(resolved)

    pub fn refinement_union_issue(self, kind: string, token: Token) -> Option[AnalysisIssue]:
        if self.refinements.len() == 0 or not kind.contains('.refined.'):
            return None
        let parts = self.arguments(kind)
        if self.base(kind) == 'Union':
            for member in parts:
                if not member.starts_with('.refined.'):
                    continue
                let storage = refinement_storage(member)
                for other in parts:
                    let base = refinement_storage(other)
                    if member != other and (compatible(storage, base) or compatible(base, storage)):
                        let names: list[string] = []
                        for kind_part in parts:
                            if not kind_part.starts_with('.refined.'):
                                names.append(self.shown(kind_part, source_types=true))
                        for kind_part in parts:
                            if kind_part.starts_with('.refined.'):
                                names.append(self.shown(kind_part, source_types=true))
                        let shown = self.shown(member, source_types=true)
                        let shown_union = `Union[{', '.join(names)}]`
                        return AnalysisIssue { token: token, code: 'E0325',
                            message: `{shown_union} cannot tell {shown} from {self.shown(other, source_types=true)}`,
                            note: `A value of {shown} has the representation of {storage}, so nothing in it says which one it is`,
                            help: `Use {shown} with members that no {storage} converts to, or a record for each meaning` }
        for part in parts:
            let issue = self.refinement_union_issue(part, token)
            if issue is AnalysisIssue:
                return issue
        return None
