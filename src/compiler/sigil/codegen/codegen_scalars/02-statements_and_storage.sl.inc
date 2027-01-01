    fn heap_storage(self, ty: string) -> string:
        let end = self.output(`getelementptr {ty}, ptr null, i32 1`)
        let size = self.output(`ptrtoint ptr {end} to i64`)
        let pointer = self.output(`call ptr @calloc(i64 1, i64 {size})`)
        let missing = self.output(`icmp eq ptr {pointer}, null`)
        let label = self.next_label()
        self.lines.append(`    br i1 {missing}, label %heap_alloc_failed{label}, label %heap_alloc_ready{label}`)
        self.lines.append(`heap_alloc_failed{label}:`)
        self.lines.append('    call void @sigil_out_of_memory()')
        self.lines.append('    unreachable')
        self.lines.append(`heap_alloc_ready{label}:`)
        return pointer

    fn bind(self, name: string, operand: Operand, effect_lambda: Option[Signature] = None,
            effect_factory: bool = false) -> None:
        let slot = `%local{self.next_label()}`
        let ty = self.layouts.payload_type(operand.kind)
        self.allocations.append(`    {slot} = alloca {ty}`)
        let value = self.retain(operand)
        self.lines.append(`    store {ty} {value}, ptr {slot}`)
        let storage = StorageSlot { kind: operand.kind, address: slot }
        self.values.set(name, storage)
        if effect_lambda is Signature:
            self.effect_lambdas.set(slot, effect_lambda)
            if effect_factory:
                self.effect_factory_bindings.add(slot)
        if self.needs_storage(operand.kind):
            self.managed_slots.append(storage)

    fn block(self, nodes: list[Node], scoped: bool = true) -> Result[bool, CodegenError]:
        let before = self.values
        let start = self.managed_slots.len()
        if scoped:
            self.values := {}
            for name, slot in before:
                self.values.set(name, slot)
        let finished = false
        for node in nodes:
            if finished:
                break
            finished := try self.statement(node)
        if scoped:
            if not finished:
                self.unwind(start)
            loop self.managed_slots.len() > start:
                let _ = self.managed_slots.pop()
            self.values := before
        return Ok(finished)

    fn conditional(self, node: Node) -> Result[bool, CodegenError]:
        if self.junction_view_condition(node):
            return self.junction_conditional(node)
        let group = self.next_label()
        let merge = `join{group}`
        let continues = false
        let ends_with_else = false
        for index in 0..node.children.len():
            let branch = node.children.get(index)
            let otherwise = branch.kind == 'ElseStatement'
            let more = index + 1 < node.children.len()
            let fallthrough = more ? `test{group}.{index + 1}` : merge
            ends_with_else := otherwise
            if not otherwise:
                let condition = try self.condition(branch.children.get(0))
                let entered = `branch{group}.{index}`
                self.lines.append(`    br i1 {condition}, label %{entered}, label %{fallthrough}`)
                self.lines.append(`{entered}:`)
            let statements = otherwise ? branch.children : branch.children.get(1).children
            if not (try self.block(statements)):
                self.lines.append(`    br label %{merge}`)
                continues := true
            if more:
                self.lines.append(`{fallthrough}:`)
        if not ends_with_else or continues:
            self.lines.append(`{merge}:`)
            return Ok(false)
        return Ok(true)

    fn loop_statement(self, node: Node) -> Result[bool, CodegenError]:
        let group = self.next_label()
        let condition = node.children.get(0).children
        let statements = node.children.get(1).children
        let clauses = leading_contracts(statements)
        let checks = self.prepare_loop_contracts(clauses)
        let labels = LoopLabels { entry: `loop{group}`, exit: `exit{group}`, scope_start: self.managed_slots.len(),
                                  task_scope_depth: self.task_scopes.len() }
        let body = `body{group}`
        self.lines.append(`    br label %{labels.entry}`)
        self.lines.append(`{labels.entry}:`)
        try self.check_loop_header(checks)
        let decision = condition.len() == 0 ? 'true' : try self.condition(condition.get(0))
        self.lines.append(`    br i1 {decision}, label %{body}, label %{labels.exit}`)
        self.lines.append(`{body}:`)
        try self.check_loop_entry(checks)
        self.loops.append(labels)
        let finished = try self.block(after_contracts(statements, clauses.len()))
        let _ = self.loops.pop()
        if not finished:
            self.lines.append(`    br label %{labels.entry}`)
        self.lines.append(`{labels.exit}:`)
        if loop_never_exits(node):
            self.lines.append('    unreachable')
            return Ok(true)
        return Ok(false)

    fn statement(self, node: Node) -> Result[bool, CodegenError]:
        self.cover_statement(node)
        self.cover_source(node, false)
        let finished = try self.lowered_statement(node)
        self.cover_source(node, true)
        return Ok(finished)

    fn lowered_statement(self, node: Node) -> Result[bool, CodegenError]:
        let frames = self.resumable
        if frames is ResumableFrames:
            let hoisted = self.resumable_hoisted(node)
            if hoisted is Node:
                return self.hoisted_statement(node, hoisted)
        if node.kind == 'EllipsisLiteral':
            return Ok(false)
        if node.kind == 'EffectCleanup':
            return self.block(node.children, scoped=true)
        if node.kind == 'EffectBoundTry' and node.children.len() == 4:
            return self.delegated_range_body(node)
        if self.unit.analysis.erased_lemma_statements.contains(constant_site(node)):
            return Ok(false)
        if node.kind == 'Decorator':
            try self.decorated_local_declaration(node)
            return Ok(false)
        if node.kind == 'FunctionDeclaration':
            try self.declare_local_callable(node)
            return Ok(false)
        if node.kind == 'ReturnStatement' or node.kind == 'AbortExpression' and self.effect_resumption is EffectResumption:
            if node.value in ['@handler.resume', '@handler.abort']:
                try self.emit_handler_return(node)
                return Ok(true)
            if self.generator_kind != '':
                try self.generator_finished()
                return Ok(true)
            if self.constructing:
                # Constructors can only return self. The factory owns and returns it.
                if self.constructor_exit == '':
                    self.release_function_values()
                    self.lines.append('    ret void')
                else:
                    self.unwind(self.constructor_scope)
                    self.lines.append(`    br label %{self.constructor_exit}`)
                return Ok(true)
            if node.children.len() == 0:
                try self.emit_return_value(Operand { kind: 'none', value: '0' })
            else:
                let child = node.children.get(0)
                if child.kind == 'TernaryExpression' and self.tail_choice(child):
                    try self.return_tail_choice(child)
                    return Ok(true)
                let tail = self.feedback_tail
                if tail is Node and tail is child:
                    try self.request_feedback_resume(child)
                    return Ok(true)
                if child.kind == 'AbortExpression' and self.effect_resumption is EffectResumption:
                    return self.statement(child)
                let operand = try self.expression(child)
                if node.kind == 'AbortExpression' and self.staged_abort != '':
                    self.lines.append(`    store i1 true, ptr {self.staged_abort}`)
                try self.emit_return_value(try self.convert(operand, self.returns, child))
            return Ok(true)
        if node.kind == 'OwnedDeclaration':
            # The analyzer enforces ownership. Lower the checked value to the same
            # scoped storage and cleanup as an ordinary declaration.
            return self.statement(node.children.get(0))
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration'] and node.children.len() > 0:
            let first = node.children.get(0)
            if first.kind == 'TypeAnnotation' and node.children.len() < 2:
                # A declaration without a value holds the zero of its type, as in the reference.
                let declared = self.node_kind(node)
                if declared == 'string':
                    self.bind(node.value, self.literal_text(''))
                else if declared == 'complex':
                    self.bind(node.value, Operand { kind: declared, value: self.pack_complex('0.0', '0.0') })
                else if declared in ['int8', 'int32', 'int64', 'byte', 'char', 'none']:
                    self.bind(node.value, Operand { kind: declared, value: '0' })
                else if declared == 'bool':
                    self.bind(node.value, Operand { kind: declared, value: 'false' })
                else if declared in ['float32', 'float64']:
                    self.bind(node.value, Operand { kind: declared, value: '0.0' })
                else:
                    return Err(unsupported(node))
                return Ok(false)
            let child = node.children.get(first.kind == 'TypeAnnotation' ? 1 : 0)
            if child.kind == 'LambdaExpression' and node.value != '_' and callable_parts(self.node_kind(node)).len() != 0:
                let parameters = child.children.get(0).children
                for parameter in parameters:
                    if parameter.children.len() == 2:
                        try self.declare_local_callable(node, child)
                        return Ok(false)
            let operand = try self.expression(child)
            if node.value == '_':
                self.release(operand)
                return Ok(false)
            let kind = self.node_kind(node)
            let factory_signature = self.effect_factory_signature(node, child, kind)
            let lambda_signature = factory_signature is Signature ? factory_signature :
                self.effect_lambda_signature(node, child, kind)
            self.bind(node.value, try self.convert(operand, kind, child), effect_lambda=lambda_signature,
                      effect_factory=factory_signature is Signature)
            if operand.kind != kind and self.layouts.protocol_layout(kind) is LoweredProtocol:
                let slot = self.values.get(node.value)
                if slot is StorageSlot and self.layouts.object_layout(operand.kind) is LoweredClass:
                    self.effect_receivers.set(slot.address, operand.kind)
            return Ok(false)
        if node.kind in ['DestructuringDeclaration', 'DestructuringAssignment']:
            try self.destructure(node)
            return Ok(false)
        if node.kind == 'ConditionalStatement':
            return self.conditional(node)
        if node.kind in ['MatchStatement', 'HandlerTailMatch']:
            try self.emit_match(node, 'none')
            return Ok(node.kind == 'HandlerTailMatch')
        if node.kind == 'AssertStatement':
            return self.assertion(node)
        if node.kind == 'ContractClause':
            if node.value == 'ensures' or self.measure_group != '':
                return Ok(false)
            if node.value == 'invariant':
                try self.contract_check(node, 'literal', 'record literal', self.contract_caller)
                return Ok(false)
            return self.tail_checks ? self.unproven_precondition(node) : self.precondition(node)
        if node.kind == 'UnsafeBlock':
            return self.block(node.children, scoped=false)
        if node.kind == 'LoopStatement':
            return self.loop_statement(node)
        if node.kind == 'ForStatement':
            return self.for_statement(node)
        if node.kind == 'TryStatement':
            return self.emit_try_statement(node)
        if self.generator_kind != '' and node.kind == 'YieldStatement':
            try self.emit_yield(node)
            return Ok(false)
        if self.generator_kind != '' and node.kind == 'YieldFromStatement':
            return self.emit_yield_from(node)
        if node.kind in ['BreakStatement', 'ContinueStatement'] and self.loops.len() > 0:
            try self.emit_loop_exit(node.kind == 'BreakStatement')
            return Ok(true)
        if node.kind == 'AssignmentExpression' or node.kind == 'UnaryExpression' and node.token.kind in ['++', '--']:
            let slot = self.assignment_slot(node.children.get(0))
            if slot is StorageSlot:
                self.release(try self.update_slot(node, slot))
            else:
                self.release(try self.assign_object_field(node))
            return Ok(false)
        if discarded_expression(node.kind) or node.kind in ['HandleExpression', 'ResumeExpression']:
            self.release(try self.expression(node))
            return Ok(false)
        return Err(unsupported(node))

    # Every value is evaluated before the first text is made, and the line is written once.
    fn print_values(self, node: Node) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let sources: list[Node] = []
        let values = try self.builtin_operands(node, origins=sources)
        let texts: list[Operand] = []
        for index, value in values:
            let kind = refinement_storage(value.kind)
            let owned = Operand { kind: kind, value: self.retain(value), owned: self.needs_storage(kind) }
            let text = try self.format_text(owned, sources.get(index))
            self.hold_temporary(text)
            texts.append(text)
        self.native_declarations.set('sigil_text_begin', 'declare void @sigil_text_begin()')
        self.native_declarations.set('sigil_text_end', 'declare ptr @sigil_text_end()')
        self.native_declarations.set('sigil_print_string_value', 'declare void @sigil_print_string_value(ptr)')
        self.lines.append('    call void @sigil_text_begin()')
        for index, text in texts:
            if index != 0:
                self.put_text(' ')
            self.lines.append(`    call void @sigil_print_string_value(ptr {text.value})`)
        let line = self.output('call ptr @sigil_text_end()')
        self.lines.append(`    call void @sigil_print_string(ptr {line})`)
        self.release(Operand { kind: 'string', value: line, owned: true })
        self.release_temporaries(start)
        return Ok(Operand { kind: 'none', value: '0' })

    fn print_value(self, node: Node) -> Result[Operand, CodegenError]:
        if self.iterator_arguments(node).len() > 1:
            return self.print_values(node)
        let original = try self.unary_operand(node)
        let child = node.children.get(0)
        let operand = Operand { ...original, kind: refinement_storage(original.kind) }
        if operand.kind == 'string' or not scalar(operand.kind):
            let text = try self.format_text(operand, child)
            self.lines.append(`    call void @sigil_print_string(ptr {text.value})`)
            self.release(text)
            return Ok(Operand { kind: 'none', value: '0' })
        let suffix = match operand.kind:
            'bool' => 'bool'
            'char' => 'char'
            'int64' => 'i64'
            'float32' => 'f32'
            'float64' => 'f64'
            _ => 'i32'
        let kind = operand.kind == 'int64' or floating(operand.kind) ? operand.kind : 'int32'
        let value = try self.coerce(operand, kind, child)
        self.lines.append(`    call void @sigil_print_{suffix}({self.layouts.llvm_type(kind)} {value})`)
        return Ok(Operand { kind: 'none', value: '0' })

    fn update_slot(self, node: Node, slot: StorageSlot) -> Result[Operand, CodegenError]:
        let postfix = node.token.kind in ['++', '--']
        if postfix and junction_kind(slot.kind):
            let previous = self.load_slot(slot, slot.kind)
            let updated = try self.distribute_unary(node, previous, slot.kind)
            self.lines.append(`    store ptr {updated.value}, ptr {slot.address}`)
            return Ok(Operand { ...previous, owned: true })
        let before = node.token.kind in ['=', ':='] ? '' : self.load_slot(slot, slot.kind).value
        let value = self.retain(try self.replacement_value(node, slot, before))
        if self.needs_storage(slot.kind):
            self.release_slot(slot)
        self.lines.append(`    store {self.layouts.payload_type(slot.kind)} {value}, ptr {slot.address}`)
        return Ok(Operand { kind: slot.kind, value: postfix ? before : value })

    fn postfix_value(self, node: Node, kind: string, before: string) -> Result[Operand, CodegenError]:
        let add = node.token.kind == '++'
        let operated = add ? '+' : '-'
        if kind == 'byte':
            let value = self.checked(add ? 'uadd' : 'usub', kind, before, '1', node.token)
            return Ok(Operand { kind: kind, value: value })
        if signed(kind):
            return self.integer_binary(node, kind, operated, before, '1')
        if floating(kind):
            return self.float_binary(node, kind, operated, before, '1.000000e+00')
        if kind == 'complex':
            return self.complex_binary(node, operated, before, self.pack_complex('1.0', '0.0'))
        return Err(unsupported(node))

    fn assignment_value(self, node: Node, kind: string, previous: string) -> Result[Operand, CodegenError]:
        let before = previous
        let spelling = node.token.kind
        if node.kind == 'AssignmentExpression' and node.children.len() == 3:
            let saved = try self.expression(node.children.get(2))
            before := saved.value
        if spelling in ['++', '--']:
            return self.postfix_value(node, kind, before)
        let child = node.children.get(1)
        let operator = spelling in ['=', ':='] ? '' : spelling.slice(0, spelling.len() - 1)
        let method = arithmetic_method(operator)
        if method != '' and (self.layouts.object_layout(kind) is LoweredClass or self.layouts.record_layout(kind) is LoweredRecord):
            let start = self.managed_slots.len()
            let receiver = self.hold_argument(Operand { kind: kind, value: before })
            let argument = self.hold_argument(try self.expression(child))
            let result = try self.lower_core_arithmetic(receiver, method, [argument], node)
            self.release_temporaries(start)
            return Ok(result)
        let inner = option_part(kind)
        if (matrix_element_kind(kind) != '' or matrix_element_kind(inner) != '') and spelling not in ['=', ':=']:
            # Keep the original payload alive while the RHS can rebind the
            # variable. Test presence only after both operands have run.
            let start = self.managed_slots.len()
            let left = self.hold_argument(Operand { kind: kind, value: before })
            let right = self.hold_argument(try self.expression(child))
            let result = try self.compound_update(node, operator, kind, left.value, right)
            self.release_temporaries(start)
            return Ok(result)
        let operand = try self.expression(child)
        if spelling in ['=', ':=']:
            return self.convert(operand, kind, child)
        return self.compound_update(node, operator, kind, before, operand)

    fn compound_update(self, node: Node, operator: string, kind: string, before: string,
                       operand: Operand) -> Result[Operand, CodegenError]:
        let inner = option_part(kind)
        if inner != '':
            let ty = self.layouts.llvm_type(kind)
            let present = self.output(`extractvalue {ty} {before}, 0`)
            self.guard(self.output(`xor i1 {present}, true`), '.compound_option_none', node.token)
            let payload = self.output(`extractvalue {ty} {before}, 1`)
            let updated = try self.scalar_update(node, operator, inner, payload, operand)
            return self.present_option(kind, updated, node)
        return self.scalar_update(node, operator, kind, before, operand)

    fn scalar_update(self, node: Node, operator: string, kind: string, before: string,
                     operand: Operand) -> Result[Operand, CodegenError]:
        if matrix_element_kind(kind) != '':
            return self.matrix_operation(node, kind, operator, Operand { kind: kind, value: before }, operand)
        let child = node.children.get(1)
        if kind == 'byte' and (signed(operand.kind) or operand.kind == 'byte'):
            return self.byte_update(node, operator, before, operand)
        if signed(kind) and operand.kind == 'byte' and operator not in ['<<', '>>']:
            return self.mixed_integer_update(node, operator, Operand { kind: kind, value: before }, operand)
        let right = try self.coerce(operand, kind, child)
        if signed(kind) or kind == 'byte' and operator == '/':
            return self.integer_binary(node, kind, operator, before, right)
        if floating(kind):
            return self.float_binary(node, kind, operator, before, right)
        if kind == 'complex':
            return self.complex_binary(node, operator, before, right)
        return Err(unsupported(node))

    fn literal_text(self, text: string) -> Operand:
        let bytes = encoding.utf8(text)
        let name = `.text.{encoding.hex(bytes)}`
        self.constants.set(name, text)
        let value = self.output(`call ptr @sigil_string_literal(ptr @{name}.cell)`)
        return Operand { kind: 'string', value: value, owned: true }

    fn format_text(self, operand: Operand, node: Node) -> Result[Operand, CodegenError]:
        if operand.kind.starts_with('.refined.'):
            return self.format_text(Operand { ...operand, kind: refinement_storage(operand.kind) }, node)
        if operand.kind == 'string':
            return Ok(operand)
        if operand.kind == 'none':
            return Ok(self.literal_text('None'))
        if operand.kind == 'complex':
            return Ok(self.complex_text(operand.value))
        let instance = self.layouts.object_layout(operand.kind)
        if instance is LoweredClass:
            let method = instance.method('to_string')
            if (method is ClassMethod and not method.is_static and user_effects(method.signature) and
                method.signature.generics.names.len() == 0 and method.signature.parameter_types.len() == 0 and
                method.signature.return_type == 'string'):
                let start = self.managed_slots.len()
                let held = self.hold_argument(operand)
                let target = self.method_dispatch_label(instance.source.name, method.signature, [], from_super=false)
                return self.invoke_method(target, method.signature, [], start, node, held.value)
        if not scalar(operand.kind):
            return self.format_composite_text(operand, node)
        let suffix = match operand.kind:
            'bool' => 'format_bool'
            'char' => 'string_from_scalar'
            'int64' => 'format_i64'
            'float32' => 'format_f32'
            'float64' => 'format_f64'
            _ => 'format_i32'
        let kind = operand.kind == 'int64' or floating(operand.kind) ? operand.kind : 'int32'
        let value = try self.coerce(operand, kind, node)
        let text = self.output(`call ptr @sigil_{suffix}({self.layouts.llvm_type(kind)} {value})`)
        return Ok(Operand { kind: 'string', value: text, owned: true })

    fn template(self, node: Node) -> Result[Operand, CodegenError]:
        let count = node.children.len()
        if count == 0:
            return Ok(self.literal_text(''))
        let slot = `%pieces{self.next_label()}`
        self.allocations.append(`    {slot} = alloca [{count} x ptr]`)
        let start = self.managed_slots.len()
        # An integer is formatted into the frame just before the concatenation, so it needs no text of its own.
        let integers: map[int64, string] = {}
        for index in 0..count:
            let child = node.children.get(index)
            let written = child.kind == 'TemplateText'
            let part = written ? self.literal_text(try decode_text(child.value)) : try self.expression(child)
            if not written and part.kind in ['byte', 'int8', 'int32', 'int64']:
                let wide = try self.coerce(part, 'int64', child)
                let held = self.entry_slot('i64')
                self.lines.append(`    store i64 {wide}, ptr {held}`)
                integers.set(index, held)
                continue
            let operand = written ? part : try self.format_text(part, child)
            let value = self.retain(operand)
            let _ = self.hold_temporary(Operand { kind: 'string', value: value, owned: true })
            let item = self.output(`getelementptr [{count} x ptr], ptr {slot}, i64 0, i64 {index}`)
            self.lines.append(`    store ptr {value}, ptr {item}`)
        for index, held in integers:
            self.native_declarations.set('sigil_integer_piece', 'declare ptr @sigil_integer_piece(i64, ptr)')
            let value = self.output(`load i64, ptr {held}`)
            let storage = self.entry_slot('[8 x i64]')
            let text = self.output(`call ptr @sigil_integer_piece(i64 {value}, ptr {storage})`)
            let item = self.output(`getelementptr [{count} x ptr], ptr {slot}, i64 0, i64 {index}`)
            self.lines.append(`    store ptr {text}, ptr {item}`)
        let result = self.output(`call ptr @sigil_string_concat(ptr {slot}, i64 {count})`)
        self.release_temporaries(start)
        return Ok(Operand { kind: 'string', value: result, owned: true })

    pub fn lower(self, signature: Signature, initialize_environment: bool, initializers: list[string]) -> Result[list[string], CodegenError]:
        let label = self.specialized_label == '' ? symbol(self.scope, signature.name) : self.specialized_label
        if signature.generator_element != '':
            return self.lower_generator(signature, label)
        self.entry := signature.name == 'main'
        self.returns := signature.return_type
        let parameters: list[string] = []
        if self.entry:
            for parameter in self.initialize_entry(initialize_environment, initializers):
                parameters.append(parameter)
        if user_effects(signature):
            self.effect_handlers := '%handlers'
            self.effect_signal := '%signal'
            self.effect_returns := true
            parameters.append('ptr %handlers')
            parameters.append('ptr %signal')
        self.measure_group := signature.measure_group
        if self.measure_group != '':
            parameters.append('i64 %previous.measure')
        for parameter in self.bind_parameters(signature):
            parameters.append(parameter)
        self.prepare_tail_sites(signature, label)
        self.prepare_proven_entry(signature)
        try self.lower_body(signature)
        self.lower_tail_edges(parameters)
        let result = self.entry ? 'i32' : self.layouts.llvm_type(self.returns)
        if self.proven_entry:
            return Ok(self.entry_functions(result, label, parameters))
        let header = `{result} {label}({', '.join(parameters)})`
        return Ok(self.defined_function(header, self.lines))

    fn initialize_entry(self, initialize_environment: bool, initializers: list[string]) -> list[string]:
        self.lines.append('    call void @sigil_stack_watch()')
        if initialize_environment:
            self.lines.append('    call void @sigil_env_start(i32 %argc, ptr %argv)')
        for initializer in initializers:
            self.lines.append(`    call void {initializer}()`)
        return initialize_environment ? ['i32 %argc', 'ptr %argv'] : []

    fn lower_body(self, signature: Signature) -> Result[None, CodegenError]:
        self.source_body := signature.body
        if (not signature.asynchronous and (self.has_precondition(signature) or signature.measure_group != '') or
            signature.name.starts_with('.record.invariant.')):
            self.contract_caller := self.take_contract_caller()
        self.prepare_postconditions(signature)
        if self.measure_group != '' and not signature.asynchronous:
            try self.prepare_recursive_measure(signature)
        let body = signature.asynchronous ? self.deferred_body(signature) : signature.body
        if user_effects(signature) and not signature.asynchronous:
            body := self.delegated_range(body, signature)
        let returned = try self.block(body, scoped=false)
        if not returned:
            if self.entry and self.returns.starts_with('Result[none, '):
                let success = self.pack_result(self.returns, '0', true)
                return self.emit_return_value(Operand { kind: self.returns, value: success })
            if self.returns != 'none':
                return Err(CodegenError { message: `Native codegen cannot return from {signature.name}` })
            try self.emit_return_value(Operand { kind: 'none', value: '0' })
        return Ok(None)

    fn bind_parameters(self, signature: Signature) -> list[string]:
        let parameters: list[string] = []
        for index in 0..signature.parameters.len():
            let name = `%p{index}`
            let kind = signature.parameter_types.get(index)
            parameters.append(`{self.layouts.payload_type(kind)} {name}`)
            self.bind(signature.parameters.get(index).value, Operand { kind: kind, value: name })
        return parameters
