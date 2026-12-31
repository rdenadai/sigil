    fn gadt_kind(self, kind: string) -> string:
        return self.gadt_equalities.len() == 0 ? kind : self.records.substitute(kind, self.gadt_equalities)

    fn collect_arm_parts(self, kind: string, names: set[string]) -> None:
        if kind.starts_with('$__variant_'):
            names.add(kind)
            return
        for part in self.records.arguments(kind):
            self.collect_arm_parts(part, names)

    arm_paths: map[string, string] = {}

    fn show_arm_parts(self, kind: string) -> string:
        let shown = self.records.shown(kind, source_types=true)
        for fresh, path in self.arm_paths:
            if kind.contains(fresh):
                shown := shown.replace(fresh, path).replace(describe_record_type(fresh), path)
        return shown

    fn escaping_arm_part(self, token: Token, name: string, kind: string, fresh: string) -> None:
        let shown = self.show_arm_parts(kind)
        let part = self.arm_paths.get(fresh, 'a component of the subject')
        self.error(token, 'E0373', `The type of {name} would be {shown}, and only the arm knows {part}`,
                   help='Give it a type without this part, or use it only in the arm')

    fn incompatible_variant(self, location: Token, variant: string, subject: string, equalities: map[string, string]) -> None:
        let owner = self.records.enum_type(subject)
        if owner is EnumLayout and owner.variant_results.contains(variant):
            for key, kind in equalities:
                if not key.starts_with('$__variant_'):
                    self.arm_component_names(kind, describe_record_type(key), self.arm_paths)
            let result = self.records.shown(owner.variant_results.get(variant, ''), source_types=true)
            let given = self.show_arm_parts(subject)
            self.error(location, 'E0321', `{variant} builds {result}, so it never matches a value of {given}`,
                       help='Remove the pattern: the match needs no arm for this variant')
        else:
            self.error(location, 'E0321', 'The variants selected by this pattern cannot match together')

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
                self.escaping_arm_part(token, 'the match', kind, name)
                return false
        return true

    # Equalities introduced by one alternative are local to it. A guard
    # or body can rely only on equalities shared by every alternative.
    fn alternative_equations(self, pattern: Node, subject: string) -> map[string, string]:
        let equations: list[tuple[string, string, Token, string]] = []
        self.pattern_variant_equations(pattern, subject, equations)
        let result: map[string, string] = {}
        for (actual, template, location, variant) in equations:
            let before = self.records.effective_arm_kind(actual, result)
            if not self.records.solve_variant_equations(actual, template, result):
                self.incompatible_variant(location, variant, before, result)
                return {}
        return result

    fn check_alternative(self, pattern: Node, subject: string, names: PatternBindings) -> bool:
        if not subject.contains('$'):
            return self.check_pattern(pattern, subject, names)
        let equations = self.alternative_equations(pattern, subject)
        let selected = self.records.effective_arm_kind(subject, equations)
        return self.check_pattern(pattern, selected, names)

    fn pattern_variant_equations(self, pattern: Node, subject: string, equations: list[tuple[string, string, Token, string]],
                                 scoped: Option[GenericParameters] = None) -> None:
        if pattern.kind == 'OrPattern':
            let common = self.alternative_equations(pattern.children.get(0), subject)
            for index in 1..pattern.children.len():
                let next = self.alternative_equations(pattern.children.get(index), subject)
                let shared: map[string, string] = {}
                for key, kind in common:
                    if not key.starts_with('$__variant_') and next.get(key, '') == kind and not kind.contains('$__variant_'):
                        shared.set(key, kind)
                common := shared
            for key, kind in common:
                equations.append((key, kind, pattern.token, ''))
            return
        if pattern.kind == 'BindingPattern':
            self.pattern_variant_equations(pattern.children.get(0), subject, equations, scoped)
            return
        let family = self.records.base(subject)
        if pattern.kind == 'TypePattern':
            let selected = self.annotation(pattern.children.get(1))
            if selected != '':
                self.pattern_variant_equations(pattern.children.get(0), selected, equations, scoped)
            return
        if family == 'Union' and pattern.kind in ['IdentifierPattern', 'BareStructPattern', 'StructPattern']:
            let member = self.union_enum_choice(pattern, subject)
            if member != '':
                self.pattern_variant_equations(pattern, member, equations, scoped)
            return
        if family == 'Option' and pattern.kind in ['IdentifierPattern', 'BareStructPattern', 'StructPattern', 'ResultPattern', 'ListPattern', 'TuplePattern']:
            self.pattern_variant_equations(pattern, self.records.arguments(subject).get(0), equations, scoped)
            return
        if pattern.kind == 'ResultPattern' and family == 'Result' and pattern.children.len() == 1:
            let payload = self.records.arguments(subject).get(pattern.value == 'Ok' ? 0 : 1)
            self.pattern_variant_equations(pattern.children.get(0), payload, equations, scoped)
            return
        if pattern.kind == 'ListPattern' and family == 'list':
            for item in pattern.children:
                if item.kind != 'RestPattern':
                    self.pattern_variant_equations(item, self.records.arguments(subject).get(0), equations, scoped)
            return
        if pattern.kind == 'TuplePattern' and self.records.base(subject) == 'tuple':
            let parts = self.records.arguments(subject)
            for index in 0..pattern.children.len():
                if index < parts.len():
                    self.pattern_variant_equations(pattern.children.get(index), parts.get(index), equations, scoped)
            return
        if pattern.kind not in ['IdentifierPattern', 'BareStructPattern', 'StructPattern']:
            return
        let owner = self.records.enum_type(subject)
        let layout = self.records.get(subject)
        let arguments: map[string, string] = {}
        if owner is EnumLayout:
            let variant = variant_name(pattern)
            layout := self.records.get(owner.records.get(variant, ''))
            let written = owner.variant_results.get(variant, '')
            if written != '':
                let site = `{pattern.token.line}_{pattern.token.column}`
                equations.append((subject, self.records.rename_variant_parameters(owner, written, site), pattern.token, variant))
                for parameter in owner.generics.names:
                    arguments.set(`${parameter}`, `$__variant_{site}_{parameter}`)
                # The arm's existential variables carry the constraints
                # declared on the variant, with sibling names renamed too.
                if scoped is GenericParameters:
                    for parameter in owner.generics.names:
                        let bounds = owner.generics.bounds.get(parameter, [])
                        let fresh = `__variant_{site}_{parameter}`
                        let required: list[string] = []
                        for bound in bounds:
                            required.append(self.records.substitute(bound, arguments))
                        scoped.names.append(fresh)
                        scoped.bounds.set(fresh, required)
        if layout is RecordLayout and pattern.kind == 'StructPattern':
            if arguments.len() == 0:
                arguments := self.records.bindings(layout, subject)
            for field in pattern.children:
                let declaration = layout.field(field.value)
                if declaration is RecordField and field.children.len() == 1:
                    let kind = self.records.substitute(declaration.kind, arguments)
                    self.pattern_variant_equations(field.children.get(0), kind, equations, scoped)

    fn reject_class_equations(self, node: Node, results: list[string], blocked: list[tuple[string, string, string]]) -> bool:
        if blocked.len() == 0:
            return false
        let distinct: list[string] = []
        let variables: set[string] = {}
        for kind in results:
            self.gadt_parameters(kind, variables)
            let shown = self.records.shown(kind, source_types=true)
            if not distinct.contains(shown):
                distinct.append(shown)
        if distinct.len() < 2:
            return false
        for (variant, name, required) in blocked:
            if variables.contains(name):
                let detail = `{variant} needs {name} to be {required}, and a match knows that only for a type parameter of a function, not for one of a class`
                self.error(node.token, 'E0373', `The arms of this match have different types: {', '.join(distinct)}`,
                           note=detail, help='Move the match to a function with its own type parameter, and call it from the class')
                return true
        return false

    fn match_variant_arm(self, arm: Node, subject: string, subject_node: Node, expected: string,
                         blocked: list[tuple[string, string, string]], guard_paths: list[map[int64, int64]],
                         names: PatternBindings) -> string:
        if not subject.contains('$'):
            return self.match_arm(arm, subject, subject_node, expected, guard_paths, names)
        let pattern = arm.children.get(0)
        let equations: list[tuple[string, string, Token, string]] = []
        let scoped = GenericParameters()
        self.pattern_variant_equations(pattern, subject, equations, scoped)
        if equations.len() == 0:
            return self.match_arm(arm, subject, subject_node, expected, guard_paths, names)
        let previous = self.gadt_equalities
        let inferred = previous.clone()
        for (selected, template, location, variant) in equations:
            let before = self.records.effective_arm_kind(selected, inferred)
            if not self.records.solve_variant_equations(selected, template, inferred):
                self.incompatible_variant(location, variant, before, inferred)
                return ''
        let equalities = previous.clone()
        let owner = self.classes.get(self.current_class)
        let class_constraint = false
        for variable, kind in inferred:
            if not variable.starts_with('$__variant_'):
                let effective = self.records.effective_arm_kind(kind, inferred)
                let name = variable.slice(1, variable.len())
                if owner is ClassLayout and owner.generics.names.contains(name):
                    blocked.append((pattern.value, name, self.records.shown(effective, source_types=true)))
                    class_constraint := true
                else:
                    equalities.set(variable, effective)
                    self.arm_component_names(effective, describe_record_type(variable), self.arm_paths)
        let outer = self.active_generics
        self.active_generics := self.combined_generics(outer, scoped)
        self.gadt_equalities := equalities
        let target = self.gadt_kind(expected)
        names.refines_subject := not class_constraint and equalities.len() > previous.len()
        # The selected variant fixes the payload even when its equation
        # cannot refine an enclosing class parameter in the arm body.
        let selected_subject = class_constraint ? self.records.effective_arm_kind(subject, inferred) : self.gadt_kind(subject)
        let result = self.match_arm(arm, selected_subject, subject_node, target, guard_paths, names)
        let value = arm.children.get(arm.children.len() - 1)
        let place = equalities.len() > 0 and not class_constraint and target != '' and result != ''
        let compatible = not place or self.can_store(target, result, value)
        if not compatible:
            let actual = self.records.shown(result, source_types=true)
            let wanted = self.records.shown(target, source_types=true)
            self.error(value.token, 'E0300', `This arm gives {actual}, and the match has the type {wanted} here`)
        self.gadt_equalities := previous
        self.active_generics := outer
        return not compatible ? '' : place ? expected : result

    # The solver uses fresh names for the components revealed by an arm.
    # Keep them private and describe their path from the original parameter.
    fn arm_component_names(self, kind: string, path: string, names: map[string, string]) -> None:
        if not kind.contains('$__variant_'):
            return
        if kind.starts_with('$__variant_'):
            if not names.contains(kind):
                names.set(kind, path)
            return
        let base = self.records.base(kind)
        let parts = self.records.arguments(kind)
        for index in 0..parts.len():
            let step = `{index}`
            if base in ['list', 'set', 'array', 'Matrix', 'Tensor']:
                step := 'element'
            else if base == 'Option':
                step := 'inner'
            else if base == 'map':
                step := index == 0 ? 'key' : 'value'
            else if base == 'Result':
                step := index == 0 ? 'success' : 'error'
            self.arm_component_names(parts.get(index), `{path}.{step}`, names)

    fn arm_diagnostic(self, message: string, note: string) -> tuple[string, string]:
        let names: map[string, string] = {}
        for variable, kind in self.gadt_equalities:
            self.arm_component_names(kind, describe_record_type(variable), names)
        let text = message
        for fresh, path in names:
            text := text.replace(fresh, path).replace(describe_record_type(fresh), path)
        let known: list[string] = []
        for variable, kind in self.gadt_equalities:
            # A refinement check already reports its public name. The
            # name alone is not an occurrence of its internal type.
            if kind.starts_with('.refined.') and not message.contains(kind):
                continue
            let shown = self.records.shown(kind, source_types=true)
            for fresh, path in names:
                shown := shown.replace(describe_record_type(fresh), path)
            if shown != '' and text.contains(shown):
                known.append(`{describe_record_type(variable)} is {shown}`)
        if known.len() == 0 or note.contains('In this arm'):
            return (text, note)
        let prefix = note == '' ? '' : `{note}. `
        return (text, `{prefix}In this arm { ' and '.join(known) }`)
