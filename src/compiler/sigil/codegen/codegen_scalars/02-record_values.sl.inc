    fn record_expression(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let layout = self.layouts.record_layout(kind)
        if layout is not LoweredRecord:
            return Err(unsupported(node))
        let aggregate = 'zeroinitializer'
        let ty = self.layouts.llvm_type(kind)
        let storage = self.hold_temporary(Operand { kind: kind, value: aggregate, owned: true })
        let supplied: set[int64] = {}
        for part in node.children:
            if part.kind == 'TypeArguments':
                continue
            if part.kind == 'SpreadExpression':
                let spread = try self.expression(part.children.get(0))
                if spread.kind != kind:
                    return Err(unsupported(part))
                let copied = self.retain(spread)
                self.release(Operand { kind: kind, value: aggregate, owned: true })
                aggregate := copied
                for index in 0..layout.fields.len():
                    supplied.add(index)
            else:
                let index = layout.field_index(part.value)
                if index < 0 or part.kind != 'NamedArgument':
                    return Err(unsupported(part))
                let child = part.children.get(0)
                let field = layout.fields.get(index).kind
                let value = try self.convert(try self.expression(child), field, child)
                aggregate := self.insert_record_field(ty, aggregate, index, value, supplied.contains(index))
                supplied.add(index)
            self.lines.append(`    store {ty} {aggregate}, ptr {storage}`)
        for index in 0..layout.fields.len():
            if supplied.contains(index):
                continue
            let field = layout.fields.get(index)
            let initializer = layout.defaults.get(field.name)
            if initializer is not Node:
                return Err(unsupported(node))
            let label = `@.sigil.record.default.{encoding.hex(encoding.utf8(kind))}.{index}`
            let definition = DefaultExpression(label, layout.scope, initializer, field.kind)
            let effects = layout.default_effects.get(field.name)
            definition.effectful := effects is set[string] and suspending_default(effects)
            if definition.effectful and self.effect_signal == 'null':
                return Err(unsupported(initializer))
            self.layouts.register_default(definition)
            let value = self.object_invoke(label, field.kind, [], effectful=definition.effectful)
            if definition.effectful:
                try self.check_effect_abort()
            aggregate := self.insert_record_field(ty, aggregate, index, value, false)
            self.lines.append(`    store {ty} {aggregate}, ptr {storage}`)
        if layout.has_invariants and (self.substitutions.len() != 0 or
            not self.proven_site(node.token, 'record', 'invariant')):
            let arguments: list[string] = []
            let kinds: list[string] = []
            for index in 0..layout.fields.len():
                let field = layout.fields.get(index)
                let value = self.output(`extractvalue {ty} {aggregate}, {index}`)
                arguments.append(`{self.layouts.payload_type(field.kind)} {value}`)
                kinds.append(field.kind)
            let template = layout.name.slice(0, layout.name.find('[') ?? layout.name.len())
            let name = `.record.invariant.{template}`
            let checker = symbol(layout.scope, name)
            if template != layout.name:
                let declared = self.signatures.get(qualified(layout.scope, name))
                if declared is not Signature:
                    return Err(unsupported(node))
                let bindings = self.layouts.record_specialization_types(kind, declared.generics.names)
                let signature = Signature(name, declared.token, declared.parameters, kinds, 'none', declared.body, declared.generics)
                signature.module_name := declared.module_name
                signature.pure := declared.pure
                checker := `{checker}.types.{encoding.hex(encoding.utf8(kind))}`
                self.layouts.register_specialization(FunctionSpecialization(checker, signature, bindings))
            self.mark_contract_call(node)
            self.lines.append(`    call void {checker}({', '.join(arguments)})`)
        let _ = self.managed_slots.pop()
        return Ok(Operand { kind: kind, value: aggregate, owned: true })

    fn enum_record_expression(self, node: Node, kind: string, variant: string) -> Result[Operand, CodegenError]:
        let enumeration = self.layouts.enum_layout(kind)
        if enumeration is not EnumLayout:
            return Err(unsupported(node))
        let payload_kind = enumeration.records.get(variant, '')
        let tag: int64 = 0
        loop tag < enumeration.variants.len() and enumeration.variants.get(tag) != variant:
            tag += 1
        if tag == enumeration.variants.len() or payload_kind == '':
            return Err(unsupported(node))
        let payload = try self.record_expression(node, payload_kind)
        let ty = self.layouts.llvm_type(payload_kind)
        let slot = self.entry_slot(ty)
        self.lines.append(`    store {ty} {payload.value}, ptr {slot}`)
        let operations = element_operations(payload_kind)
        let table = `@.sigil.enum.table.{encoding.hex(encoding.utf8(payload_kind))}`
        self.element_types.add(payload_kind)
        self.native_declarations.set(table, `{table} = private constant [2 x ptr] [ptr @sigil_enum_destroy, ptr @{operations}]`)
        let pointer = self.output(`call ptr @sigil_enum_new(ptr {table}, i64 {tag}, ptr {slot})`)
        return Ok(Operand { kind: kind, value: pointer, owned: true })

    fn widen_refined_record(self, operand: Operand, target: string, node: Node) -> Result[Operand, CodegenError]:
        let layout = self.layouts.record_layout(target)
        if layout is not LoweredRecord:
            return Err(unsupported(node))
        let source_type = self.layouts.llvm_type(operand.kind)
        let target_type = self.layouts.llvm_type(target)
        let result = 'zeroinitializer'
        # The analyzer verified that all fields retain their storage type.
        for index in 0..layout.fields.len():
            let kind = layout.fields.get(index).kind
            let value = self.output(`extractvalue {source_type} {operand.value}, {index}`)
            result := self.output(`insertvalue {target_type} {result}, {self.layouts.payload_type(kind)} {value}, {index}`)
        return Ok(Operand { ...operand, kind: target, value: result })

    fn insert_record_field(self, ty: string, aggregate: string, index: int64, operand: Operand, replacing: bool) -> string:
        let field_type = self.layouts.payload_type(operand.kind)
        let value = operand.kind == 'none' ? '0' : self.snapshot(operand)
        if replacing and self.needs_storage(operand.kind):
            let previous = self.output(`extractvalue {ty} {aggregate}, {index}`)
            self.release(Operand { kind: operand.kind, value: previous, owned: true })
        return self.output(`insertvalue {ty} {aggregate}, {field_type} {value}, {index}`)
