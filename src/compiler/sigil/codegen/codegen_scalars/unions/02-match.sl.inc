    fn emit_match(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let evaluated = try self.destructured_source(node.children.get(0), match_tuple_plan(node))
        if self.needs_storage(evaluated.kind):
            let _ = self.hold_temporary(Operand { ...evaluated, value: self.retain(evaluated), owned: true })
        # The temporary owns the subject while each arm borrows its bindings.
        let subject = Operand { ...evaluated, owned: false }
        let group = self.next_label()
        let join_label = `match_join{group}`
        let result_type = self.layouts.llvm_type(kind)
        let slot = kind == 'none' ? '' : self.entry_slot(result_type)
        let tail_return = node.kind == 'HandlerTailMatch'
        for index in 1..node.children.len():
            let arm = node.children.get(index)
            let inferred: map[string, string] = {}
            if not self.bind_variant_pattern(arm.children.get(0), subject.kind, inferred):
                continue
            let next_arm = `match_next{group}.{index}`
            let outside = self.substitutions
            if inferred.len() > 0:
                self.substitutions := outside.clone()
                for name, replacement in inferred:
                    self.substitutions.set(name, replacement)
            try self.emit_match_arm(arm, subject, kind, slot, next_arm, join_label, tail_return)
            self.substitutions := outside
            self.lines.append(`{next_arm}:`)
        self.lines.append(node.kind == 'MatchStatement' ? `    br label %{join_label}` : '    unreachable')
        if tail_return:
            loop self.managed_slots.len() > start:
                let _ = self.managed_slots.pop()
            return Ok(Operand { kind: 'none', value: '' })
        self.lines.append(`{join_label}:`)
        self.release_temporaries(start)
        if slot == '':
            return Ok(Operand { kind: 'none', value: '' })
        let result = self.output(`load {result_type}, ptr {slot}`)
        return Ok(Operand { kind: kind, value: result, owned: self.needs_storage(kind) })

    # Specialization can rule out a variant deep inside a product, even
    # though the arm is necessary in the unspecialized generic function.
    fn bind_variant_pattern(self, pattern: Node, kind: string, bound: map[string, string]) -> bool:
        if pattern.kind == 'OrPattern':
            for choice in pattern.children:
                if self.bind_variant_pattern(choice, kind, {}):
                    return true
            return false
        if pattern.kind == 'BindingPattern':
            return self.bind_variant_pattern(pattern.children.get(0), kind, bound)
        let optional = option_part(kind)
        if optional != '':
            if pattern.kind == 'TypePattern':
                return self.bind_variant_pattern(pattern.children.get(0), optional, bound)
            if pattern.kind != 'NoneLiteral':
                return self.bind_variant_pattern(pattern, optional, bound)
        if pattern.kind == 'TuplePattern':
            let parts = tuple_parts(kind)
            for index in 0..pattern.children.len():
                if index < parts.len() and not self.bind_variant_pattern(pattern.children.get(index), parts.get(index), bound):
                    return false
            return true
        if pattern.kind == 'ResultPattern':
            let parts = sum_parts(kind)
            let index: int64 = pattern.value == 'Ok' ? 0 : 1
            return parts.len() != 2 or self.bind_variant_pattern(pattern.children.get(0), parts.get(index), bound)
        if pattern.kind == 'ListPattern':
            let element = list_element(kind)
            for item in pattern.children:
                if item.kind != 'RestPattern' and not self.bind_variant_pattern(item, element, bound):
                    return false
            return true
        let annotation = self.kinds.get(key(pattern.kind, pattern.token, pattern.value))
        let storage = kind
        if annotation is Annotation and annotation.variant != '':
            if kind.starts_with('Union[') and annotation.selects_member:
                let selected = self.resolve_kind(annotation.inferred)
                if self.union_member_index(union_parts(kind), selected) < 0:
                    return false
                return self.bind_variant_pattern(pattern, selected, bound)
            let enumeration = self.layouts.enum_layout(kind)
            if enumeration is EnumLayout:
                storage := enumeration.records.get(annotation.variant, '')
                if storage == '':
                    return false
                if annotation.inferred.contains('$__variant_'):
                    let _ = self.unit.analysis.records.infer(annotation.inferred, kind, self.substitutions, bound)
        if pattern.kind == 'StructPattern':
            let layout = self.layouts.record_layout(storage)
            if layout is LoweredRecord:
                for field in pattern.children:
                    if field.kind == 'MapEntry':
                        let index = layout.field_index(field.value)
                        if index >= 0 and not self.bind_variant_pattern(field.children.get(0), layout.fields.get(index).kind, bound):
                            return false
        return true

    fn emit_match_arm(self, arm: Node, subject: Operand, kind: string, slot: string,
                      next_arm: string, join_label: string, tail_return: bool) -> Result[None, CodegenError]:
        let names: map[string, Operand] = {}
        let rests: list[ListRestBinding] = []
        try self.test_pattern(arm.children.get(0), subject, next_arm, names, rests)
        let outer = self.values
        let start = self.managed_slots.len()
        self.values := {}
        for name, storage in outer:
            self.values.set(name, storage)
        for name, value in names:
            self.bind(name, value)
        for binding in rests:
            self.bind(binding.pattern.value, self.copy_pattern_tail(binding))
        if arm.children.len() == 3:
            let condition = try self.condition(arm.children.get(1))
            let label = self.next_label()
            self.lines.append(`    br i1 {condition}, label %match_guard_yes{label}, label %match_guard_no{label}`)
            self.lines.append(`match_guard_no{label}:`)
            self.unwind(start)
            self.lines.append(`    br label %{next_arm}`)
            self.lines.append(`match_guard_yes{label}:`)
        self.cover_arm(arm)
        let body = arm.children.get(arm.children.len() - 1)
        # An abort exits the enclosing clause even in a non-tail match.
        # Its return path unwinds the subject and any pattern bindings.
        if tail_return or (body.kind == 'AbortExpression' and self.effect_resumption is EffectResumption):
            if not (try self.statement(body)):
                return Err(unsupported(body))
            loop self.managed_slots.len() > start:
                let _ = self.managed_slots.pop()
            self.values := outer
            return Ok(None)
        if slot != '':
            let value = try self.expression(body)
            let held = self.retain(try self.convert(value, kind, body))
            self.lines.append(`    store {self.layouts.llvm_type(kind)} {held}, ptr {slot}`)
        else if body.kind == 'CallExpression' and body.value == 'print':
            try self.statement(body)
        else:
            self.release(try self.expression(body))
        self.release_temporaries(start)
        self.values := outer
        self.lines.append(`    br label %{join_label}`)
        return Ok(None)

    fn test_pattern(self, pattern: Node, value: Operand, rejected: string,
                    names: map[string, Operand], rests: Option[list[ListRestBinding]] = None) -> Result[None, CodegenError]:
        if pattern.kind == 'ImpossibleCatchPattern':
            self.require_pattern('false', rejected)
            return Ok(None)
        if pattern.kind == 'WildcardPattern':
            return Ok(None)
        let annotation = self.kinds.get(key(pattern.kind, pattern.token, pattern.value))
        if (self.layouts.protocol_layout(value.kind) is LoweredProtocol and annotation is Annotation and
            annotation.reference_module == '@protocol-pattern'):
            let kind = self.resolve_kind(annotation.reference_name)
            self.require_pattern(self.protocol_matches(value, kind), rejected)
            let inner = pattern.kind == 'TypePattern' ? pattern.children.get(0) : pattern
            return self.test_pattern(inner, self.protocol_unbox(value, kind), rejected, names, rests)
        if self.union_kind(value.kind) != '' and annotation is Annotation and annotation.selects_member:
            let selected = self.resolve_kind(annotation.inferred)
            self.require_pattern(self.union_matches(value, selected), rejected)
            let inner = pattern.kind == 'TypePattern' ? pattern.children.get(0) : pattern
            let payload = self.union_payload(value, selected)
            if pattern.kind != 'TypePattern' and payload.kind == value.kind:
                return Err(unsupported(pattern))
            return self.test_pattern(inner, payload, rejected, names, rests)
        let optional = option_part(value.kind)
        if optional != '' and annotation is Annotation and annotation.selects_member:
            let selected = self.resolve_kind(annotation.inferred)
            if selected == optional:
                self.require_pattern(self.union_tag(value), rejected)
                return self.test_pattern(pattern, self.tagged_member(value, optional, 0), rejected, names, rests)
        let enumeration = self.layouts.enum_layout(value.kind)
        if enumeration is EnumLayout and annotation is Annotation and annotation.variant != '':
            return self.test_enum_pattern(pattern, value, rejected, names, enumeration, annotation.variant, rests)
        if pattern.kind in ['IdentifierPattern', 'ShorthandPattern', 'BindingPattern']:
            if pattern.kind == 'BindingPattern':
                try self.test_pattern(pattern.children.get(0), value, rejected, names, rests)
            names.set(pattern.value, value)
            return Ok(None)
        let parts = sum_parts(value.kind)
        let ty = self.layouts.llvm_type(value.kind)
        if pattern.kind == 'ResultPattern' and parts.len() == 2:
            let success = pattern.value == 'Ok'
            let tag = self.output(`extractvalue {ty} {value.value}, 0`)
            let matches = self.output(`icmp eq i8 {tag}, {success ? 1 : 0}`)
            self.require_pattern(matches, rejected)
            let index: int64 = success ? 0 : 1
            let payload = self.output(`extractvalue {ty} {value.value}, {index + 1}`)
            return self.test_pattern(pattern.children.get(0), Operand { kind: parts.get(index), value: payload }, rejected, names, rests)
        if pattern.kind == 'TypePattern' and parts.len() == 1 and parts.get(0) == self.node_kind(pattern):
            let present = self.output(`extractvalue {ty} {value.value}, 0`)
            self.require_pattern(present, rejected)
            let payload = self.output(`extractvalue {ty} {value.value}, 1`)
            return self.test_pattern(pattern.children.get(0), Operand { kind: parts.get(0), value: payload }, rejected, names, rests)
        if pattern.kind == 'TuplePattern' and variadic_tuple_element(value.kind) != '':
            return self.test_variadic_pattern(pattern, value, rejected, names, rests)
        if pattern.kind == 'TuplePattern' and fixed_tuple_kind(value.kind):
            return self.test_tuple_pattern(pattern, value, rejected, names, rests)
        if pattern.kind == 'ListPattern':
            return self.test_list_pattern(pattern, value, rejected, names, rests)
        if pattern.kind == 'StructPattern':
            let class_layout = self.layouts.object_layout(value.kind)
            if class_layout is LoweredClass:
                for field in pattern.children:
                    let index = class_layout.field_index(field.value)
                    if field.kind != 'MapEntry' or index < 0:
                        return Err(unsupported(field))
                    let slot = self.object_field(value, class_layout, index)
                    try self.test_pattern(field.children.get(0), self.load_slot(slot, slot.kind), rejected, names, rests)
                return Ok(None)
            let layout = self.layouts.record_layout(value.kind)
            if layout is not LoweredRecord:
                return Err(unsupported(pattern))
            for field in pattern.children:
                if field.kind == 'RestPattern':
                    if field.value != '_':
                        names.set(field.value, try self.project_record_rest(field, value, layout))
                    continue
                let index = layout.field_index(field.value)
                if field.kind != 'MapEntry' or index < 0:
                    return Err(unsupported(field))
                let selected = self.output(`extractvalue {ty} {value.value}, {index}`)
                try self.test_pattern(field.children.get(0), Operand { kind: layout.fields.get(index).kind, value: selected }, rejected, names, rests)
            return Ok(None)
        if pattern.kind == 'RangePattern' and signed(value.kind):
            let lower = try self.expression(pattern.children.get(0))
            let upper = try self.expression(pattern.children.get(1))
            let minimum = self.output(`icmp sge {ty} {value.value}, {lower.value}`)
            let end = pattern.value == '..=' ? 'sle' : 'slt'
            let maximum = self.output(`icmp {end} {ty} {value.value}, {upper.value}`)
            self.require_pattern(self.output(`and i1 {minimum}, {maximum}`), rejected)
            return Ok(None)
        if pattern.kind == 'OrPattern':
            return self.test_pattern_alternatives(pattern, value, rejected, names, rests)
        if pattern.kind in ['IntegerLiteral', 'FloatLiteral', 'ComplexLiteral', 'CharLiteral', 'ByteLiteral',
                            'StringLiteral', 'StringTemplate', 'BooleanLiteral', 'NoneLiteral', 'CustomNumericLiteral', 'UnaryExpression']:
            let expected = try self.expression(pattern)
            let tested = Operand { ...value, kind: refinement_storage(value.kind) }
            let same = try self.compare_identity(pattern, tested, expected)
            self.release(expected)
            self.require_pattern(same, rejected)
            return Ok(None)
        return Err(unsupported(pattern))

    fn project_record_rest(self, field: Node, value: Operand, source: LoweredRecord) -> Result[Operand, CodegenError]:
        let kind = self.node_kind(field)
        let target = self.layouts.record_layout(kind)
        if target is not LoweredRecord:
            return Err(unsupported(field))
        let source_type = self.layouts.llvm_type(value.kind)
        let target_type = self.layouts.llvm_type(kind)
        let aggregate = 'zeroinitializer'
        for index in 0..target.fields.len():
            let entry = target.fields.get(index)
            let position = source.field_index(entry.name)
            if position < 0:
                return Err(unsupported(field))
            let selected = self.output(`extractvalue {source_type} {value.value}, {position}`)
            aggregate := self.output(`insertvalue {target_type} {aggregate}, {self.layouts.payload_type(entry.kind)} {selected}, {index}`)
        return Ok(Operand { kind: kind, value: aggregate })

    fn test_pattern_alternatives(self, pattern: Node, value: Operand, rejected: string,
                                 names: map[string, Operand], rests: Option[list[ListRestBinding]]) -> Result[None, CodegenError]:
        let group = self.next_label()
        let found = `match_or_found{group}`
        # Each alternative defines the same names, potentially at different
        # offsets. Borrow from the subject until the entire pattern succeeds.
        let slots: map[string, StorageSlot] = {}
        let sources: map[string, ListRestBinding] = {}
        let alternatives: list[Node] = []
        for choice in pattern.children:
            if self.bind_variant_pattern(choice, value.kind, {}):
                alternatives.append(choice)
        if alternatives.len() == 0:
            return Err(unsupported(pattern))
        for index in 0..alternatives.len():
            let more = index + 1 < alternatives.len()
            let next = more ? `match_or_next{group}.{index}` : rejected
            let captures: map[string, Operand] = {}
            let tails: list[ListRestBinding] = []
            try self.test_pattern(alternatives.get(index), value, next, captures, tails)
            if index > 0 and (slots.len() != captures.len() or sources.len() != tails.len()):
                return Err(unsupported(pattern))
            for name, operand in captures:
                let ty = self.layouts.payload_type(operand.kind)
                if index == 0:
                    slots.set(name, StorageSlot { kind: operand.kind, address: self.entry_slot(ty) })
                let slot = slots.get(name)
                if slot is not StorageSlot or slot.kind != operand.kind:
                    return Err(unsupported(pattern))
                self.lines.append(`    store {ty} {operand.value}, ptr {slot.address}`)
            for tail in tails:
                let name = tail.pattern.value
                if index == 0:
                    let source = Operand { kind: tail.source.kind, value: self.entry_slot('ptr') }
                    sources.set(name, ListRestBinding(tail.pattern, source, self.entry_slot('i64')))
                let destination = sources.get(name)
                if destination is not ListRestBinding or destination.source.kind != tail.source.kind:
                    return Err(unsupported(pattern))
                self.lines.append(`    store ptr {tail.source.value}, ptr {destination.source.value}`)
                self.lines.append(`    store i64 {tail.prefix}, ptr {destination.prefix}`)
            self.lines.append(`    br label %{found}`)
            if more:
                self.lines.append(`{next}:`)
        self.lines.append(`{found}:`)
        for name, slot in slots:
            names.set(name, self.load_slot(slot, slot.kind))
        for binding in sources.values():
            if rests is not list[ListRestBinding]:
                return Err(unsupported(pattern))
            let source = self.output(`load ptr, ptr {binding.source.value}`)
            let prefix = self.output(`load i64, ptr {binding.prefix}`)
            rests.append(ListRestBinding(binding.pattern, Operand { kind: binding.source.kind, value: source }, prefix))
        return Ok(None)

    fn require_pattern(self, condition: string, rejected: string) -> None:
        let matched = `pattern_yes{self.next_label()}`
        self.lines.append(`    br i1 {condition}, label %{matched}, label %{rejected}`)
        self.lines.append(`{matched}:`)

    fn test_enum_pattern(self, pattern: Node, value: Operand, rejected: string,
                         names: map[string, Operand], enumeration: EnumLayout, variant: string,
                         rests: Option[list[ListRestBinding]]) -> Result[None, CodegenError]:
        let index: int64 = 0
        loop index < enumeration.variants.len() and enumeration.variants.get(index) != variant:
            index += 1
        if index == enumeration.variants.len():
            return Err(unsupported(pattern))
        let header = '{ i64, ptr, i64 }'
        let address = self.output(`getelementptr {header}, ptr {value.value}, i32 0, i32 2`)
        let tag = self.output(`load i64, ptr {address}`)
        self.require_pattern(self.output(`icmp eq i64 {tag}, {index}`), rejected)
        if pattern.children.len() == 0:
            return Ok(None)
        let layout = self.layouts.record_layout(enumeration.records.get(variant, ''))
        if layout is not LoweredRecord:
            return Err(unsupported(pattern))
        let fields = self.output(`getelementptr {header}, ptr {value.value}, i32 1`)
        let record_ty = record_type(layout.name)
        for field in pattern.children:
            if field.kind == 'RestPattern' and field.value == '_':
                continue
            let field_index = layout.field_index(field.value)
            if field.kind != 'MapEntry' or field_index < 0:
                return Err(unsupported(field))
            let kind = layout.fields.get(field_index).kind
            let field_slot = self.output(`getelementptr {record_ty}, ptr {fields}, i32 0, i32 {field_index}`)
            let loaded = self.output(`load {self.layouts.payload_type(kind)}, ptr {field_slot}`)
            try self.test_pattern(field.children.get(0), Operand { kind: kind, value: loaded }, rejected, names, rests)
        return Ok(None)
