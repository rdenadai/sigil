    pub fn variant_result(self, enumeration: EnumLayout, variant: string, arguments: list[string]) -> string:
        let template = enumeration.variant_results.get(variant)
        if template is not string:
            return self.apply_type(enumeration.name, arguments)
        let bindings: map[string, string] = {}
        for index in 0..enumeration.generics.names.len():
            bindings.set(`${enumeration.generics.names.get(index)}`, arguments.get(index, 'Unknown'))
        return self.substitute(template, bindings)

    pub fn variant_arguments(self, enumeration: EnumLayout, variant: string, subject: string) -> Option[list[string]]:
        let template = enumeration.variant_results.get(variant)
        if template is not string:
            return self.arguments(subject)
        let bindings: map[string, string] = {}
        if not self.solve_variant_arguments(template, subject, bindings, 0):
            return None
        let arguments: list[string] = []
        for name in enumeration.generics.names:
            arguments.append(bindings.get(`${name}`, 'Unknown'))
        return arguments

    # Different substitutions can produce the same union, junction or
    # callable type. Their components cannot refine an arm by position.
    fn ambiguous_variant_type(self, kind: string) -> bool:
        return kind.contains('$') and (self.base(kind) in ['Union', 'any', 'all'] or self.is_callable_kind(kind))

    fn solve_variant_arguments(self, template: string, subject: string, bindings: map[string, string], depth: int64) -> bool:
        if depth >= 32:
            return false
        if template.starts_with('$'):
            let previous = bindings.get(template)
            if previous is string:
                return previous == subject
            bindings.set(template, subject)
            return true
        if self.ambiguous_variant_type(subject) or template == subject and not template.contains('$'):
            return true
        let shape = self.arguments(template)
        let parts = self.arguments(subject)
        if shape.len() == 0 or shape.len() != parts.len() or self.base(template) != self.base(subject):
            return false
        for index in 0..shape.len():
            if not self.solve_variant_arguments(shape.get(index), parts.get(index), bindings, depth + 1):
                return false
        return true

    pub fn effective_arm_kind(self, kind: string, equations: map[string, string], depth: int64 = 0) -> string:
        if depth >= 64:
            return kind
        let held = self.substitute(kind, equations)
        return held == kind ? held : self.effective_arm_kind(held, equations, depth + 1)

    fn occurs_in_arm(self, variable: string, kind: string) -> bool:
        if variable == kind:
            return true
        for part in self.arguments(kind):
            if self.occurs_in_arm(variable, part):
                return true
        return false

    pub fn solve_variant_equations(self, subject: string, result: string, equations: map[string, string]) -> bool:
        let known = self.effective_arm_kind(subject, equations)
        let built = self.effective_arm_kind(result, equations)
        if known == built:
            return true
        # A repeated fresh parameter can already denote a caller variable.
        # Refl in Same[T, list[U]] therefore also needs list[U] = T.
        if built.starts_with('$__variant_') or built.starts_with('$') and not known.starts_with('$'):
            if self.occurs_in_arm(built, known):
                return false
            equations.set(built, known)
            return true
        if known.starts_with('$'):
            if self.occurs_in_arm(known, built):
                return false
            equations.set(known, built)
            return true
        if self.ambiguous_variant_type(known) or self.ambiguous_variant_type(built):
            return true
        let expected = self.arguments(known)
        let actual = self.arguments(built)
        if self.base(known) != self.base(built) or expected.len() == 0 or expected.len() != actual.len():
            return false
        for index in 0..expected.len():
            if not self.solve_variant_equations(expected.get(index), actual.get(index), equations):
                return false
        return true

    pub fn rename_variant_parameters(self, owner: EnumLayout, written: string, site: string) -> string:
        let names: map[string, string] = {}
        for parameter in owner.generics.names:
            names.set(`${parameter}`, `$__variant_{site}_{parameter}`)
        return self.substitute(written, names)

    pub fn variant_viable(self, enumeration: EnumLayout, variant: string, subject: string) -> bool:
        let written = enumeration.variant_results.get(variant, '')
        if written == '':
            return true
        if not subject.contains('$'):
            return self.variant_arguments(enumeration, variant, subject) is not None
        let result = self.rename_variant_parameters(enumeration, written, 'viability')
        return self.solve_variant_equations(subject, result, {})

    # A result-indexed variant can be impossible, or bind its own fields to
    # different parameters than the enclosing enum (Box[T] -> E[list[T]]).
    pub fn variant_storage(self, owner: EnumLayout, variant: string, subject: string) -> string:
        let arguments = self.variant_arguments(owner, variant, subject)
        if arguments is None and subject.contains('$') and self.variant_viable(owner, variant, subject):
            arguments := self.variant_arguments(owner, variant, owner.variant_results.get(variant, ''))
        if arguments is None:
            return ''
        return self.apply_type(owner.records.get(variant, ''), arguments ?? [])
