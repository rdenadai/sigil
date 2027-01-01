    pub fn clone_problem(self, kind: string, active: GenericParameters, frozen: bool = false,
                         seen: set[string] = {}) -> Option[CloneProblem]:
        let shape = self.base(kind)
        if numeric_type(refinement_storage(kind)) or refinement_storage(kind) in ['string', 'char', 'bool', 'none', 'Unknown'] or shape in ['Matrix', 'range', WEAK_TYPE]:
            return None
        let visit = frozen ? `frozen:{kind}` : kind
        if seen.contains(visit):
            return None
        if self.specialization_grows(kind):
            return CloneProblem { note: 'The type of the copy is too deeply nested' }
        seen.add(visit)
        if self.is_callable_kind(kind):
            return CloneProblem { note: 'A function has no copy: it can hold variables that change' }
        if shape == 'Iterator':
            return CloneProblem { note: 'An iterator has no copy: reading it changes it', help: 'Use `to_list(...)` to keep its values' }
        if self.junction(kind):
            return CloneProblem { note: 'A junction has no copy', help: 'Clone each of its values' }
        if kind.starts_with('$'):
            if frozen or self.covers(kind, 'Cloneable', active):
                return None
            let name = kind.slice(1, kind.len())
            return CloneProblem { note: `'{name}' can be a type without a copy`,
                                  help: self.core_bound_visible('Cloneable') ? `Declare it as [{name}: Cloneable]` : '' }
        if self.persistent_collection(kind):
            for part in self.arguments(kind):
                let failure = self.clone_problem(part, active, frozen, seen)
                if failure is CloneProblem:
                    return failure
            return None
        let object_layout = self.class_layouts.get(shape)
        if object_layout is ClassLayout:
            return frozen ? None : self.class_clone_problem(kind, object_layout, active, seen)
        let interface_layout = self.protocol_layout(kind)
        if interface_layout is RecordLayout:
            if (frozen or self.extends_protocol(kind, 'Cloneable') or
                self.extends_protocol(kind, 'sigil_module_3_std_8_language_4_core___Cloneable')):
                return None
            return CloneProblem { note: `'{self.shown(kind)}' does not require 'clone'`,
                                  help: 'Extend `Cloneable` in the protocol' }
        let fields = self.get(kind)
        if fields is RecordLayout:
            return self.clone_fields_problem(fields, kind, active, seen)
        let enumeration = self.enum_type(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                let layout = self.get(enumeration.records.get(variant, ''))
                if layout is RecordLayout:
                    let applied = self.variant_storage(enumeration, variant, kind)
                    if applied == '':
                        continue
                    let failure = self.clone_fields_problem(layout, applied, active, seen)
                    if failure is CloneProblem:
                        return failure
            return None
        if shape in ['list', 'array', 'map', 'set', 'tuple', 'tuple...', 'Option', 'Result', 'Union']:
            let arguments = self.arguments(kind)
            let count = shape == 'array' ? 1 : arguments.len()
            let immutable = frozen or shape in ['tuple', 'tuple...']
            for index in 0..count:
                let failure = self.clone_problem(arguments.get(index), active, immutable, seen)
                if failure is CloneProblem:
                    return failure
            return None
        return CloneProblem { note: `A value of type {self.shown(kind, source_types=true)} has no copy: it stands for something outside of the program` }

    fn clone_fields_problem(self, layout: RecordLayout, kind: string, active: GenericParameters,
                            seen: set[string]) -> Option[CloneProblem]:
        let applied = self.bindings(layout, kind)
        for field in layout.fields:
            let failure = self.clone_problem(self.substitute(field.kind, applied), active, true, seen)
            if failure is CloneProblem:
                return failure
        return None

    fn class_clone_problem(self, kind: string, layout: ClassLayout, active: GenericParameters,
                           seen: set[string]) -> Option[CloneProblem]:
        let name = layout.node.value
        let root = self.root_method(kind, 'clone')
        if root is not ClassLayout:
            let help = ''.join(['Write `@derive(Cloneable)` before ', `'{name}'`, ', or declare `fn clone(self) -> Self`'])
            return CloneProblem { note: `'{name}' has no method 'clone'`, help: help }
        if not self.has_core_method(kind, 'clone'):
            let method = root.methods.get('clone')
            let note = `'{name}.clone' does not have the signature that the built-in operation calls`
            if method is ClassMethod and method.signature.effects.len() > 0:
                let labels: list[string] = []
                for identity in method.signature.effects:
                    let parts = identity.split('.')
                    labels.append(parts.get(parts.len() - 1))
                let effects = ', '.join(labels)
                note := `'{name}.clone' performs {effects}, and the runtime calls it where no handler can run`
            return CloneProblem { note: note, help: 'Declare `fn clone(self) -> Self`' }
        for ancestor in layout.order:
            let owner = self.class_layouts.get(ancestor)
            if owner is not ClassLayout:
                continue
            let implementation = owner.methods.get('clone')
            if implementation is ClassMethod:
                let owner_kind = self.class_as(kind, owner.name)
                let returns = self.substitute(implementation.signature.return_type, self.class_bindings(owner_kind))
                if returns != kind:
                    let help = ''.join(['Declare it as `fn clone(self) -> ', name, '`'])
                    return CloneProblem { note: `'{name}.clone' gives '{owner.node.value}'`, help: help }
                if implementation.derived == 'Cloneable':
                    return self.derived_clone_problem(kind, owner, active, seen)
                return None
        return None

    fn derived_clone_problem(self, kind: string, owner: ClassLayout, active: GenericParameters,
                             seen: set[string]) -> Option[CloneProblem]:
        for name in owner.derived_fields:
            for ancestor in owner.order:
                let holder = self.class_layouts.get(ancestor)
                if holder is not ClassLayout:
                    continue
                let field = holder.fields.get(name)
                if field is ClassField:
                    if field.kind.contains('$'):
                        let bindings = self.class_bindings(self.class_as(kind, holder.name))
                        let failure = self.clone_problem(self.substitute(field.kind, bindings), active, false, seen)
                        if failure is CloneProblem:
                            return CloneProblem { note: `Field '{holder.node.value}.{name}': {failure.note}`,
                                                  help: failure.help, derived_field: true }
                    break
        return None
