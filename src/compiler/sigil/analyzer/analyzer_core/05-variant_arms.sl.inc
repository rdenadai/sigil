    fn gadt_kind(self, kind: string) -> string:
        return self.gadt_equalities.len() == 0 ? kind : self.records.substitute(kind, self.gadt_equalities)

    fn collect_arm_parts(self, kind: string, names: set[string]) -> None:
        if kind.starts_with('$__variant_'):
            names.add(kind)
            return
        for part in self.records.arguments(kind):
            self.collect_arm_parts(part, names)

    fn check_arm_parts_do_not_escape(self, kind: string, token: Token) -> bool:
        if not kind.contains('$__variant_'):
            return true
        let carried: set[string] = {}
        self.collect_arm_parts(kind, carried)
        let known: set[string] = {}
        for refined in self.gadt_equalities.values():
            self.collect_arm_parts(refined, known)
        for name in carried:
            if not known.contains(name):
                self.error(token, 'E0373', 'The type of the match would contain a type known only inside one of its arms',
                           help='Give the match a result type that is available outside its arms')
                return false
        return true

    fn pattern_variant_equations(self, pattern: Node, subject: string, equations: list[tuple[string, string]]) -> None:
        if pattern.kind == 'BindingPattern':
            self.pattern_variant_equations(pattern.children.get(0), subject, equations)
            return
        if pattern.kind == 'TuplePattern' and self.records.base(subject) == 'tuple':
            let parts = self.records.arguments(subject)
            for index in 0..pattern.children.len():
                if index < parts.len():
                    self.pattern_variant_equations(pattern.children.get(index), parts.get(index), equations)
            return
        let owner = self.records.enum_type(subject)
        if owner is EnumLayout and pattern.kind in ['IdentifierPattern', 'BareStructPattern', 'StructPattern']:
            let written = owner.variant_results.get(variant_name(pattern), '')
            if written != '':
                let site = `{pattern.token.line}_{pattern.token.column}`
                equations.append((subject, self.records.rename_variant_parameters(owner, written, site)))

    fn match_variant_arm(self, arm: Node, subject: string, subject_node: Node, expected: string, defer_value: bool) -> string:
        if not subject.contains('$'):
            return self.match_arm(arm, subject, subject_node, expected, defer_value)
        let pattern = arm.children.get(0)
        let equations: list[tuple[string, string]] = []
        self.pattern_variant_equations(pattern, subject, equations)
        if equations.len() == 0:
            return self.match_arm(arm, subject, subject_node, expected, defer_value)
        let previous = self.gadt_equalities
        let inferred = previous.clone()
        for (selected, template) in equations:
            if not self.records.solve_variant_equations(selected, template, inferred):
                self.error(pattern.token, 'E0321', 'The variants selected by this pattern cannot match together')
                return ''
        let equalities = previous.clone()
        for variable, kind in inferred:
            if not variable.starts_with('$__variant_'):
                equalities.set(variable, self.records.effective_arm_kind(kind, inferred))
        self.gadt_equalities := equalities
        let target = self.gadt_kind(expected)
        let result = self.match_arm(arm, self.gadt_kind(subject), subject_node, target, defer_value)
        let value = arm.children.get(arm.children.len() - 1)
        let place = target != '' and result not in ['', '@empty-arm']
        let compatible = not place or self.can_store(target, result, value)
        if not compatible:
            let actual = self.records.shown(result, source_types=true)
            let wanted = self.records.shown(target, source_types=true)
            self.error(value.token, 'E0300', `This arm gives {actual}, and the match has the type {wanted} here`)
        self.gadt_equalities := previous
        return not compatible ? '' : place ? expected : result
