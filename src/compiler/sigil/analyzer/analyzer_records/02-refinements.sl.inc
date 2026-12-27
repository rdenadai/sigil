    pub fn declare_refinement(self, node: Node, canonical: string) -> None:
        self.refinement_declarations.set(node.value, RefinementLayout(node, canonical))

    fn resolve_refinement(self, layout: RefinementLayout, declared: Result[string, AnalysisIssue]) -> Result[string, AnalysisIssue]:
        let base = try declared
        let storage = refinement_storage(base)
        if self.base(storage) in ['tuple', 'tuple...'] or self.contains(storage):
            return Err(AnalysisIssue { token: layout.node.token, code: '', message: '' })
        if storage == 'complex' or (not numeric_type(storage) and storage not in ['bool', 'char', 'string']):
            return Err(AnalysisIssue { token: layout.node.token, code: 'E0400',
                message: `A refinement cannot have the base '{self.shown(base, source_types=true)}'` })
        let kind = `.refined.{storage}.{layout.canonical}`
        layout.kind := kind
        layout.parent := base.starts_with('.refined.') ? base : ''
        self.refinements.set(kind, layout)
        return Ok(kind)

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
