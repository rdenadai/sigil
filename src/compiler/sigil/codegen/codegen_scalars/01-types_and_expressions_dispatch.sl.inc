    chain_input: Option[Node] = None
    chain_operand: Option[Operand] = None
    resumable_held: list[HeldOperand] = []
    # The names that the clauses of the handle being lowered mention.
    clause_names: set[string] = {}

    # Only peel stages that evaluate their receiver first. Placeholder pipes
    # can evaluate earlier arguments before the input and stay on the normal path.
    fn chain_link(self, node: Node) -> bool:
        # Direct calls evaluate the first positional argument before their
        # remaining arguments. Exclude dispatches with an implicit receiver,
        # special evaluation rules or effect handlers.
        if node.kind == 'CallExpression' and node.children.len() != 0:
            let first = node.children.get(0)
            if first.kind != 'CallExpression':
                return false
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is not Annotation or info.reference_module.starts_with('@'):
                return false
            let scope = info.reference_module == '' ? self.scope : info.reference_module
            let name = info.reference_module == '' ? node.value : info.reference_name
            let target = self.signatures.get(qualified(scope, name))
            return (target is Signature and target.generics.names.len() == 0 and target.effects.len() == 0 and
                    not target.asynchronous and not target.proof_only and target.native_intrinsic == '' and
                    target.c_import_name == '' and target.parameter_types.len() == node.children.len() and
                    not junction_kind(self.node_kind(node)) and self.local_callable_slot(node, info) is None)
        if node.kind == 'ReceiverMember':
            return node.children.len() == 2 and node.children.get(1).kind == 'CallExpression'
        return node.kind == 'PipeExpression' and node.children.get(1).kind == 'Identifier'

    fn emit_chain(self, node: Node) -> Result[Operand, CodegenError]:
        let pending: list[Node] = []
        let current = node
        # The first call may use a static receiver or an argument binding
        # that has no independently materialized operand.
        loop (self.chain_link(current) and self.held_operand(current.children.get(0)) is not HeldOperand and
              self.chain_link(current.children.get(0))):
            pending.append(current)
            current := current.children.get(0)
        let value = try self.expression(current)
        loop pending.len() > 0:
            let stage = pending.remove(pending.len() - 1)
            let previous = self.chain_input
            let saved = self.chain_operand
            self.chain_input := current
            self.chain_operand := value
            let result = self.general_expression(stage)
            self.chain_operand := saved
            self.chain_input := previous
            value := try result
            current := stage
        return Ok(value)

    fn expression(self, node: Node) -> Result[Operand, CodegenError]:
        if self.resumable_held.len() != 0:
            let held = self.held_operand(node)
            if held is HeldOperand:
                return Ok(self.read_held(held))
        let input = self.chain_input
        if input is Node and node.kind == input.kind and node.token == input.token and node.value == input.value:
            let stored = self.chain_operand
            if stored is Operand:
                return Ok(stored)
        let framed = self.resumable
        if framed is ResumableFrames:
            let operands = try self.bound_operands(node, framed)
            if operands.len() != 0:
                return self.bound_expression(node, operands)
        # A held first argument ends the chain, as it does in `emit_chain`.
        if (self.chain_link(node) and self.held_operand(node.children.get(0)) is not HeldOperand and
            self.chain_link(node.children.get(0))):
            return self.emit_chain(node)
        if node.kind in ['EffectOperandScope', 'EffectOperandFinally']:
            return self.operand_scope(node)
        if node.kind == 'EffectReceiver':
            let receiver = self.values.get('self')
            if receiver is not StorageSlot:
                return Err(unsupported(node))
            return Ok(self.load_slot(receiver, receiver.kind))
        if node.kind == 'EffectDefaultSlot':
            let global_slot = self.global_slots.get(qualified(self.scope, node.value))
            if global_slot is not StorageSlot:
                return Err(unsupported(node))
            return Ok(self.load_slot(global_slot, global_slot.kind))
        if node.kind == 'EffectListSnapshot':
            let source = try self.expression(node.children.get(0))
            let copy = self.copy_pattern_tail(ListRestBinding(node, source, '0'))
            self.release(source)
            return Ok(copy)
        if node.kind == 'EffectValueRead':
            let slot = self.local_or_global(node.value)
            if slot is not StorageSlot:
                return Err(unsupported(node))
            return Ok(self.read_expression_slot(slot, slot.kind))
        if node.kind == 'EffectWriteInput':
            return self.expression(node.children.get(0))
        if self.resumable is ResumableFrames:
            if node.kind in ['ClassMemberAccess', 'ReceiverMember']:
                let chained = try self.resumable_chain(node)
                if chained is Operand:
                    return Ok(chained)
            if node.kind in ['CallExpression', 'ClassMemberAccess']:
                let callee = try self.resumable_callee(node)
                if callee is Signature:
                    return self.emit_resumable_call(node, callee)
        # Peel left-associated integer expressions without reordering operands
        # or losing individual overflow checks and proof locations.
        if node.kind == 'BinaryExpression' and node.token.kind in ['+', '-', '*']:
            let kind = self.node_kind(node)
            if signed(kind):
                let info = self.kinds.get(key(node.kind, node.token, node.value))
                if info is Annotation and info.reference_module == '':
                    return self.integer_chain(node, kind)
        return self.general_expression(node)

    fn integer_chain(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let pending = [node]
        let left = node.children.get(0)
        loop (left.kind == 'BinaryExpression' and left.token.kind in ['+', '-', '*'] and self.node_kind(left) == kind and
              self.held_operand(left) is not HeldOperand):
            let info = self.kinds.get(key(left.kind, left.token, left.value))
            if info is not Annotation or info.reference_module != '':
                break
            pending.append(left)
            left := left.children.get(0)
        let result = try self.expression(left)
        loop pending.len() > 0:
            let operation = pending.pop() ?? node
            let rhs = operation.children.get(1)
            let first = try self.coerce(result, kind, operation.children.get(0))
            # A request on the right leaves the function, so hold the left side.
            let frames = self.resumable
            let slot = ''
            if frames is ResumableFrames and self.resumable_performs(rhs, frames, {}):
                slot := self.entry_slot(self.layouts.llvm_type(kind))
                self.lines.append(`    store {self.layouts.llvm_type(kind)} {first}, ptr {slot}`)
            let second = try self.coerce(try self.expression(rhs), kind, rhs)
            let held = slot == '' ? first : self.output(`load {self.layouts.llvm_type(kind)}, ptr {slot}`)
            result := try self.integer_binary(operation, kind, operation.token.kind, held, second)
        return Ok(result)

    fn general_expression(self, node: Node) -> Result[Operand, CodegenError]:
        # The arm of a statement match can be an assertion.
        if node.kind == 'AssertStatement':
            let _ = try self.assertion(node)
            return Ok(Operand { kind: 'none', value: '0' })
        if node.kind == 'CallExpression' and self.replaced_call == node.token:
            let value = self.forwarded_value
            if value is Operand:
                return Ok(value)
        if node.kind == 'DecoratorValue':
            let kind = self.node_kind(node)
            if kind.starts_with('fn:'):
                let reference = self.kinds.get(key(node.kind, node.token, node.value))
                if reference is Annotation and reference.reference_name != '':
                    return self.named_callable(node, kind)
            return self.expression(node.children.get(1))
        if node.kind == 'ClassValueExpression':
            return Ok(self.class_value(self.node_kind(node)))
        if node.kind == 'ClassDecoratorGuard':
            let actual = try self.expression(node.children.get(0))
            let expected = self.class_value(self.node_kind(node))
            let different = self.output(`icmp ne ptr {actual.value}, {expected.value}`)
            self.check_decorator_value(different, node, 'class_decorator_identity', 'a class decorator must return the same class')
            return Ok(actual)
        if (node.kind == 'CustomNumericLiteral' or node.kind == 'UnaryExpression' and node.token.kind == '-' and
            node.children.get(0).kind == 'CustomNumericLiteral'):
            let expanded = self.unit.analysis.numeric_expansions.get(constant_site(node))
            if expanded is Node:
                let conversion = expanded.children.get(0)
                let value = try self.expression(conversion)
                return self.convert(value, self.node_kind(node), conversion)
        if node.kind == 'DerivedDefaultValue':
            return self.default_operand(self.resolve_kind(node.value), node)
        if node.kind == 'BooleanLiteral':
            let kind = self.node_kind(node)
            let value = Operand { kind: 'bool', value: node.value.lower() }
            if kind.starts_with('.refined.'):
                return self.cast_refinement_literal(node, kind)
            return Ok(value)
        if node.kind == 'NoneLiteral':
            return Ok(Operand { kind: 'none', value: '0' })
        if node.kind == 'VerifiedRefinement':
            let value = try self.expression(node.children.get(0))
            return Ok(Operand { ...value, kind: node.value })
        if node.kind == 'ComptimeExpression':
            let stored = self.unit.analysis.comptime_values.get(constant_site(node))
            if stored is not ConstantValue:
                return Err(unsupported(node))
            let value = try self.comptime_operand(node, stored)
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '@check-refinement-literal':
                return self.check_refined_operand(node, self.node_kind(node), value)
            if info is Annotation and info.reference_module == '@primitive-refinement':
                return Ok(Operand { ...value, kind: self.node_kind(node) })
            return Ok(value)
        if node.kind == 'EmbeddedComptime':
            let stored = self.comptime_slots.remove(node.value)
            if stored is not ConstantValue:
                return Err(unsupported(node))
            let value = try self.comptime_operand(node, stored)
            return stored.proven_refinement == '' ? Ok(value) : Ok(Operand { ...value, kind: stored.proven_refinement })
        if node.kind == 'UnaryExpression' and node.token.kind == '-':
            let child = node.children.get(0)
            if child.kind == 'IntegerLiteral' and minimum_integer_magnitude(child.value):
                return Ok(Operand { kind: 'int64', value: '-9223372036854775808' })
        let kind = self.node_kind(node)
        if node.kind == 'TryExpression':
            return self.try_result(node)
        if node.kind == 'AwaitExpression':
            return self.await_task(node)
        if node.kind == 'PipeExpression':
            return self.pipe_expression(node)
        if node.kind == 'HandleExpression':
            return self.handle_effect(node, kind)
        if node.kind == 'ResumeExpression':
            return self.resume_effect_stage(node)
        if node.kind == 'PerformExpression':
            return self.perform_effect(node)
        if node.kind == 'ImplicitFloat':
            return Ok(Operand { kind: 'float64', value: '0.0' })
        if kind != 'none' and not self.layouts.available(kind):
            return Err(unsupported(node))
        if node.value == 'super':
            if node.kind == 'CallExpression':
                return self.super_constructor_call(node)
            if node.kind == 'ClassMemberAccess':
                return self.super_method_call(node)
        let object_call = self.kinds.get(key(node.kind, node.token, node.value))
        if object_call is Annotation and object_call.reference_module == '@static-method-value':
            return self.static_method_value(node, object_call, kind)
        if object_call is Annotation and object_call.reference_module == '@local-function-reference':
            let slot = self.local_callable_slot(node, object_call)
            if slot is StorageSlot:
                return Ok(self.load_slot(slot, kind))
            return Err(unsupported(node))
        if object_call is Annotation and object_call.reference_module in ['@ffi-callback', '@ffi-callback-lambda']:
            return self.c_callback(node, kind, object_call)
        if node.kind == 'AssertMatchesCall':
            return self.assert_matches(node)
        if object_call is Annotation and object_call.reference_module in ['@new', '@static-receiver', '@bound-static', '@priority-queue']:
            return self.object_call(node, object_call)
        if object_call is Annotation and object_call.reference_module == '@primitive-method-value':
            return self.primitive_method_value(node, object_call.reference_name, kind)
        if object_call is Annotation and object_call.reference_module in ['@primitive-refinement', '@check-refinement-literal']:
            return self.cast_refinement_literal(node, kind)
        if object_call is Annotation and object_call.reference_module in ['@integer-constant', '@refinement-literal']:
            return Ok(Operand { kind: kind, value: object_call.reference_name })
        if object_call is Annotation and object_call.reference_module == '@junction-number' and object_call.reference_name != '':
            return Ok(Operand { kind: kind, value: object_call.reference_name })
        if object_call is Annotation and object_call.reference_module == '@check-refinement-number':
            let value = Operand { kind: refinement_storage(kind), value: object_call.reference_name }
            return self.check_refined_operand(node, kind, value)
        if object_call is Annotation and object_call.reference_module in ['@integer-real', '@refinement-real', '@check-refinement-real']:
            let storage = refinement_storage(kind)
            let decimal = float_constant(object_call.reference_name)
            let real = storage == 'float32' ? self.output(`fptrunc double {decimal} to float`) : decimal
            if object_call.reference_module != '@check-refinement-real':
                return Ok(Operand { kind: kind, value: real })
            return self.check_refined_operand(node, kind, Operand { kind: storage, value: real })
        if object_call is Annotation and object_call.reference_module == '@refinement-cast':
            return self.cast_refinement(node, kind)
        if object_call is Annotation and object_call.reference_module == '@alias-cast':
            let call = node
            loop call.kind == 'ClassMemberAccess' and call.children.len() == 1:
                call := call.children.get(0)
            return self.cast(call, kind)
        if object_call is Annotation and object_call.reference_module == '@primitive-static':
            return self.primitive_static_value(node, object_call.reference_name, kind)
        if object_call is Annotation and object_call.reference_module == '@refined-default':
            return self.default_operand(kind, node)
        if object_call is Annotation and object_call.reference_module == '@aggregate-default':
            return self.default_operand(kind, node)
        if object_call is Annotation and (object_call.reference_module in ['@class-arithmetic', '@record-arithmetic'] or
            object_call.reference_module == '@generic-arithmetic' and
            (self.layouts.object_layout(kind) is LoweredClass or self.layouts.record_layout(kind) is LoweredRecord)):
            let start = self.managed_slots.len()
            let receiver = self.hold_argument(try self.expression(node.children.get(0)))
            let arguments: list[Operand] = []
            if node.children.len() == 2:
                arguments.append(self.hold_argument(try self.expression(node.children.get(1))))
            let result = try self.lower_core_arithmetic(receiver, object_call.reference_name, arguments, node)
            self.release_temporaries(start)
            return Ok(result)
        if node.kind in ['IntegerLiteral', 'ByteLiteral']:
            let number = node.kind == 'ByteLiteral' ? byte_literal_value(node.value) : integer_literal(node.value)
            if number is not int64:
                if node.kind == 'IntegerLiteral' and floating(kind):
                    let decimal = float_constant(node.value)
                    let real = kind == 'float32' ? self.output(`fptrunc double {decimal} to float`) : decimal
                    return Ok(Operand { kind: kind, value: real })
                return Err(unsupported(node))
            let value = floating(kind) ? self.output(`sitofp i64 {number} to {self.layouts.llvm_type(kind)}`) : number.to_string()
            return Ok(Operand { kind: kind, value: value })
        if node.kind == 'StringLiteral' and kind != 'char':
            return Ok(self.literal_text(try decode_text(node.value)))
        if node.kind == 'CharLiteral' or node.kind == 'StringLiteral' and kind == 'char':
            let codepoint = int32(char(try decode_text(node.value)))
            return Ok(Operand { kind: 'char', value: codepoint.to_string() })
        if node.kind == 'StringTemplate':
            return self.template(node)
        if node.kind == 'FloatLiteral':
            let decimal = float_constant(node.value)
            # Match the reference compiler's double rounding through float64.
            let value = kind == 'float32' ? self.output(`fptrunc double {decimal} to float`) : decimal
            return Ok(Operand { kind: kind, value: value })
        if node.kind == 'ComplexLiteral':
            let imag = float_constant(node.value.slice(0, node.value.len() - 1))
            return Ok(Operand { kind: 'complex', value: self.pack_complex('0.0', imag) })
        if node.kind == 'Parenthesized':
            return self.expression(node.children.get(0))
        if node.kind == 'TernaryExpression':
            return self.ternary(node, kind)
        if node.kind == 'MatchExpression':
            return self.emit_match(node, kind)
        if node.kind == 'CoalesceExpression':
            return self.coalesce(node, kind)
        if node.kind == 'SafeMemberExpression':
            return self.safe_member(node, kind)
        if node.kind == 'ChainedComparisonExpression':
            return self.compare_chain(node)
        if node.kind == 'AssignmentExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
            let target = node.children.get(0)
            let slot = self.assignment_slot(target)
            if slot is StorageSlot:
                let stored = try self.update_slot(node, slot)
                return Ok(Operand { ...stored, value: self.retain(stored), owned: self.needs_storage(stored.kind) })
            return self.assign_object_field(node)
        if node.kind == 'LambdaExpression':
            return self.lambda_value(node, kind)
        if kind.starts_with('fn:') and node.kind in ['Identifier', 'ClassMemberAccess', 'IndexExpression'] and self.local_or_global(node.value) is None:
            return self.named_callable(node, kind)
        if node.kind == 'Identifier':
            let lexical = self.local_or_global(node.value)
            let stored = lexical is StorageSlot ? lexical : self.referenced_global(node)
            if stored is not StorageSlot:
                return Err(unsupported(node))
            return Ok(self.read_expression_slot(stored, kind))
        if node.kind == 'RecordLiteral':
            if object_call is Annotation and object_call.variant != '' and self.layouts.enum_layout(kind) is EnumLayout:
                return self.enum_record_expression(node, kind, object_call.variant)
            return self.record_expression(node, kind)
        if kind.starts_with('range[') and self.inline_range(node):
            return self.range_value(node, kind)
        if node.kind == 'JunctionLiteral':
            return self.junction_literal(node, kind)
        if node.kind == 'IndexExpression' and junction_kind(kind):
            return self.junction_index(node)
        if node.kind == 'ListLiteral':
            return self.list_literal(node, kind)
        if node.kind == 'ArrayLiteral':
            return self.array_literal(node, kind)
        if node.kind == 'MatrixLiteral':
            return self.matrix_literal(node, kind)
        if node.kind in ['MapLiteral', 'SetLiteral']:
            return self.hashed_literal(node, kind)
        if node.kind == 'TupleLiteral':
            if variadic_tuple_element(kind) != '':
                return self.variadic_tuple_literal(node, kind)
            if fixed_tuple_kind(kind):
                return self.tuple_literal(node, kind)
        if node.kind == 'CallExpression' and node.value == 'len' and node.children.len() > 0:
            let call_info = self.kinds.get(key(node.kind, node.token, node.value))
            if call_info is Annotation and call_info.reference_module == '@bound-length':
                let target = self.node_kind(node.children.get(0))
                let method = self.layouts.object_layout(target) is LoweredClass or self.layouts.protocol_layout(target) is LoweredProtocol
                return self.lower_builtin_length(node, method)
            if call_info is Annotation and call_info.reference_module in ['', '@length-method']:
                return self.lower_builtin_length(node, method=call_info.reference_module == '@length-method')
        if node.kind == 'CallExpression' and node.value in ['iter', 'reversed', 'next', 'take', 'skip', 'to_list']:
            if (object_call is Annotation and object_call.reference_module == '' and
                self.signatures.get(qualified(self.scope, node.value)) is None and self.local_or_global(node.value) is None):
                return self.iterator_builtin(node, kind)
        if node.kind == 'CallExpression' and node.value in ['transform', 'filter', 'reduce', 'each']:
            if (object_call is Annotation and object_call.reference_module in ['', '@builtin-spread'] and
                self.signatures.get(qualified(self.scope, node.value)) is None and self.local_or_global(node.value) is None):
                let arguments = self.iterator_arguments(node)
                if node.value in ['reduce', 'each']:
                    return self.iterator_terminal(node, kind, arguments)
                return self.iterator_callback(node, kind, arguments)
        if node.kind in ['CallExpression', 'IndexedCall'] and is_c_pointer(kind):
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '@c-pointer-constructor':
                if node.children.len() == 1:
                    return Ok(Operand { kind: kind, value: 'null' })
                let converted = try self.expression(node.children.get(0))
                return Ok(Operand { kind: kind, value: converted.value })
        if node.kind in ['ClassMemberAccess', 'ReceiverMember']:
            if object_call is Annotation and object_call.reference_module == '' and object_call.variant != '' and self.layouts.enum_layout(kind) is EnumLayout:
                return Ok(Operand { kind: kind, value: enum_constant(kind, object_call.variant) })
            if object_call is Annotation and object_call.reference_module == '@enum-projection':
                let member = node.children.get(node.kind == 'ReceiverMember' ? 1 : 0)
                loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
                    let projection = self.kinds.get(key(member.kind, member.token, member.value))
                    if projection is Annotation and projection.reference_module == '@enum-receiver':
                        let receiver = self.resolve_kind(projection.inferred)
                        if self.layouts.enum_layout(receiver) is EnumLayout:
                            return self.member_access(Operand { kind: receiver, value: enum_constant(receiver, projection.variant) },
                                                      member.children.get(0), node.token)
                        break
                    member := member.children.get(0)
                return Err(unsupported(node))
        if node.kind == 'ClassMemberAccess':
            let imported = self.referenced_global(node)
            if imported is StorageSlot:
                if object_call is Annotation and object_call.variant == '@module-call':
                    let member = node.children.get(0)
                    loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
                        member := member.children.get(0)
                    if member.kind != 'CallExpression':
                        return Err(unsupported(node))
                    let method = self.kinds.get(key(member.kind, member.token, member.value))
                    if method is not Annotation:
                        return Err(unsupported(member))
                    if junction_kind(imported.kind):
                        return self.indexed_junction_call(self.load_slot(imported, imported.kind), member, method)
                    if method.reference_module == '@junction-callable':
                        return self.call_junction_value(member, self.load_slot(imported, imported.kind), method)
                    return self.call_value(member, imported, imported.kind)
                let located = self.read_expression_slot(imported, kind)
                if object_call is Annotation and (object_call.reference_module == '@static-chain' or object_call.variant == '@module-chain'):
                    let selector = self.static_selector(node)
                    if selector is not Node:
                        return Err(unsupported(node))
                    return self.member_access(located, selector, node.token)
                return Ok(located)
            let stored = self.receiver_slot(node)
            if stored is StorageSlot:
                let info = self.kinds.get(key(node.kind, node.token, node.value))
                let receiver = info is Annotation and info.reference_module == '@narrowed' ? self.resolve_kind(info.variant) : stored.kind
                if receiver == 'none' or self.layouts.available(receiver):
                    if receiver.starts_with('map[') and self.local_counter_update(node, receiver):
                        return self.increment_counter(self.load_slot(stored, receiver), node)
                    let held = self.held_operand(Node('EffectGlobalReceiver', node.value, node.token, []))
                    let located = held is HeldOperand ? self.read_held(held) : self.read_expression_slot(stored, receiver)
                    return self.member_access(located, node.children.get(0), node.token)
        if node.kind == 'ReceiverMember':
            let receiver = try self.expression(node.children.get(0))
            return self.member_access(receiver, node.children.get(1), node.token)
        if node.kind == 'CallExpression' and node.value in ['Ok', 'Err'] and kind.starts_with('Result['):
            return self.result_expression(node, kind)
        if node.kind in ['CallExpression', 'IndexedCall', 'ClassMemberAccess']:
            return self.call(node)
        if node.kind == 'CastExpression':
            return self.cast(node, kind)
        if node.kind == 'UnaryExpression' and kind == 'complex' and node.token.kind in ['+', '-']:
            return self.complex_unary(node)
        if node.kind == 'UnaryExpression' and node.token.kind in ['+', '-'] and floating(kind):
            let child = try self.expression(node.children.get(0))
            let result = node.token.kind == '-' ? self.output(`fneg {self.layouts.llvm_type(kind)} {child.value}`) : child.value
            return Ok(Operand { kind: kind, value: result })
        if node.kind == 'UnaryExpression' and junction_kind(kind):
            let value = try self.expression(node.children.get(0))
            return self.distribute_unary(node, value, kind)
        if node.kind == 'UnaryExpression' and node.token.kind in ['+', '-'] and signed(kind):
            let number = signed_integer_literal(node)
            if number is int64:
                return Ok(Operand { kind: kind, value: number.to_string() })
            let child = node.children.get(0)
            let value = try self.coerce(try self.expression(child), kind, child)
            if (node.token.kind == '-' and self.substitutions.len() == 0 and
                self.proven_site(node.token, kind, 'negate')):
                let result = self.output(`sub {self.layouts.llvm_type(kind)} 0, {value}`)
                return Ok(Operand { kind: kind, value: result })
            let result = node.token.kind == '-' ? self.checked('ssub', kind, '0', value, node.token) : value
            return Ok(Operand { kind: kind, value: result })
        if node.kind == 'UnaryExpression' and node.token.kind == '~' and signed(kind):
            let child = node.children.get(0)
            let value = try self.coerce(try self.expression(child), kind, child)
            let ty = self.layouts.llvm_type(kind)
            return Ok(Operand { kind: kind, value: self.output(`xor {ty} {value}, -1`) })
        if node.kind == 'UnaryExpression' and node.token.kind == 'NOT' and kind == 'bool':
            let child = try self.condition(node.children.get(0))
            return Ok(Operand { kind: 'bool', value: self.output(`xor i1 {child}, true`) })
        if node.token.kind == 'IS' and kind == 'bool':
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '@type-test':
                return self.emit_type_test(node, self.resolve_kind(info.reference_name))
            return self.identity(node)
        if node.token.kind == 'IN' or node.value == 'not in':
            return self.membership(node)
        if node.kind in ['BinaryExpression', 'LogicalExpression']:
            if junction_kind(kind):
                self.uncover_short(node)
                return self.junction_binary(node, kind)
            if kind == 'bool':
                let result = node.token.kind in ['AND', 'OR'] ? try self.logic(node) : try self.compare(node)
                return Ok(Operand { kind: 'bool', value: result })
            if floating(kind):
                return self.float_operation(node, kind, node.token.kind)
            if kind == 'complex':
                let left = node.children.get(0)
                let right = node.children.get(1)
                let a = try self.coerce(try self.expression(left), kind, left)
                let b = try self.coerce(try self.expression(right), kind, right)
                return self.complex_binary(node, node.token.kind, a, b)
            if matrix_element_kind(kind) != '':
                return self.matrix_binary(node, kind)
            return self.integer_operation(node, kind, node.token.kind)
        return Err(unsupported(node))
