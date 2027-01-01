    fn indexed_junction_call(self, receiver: Operand, member: Node, method_value: Annotation) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let source = self.hold_argument(receiver)
        let types = member.children.get(member.children.len() - 1)
        let index = types.children.get(0)
        let variable = junction_field_index(index)
        let position = try self.convert(try self.expression(variable), 'int64', variable)
        let selected = self.junction_at(source.value, position.value, index.token)
        self.release_temporaries(start)
        return self.call_junction_value(member, Operand { kind: source.kind, value: selected, owned: true }, method_value)

    fn member_access(self, receiver: Operand, member: Node, token: Token) -> Result[Operand, CodegenError]:
        let method_value = self.kinds.get(key(member.kind, member.token, member.value))
        if method_value is Annotation and method_value.reference_module == '@collection-iterator':
            let iterator = try self.iterator_operand(receiver, iterator_element(self.resolve_kind(method_value.inferred)), member)
            return Ok(member.value == 'reversed' ? self.reverse_iterator(iterator) : iterator)
        if method_value is Annotation and method_value.reference_module == '@text-member' and junction_kind(method_value.inferred):
            return self.distribute_text(receiver, member, self.resolve_kind(method_value.inferred))
        if junction_kind(receiver.kind):
            if method_value is Annotation and method_value.reference_module == '@junction-chain' and member.children.len() == 1:
                let field = Node(member.kind, member.value, member.token, [])
                let projected = try self.distribute_unary(field, receiver, self.resolve_kind(method_value.inferred))
                return self.member_access(projected, member.children.get(0), token)
            if method_value is Annotation and method_value.reference_module == '@junction-method':
                let common = self.resolve_kind(method_value.reference_name)
                let layout = self.layouts.object_layout(common)
                if layout is not LoweredClass:
                    return Err(unsupported(member))
                return self.object_member(receiver, member, token, layout)
            if (method_value is Annotation and method_value.reference_module == '@junction-member' and
                member.kind == 'CallExpression' and self.homogeneous_receiver(receiver.kind)):
                let instance = junction_parts(receiver.kind).get(0)
                let interface_layout = self.layouts.protocol_layout(instance)
                if interface_layout is LoweredProtocol and interface_layout.slot(member.value) >= 0:
                    return self.protocol_member(receiver, interface_layout, member, token)
                let layout = self.layouts.object_layout(instance)
                if layout is LoweredClass:
                    let method = layout.method(member.value)
                    if method is ClassMethod and method.signature.generics.names.len() > 0:
                        return self.object_member(receiver, member, token, layout)
            if (method_value is Annotation and method_value.reference_module == '@junction-member' and
                member.kind == 'CallExpression' and member.value == 'contains' and member.children.len() == 1 and
                self.junction_sequence_receiver(receiver.kind)):
                let start = self.managed_slots.len()
                let source = self.hold_argument(receiver)
                let needle = self.hold_argument(try self.expression(member.children.get(0)))
                let result = try self.distribute_binary(member, self.resolve_kind(method_value.inferred), source, needle)
                self.release_temporaries(start)
                return Ok(result)
            if (method_value is Annotation and method_value.reference_module == '@junction-member' and
                member.kind == 'CallExpression' and member.value in ['contains', 'get'] and self.junction_hashed_receiver(receiver.kind)):
                let start = self.managed_slots.len()
                let inputs = [self.hold_argument(receiver)]
                let indexes: set[int64] = {0}
                if member.value == 'contains':
                    let needle = collection_argument(member.children.get(map_needle_index(member.children)))
                    let item = self.hold_argument(try self.expression(needle))
                    inputs.append(item)
                    if junction_kind(item.kind):
                        indexes.add(1)
                else:
                    for value in (try self.named_collection_operands(member, 'key')):
                        inputs.append(value)
                let result = try self.distribute_call(member, self.resolve_kind(method_value.inferred), None, '@hashed', inputs, indexes)
                self.release_temporaries(start)
                return Ok(result)
            if (method_value is not Annotation or method_value.reference_module != '@junction-member' or
                not self.simple_junction_selector(member)):
                return Err(unsupported(member))
            return self.distribute_unary(member, receiver, self.resolve_kind(method_value.inferred))
        if method_value is Annotation and method_value.reference_module == '@junction-callable':
            let field = Node('ClassMemberAccess', member.value, member.token, [])
            return self.indexed_junction_call(try self.member_access(receiver, field, token), member, method_value)
        if method_value is Annotation and method_value.reference_module == '@bound-method-value':
            return self.bound_method_value(receiver, member, self.resolve_kind(method_value.inferred))
        if method_value is Annotation and method_value.reference_module == '@bound-builtin-method-value':
            return self.bound_builtin_method_value(receiver, member, self.resolve_kind(method_value.inferred))
        if member.kind == 'CallExpression' and member.value == 'to_string':
            let info = self.kinds.get(key(member.kind, member.token, member.value))
            if info is Annotation and info.reference_module == '@provided-text':
                return self.format_text(receiver, member)
        if member.kind == 'CallExpression' and member.value in ['clone', 'compare', 'equals', 'hash']:
            let info = self.kinds.get(key(member.kind, member.token, member.value))
            if info is Annotation:
                if info.reference_module == '@provided-clone':
                    return self.copy_value(receiver, member)
                if (info.reference_module == '@provided-compare' or
                    info.reference_module == '@bound-method' and member.value == 'compare' and
                    self.layouts.object_layout(receiver.kind) is None and self.layouts.protocol_layout(receiver.kind) is None):
                    return self.provided_compare(receiver, member)
                if info.reference_module == '@provided-equals':
                    return self.provided_equals(receiver, member)
                if info.reference_module == '@provided-hash':
                    return self.provided_hash(receiver, member)
                if (info.reference_module == '@bound-equality' and self.layouts.object_layout(receiver.kind) is None and
                    self.layouts.protocol_layout(receiver.kind) is None):
                    return member.value == 'hash' ? self.provided_hash(receiver, member) : self.provided_equals(receiver, member)
        if method_value is Annotation and method_value.reference_module == '@json-value':
            return self.lower_json_encoder(receiver, member)
        if (method_value is Annotation and (method_value.reference_module == '@provided-arithmetic' or
            method_value.reference_module == '@bound-method' and member.value in ['add', 'subtract', 'multiply', 'divide', 'negate'] and
            self.layouts.object_layout(receiver.kind) is None and self.layouts.protocol_layout(receiver.kind) is None)):
            let start = self.managed_slots.len()
            let base = refinement_storage(receiver.kind)
            let held = self.hold_argument(try self.convert(receiver, base, member))
            let arguments = try self.provided_operands(base, member, member.value == 'negate' ? 0 : 1)
            let result = try self.lower_core_arithmetic(held, member.value, arguments, member)
            self.release_temporaries(start)
            return Ok(result)
        if (method_value is Annotation and method_value.reference_module == '@bound-method' and
            method_value.reference_name == TO_JSON and self.layouts.object_layout(receiver.kind) is None and
            self.layouts.protocol_layout(receiver.kind) is None):
            return self.lower_json_encoder(receiver, member)
        let receiver_class = self.layouts.object_layout(receiver.kind)
        if receiver_class is LoweredClass:
            return self.object_member(receiver, member, token, receiver_class)
        if is_c_pointer(receiver.kind):
            return self.pointer_access(receiver, member)
        let protocol_layout = self.layouts.protocol_layout(receiver.kind)
        if protocol_layout is LoweredProtocol:
            return self.protocol_member(receiver, protocol_layout, member, token)
        if (method_value is Annotation and method_value.reference_module in ['@bound-method', '@tuple-length'] and
            member.kind == 'CallExpression' and member.children.len() == 0):
            if member.value == 'len':
                return self.builtin_length_of(receiver, member)
            if member.value == 'to_string':
                return self.format_text(receiver, member)
        let family = self.layouts.reference_family(receiver.kind)
        if (member.kind == 'CallExpression' and member.value == 'contains' and
            (variadic_tuple_element(receiver.kind) != '' or family == 'string' and junction_kind(self.node_kind(member)))):
            let start = self.managed_slots.len()
            let held = self.hold_argument(receiver)
            let needle = self.hold_argument(try self.expression(member.children.get(0)))
            let result = (junction_kind(self.node_kind(member)) ? try self.distribute_binary(member, self.node_kind(member), held, needle) :
                          try self.junction_builtin_member(member, held, needle))
            self.release_temporaries(start)
            return Ok(result)
        if family == 'matrix':
            return self.matrix_member(receiver, member, token)
        if family in ['list', 'array'] or family == 'tuple' and member.value in ['get', 'len']:
            return self.sequence_member(receiver, member, token, family)
        if self.layouts.reference_family(receiver.kind) in ['map', 'set']:
            return self.hashed_member(receiver, member, token)
        if receiver.kind.starts_with('Entry[') and member.kind == 'ClassMemberAccess':
            let index = member.value == 'key' ? 0 : (member.value == 'value' ? 1 : -1)
            if index >= 0:
                return self.aggregate_member(receiver, member, token, index, tuple_parts(receiver.kind).get(index))
        if scalar(receiver.kind):
            return self.lower_text_member(Operand { ...receiver, kind: refinement_storage(receiver.kind) }, member, token)
        let layout = self.layouts.record_layout(receiver.kind)
        if layout is not LoweredRecord or member.kind != 'ClassMemberAccess':
            return Err(unsupported(member))
        let index = layout.field_index(member.value)
        if index < 0:
            return Err(unsupported(member))
        return self.aggregate_member(receiver, member, token, index, layout.fields.get(index).kind)

    fn aggregate_member(self, receiver: Operand, member: Node, token: Token, index: int64, kind: string) -> Result[Operand, CodegenError]:
        let value = self.output(`extractvalue {self.layouts.llvm_type(receiver.kind)} {receiver.value}, {index}`)
        let extracted = Operand { kind: kind, value: value }
        if receiver.owned:
            let _ = self.retain(extracted)
            self.release(receiver)
        let operand = Operand { ...extracted, owned: receiver.owned }
        return member.children.len() == 0 ? Ok(operand) : self.member_access(operand, member.children.get(0), token)

    fn pointer_access(self, address: Operand, member: Node) -> Result[Operand, CodegenError]:
        if member.kind != 'CallExpression':
            return Err(unsupported(member))
        if member.value == 'is_null':
            let result = self.output(`icmp eq ptr {address.value}, null`)
            return Ok(Operand { kind: 'bool', value: result })
        let kind = address.kind.slice(4, address.kind.len() - 1)
        let ty = self.layouts.llvm_type(kind)
        if member.value == 'read':
            let result = self.output(`load {ty}, ptr {address.value}`)
            return Ok(Operand { kind: kind, value: result })
        let child = member.children.get(0)
        let operand = try self.expression(child)
        if member.value == 'offset':
            let count = try self.coerce(operand, 'int64', child)
            let result = self.output(`getelementptr {ty}, ptr {address.value}, i64 {count}`)
            return Ok(Operand { kind: address.kind, value: result })
        if member.value == 'write':
            let value = try self.coerce(operand, kind, child)
            self.lines.append(`    store {ty} {value}, ptr {address.value}`)
            return Ok(Operand { kind: 'none', value: '' })
        return Err(unsupported(member))

    fn cast(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        if kind == 'complex':
            return self.complex_cast(node)
        let child = node.children.get(0)
        let original = try self.expression(child)
        let operand = Operand { ...original, kind: refinement_storage(original.kind) }
        let source_ty = self.layouts.llvm_type(operand.kind)
        let target_ty = self.layouts.llvm_type(kind)
        if operand.kind == kind:
            return Ok(operand)
        if operand.kind == 'cstring' and kind == 'string':
            let text = self.output(`call ptr @sigil_ffi_string(ptr {operand.value})`)
            return Ok(Operand { kind: 'string', value: text, owned: true })
        let value = ''
        if operand.kind == 'bool' and kind != 'string':
            let operation = floating(kind) ? 'uitofp' : 'zext'
            value := self.output(`{operation} i1 {operand.value} to {target_ty}`)
            return Ok(Operand { kind: kind, value: value })
        if kind == 'string':
            return self.format_text(operand, node)
        if operand.kind == 'string':
            return self.cast_text(operand, kind, node)
        if kind == 'bool':
            let test = floating(operand.kind) ? 'fcmp one' : 'icmp ne'
            let zero = floating(operand.kind) ? '0.0' : '0'
            value := self.output(`{test} {source_ty} {operand.value}, {zero}`)
        else if floating(kind):
            value := try self.coerce(operand, kind, child)
        else if kind == 'char':
            value := try self.integer_to_char(operand, child, node.token)
        else if floating(operand.kind):
            value := try self.float_to_integer(operand, kind, node.token)
        else:
            if kind == 'byte' and (signed(operand.kind) or operand.kind == 'char'):
                let below = self.output(`icmp slt {source_ty} {operand.value}, 0`)
                let invalid = below
                if width(operand.kind) > 8:
                    let above = self.output(`icmp sge {source_ty} {operand.value}, 256`)
                    invalid := self.output(`or i1 {below}, {above}`)
                self.guard(invalid, '.invalid_byte_cast', node.token)
            else if kind == 'int8' and operand.kind == 'byte':
                self.guard(self.output(`icmp slt i8 {operand.value}, 0`), '.narrow_int8', node.token)
            else if kind != 'byte' and signed(operand.kind) and width(operand.kind) > width(kind):
                # The value fits when it comes back the same.
                let narrow = self.output(`trunc {source_ty} {operand.value} to {target_ty}`)
                let back = self.output(`sext {target_ty} {narrow} to {source_ty}`)
                self.guard(self.output(`icmp ne {source_ty} {back}, {operand.value}`), `.narrow_{kind}`, node.token)
            value := (width(operand.kind) > width(kind) ?
                self.output(`trunc {source_ty} {operand.value} to {target_ty}`) : try self.coerce(operand, kind, child))
        return Ok(Operand { kind: kind, value: value })

    fn cast_text(self, operand: Operand, kind: string, node: Node) -> Result[Operand, CodegenError]:
        if kind == 'char':
            let result = self.entry_slot('i32')
            let valid = self.output(`call i8 @sigil_string_to_scalar(ptr {operand.value}, ptr {result})`)
            self.release(operand)
            self.guard(self.output(`icmp eq i8 {valid}, 0`), '.invalid_string_char', node.token)
            return Ok(Operand { kind: kind, value: self.output(`load i32, ptr {result}`) })
        let parser = match kind:
            'int8' or 'byte' or 'int32' => 'i32'
            'int64' => 'i64'
            'float32' => 'f32'
            'float64' => 'f64'
            'bool' => 'bool'
            _ => ''
        if parser == '':
            return Err(unsupported(node))
        let narrow = kind in ['byte', 'int8']
        let ty = narrow or kind == 'bool' ? 'i32' : self.layouts.llvm_type(kind)
        let place = (node.token.line << 32) | node.token.column
        let parsed = self.output(`call {ty} @sigil_parse_{parser}_value(ptr {operand.value}, ptr @{self.source_label}, i64 {place})`)
        self.release(operand)
        let value = parsed
        if kind == 'bool':
            value := self.output(`icmp ne i32 {parsed}, 0`)
        else if narrow:
            let below = self.output(`icmp slt i32 {parsed}, {kind == 'byte' ? '0' : '-128'}`)
            let above = self.output(`icmp sge i32 {parsed}, {kind == 'byte' ? '256' : '128'}`)
            self.guard(self.output(`or i1 {below}, {above}`), '.invalid_int_cast', node.token)
            value := self.output(`trunc i32 {parsed} to i8`)
        return Ok(Operand { kind: kind, value: value })

    fn integer_to_char(self, operand: Operand, child: Node, token: Token) -> Result[string, CodegenError]:
        let code = try self.coerce(operand, 'int64', child)
        # An unsigned comparison also rejects a negative value.
        let above = self.output(`icmp ugt i64 {code}, 1114111`)
        let offset = self.output(`sub i64 {code}, 55296`)
        let surrogate = self.output(`icmp ult i64 {offset}, 2048`)
        self.guard(self.output(`or i1 {above}, {surrogate}`), '.invalid_char', token)
        return Ok(self.output(`trunc i64 {code} to i32`))

    fn float_to_integer(self, operand: Operand, kind: string, token: Token) -> Result[string, CodegenError]:
        let limits = match kind:
            'byte' => ('0', '256')
            'int8' => ('-128', '128')
            'int32' => ('-2147483648', '2147483648')
            _ => ('-9223372036854775808', '9223372036854775808')
        let (minimum, maximum) = limits
        let low = float_constant(minimum)
        let high = float_constant(maximum)
        let ty = self.layouts.llvm_type(operand.kind)
        let below = self.output(`fcmp ult {ty} {operand.value}, {low}`)
        let above = self.output(`fcmp oge {ty} {operand.value}, {high}`)
        let invalid = self.output(`or i1 {below}, {above}`)
        self.guard(invalid, '.invalid_float_cast', token)
        let operation = kind == 'byte' ? 'fptoui' : 'fptosi'
        return Ok(self.output(`{operation} {ty} {operand.value} to {self.layouts.llvm_type(kind)}`))

    fn integer_operation(self, node: Node, kind: string, operator: string) -> Result[Operand, CodegenError]:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let left = try self.coerce(try self.expression(lhs), kind, lhs)
        let right = try self.coerce(try self.expression(rhs), kind, rhs)
        return self.integer_binary(node, kind, operator, left, right)

    fn integer_binary(self, node: Node, kind: string, operator: string, left: string, right: string) -> Result[Operand, CodegenError]:
        if kind == 'string':
            return Err(unsupported(node))
        let ty = self.layouts.llvm_type(kind)
        if operator in ['+', '-', '*'] and signed(kind):
            if (node.kind in ['BinaryExpression', 'AssignmentExpression'] and self.substitutions.len() == 0 and
                self.proven_site(node.token, kind, operator)):
                let opcode = operator == '+' ? 'add' : operator == '-' ? 'sub' : 'mul'
                return Ok(Operand { kind: kind, value: self.output(`{opcode} {ty} {left}, {right}`) })
            let operation = operator == '+' ? 'sadd' : operator == '-' ? 'ssub' : 'smul'
            let checked = self.checked(operation, kind, left, right, node.token)
            return Ok(Operand { kind: kind, value: checked })
        if operator in ['/', '//', '%'] and (signed(kind) or kind == 'byte'):
            let divisor = signed_integer_literal(node.children.get(1)) ?? 0
            let shift = power_of_two_shift(divisor)
            let bits = width(kind) - int64(signed(kind) ? 1 : 0)
            if operator != '/' and shift >= 0 and shift < bits:
                # A positive power of two rounds the quotient down even for negative inputs.
                let operation = kind == 'byte' ? 'lshr' : 'ashr'
                let lowered = (operator == '%' ? self.output(`and {ty} {left}, {divisor - 1}`) :
                               self.output(`{operation} {ty} {left}, {shift}`))
                return Ok(Operand { kind: kind, value: lowered })
            let result = self.integer_division(node.token, kind, left, right, operator)
            return Ok(Operand { kind: kind, value: result })
        if operator == '**' and signed(kind):
            return Ok(Operand { kind: kind, value: self.integer_power(node.token, kind, left, right) })
        if operator in ['<<', '>>']:
            # A byte shift uses a 32-bit count limit even if the other
            # operand promotes the LLVM operation to i64.
            let byte_shift = kind == 'int64' and node.kind == 'BinaryExpression' and (
                self.node_kind(node.children.get(0)) == 'byte' or self.node_kind(node.children.get(1)) == 'byte')
            let limit = byte_shift ? int64(32) : width(kind)
            let invalid = self.output(`icmp uge {ty} {right}, {limit}`)
            if self.substitutions.len() != 0 or not self.proven_site(node.token, kind, 'shift'):
                self.guard(invalid, '.invalid_shift', node.token)
        let operation = match operator:
            '&' => 'and'
            '|' => 'or'
            '^' => 'xor'
            '<<' => 'shl'
            '>>' => 'lshr'
            _ => ''
        if operation == '':
            return Err(unsupported(node))
        let result = self.output(`{operation} {ty} {left}, {right}`)
        return Ok(Operand { kind: kind, value: result })

    fn integer_division(self, token: Token, kind: string, left: string, right: string, operator: string) -> string:
        let ty = self.layouts.llvm_type(kind)
        let remainder_only = operator == '%'
        let zero = self.output(`icmp eq {ty} {right}, 0`)
        if self.substitutions.len() != 0 or not self.proven_site(token, kind, 'divisor'):
            self.guard(zero, '.zero_divisor', token)
        if not signed(kind):
            let operation = remainder_only ? 'urem' : 'udiv'
            return self.output(`{operation} {ty} {left}, {right}`)
        let negative_one = self.output(`icmp eq {ty} {right}, -1`)
        if not remainder_only:
            let smallest = match kind:
                'int8' => '-128'
                'int32' => '-2147483648'
                _ => '-9223372036854775808'
            let at_limit = self.output(`icmp eq {ty} {left}, {smallest}`)
            let overflow = self.output(`and i1 {at_limit}, {negative_one}`)
            if self.substitutions.len() != 0 or not self.proven_site(token, kind, 'quotient'):
                self.guard(overflow, '.integer_overflow', token)
        let divisor = self.output(`select i1 {negative_one}, {ty} 1, {ty} {right}`)
        if operator == '/':
            let quotient = self.output(`sdiv {ty} {left}, {divisor}`)
            let negated = self.output(`sub {ty} 0, {left}`)
            return self.output(`select i1 {negative_one}, {ty} {negated}, {ty} {quotient}`)
        let remainder = self.output(`srem {ty} {left}, {divisor}`)
        let nonzero = self.output(`icmp ne {ty} {remainder}, 0`)
        let signs = self.output(`xor {ty} {remainder}, {divisor}`)
        let opposite = self.output(`icmp slt {ty} {signs}, 0`)
        let changes = self.output(`and i1 {nonzero}, {opposite}`)
        if remainder_only:
            let adjustment = self.output(`select i1 {changes}, {ty} {divisor}, {ty} 0`)
            return self.output(`add {ty} {remainder}, {adjustment}`)
        let quotient = self.output(`sdiv {ty} {left}, {divisor}`)
        let negated = self.output(`sub {ty} 0, {quotient}`)
        let signed_quotient = self.output(`select i1 {negative_one}, {ty} {negated}, {ty} {quotient}`)
        let adjustment = self.output(`zext i1 {changes} to {ty}`)
        return self.output(`sub {ty} {signed_quotient}, {adjustment}`)

    fn float_operation(self, node: Node, kind: string, spelling: string) -> Result[Operand, CodegenError]:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let left = try self.coerce(try self.expression(lhs), kind, lhs)
        let right = try self.coerce(try self.expression(rhs), kind, rhs)
        return self.float_binary(node, kind, spelling, left, right)

    fn float_binary(self, node: Node, kind: string, spelling: string, left: string, right: string) -> Result[Operand, CodegenError]:
        let ty = self.layouts.llvm_type(kind)
        let suffix = kind == 'float32' ? 'f32' : 'f64'
        if spelling == '//':
            let callee = `llvm.floor.{suffix}`
            self.native_declarations.set(callee, `declare {ty} @{callee}({ty})`)
            let quotient = self.output(`fdiv {ty} {left}, {right}`)
            return Ok(Operand { kind: kind, value: self.output(`call {ty} @{callee}({ty} {quotient})`) })
        if spelling == '%':
            # frem truncates toward zero. For finite divisors adjust the nonzero
            # remainder to have the divisor's sign instead.
            let remainder = self.output(`frem {ty} {left}, {right}`)
            let nonzero = self.output(`fcmp one {ty} {remainder}, 0.0`)
            let negative = self.output(`fcmp olt {ty} {remainder}, 0.0`)
            let divisor_negative = self.output(`fcmp olt {ty} {right}, 0.0`)
            let opposite = self.output(`xor i1 {negative}, {divisor_negative}`)
            let changed = self.output(`and i1 {nonzero}, {opposite}`)
            let callee = `llvm.fabs.{suffix}`
            self.native_declarations.set(callee, `declare {ty} @{callee}({ty})`)
            let magnitude = self.output(`call {ty} @{callee}({ty} {right})`)
            let finite = self.output(`fcmp olt {ty} {magnitude}, 0x7FF0000000000000`)
            let adjust = self.output(`and i1 {changed}, {finite}`)
            let corrected = self.output(`fadd {ty} {remainder}, {right}`)
            let result = self.output(`select i1 {adjust}, {ty} {corrected}, {ty} {remainder}`)
            return Ok(Operand { kind: kind, value: result })
        if spelling == '**':
            let callee = `llvm.pow.{suffix}`
            self.native_declarations.set(callee, `declare {ty} @{callee}({ty}, {ty})`)
            return Ok(Operand { kind: kind, value: self.output(`call {ty} @{callee}({ty} {left}, {ty} {right})`) })
        let operation = match spelling:
            '+' => 'fadd'
            '-' => 'fsub'
            '*' => 'fmul'
            '/' => 'fdiv'
            _ => ''
        if operation == '':
            return Err(unsupported(node))
        let result = self.output(`{operation} {ty} {left}, {right}`)
        return Ok(Operand { kind: kind, value: result })

    fn logic(self, node: Node) -> Result[string, CodegenError]:
        let links = [node]
        let first = node.children.get(0)
        loop first.kind in ['BinaryExpression', 'LogicalExpression'] and first.token.kind in ['AND', 'OR'] and self.node_kind(first) == 'bool':
            links.append(first)
            first := first.children.get(0)
        let result = try self.condition(first)
        loop links.len() > 0:
            let link = links.remove(links.len() - 1)
            result := try self.logic_step(link, result)
        return Ok(result)

    fn logic_step(self, node: Node, lhs: string) -> Result[string, CodegenError]:
        # `or` skips its right operand when the left one holds.
        self.cover_outcome('short', node, lhs, inverted=node.token.kind != 'AND')
        let label = self.next_label()
        let slot = `%logic{label}`
        self.allocations.append(`    {slot} = alloca i1`)
        self.lines.append(`    store i1 {lhs}, ptr {slot}`)
        let both = node.token.kind == 'AND'
        let yes = both ? `right{label}` : `join_logic{label}`
        let no = both ? `join_logic{label}` : `right{label}`
        self.lines.append(`    br i1 {lhs}, label %{yes}, label %{no}`)
        self.lines.append(`right{label}:`)
        let rhs = try self.condition(node.children.get(1))
        self.lines.append(`    store i1 {rhs}, ptr {slot}`)
        self.lines.append(`    br label %join_logic{label}`)
        self.lines.append(`join_logic{label}:`)
        return Ok(self.output(`load i1, ptr {slot}`))

    fn call(self, node: Node) -> Result[Operand, CodegenError]:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is Annotation and info.reference_module == '@module-indexed-junction':
            let member = node
            loop member.kind == 'ClassMemberAccess':
                member := member.children.get(0)
            let types = member.children.get(member.children.len() - 1)
            let slot = self.referenced_global(types)
            let method = self.kinds.get(key(member.kind, member.token, member.value))
            if slot is not StorageSlot or method is not Annotation:
                return Err(unsupported(member))
            let variable = junction_field_index(types.children.get(0))
            let position = try self.convert(try self.expression(variable), 'int64', variable)
            let selected = self.junction_at(self.load_slot(slot, slot.kind).value, position.value, variable.token)
            return self.call_junction_value(member, Operand { kind: slot.kind, value: selected, owned: true }, method)
        if info is Annotation and info.reference_module == '@module-junction-call':
            let invocation = node
            loop invocation.kind == 'ClassMemberAccess':
                invocation := invocation.children.get(0)
            let slot = self.referenced_global(invocation)
            if slot is not StorageSlot:
                return Err(unsupported(invocation))
            return self.call_junction_value(invocation, self.load_slot(slot, self.resolve_kind(info.reference_name)), info)
        if node.kind == 'IndexedCall' and info is Annotation and info.reference_module == '@junction-callable':
            let args: list[Node] = []
            for index in 0..(node.children.len() - 1):
                args.append(node.children.get(index))
            let receiver = try self.expression(node.children.get(node.children.len() - 1))
            return self.call_junction_value(Node(node.kind, node.value, node.token, args), receiver, info)
        if node.kind == 'CallExpression' or (node.kind == 'IndexedCall' and info is Annotation and info.reference_module == '@local-function'):
            let slot = self.local_callable_slot(node, info)
            if slot is StorageSlot:
                if info is Annotation and info.reference_module == '@junction-callable':
                    return self.call_junction_value(node, self.load_slot(slot, self.resolve_kind(info.reference_name)), info)
                let kind = info is Annotation and info.reference_module == '@narrowed-callable' ? self.resolve_kind(info.reference_name) : slot.kind
                if callable_kind(kind):
                    return self.call_value(node, slot, kind)
            if info is Annotation and info.reference_module == '@local-function':
                return Err(unsupported(node))
        if info is Annotation and info.reference_module == '@provided-clone':
            return self.copy_value(try self.expression(node.children.get(0)), node)
        if info is Annotation and info.reference_module == '@provided-hash':
            return self.provided_hash(try self.expression(node.children.get(0)), node)
        if info is Annotation and info.reference_module == '@task-builtin':
            return self.task_builtin(node, info.reference_name)
        if info is Annotation and info.reference_module == '@blocking-input':
            # Zero-width spreads can still run user code before the read.
            if node.children.len() != 0:
                let start = self.managed_slots.len()
                let operands = try self.builtin_operands(node)
                if operands.len() > 1:
                    return Err(unsupported(node))
                if operands.len() == 1:
                    self.native_declarations.set('sigil_input_prompt', 'declare ptr @sigil_input_prompt(ptr)')
                    let line = self.output(`call ptr @sigil_input_prompt(ptr {operands.get(0).value})`)
                    self.release_temporaries(start)
                    return Ok(Operand { kind: 'string', value: line, owned: true })
                self.release_temporaries(start)
            self.native_declarations.set('sigil_input_line', 'declare ptr @sigil_input_line()')
            return Ok(Operand { kind: 'string', value: self.output('call ptr @sigil_input_line()'), owned: true })
        let scope = self.scope
        let name = node.value
        let invocation = node
        if info is Annotation and info.reference_module != '' and not info.reference_module.starts_with('@'):
            scope := info.reference_module
            name := info.reference_name
        else if node.kind == 'ClassMemberAccess':
            return Err(unsupported(node))
        loop invocation.kind == 'ClassMemberAccess' and invocation.children.len() == 1:
            invocation := invocation.children.get(0)
        let declared = self.signatures.get(qualified(scope, name))
        if (node.kind == 'CallExpression' and name == 'print' and declared is None and
            self.local_or_global(name) is None and info is Annotation and info.reference_module == ''):
            return self.print_value(node)
        if node.kind == 'CallExpression' and info is Annotation and info.reference_module == '@reduction':
            return self.reduction(node, info)
        if (node.kind == 'CallExpression' and name in ['abs', 'min', 'max'] and declared is None and
            self.local_or_global(name) is None and info is Annotation and info.reference_module in ['', '@builtin-spread']):
            return self.numeric_builtin(node)
        if declared is not Signature or declared.name == 'main':
            return Err(unsupported(node))
        if declared.native_intrinsic == 'sigil_worker_spawn':
            return self.spawn_worker(invocation, self.node_kind(node))
        let target = declared
        let bindings: map[string, string] = {}
        let callee = declared.c_import_name == '' ? symbol(scope, name) : `@{declared.c_import_name}`
        if declared.generics.names.len() != 0:
            let specialized = try self.specialize_function(declared, invocation, self.node_kind(node), callee)
            target := specialized.signature
            callee := specialized.label
            bindings := specialized.bindings
            if target.native_intrinsic == '':
                if junction_kind(target.return_type) and self.junction_parameters(invocation, target).len() != 0:
                    # Only the distributed call has a junction result. Each callback invokes the same scalar body.
                    target.return_type := self.unit.analysis.records.substitute(declared.return_type, bindings)
                self.layouts.register_specialization(specialized)
        if target.native_intrinsic in ['sigil_list_held_once', 'sigil_item_held_once', 'sigil_object_held_once']:
            return self.unique_collection_value(target.native_intrinsic, invocation)
        let arguments: list[string] = []
        let c_text: list[string] = []
        let foreign = target.c_import_name != ''
        let start = self.managed_slots.len()
        let produced = self.node_kind(node)
        let distributed: set[int64] = junction_kind(produced) ? self.junction_parameters(invocation, target) : {}
        let unsupported_intrinsic = target.native_intrinsic != '' and not target.native_intrinsic.starts_with('llvm.')
        if (distributed.len() != 0 and (foreign or unsupported_intrinsic or user_effects(target) or
            target.asynchronous or target.measure_group != '' or self.has_precondition(target))):
            return Err(unsupported(node))
        let values = try self.call_arguments(invocation, target, scope, callee, bindings=bindings, distributed=distributed)
        if distributed.len() != 0:
            let result = try self.distribute_direct(invocation, produced, target, callee, values, distributed)
            self.release_temporaries(start)
            return Ok(result)
        if target.native_intrinsic != '':
            let result = try self.native_call(target, values, node)
            self.release_temporaries(start)
            return Ok(result)
        let effectful = user_effects(target)
        if effectful:
            if self.effect_signal == 'null':
                return Err(unsupported(node))
            let frames = self.resumable
            if frames is ResumableFrames:
                self.mark_unframed(self.resumable_reaches(target, frames))
            arguments.append(`ptr {self.effect_handlers}`)
            arguments.append(`ptr {self.effect_signal}`)
        if target.measure_group != '':
            let previous = target.measure_group == self.measure_group and self.current_measure != '' ? self.current_measure : '-1'
            arguments.append(`i64 {previous}`)
        for argument in values:
            let value = argument.value
            if foreign and argument.kind == 'string':
                value := self.output(`call ptr @sigil_ffi_cstring(ptr {value})`)
                c_text.append(value)
            let ty = foreign ? c_parameter_type(argument.kind) : self.layouts.payload_type(argument.kind)
            arguments.append(`{ty} {value}`)
        if self.has_precondition(target) or target.measure_group != '':
            self.mark_contract_call(node)
        if scope == 'std.numbers.matrix' and self.scope != scope:
            self.matrix_call_position(node.token)
        let result_type = foreign ? c_return_type(target.return_type) : self.layouts.llvm_type(target.return_type)
        let function_type = target.c_variadic ? ` {c_variadic_type(target.parameter_types)}` : ''
        let proven = (self.substitutions.len() == 0 and
                      self.unit.verified_calls.contains(`{arithmetic_proof_site(node.token, 'call', target.name)}{self.trap_copy}`))
        let entry = proven ? `{callee}.proven` : callee
        let call = `call {result_type}{function_type} {entry}({', '.join(arguments)})`
        let result = ''
        if target.return_type == 'none':
            self.lines.append(`    {call}`)
        else:
            result := self.output(call)
        if self.tail_label == callee and self.tail_site(node):
            let position = self.lines.len() - 1
            self.tail_arguments.set(position, arguments)
            if proven:
                self.tail_proved.add(position)
            self.tail_returns.set(position, result == '' ? '    ret void' : `    ret {result_type} {result}`)
        for temporary in c_text:
            self.lines.append(`    call void @free(ptr {temporary})`)
        self.release_temporaries(start)
        if effectful:
            try self.check_effect_abort()
        let returned = Operand { kind: target.return_type, value: result, owned: self.needs_storage(target.return_type) }
        if scope in ['std.numbers.linalg', 'std.numbers.series']:
            return self.numeric_call_member(returned, self.node_kind(node), node)
        return Ok(returned)

    fn condition(self, node: Node) -> Result[string, CodegenError]:
        let operand = try self.expression(node)
        if junction_kind(operand.kind):
            let result = try self.collapse_junction(operand, node)
            self.cover_condition(node, result.value)
            return Ok(result.value)
        if refinement_storage(operand.kind) != 'bool':
            return Err(unsupported(node))
        self.cover_condition(node, operand.value)
        return Ok(operand.value)

    fn emit_type_test(self, node: Node, selected: string) -> Result[Operand, CodegenError]:
        let subject = try self.expression(node.children.get(0))
        let parts = sum_parts(subject.kind)
        let present = ''
        if self.layouts.protocol_layout(subject.kind) is LoweredProtocol:
            present := self.protocol_matches(subject, selected)
        else if self.union_kind(subject.kind) != '':
            present := self.union_matches(subject, selected)
        else if parts.len() == 1 and parts.get(0) == selected:
            present := self.output(`extractvalue {self.layouts.llvm_type(subject.kind)} {subject.value}, 0`)
        else:
            return Err(unsupported(node))
        self.release(subject)
        let matches = node.value == 'is not' ? self.output(`xor i1 {present}, true`) : present
        return Ok(Operand { kind: 'bool', value: matches })

    fn compare(self, node: Node) -> Result[string, CodegenError]:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let start = self.managed_slots.len()
        let left = self.hold_argument(try self.expression(lhs))
        let right = self.hold_argument(try self.expression(rhs))
        let value = try self.compare_values(node, lhs, left, rhs, right)
        self.release_temporaries(start)
        return Ok(value)

    fn compare_values(self, operator: Node, lhs: Node, left: Operand, rhs: Node, right: Operand) -> Result[string, CodegenError]:
        let predicate = match operator.token.kind:
            '==' => 'eq'
            '!=' => 'ne'
            '<' => 'lt'
            '<=' => 'le'
            '>' => 'gt'
            '>=' => 'ge'
            _ => ''
        if predicate == '':
            return Err(unsupported(operator))
        if callable_kind(left.kind) and callable_kind(right.kind) and predicate in ['eq', 'ne']:
            let same = self.equal_callables(left.value, right.value)
            return Ok(predicate == 'eq' ? same : self.output(`xor i1 {same}, true`))
        if left.kind == 'none' and right.kind == 'none' and predicate in ['eq', 'ne']:
            return Ok(predicate == 'eq' ? 'true' : 'false')
        if (left.kind == 'complex' and width(right.kind) != 0 or right.kind == 'complex' and width(left.kind) != 0 or
            left.kind == 'complex' and right.kind == 'complex'):
            if predicate not in ['eq', 'ne']:
                return Err(unsupported(operator))
            let a = try self.coerce(left, 'complex', lhs)
            let b = try self.coerce(right, 'complex', rhs)
            let same = self.equal_complexes(a, b)
            return Ok(predicate == 'eq' ? same : self.output(`xor i1 {same}, true`))
        let family = self.layouts.reference_family(left.kind)
        let aggregate = (fixed_tuple_kind(left.kind) or tagged_parts(left.kind).len() != 0 or
            self.layouts.record_layout(left.kind) is LoweredRecord or self.layouts.protocol_layout(left.kind) is LoweredProtocol)
        if left.kind == right.kind and (family in ['class', 'enum', 'list', 'tuple', 'array', 'map', 'set', 'matrix'] or
            aggregate or left.kind.starts_with('range[')):
            if predicate not in ['eq', 'ne']:
                if family in ['class', 'tuple', 'enum'] or fixed_tuple_kind(left.kind) or self.layouts.record_layout(left.kind) is LoweredRecord:
                    let order = try self.derived_order(left, right, operator)
                    return Ok(self.output(`icmp s{predicate} i32 {order}, 0`))
                return Err(unsupported(operator))
            let same = self.equal_values(left.kind, left.value, right.value)
            return Ok(predicate == 'eq' ? same : self.output(`xor i1 {same}, true`))
        if predicate in ['eq', 'ne'] and left.kind != right.kind:
            if self.unit.analysis.records.same_list_storage(left.kind, right.kind):
                let same = self.equal_values(left.kind, left.value, right.value)
                return Ok(predicate == 'eq' ? same : self.output(`xor i1 {same}, true`))
            let left_tagged = left.kind.starts_with('Union[') or option_part(left.kind) != ''
            let right_tagged = right.kind.starts_with('Union[') or option_part(right.kind) != ''
            # A refinement is a condition on construction, not equality.
            # Compare using its storage without constructing a refined value.
            let a = option_part(left.kind)
            let b = option_part(right.kind)
            let left_type = a.starts_with('.refined.') ? `Option[{refinement_storage(a)}]` : left.kind
            let right_type = b.starts_with('.refined.') ? `Option[{refinement_storage(b)}]` : right.kind
            let left_wide = left_tagged and self.unit.analysis.records.accepts(left_type, right_type)
            let right_wide = right_tagged and self.unit.analysis.records.accepts(right_type, left_type)
            if left_wide or right_wide:
                let wide = left_wide ? left : right
                let other = left_wide ? right : left
                let target = left_wide ? left_type : right_type
                let input = Operand { ...other, kind: left_wide ? right_type : left_type }
                let mapped = try self.convert(input, target, left_wide ? rhs : lhs)
                let same = self.equal_values(target, wide.value, mapped.value)
                self.release(mapped)
                return Ok(predicate == 'eq' ? same : self.output(`xor i1 {same}, true`))
        if refinement_storage(left.kind) == 'string' and refinement_storage(right.kind) == 'string':
            let order = self.output(`call i32 @sigil_string_compare(ptr {left.value}, ptr {right.value})`)
            let relation = predicate in ['eq', 'ne'] ? predicate : `s{predicate}`
            return Ok(self.output(`icmp {relation} i32 {order}, 0`))
        if self.needs_storage(left.kind) or self.needs_storage(right.kind):
            return Err(unsupported(operator))
        if floating(left.kind) or floating(right.kind):
            let precision = refinement_storage(left.kind) == 'float64' or refinement_storage(right.kind) == 'float64' ? 'float64' : 'float32'
            let a = try self.coerce(left, precision, lhs)
            let b = try self.coerce(right, precision, rhs)
            let condition = predicate == 'ne' ? 'une' : `o{predicate}`
            return Ok(self.output(`fcmp {condition} {self.layouts.llvm_type(precision)} {a}, {b}`))
        let kind = refinement_storage(width(left.kind) >= width(right.kind) ? left.kind : right.kind)
        let relation = predicate in ['eq', 'ne'] ? predicate : `{signed(kind) ? 's' : 'u'}{predicate}`
        let a = try self.coerce(left, kind, lhs)
        let b = try self.coerce(right, kind, rhs)
        return Ok(self.output(`icmp {relation} {self.layouts.llvm_type(kind)} {a}, {b}`))
