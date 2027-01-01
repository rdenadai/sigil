    fn junction_literal(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is not Annotation or info.reference_module not in ['@junction-tags', '@junction-retag']:
            return Err(unsupported(node))
        let kinds = tuple_parts(self.resolve_kind(info.reference_name))
        if kinds.len() != node.children.len():
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let values: list[Operand] = []
        for index in 0..kinds.len():
            let child = node.children.get(index)
            let value = try self.convert(try self.expression(child), kinds.get(index), child)
            values.append(self.hold_argument(value))
        let result = self.build_junction(kind, values)
        self.release_temporaries(start)
        return Ok(result)

    fn junction_tag(self, kind: string) -> string:
        let label = `.sigil.junction.tag.{encoding.hex(encoding.utf8(kind))}`
        self.constants.set(label, kind)
        return `@{label}`

    fn junction_mode(self, kind: string) -> int64:
        return kind == 'all' or kind.starts_with('all[') ? 1 : 0

    fn build_junction(self, kind: string, values: list[Operand], share: bool = false) -> Operand:
        let item_type = '{ ptr, ptr, ptr, ptr }'
        let array_type = `[{values.len()} x {item_type}]`
        let items = values.len() == 0 ? 'null' : self.entry_slot(array_type)
        for index in 0..values.len():
            let value = values.get(index)
            let storage = self.entry_slot(self.layouts.element_storage_type(value.kind))
            self.store_element(storage, value.kind, value.value)
            self.element_types.add(value.kind)
            let item = self.output(`getelementptr inbounds {array_type}, ptr {items}, i32 0, i64 {index}`)
            let fields = [`@{element_operations(value.kind)}`, self.junction_tag(value.kind), storage, self.junction_printer(value.kind)]
            for field in 0..fields.len():
                let slot = self.output(`getelementptr inbounds {item_type}, ptr {item}, i32 0, i32 {field}`)
                self.lines.append(`    store ptr {fields.get(field)}, ptr {slot}`)
        let operation = share ? 'sigil_junction_share' : 'sigil_junction_new'
        self.native_declarations.set(operation, `declare ptr @{operation}(i8, ptr, i64)`)
        let value = self.output(`call ptr @{operation}(i8 {self.junction_mode(kind)}, ptr {items}, i64 {values.len()})`)
        return Operand { kind: kind, value: value, owned: true }

    fn junction_index(self, node: Node) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let index = node.children.get(1)
        let start = self.managed_slots.len()
        let value = self.hold_argument(try self.expression(subject))
        let position = try self.convert(try self.expression(index), 'int64', index)
        let selected = self.junction_at(value.value, position.value, node.token)
        self.release_temporaries(start)
        return Ok(Operand { kind: value.kind, value: selected, owned: true })

    fn junction_at(self, pointer: string, index: string, token: Token) -> string:
        let source = (token.line << 32) | token.column
        self.native_declarations.set('sigil_junction_single', 'declare ptr @sigil_junction_single(ptr, i64, ptr, i64)')
        return self.output(`call ptr @sigil_junction_single(ptr {pointer}, i64 {index}, ptr @{self.source_label}, i64 {source})`)

    fn junction_printer(self, kind: string) -> string:
        # Native complex values are inline pairs, so use their native text callback.
        if kind == 'complex':
            return self.text_printer(kind)
        let suffix = match refinement_storage(kind):
            'none' => 'none'
            'bool' => 'bool'
            'byte' => 'byte'
            'int8' => 'i8'
            'int32' => 'i32'
            'int64' => 'i64'
            'char' => 'char'
            'float32' => 'f32'
            'float64' => 'f64'
            'string' => 'string'
            _ => junction_kind(kind) ? 'nested' : ''
        if suffix != '':
            let name = `sigil_junction_print_{suffix}`
            self.native_declarations.set(name, `declare void @{name}(ptr)`)
            return `@{name}`
        if not fixed_tuple_kind(kind):
            return 'null'
        let name = `.sigil.junction.print.{encoding.hex(encoding.utf8(kind))}`
        if self.native_declarations.get(name) is None:
            let tuple_type = self.layouts.payload_type(kind)
            let parts = tuple_parts(kind)
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            emitter.put_text('(')
            for index in 0..parts.len():
                let printer = self.junction_printer(parts.get(index))
                if printer == 'null':
                    return 'null'
                if index != 0:
                    emitter.put_text(', ')
                let slot = emitter.output(`getelementptr inbounds {tuple_type}, ptr %value, i32 0, i32 {index}`)
                if parts.get(index) == 'bool':
                    let stored = emitter.entry_slot('i8')
                    let loaded = emitter.output(`load i1, ptr {slot}`)
                    emitter.store_element(stored, 'bool', loaded)
                    emitter.lines.append(`    call void {printer}(ptr {stored})`)
                else:
                    emitter.lines.append(`    call void {printer}(ptr {slot})`)
            emitter.put_text(parts.len() == 1 ? ',)' : ')')
            emitter.lines.append('    ret void')
            let header = `internal void @{name}(ptr %value)`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return `@{name}`

    fn boolean_junction(self, kind: string) -> bool:
        for item in junction_parts(kind):
            if item != 'bool' and (not junction_kind(item) or not self.boolean_junction(item)):
                return false
        return true

    fn collapse_junction(self, value: Operand, node: Node) -> Result[Operand, CodegenError]:
        if not self.boolean_junction(value.kind):
            return Err(unsupported(node))
        self.native_declarations.set('sigil_junction_collapse_bool', 'declare i8 @sigil_junction_collapse_bool(ptr)')
        let status = self.output(`call i8 @sigil_junction_collapse_bool(ptr {value.value})`)
        self.release(value)
        return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {status}, 0`) })

    fn junction_binary(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let left = self.hold_argument(try self.expression(node.children.get(0)))
        let right = self.hold_argument(try self.expression(node.children.get(1)))
        let output = try self.distribute_binary(node, kind, left, right)
        self.release_temporaries(start)
        return Ok(output)

    fn distribute_binary(self, node: Node, kind: string, left: Operand, right: Operand) -> Result[Operand, CodegenError]:
        let left_types = junction_kind(left.kind) ? junction_parts(left.kind) : [left.kind]
        let right_types = junction_kind(right.kind) ? junction_parts(right.kind) : [right.kind]
        let results = junction_parts(kind)
        let count = left_types.len() * right_types.len()
        if count != results.len():
            return Err(unsupported(node))
        let lhs = junction_kind(left.kind) ? left : self.build_junction(kind, [left], share=true)
        let rhs = junction_kind(right.kind) ? right : self.build_junction(kind, [right], share=true)
        let case_type = '{ ptr, ptr, ptr, ptr, ptr, ptr }'
        let array_type = `[{count} x {case_type}]`
        let cases = count == 0 ? 'null' : self.entry_slot(array_type)
        for row in 0..left_types.len():
            let left_type = left_types.get(row)
            for column in 0..right_types.len():
                let index = row * right_types.len() + column
                let right_type = right_types.get(column)
                let result = results.get(index)
                let apply = try self.junction_binary_callback(node, left_type, right_type, result)
                self.element_types.add(result)
                let fields = [self.junction_tag(left_type), self.junction_tag(right_type),
                              `@{element_operations(result)}`, self.junction_tag(result), self.junction_printer(result), apply]
                let item = self.output(`getelementptr inbounds {array_type}, ptr {cases}, i32 0, i64 {index}`)
                for field in 0..fields.len():
                    let slot = self.output(`getelementptr inbounds {case_type}, ptr {item}, i32 0, i32 {field}`)
                    self.lines.append(`    store ptr {fields.get(field)}, ptr {slot}`)
        self.native_declarations.set('sigil_junction_map_binary', 'declare ptr @sigil_junction_map_binary(ptr, ptr, i8, ptr, i64)')
        let mapped = self.output(`call ptr @sigil_junction_map_binary(ptr {lhs.value}, ptr {rhs.value}, i8 {self.junction_mode(kind)}, ptr {cases}, i64 {count})`)
        self.release(lhs)
        self.release(rhs)
        return Ok(Operand { kind: kind, value: mapped, owned: true })

    fn junction_binary_callback(self, node: Node, left: string, right: string, kind: string) -> Result[string, CodegenError]:
        let context = encoding.hex(encoding.utf8(','.join([node.token.kind, left, right, kind])))
        let name = `.sigil.junction.binary{self.source_label}.{node.token.line}.{node.token.column}.{context}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let a = Operand { kind: left, value: emitter.load_element('%left', left) }
            let b = Operand { kind: right, value: emitter.load_element('%right', right) }
            let result = try emitter.junction_binary_member(node, kind, a, b)
            emitter.store_element('%result', kind, emitter.retain(result))
            emitter.lines.append('    ret void')
            let header = `internal void @{name}(ptr %left, ptr %right, ptr %result)`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(`@{name}`)

    fn junction_binary_member(self, node: Node, kind: string, left: Operand, right: Operand) -> Result[Operand, CodegenError]:
        if junction_kind(kind):
            return self.distribute_binary(node, kind, left, right)
        if matrix_element_kind(kind) != '':
            return self.matrix_operation(node, kind, node.token.kind, left, right)
        if node.token.kind == 'IN' or node.value == 'not in':
            if right.kind.starts_with('range['):
                let item = try self.coerce(left, 'int64', node)
                let found = self.range_contains(self.range_operand_bounds(right), item)
                let value = node.value == 'not in' ? self.output(`xor i1 {found}, true`) : found
                return Ok(Operand { kind: 'bool', value: value })
            let layout = self.layouts.object_layout(right.kind)
            if layout is LoweredClass:
                let method = layout.method('contains')
                let slot = layout.method_slot('contains')
                if method is not ClassMethod or slot < 0:
                    return Err(unsupported(node))
                let item = try self.convert(left, method.signature.parameter_types.get(0), node)
                let target = self.object_dispatch(right.value, slot, 'contains')
                let found = self.object_invoke(target, 'bool', [item], right.value)
                self.release(item)
                let value = node.value == 'not in' ? self.output(`xor i1 {found.value}, true`) : found.value
                return Ok(Operand { kind: 'bool', value: value })
            let family = self.layouts.reference_family(right.kind)
            let element = match family:
                'list' => list_element(right.kind)
                'array' => array_parts(right.kind).get(0)
                'set' => set_element(right.kind)
                'map' => map_parts(right.kind).get(0)
                _ => ''
            if element == '':
                return Err(unsupported(node))
            let item = try self.convert(left, refinement_storage(element), node)
            let slot = self.entry_slot(self.layouts.element_storage_type(element))
            self.store_element(slot, element, item.value)
            let status = self.output(`call i8 @sigil_{family}_contains(ptr {right.value}, ptr {slot})`)
            self.release(item)
            let predicate = node.value == 'not in' ? 'eq' : 'ne'
            return Ok(Operand { kind: 'bool', value: self.output(`icmp {predicate} i8 {status}, 0`) })
        if node.kind == 'CallExpression' and node.value in ['compare', 'equals', 'contains', 'get']:
            return self.junction_builtin_member(node, left, right)
        let source_left = node.children.get(0)
        let source_right = node.children.get(1)
        let operator = node.token.kind
        if kind == 'bool':
            if operator in ['AND', 'OR']:
                let operation = operator == 'AND' ? 'and' : 'or'
                return Ok(Operand { kind: kind, value: self.output(`{operation} i1 {left.value}, {right.value}`) })
            let result = try self.compare_values(node, source_left, left, source_right, right)
            return Ok(Operand { kind: 'bool', value: result })
        if self.layouts.object_layout(left.kind) is LoweredClass or self.layouts.record_layout(left.kind) is LoweredRecord:
            let method = arithmetic_method(operator)
            if method != '':
                return self.lower_core_arithmetic(left, method, [right], node)
        if not (signed(kind) or floating(kind) or kind == 'complex'):
            return Err(unsupported(node))
        let a = try self.coerce(left, kind, source_left)
        let b = try self.coerce(right, kind, source_right)
        if floating(kind):
            return self.float_binary(node, kind, operator, a, b)
        if kind == 'complex':
            return self.complex_binary(node, operator, a, b)
        return self.integer_binary(node, kind, operator, a, b)

    fn junction_builtin_member(self, node: Node, left: Operand, right: Operand) -> Result[Operand, CodegenError]:
        let family = self.layouts.reference_family(left.kind)
        if node.value == 'get' and family in ['list', 'array', 'tuple']:
            let element = family == 'list' ? list_element(left.kind) :
                family == 'tuple' ? variadic_tuple_element(left.kind) : array_parts(left.kind).get(0)
            let index = try self.coerce(right, 'int64', node)
            let slot = self.entry_slot(self.layouts.element_storage_type(element))
            let access = family == 'array' ? 'sigil_array_get' : family == 'tuple' ? 'sigil_tuple_get' : list_access_name(element, 'get')
            let status = self.output(`call i8 @{access}(ptr {left.value}, i64 {index}, ptr {slot})`)
            self.check_indexed_status(status, left, index, 'get', node.token)
            return Ok(Operand { kind: element, value: self.load_element(slot, element), owned: self.needs_storage(element) })
        if node.value == 'contains' and family == 'string':
            let status = self.output(`call i8 @sigil_string_contains(ptr {left.value}, ptr {right.value})`)
            return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {status}, 0`) })
        if node.value == 'contains' and family in ['list', 'array', 'tuple']:
            let element = family == 'list' ? list_element(left.kind) :
                family == 'tuple' ? variadic_tuple_element(left.kind) : array_parts(left.kind).get(0)
            let item = try self.convert(right, element, node)
            let slot = self.entry_slot(self.layouts.element_storage_type(element))
            self.store_element(slot, element, item.value)
            let status = self.output(`call i8 @sigil_{family}_contains(ptr {left.value}, ptr {slot})`)
            self.release(item)
            return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {status}, 0`) })
        let item = try self.convert(right, left.kind, node)
        let result = (node.value == 'compare' ?
            Operand { kind: 'int32', value: try self.derived_order(left, item, node) } :
            Operand { kind: 'bool', value: self.equal_values(left.kind, left.value, item.value) })
        self.release(item)
        return Ok(result)

    fn junction_view_condition(self, node: Node) -> bool:
        if node.children.len() == 0 or node.children.len() > 2:
            return false
        if node.children.len() == 2 and node.children.get(1).kind != 'ElseStatement':
            return false
        let first = node.children.get(0)
        if first.kind == 'ElseStatement':
            return false
        let condition = first.children.get(0)
        if (condition.kind not in ['BinaryExpression', 'LogicalExpression'] or condition.children.len() != 2 or
            condition.token.kind not in ['==', '!=', '<', '<=', '>', '>=']):
            return false
        let left = condition.children.get(0)
        let right = condition.children.get(1)
        let kind = self.node_kind(left)
        if left.kind != 'Identifier' or not junction_kind(kind) or junction_kind(self.node_kind(right)):
            return false
        for member in junction_parts(kind):
            if junction_kind(member):
                return false
        return true

    fn junction_conditional(self, node: Node) -> Result[bool, CodegenError]:
        let first = node.children.get(0)
        let condition = first.children.get(0)
        let source = condition.children.get(0)
        let start = self.managed_slots.len()
        let left = self.hold_argument(try self.expression(source))
        let right = self.hold_argument(try self.expression(condition.children.get(1)))
        let mask = self.hold_argument(try self.distribute_binary(condition, self.node_kind(condition), left, right))
        let matched = try self.collapse_junction(mask, condition)
        self.cover_condition(condition, matched.value)
        let label = self.next_label()
        let yes = `junction_yes{label}`
        let no = `junction_no{label}`
        let done = `junction_join{label}`
        self.lines.append(`    br i1 {matched.value}, label %{yes}, label %{no}`)
        self.lines.append(`{yes}:`)
        let returned = try self.junction_branch(source.value, left, mask, true, first.children.get(1).children)
        if not returned:
            self.lines.append(`    br label %{done}`)
        self.lines.append(`{no}:`)
        let alternate = false
        if node.children.len() == 2:
            alternate := try self.junction_branch(source.value, left, mask, false, node.children.get(1).children)
        if not alternate:
            self.lines.append(`    br label %{done}`)
        if returned and alternate:
            loop self.managed_slots.len() > start:
                let _ = self.managed_slots.pop()
            return Ok(true)
        self.lines.append(`{done}:`)
        self.release_temporaries(start)
        return Ok(false)

    fn junction_branch(self, name: string, source: Operand, mask: Operand, passed: bool,
                       statements: list[Node]) -> Result[bool, CodegenError]:
        let before = self.values
        self.values := before.clone()
        let start = self.managed_slots.len()
        self.native_declarations.set('sigil_junction_filter', 'declare ptr @sigil_junction_filter(ptr, ptr, i8)')
        let flag = passed ? 1 : 0
        let view = self.output(`call ptr @sigil_junction_filter(ptr {source.value}, ptr {mask.value}, i8 {flag})`)
        self.bind(name, Operand { kind: source.kind, value: view, owned: true })
        let returned = try self.block(statements, scoped=false)
        if not returned:
            self.unwind(start)
        loop self.managed_slots.len() > start:
            let _ = self.managed_slots.pop()
        self.values := before
        return Ok(returned)

    fn retype_junction(self, value: Operand, target: string, node: Node) -> Result[Operand, CodegenError]:
        if self.junction_mode(value.kind) != self.junction_mode(target):
            return Err(unsupported(node))
        let source = junction_parts(value.kind)
        let destinations = junction_parts(target)
        let case_type = '{ ptr, ptr, ptr, ptr, ptr, i64, ptr }'
        let array_type = `[{source.len()} x {case_type}]`
        let cases = source.len() == 0 ? 'null' : self.entry_slot(array_type)
        for index in 0..source.len():
            let from_kind = source.get(index)
            let to_kind = ''
            for candidate in destinations:
                if (from_kind != 'none' or candidate == 'none') and self.unit.analysis.records.junction_retype(from_kind, candidate):
                    to_kind := candidate
                    break
            if to_kind == '':
                return Err(unsupported(node))
            self.element_types.add(to_kind)
            let convert = try self.retype_callback(from_kind, to_kind, node)
            let fields = [self.junction_tag(from_kind), `@{element_operations(to_kind)}`, self.junction_tag(to_kind),
                          self.junction_printer(to_kind), 'null', '0', convert]
            let item = self.output(`getelementptr inbounds {array_type}, ptr {cases}, i32 0, i64 {index}`)
            for field in 0..fields.len():
                let slot = self.output(`getelementptr inbounds {case_type}, ptr {item}, i32 0, i32 {field}`)
                let ty = field == 5 ? 'i64' : 'ptr'
                self.lines.append(`    store {ty} {fields.get(field)}, ptr {slot}`)
        self.native_declarations.set('sigil_junction_retype', 'declare ptr @sigil_junction_retype(ptr, ptr, i64)')
        let converted = self.output(`call ptr @sigil_junction_retype(ptr {value.value}, ptr {cases}, i64 {source.len()})`)
        self.release(value)
        return Ok(Operand { kind: target, value: converted, owned: true })
