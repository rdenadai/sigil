    fn lower_derived_method(self, layout: LoweredClass, method: ClassMethod) -> Result[list[string], CodegenError]:
        let signature = method.signature
        let receiver = Operand { kind: layout.source.name, value: '%self' }
        let other = Operand { kind: layout.source.name, value: '%other' }
        let parameters = method.is_static ? [] : ['ptr %self']
        if signature.parameters.len() != 0:
            parameters.append('ptr %other')
        let name = signature.name
        let ty = self.layouts.llvm_type(signature.return_type)
        let callee = class_symbol(layout.source.name, `method.{name}`)
        let header = `{ty} {callee}({', '.join(parameters)})`
        if not method.available:
            # Dispatch through a base type can still reach this method.
            self.native_declarations.set('abort', 'declare void @abort()')
            return Ok(self.defined_function(header, ['    call void @abort()', '    unreachable']))
        let value = match name:
            'to_string' => try self.derived_string(layout, receiver, method.node)
            'equals' or 'compare' => try self.derived_comparison(layout, receiver, other, name == 'compare', method.node)
            'hash' => self.derived_hash(layout, receiver)
            _ => try self.derived_object(layout, receiver, other, name, method.node)
        self.lines.append(`    ret {ty} {value}`)
        return Ok(self.defined_function(header, self.lines))

    fn derived_string(self, layout: LoweredClass, receiver: Operand, node: Node) -> Result[string, CodegenError]:
        let count = layout.source.derived_fields.len()
        let name = layout.source.node.value
        if count == 0:
            return Ok(self.literal_text(''.join([name, ' {}'])).value)
        let start = self.managed_slots.len()
        let parts = [self.hold_argument(self.literal_text(''.join([name, ' { '])))]
        for index in 0..count:
            let field = layout.source.derived_fields.get(index)
            let prefix = index == 0 ? '' : ', '
            parts.append(self.hold_argument(self.literal_text(`{prefix}{field}: `)))
            let value = self.load_slot(self.object_field(receiver, layout, layout.field_index(field)), '')
            parts.append(self.hold_argument(try self.format_text(value, node)))
        parts.append(self.hold_argument(self.literal_text(' }')))
        let storage = self.entry_slot(`[{parts.len()} x ptr]`)
        for index in 0..parts.len():
            let slot = self.output(`getelementptr ptr, ptr {storage}, i64 {index}`)
            self.lines.append(`    store ptr {parts.get(index).value}, ptr {slot}`)
        let text = self.output(`call ptr @sigil_string_concat(ptr {storage}, i64 {parts.len()})`)
        self.release_temporaries(start)
        return Ok(text)

    fn derived_comparison(self, layout: LoweredClass, receiver: Operand, other: Operand, ordered: bool,
                          node: Node) -> Result[string, CodegenError]:
        for field in layout.source.derived_fields:
            let index = layout.field_index(field)
            let left = self.load_slot(self.object_field(receiver, layout, index), '')
            let right = self.load_slot(self.object_field(other, layout, index), '')
            let start = self.managed_slots.len()
            let lhs = self.hold_argument(left)
            let rhs = self.hold_argument(right)
            let result = ordered ? try self.derived_order(lhs, rhs, node) : self.equal_values(lhs.kind, lhs.value, rhs.value)
            self.release_temporaries(start)
            let equal = ordered ? self.output(`icmp eq i32 {result}, 0`) : result
            let label = self.next_label()
            self.lines.append(`    br i1 {equal}, label %same_field{label}, label %different_field{label}`)
            self.lines.append(`different_field{label}:`)
            self.lines.append(ordered ? `    ret i32 {result}` : '    ret i1 false')
            self.lines.append(`same_field{label}:`)
        return Ok(ordered ? '0' : 'true')

    fn derived_order(self, left: Operand, right: Operand, node: Node) -> Result[string, CodegenError]:
        let kind = refinement_storage(left.kind)
        if kind != left.kind:
            return self.derived_order(Operand { ...left, kind: kind }, Operand { ...right, kind: kind }, node)
        let layout = self.layouts.object_layout(kind)
        if layout is LoweredClass:
            let method = layout.method('compare')
            if method is not ClassMethod:
                return Err(unsupported(node))
            let callee = self.object_dispatch(left.value, layout.method_slot('compare'), 'compare')
            return Ok(self.object_invoke(callee, 'int32', [right], left.value).value)
        if kind == 'string':
            return Ok(self.output(`call i32 @sigil_string_compare(ptr {left.value}, ptr {right.value})`))
        let element = variadic_tuple_element(kind)
        if element != '':
            let compare = try self.order_callback(element, node)
            return Ok(self.output(`call i32 @sigil_tuple_order(ptr {left.value}, ptr {right.value}, ptr {compare})`))
        if fixed_tuple_kind(kind):
            return self.order_aggregate(left, right, tuple_parts(kind), node)
        let enumeration = self.layouts.enum_layout(kind)
        if enumeration is EnumLayout and enumeration.ordered_by_fields:
            return self.order_enum(left, right, enumeration, node)
        let record_layout = self.layouts.record_layout(kind)
        if record_layout is LoweredRecord:
            let parts: list[string] = []
            for field in record_layout.fields:
                parts.append(field.kind)
            return self.order_aggregate(left, right, parts, node)
        if not scalar(kind):
            return Err(unsupported(node))
        let ty = self.layouts.llvm_type(kind)
        let after = ''
        let before = ''
        if floating(kind):
            let left_nan = self.output(`fcmp uno {ty} {left.value}, {left.value}`)
            let right_nan = self.output(`fcmp uno {ty} {right.value}, {right.value}`)
            let unlike = self.output(`xor i1 {left_nan}, {right_nan}`)
            let greater = self.output(`fcmp ogt {ty} {left.value}, {right.value}`)
            let less = self.output(`fcmp olt {ty} {left.value}, {right.value}`)
            after := self.output(`select i1 {unlike}, i1 {left_nan}, i1 {greater}`)
            before := self.output(`select i1 {unlike}, i1 {right_nan}, i1 {less}`)
        else:
            let domain = signed(kind) ? 's' : 'u'
            after := self.output(`icmp {domain}gt {ty} {left.value}, {right.value}`)
            before := self.output(`icmp {domain}lt {ty} {left.value}, {right.value}`)
        let above = self.output(`zext i1 {after} to i32`)
        let below = self.output(`zext i1 {before} to i32`)
        return Ok(self.output(`sub i32 {above}, {below}`))

    fn order_aggregate(self, left: Operand, right: Operand, parts: list[string], node: Node) -> Result[string, CodegenError]:
        let ty = self.layouts.llvm_type(left.kind)
        let slot = self.entry_slot('i32')
        self.lines.append(`    store i32 0, ptr {slot}`)
        let end = self.next_label()
        for index in 0..parts.len():
            let kind = parts.get(index)
            let a = self.output(`extractvalue {ty} {left.value}, {index}`)
            let b = self.output(`extractvalue {ty} {right.value}, {index}`)
            let result = try self.derived_order(Operand { kind: kind, value: a }, Operand { kind: kind, value: b }, node)
            self.lines.append(`    store i32 {result}, ptr {slot}`)
            let same = self.output(`icmp eq i32 {result}, 0`)
            let next = self.next_label()
            self.lines.append(`    br i1 {same}, label %order_next{next}, label %order_done{end}`)
            self.lines.append(`order_next{next}:`)
        self.lines.append(`    br label %order_done{end}`)
        self.lines.append(`order_done{end}:`)
        return Ok(self.output(`load i32, ptr {slot}`))

    fn order_enum(self, left: Operand, right: Operand, enumeration: EnumLayout, node: Node) -> Result[string, CodegenError]:
        let header = '{ i64, ptr, i64 }'
        let left_address = self.output(`getelementptr {header}, ptr {left.value}, i32 0, i32 2`)
        let right_address = self.output(`getelementptr {header}, ptr {right.value}, i32 0, i32 2`)
        let left_tag = self.output(`load i64, ptr {left_address}`)
        let right_tag = self.output(`load i64, ptr {right_address}`)
        let pick = self.output(`icmp ult i64 {left_tag}, {right_tag}`)
        let same = self.output(`icmp eq i64 {left_tag}, {right_tag}`)
        let tag_order = self.output(`select i1 {pick}, i32 -1, i32 1`)
        let order = self.output(`select i1 {same}, i32 0, i32 {tag_order}`)
        let slot = self.entry_slot('i32')
        let end = self.next_label()
        let cases: list[string] = []
        for index in 0..enumeration.variants.len():
            let variant = enumeration.records.get(enumeration.variants.get(index), '')
            let fields = self.layouts.record_layout(variant)
            if fields is LoweredRecord and fields.fields.len() > 0:
                cases.append(`i64 {index}, label %enum_order_{end}_{index}`)
        if cases.len() == 0:
            return Ok(order)
        self.lines.append(`    store i32 {order}, ptr {slot}`)
        self.lines.append(`    br i1 {same}, label %enum_same{end}, label %enum_order_done{end}`)
        self.lines.append(`enum_same{end}:`)
        self.lines.append(`    switch i64 {left_tag}, label %enum_order_done{end} [ {' '.join(cases)} ]`)
        for index in 0..enumeration.variants.len():
            let variant = enumeration.records.get(enumeration.variants.get(index), '')
            let layout = self.layouts.record_layout(variant)
            if layout is LoweredRecord and layout.fields.len() > 0:
                self.lines.append(`enum_order_{end}_{index}:`)
                let left_payload = self.output(`getelementptr {header}, ptr {left.value}, i32 1`)
                let right_payload = self.output(`getelementptr {header}, ptr {right.value}, i32 1`)
                let ty = self.layouts.llvm_type(variant)
                let a = Operand { kind: variant, value: self.output(`load {ty}, ptr {left_payload}`) }
                let b = Operand { kind: variant, value: self.output(`load {ty}, ptr {right_payload}`) }
                let parts: list[string] = []
                for field in layout.fields:
                    parts.append(field.kind)
                let result = try self.order_aggregate(a, b, parts, node)
                self.lines.append(`    store i32 {result}, ptr {slot}`)
                self.lines.append(`    br label %enum_order_done{end}`)
        self.lines.append(`enum_order_done{end}:`)
        return Ok(self.output(`load i32, ptr {slot}`))

    fn derived_hash(self, layout: LoweredClass, receiver: Operand) -> string:
        if layout.source.derived_fields.len() == 0:
            return '0'
        let combined = '1469598103934665603'
        for name in layout.source.derived_fields:
            let value = self.load_slot(self.object_field(receiver, layout, layout.field_index(name)), '')
            let held = self.hold_argument(value)
            let hash = self.hash_value(held.kind, held.value)
            combined := self.output(`call i64 @sigil_hash_field(i64 {combined}, i64 {hash})`)
        self.release_temporaries(0)
        return combined

    fn derived_object(self, layout: LoweredClass, receiver: Operand, other: Operand, name: string,
                      node: Node) -> Result[string, CodegenError]:
        let result = self.allocate_instance(layout)
        let start = self.managed_slots.len()
        let kept = self.hold_temporary(result)
        for field in layout.source.derived_fields:
            let index = layout.field_index(field)
            let slot = self.object_field(result, layout, index)
            let before = self.managed_slots.len()
            let value = Operand { kind: slot.kind, value: '' }
            if name == 'default':
                value := try self.derived_default(layout, result, index, node)
            else:
                let lhs = self.hold_argument(self.load_slot(self.object_field(receiver, layout, index), ''))
                if name == 'clone':
                    value := try self.derived_clone(lhs, node)
                else:
                    let args: list[Operand] = []
                    if name != 'negate':
                        args.append(self.hold_argument(self.load_slot(self.object_field(other, layout, index), '')))
                    value := try self.lower_core_arithmetic(lhs, name, args, node)
            self.store_object_field(slot, value)
            self.release_temporaries(before)
        let instance = self.output(`load ptr, ptr {kept}`)
        let _ = self.managed_slots.pop()
        self.release_temporaries(start)
        return Ok(instance)

    fn derived_default(self, layout: LoweredClass, instance: Operand, index: int64, node: Node) -> Result[Operand, CodegenError]:
        let field = layout.fields.get(index)
        let kind = field.kind
        if field.initialized:
            let callee = class_symbol(layout.field_owners.get(index), `default.{field.node.value}`)
            return Ok(self.object_invoke(callee, kind, [], instance.value))
        return self.default_operand(kind, node)

    fn default_operand(self, kind: string, node: Node) -> Result[Operand, CodegenError]:
        let raw = refinement_storage(kind)
        if raw != kind:
            let base = try self.default_operand(raw, node)
            return Ok(Operand { ...base, kind: kind })
        if array_parts(kind).len() != 0:
            return self.default_array(kind, node)
        if tuple_parts(kind).len() != 0:
            let children: list[Node] = []
            for part in tuple_parts(kind):
                children.append(Node('DerivedDefaultValue', part, node.token, []))
            return self.tuple_literal(Node('TupleLiteral', '', node.token, children), kind)
        if kind == 'string':
            return Ok(self.literal_text(''))
        if floating(kind):
            return Ok(Operand { kind: kind, value: '0.0' })
        if kind == 'complex':
            return Ok(Operand { kind: kind, value: 'zeroinitializer' })
        if kind == 'none' or scalar(kind):
            return Ok(Operand { kind: kind, value: '0' })
        if option_part(kind) != '':
            return Ok(Operand { kind: kind, value: 'zeroinitializer' })
        let family = self.layouts.reference_family(kind)
        if family == 'list':
            return self.list_literal(Node('ListLiteral', '', node.token, []), kind)
        if family in ['map', 'set']:
            return self.hashed_literal(Node('MapLiteral', '', node.token, []), kind)
        let template = self.layouts.record_layout(kind)
        if template is LoweredRecord:
            let name = record_static_name(template.source_name, 'default')
            let signature = self.signatures.get(qualified(template.scope, name))
            if signature is Signature:
                let callee = self.specialize_derived_function(signature, kind)
                return Ok(self.object_invoke(callee.label, kind, []))
        let target = self.layouts.object_layout(kind)
        if target is LoweredClass and target.source.methods.get('default') is ClassMethod:
            return Ok(self.object_invoke(class_symbol(kind, 'method.default'), kind, []))
        return Err(unsupported(node))

    fn lower_core_arithmetic(self, receiver: Operand, name: string, args: list[Operand], node: Node) -> Result[Operand, CodegenError]:
        let kind = receiver.kind
        let storage = refinement_storage(kind)
        if storage != kind:
            let raw = Operand { kind: storage, value: receiver.value }
            let operands: list[Operand] = []
            for argument in args:
                operands.append(Operand { kind: storage, value: argument.value })
            let result = try self.lower_core_arithmetic(raw, name, operands, node)
            return self.check_refined_operand(node, kind, result)
        let template = self.layouts.record_layout(kind)
        if template is LoweredRecord:
            let member = record_static_name(template.source_name, name)
            let signature = self.signatures.get(qualified(template.scope, member))
            if signature is not Signature:
                return Err(unsupported(node))
            if signature.generics.names.len() == 0:
                return Ok(self.object_invoke(symbol(template.scope, member), kind, [receiver, ...args]))
            let callee = self.specialize_derived_function(signature, kind)
            return Ok(self.object_invoke(callee.label, kind, [receiver, ...args]))
        let layout = self.layouts.object_layout(kind)
        if layout is LoweredClass:
            let method = layout.method(name)
            if method is not ClassMethod:
                return Err(unsupported(node))
            let signature = method.signature
            let callee = (user_effects(signature) ? self.method_dispatch_label(layout.source.name, signature, [], from_super=false) :
                          self.object_dispatch(receiver.value, layout.method_slot(name), name))
            return self.invoke_method(callee, signature, args, self.managed_slots.len(), node, receiver.value)
        if name == 'negate':
            if kind == 'complex':
                let (real, imag) = self.complex_parts(receiver.value)
                let a = self.output(`fsub double 0.0, {real}`)
                let b = self.output(`fsub double 0.0, {imag}`)
                return Ok(Operand { kind: kind, value: self.pack_complex(a, b) })
            if floating(kind):
                return Ok(Operand { kind: kind, value: self.output(`fneg {self.layouts.llvm_type(kind)} {receiver.value}`) })
            if signed(kind):
                return Ok(Operand { kind: kind, value: self.checked('ssub', kind, '0', receiver.value, node.token) })
            return Err(unsupported(node))
        let operator = name == 'add' ? '+' : name == 'subtract' ? '-' : name == 'multiply' ? '*' : '/'
        if matrix_element_kind(kind) != '':
            return self.matrix_operation(node, kind, operator, receiver, args.get(0))
        if kind == 'complex':
            return self.complex_binary(node, operator, receiver.value, args.get(0).value)
        if kind == 'byte' and operator != '/':
            let wording = operator == '+' ? 'uadd' : operator == '-' ? 'usub' : 'umul'
            let value = self.checked(wording, kind, receiver.value, args.get(0).value, node.token)
            return Ok(Operand { kind: kind, value: value })
        if floating(kind):
            return self.float_binary(node, kind, operator, receiver.value, args.get(0).value)
        if signed(kind) and operator != '/':
            return self.integer_binary(node, kind, operator, receiver.value, args.get(0).value)
        return Err(unsupported(node))
