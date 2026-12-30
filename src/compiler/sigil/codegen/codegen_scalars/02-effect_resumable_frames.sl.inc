    # The general multi-shot lowering, used only when no shape-specific one
    # applies. The computation becomes one function whose locals live in a heap
    # frame: a perform records its state and returns, and resume retains the
    # live values of a copy of the frame and re-enters it after that perform.
    fn handle_effect_or_frames(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let marks = [self.lines.len(), self.allocations.len(), self.managed_slots.len(), self.effect_exits.len()]
        let declared = self.native_declarations.keys()
        let values = self.values
        let handlers = self.effect_handlers
        let signal = self.effect_signal
        # Some shape-specific lowerings drop the operands that a statement
        # computes before a request, so frames take those computations first.
        # Frames do not keep every loop cursor, so loops stay with the shapes.
        self.resumable_needs_hold := false
        if self.resumable_handle(node, kind) and self.resumable_needs_hold:
            let routine = self.resumable_routine(node.children.get(0), kind)
            if routine is Signature and not contains_loop(routine.body):
                let framed = self.framed_handle(node, kind)
                if framed is Operand:
                    return Ok(framed)
                self.rewind_handle(marks, declared, values, handlers, signal)
        return match self.handle_effect_value(node, kind):
            Ok(value) => Ok(value)
            Err(problem) => self.resumable_fallback(node, kind, problem, marks, declared, values, handlers, signal)

    fn framed_handle(self, node: Node, kind: string) -> Option[Operand]:
        return match self.emit_resumable_handle(node, kind):
            Ok(value) => value
            Err(_) => None

    fn resumable_fallback(self, node: Node, kind: string, problem: CodegenError, marks: list[int64],
                          declared: list[string], values: map[string, StorageSlot], handlers: string,
                          signal: string) -> Result[Operand, CodegenError]:
        if not self.resumable_handle(node, kind):
            return Err(problem)
        self.rewind_handle(marks, declared, values, handlers, signal)
        return self.emit_resumable_handle(node, kind)

    # Drop what an attempted lowering of a handle wrote.
    fn rewind_handle(self, marks: list[int64], declared: list[string], values: map[string, StorageSlot],
                     handlers: string, signal: string) -> None:
        loop self.lines.len() > marks.get(0):
            let _ = self.lines.pop()
        loop self.allocations.len() > marks.get(1):
            let _ = self.allocations.pop()
        loop self.managed_slots.len() > marks.get(2):
            let _ = self.managed_slots.pop()
        loop self.effect_exits.len() > marks.get(3):
            let _ = self.effect_exits.pop()
        let known: set[string] = {}
        for name in declared:
            known.add(name)
        for name in self.native_declarations.keys():
            if name not in known:
                let _ = self.native_declarations.remove(name)
        self.values := values
        self.effect_handlers := handlers
        self.effect_signal := signal

    fn resumable_routine(self, subject: Node, kind: string) -> Option[Signature]:
        let indirect = self.indirect_computation(subject, kind)
        if indirect is IndirectComputation:
            return indirect.routine
        if subject.kind == 'ClassMemberAccess':
            return self.suspension_method(subject, kind)
        if subject.kind != 'CallExpression' or self.local_or_global(subject.value) is StorageSlot:
            return None
        return self.suspension_routine(subject, kind)

    fn resumable_handle(self, node: Node, kind: string) -> bool:
        let routine = self.resumable_routine(node.children.get(0), kind)
        if routine is not Signature or routine.module_name != self.scope or self.has_precondition(routine):
            return false
        let frames = ResumableFrames()
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if single_shot_clause(clause, result_clause=kind.starts_with('Result[')) is None:
                if clause.children.get(clause.children.len() - 1).value == 'short':
                    return false
                let reference = clause.children.get(clause.children.len() - 2)
                let names = reference.value.split('.')
                frames.keys.append(self.effect_key(reference))
                frames.effects.add(names.get(names.len() - 1))
        if frames.keys.len() == 0:
            return false
        self.collect_frame_targets(frames)
        if routine.name.starts_with('.indirect.'):
            frames.callables.add(routine.parameters.get(0).value)
        for statement in routine.body:
            if statement.kind == 'ContractClause' or not self.resumable_statement(statement, frames):
                return false
        return true

    # A value computed before a suspension does not survive it, so a request
    # must be the first thing that its expression evaluates. A later integer
    # operand is allowed: resumable_binary keeps the earlier one in the frame.
    # resumable_statement holds the earlier operands of other statements.
    fn resumable_node(self, node: Node, frames: ResumableFrames, leading: bool) -> bool:
        if self.held_operand(node) is HeldOperand:
            return true
        if node.kind == 'LambdaExpression':
            # Without user effects, its body cannot reach a suspension.
            return not has_callable_user_effects(self.node_kind(node))
        if node.kind in ['HandleExpression', 'AwaitExpression']:
            return self.resumable_untouched(node, frames)
        if node.kind == 'PerformExpression':
            let reference = node.children.get(node.children.len() - 1)
            if self.effect_key(reference) in frames.keys and not leading:
                return false
            for index in 0..(node.children.len() - 1):
                if not self.resumable_node(node.children.get(index), frames, false):
                    return false
            return true
        if node.kind in ['Block', 'ElseStatement', 'FinallyClause']:
            for child in node.children:
                if not self.resumable_statement(child, frames):
                    return false
            return true
        if node.kind in ['CallExpression', 'ClassMemberAccess'] and not leading:
            if self.resumable_performs(node, frames, {}):
                return false
        # A method loads its receiver before its arguments.
        if node.kind == 'ClassMemberAccess' and node.children.len() != 0:
            for argument in node.children.get(0).children:
                if node.children.get(0).kind == 'CallExpression' and self.resumable_performs(argument, frames, {}):
                    return false
        # The shape lowerings split at the first of two requests only.
        if (node.kind == 'BinaryExpression' and self.resumable_performs(node.children.get(0), frames, {}) and
            self.resumable_performs(node.children.get(1), frames, {})):
            self.resumable_needs_hold := true
        let statements = node.kind in ['ConditionalStatement', 'IfStatement', 'ElseIfStatement', 'LoopStatement',
                                       'Condition', 'ForStatement', 'TryStatement']
        for index in 0..node.children.len():
            let first = (statements or
                ((node.kind in ['TernaryExpression', 'CoalesceExpression'] or short_circuit(node)) and leading) or
                (node.kind == 'LogicalExpression' and index == 0 and leading) or
                (node.kind == 'VariableDeclaration' and index == node.children.len() - 1) or
                (node.kind == 'ReturnStatement' and index == 0) or
                (node.kind == 'AssignmentExpression' and node.token.kind == ':=' and index == 1) or
                (node.kind == 'ClassMemberAccess' and index == 0 and leading) or
                (node.kind == 'CallExpression' and index == 0 and leading and
                 self.signatures.contains(qualified(self.scope, node.value))) or
                (node.kind == 'BinaryExpression' and leading and
                 (index == 0 or node.token.kind in ['+', '-', '*'] and signed(self.node_kind(node)))))
            if not self.resumable_node(node.children.get(index), frames, first):
                return false
        return true

    # Whether a routine, or one that it calls, performs a suspending operation.
    fn resumable_performs(self, node: Node, frames: ResumableFrames, visited: set[string]) -> bool:
        if self.held_operand(node) is HeldOperand:
            return false
        if node.kind == 'ClassMemberAccess' and node.children.len() != 0:
            let call = node.children.get(0)
            if call.kind == 'CallExpression' and self.resumable_method_reaches(call.value, frames):
                return true
        if node.kind == 'PerformExpression':
            if self.effect_key(node.children.get(node.children.len() - 1)) in frames.keys:
                return true
        if self.may_call_value(node, frames):
            return true
        if node.kind == 'CallExpression' and node.value not in visited:
            let target = self.signatures.get(qualified(self.scope, node.value))
            if target is Signature and user_effects(target):
                visited.add(node.value)
                for statement in target.body:
                    if self.resumable_performs(statement, frames, visited):
                        return true
        for child in node.children:
            if self.resumable_performs(child, frames, visited):
                return true
        return false

    # Only a callable that declares a suspending effect can perform it.
    fn resumable_reaches(self, signature: Signature, frames: ResumableFrames) -> bool:
        if signature.inherited_defaults.len() != 0 and user_effects(signature):
            return true
        for required in signature.effects:
            let parts = required.split('.')
            if parts.get(parts.len() - 1) in frames.effects:
                return true
        return false

    # A call whose target is not known cannot run in a frame, and a perform in
    # it would find no handler. The function that holds one is rejected.
    fn mark_unframed(self, effectful: bool) -> None:
        let frames = self.resumable
        if effectful and frames is ResumableFrames:
            frames.unframed := true

    # The routine of a call that needs a frame of its own.
    fn resumable_callee(self, node: Node) -> Result[Option[Signature], CodegenError]:
        let frames = self.resumable
        if frames is not ResumableFrames:
            return Ok(None)
        if node.kind == 'CallExpression':
            let target = self.signatures.get(qualified(self.scope, node.value))
            if self.local_or_global(node.value) is StorageSlot:
                return Ok(None)
            if target is not Signature or not self.resumable_reaches(target, frames):
                return Ok(None)
        else:
            let slot = self.local_or_global(node.value)
            if node.children.len() != 1 or node.children.get(0).kind != 'CallExpression' or slot is not StorageSlot:
                return Ok(None)
            let layout = self.layouts.object_layout(slot.kind)
            if layout is not LoweredClass:
                return Ok(None)
            let method = layout.method(node.children.get(0).value)
            if method is not ClassMethod or not self.resumable_reaches(method.signature, frames):
                return Ok(None)
        return self.framed_routine(node, self.node_kind(node), frames)

    fn framed_routine(self, node: Node, kind: string, frames: ResumableFrames) -> Result[Option[Signature], CodegenError]:
        let routine = self.resumable_routine(node, kind)
        if routine is not Signature or routine.module_name != self.scope or self.has_precondition(routine):
            return Err(unsupported(node))
        for statement in routine.body:
            if statement.kind == 'ContractClause' or not self.resumable_statement(statement, frames):
                return Err(unsupported(node))
        return Ok(routine)

    # `self.field.method()` and `make().method()`: a method frame reads its
    # receiver from a local, so hold the receiver in one before the arguments.
    fn resumable_chain(self, node: Node) -> Result[Option[Operand], CodegenError]:
        let frames = self.resumable
        if frames is not ResumableFrames or node.children.len() == 0:
            return Ok(None)
        let call = node.children.get(node.children.len() - 1)
        let fields: list[string] = []
        if node.kind == 'ClassMemberAccess':
            loop call.kind == 'ClassMemberAccess' and call.children.len() == 1:
                fields.append(call.value)
                call := call.children.get(0)
            if fields.len() == 0:
                return Ok(None)
        else if node.kind != 'ReceiverMember' or node.children.len() != 2:
            return Ok(None)
        if call.kind != 'CallExpression' or not self.resumable_method_reaches(call.value, frames):
            return Ok(None)
        let root = node.kind == 'ClassMemberAccess' ? self.local_or_global(node.value) : None
        let kind = ''
        if node.kind == 'ReceiverMember':
            kind := self.node_kind(node.children.get(0))
        else if root is StorageSlot:
            kind := root.kind
        for name in fields:
            let layout = self.layouts.object_layout(kind)
            if layout is not LoweredClass or layout.field_index(name) < 0:
                return Ok(None)
            kind := layout.fields.get(layout.field_index(name)).kind
        let target = self.layouts.object_layout(kind)
        if target is not LoweredClass:
            return Ok(None)
        let method = target.method(call.value)
        if method is not ClassMethod or not self.resumable_reaches(method.signature, frames):
            return Ok(None)

        let start = self.managed_slots.len()
        let receiver = Operand { kind: kind, value: '' }
        if node.kind == 'ReceiverMember':
            receiver := try self.expression(node.children.get(0))
        else if root is StorageSlot:
            receiver := self.read_expression_slot(root, root.kind)
        for name in fields:
            let layout = self.layouts.object_layout(receiver.kind)
            if layout is not LoweredClass:
                return Err(unsupported(node))
            let slot = self.object_field(receiver, layout, layout.field_index(name))
            let value = self.load_slot(slot, slot.kind)
            let kept = Operand { ...value, value: self.retain(value), owned: true }
            self.release(receiver)
            receiver := kept
        let value = receiver.owned ? receiver.value : self.retain(receiver)
        let holder = self.hold_temporary(Operand { ...receiver, value: value, owned: true })
        let alias = `@receiver{self.next_label()}`
        self.values.set(alias, StorageSlot { kind: receiver.kind, address: holder })
        let direct = Node('ClassMemberAccess', alias, node.token, [call])
        let routine = try self.framed_routine(direct, self.node_kind(node), frames)
        if routine is not Signature:
            return Err(unsupported(node))
        let result = try self.emit_resumable_call(direct, routine)
        self.release_temporaries(start)
        return Ok(result)

    # A field write loads its target first. Evaluate the value
    # that suspends before the statement, which then reads it from here.
    fn resumable_hoisted(self, node: Node) -> Option[Node]:
        let frames = self.resumable
        if frames is not ResumableFrames or self.chain_input is Node:
            return None
        if node.kind == 'AssignmentExpression' and node.token.kind == ':=' and node.children.get(0).kind != 'Identifier':
            let value = node.children.get(1)
            if self.resumable_performs(value, frames, {}):
                return value
        return None

    fn hoisted_statement(self, node: Node, value: Node) -> Result[bool, CodegenError]:
        let operand = try self.expression(value)
        let ty = self.layouts.llvm_type(operand.kind)
        let slot = self.entry_slot(ty)
        self.lines.append(`    store {ty} {operand.value}, ptr {slot}`)
        let held = self.output(`load {ty}, ptr {slot}`)
        self.chain_input := value
        self.chain_operand := Operand { ...operand, value: held }
        let finished = try self.statement(node)
        self.chain_input := None
        self.chain_operand := None
        return Ok(finished)

    # `left + request`: the request leaves the function, so hold the left side.
    fn resumable_binary(self, node: Node) -> Result[Option[Operand], CodegenError]:
        let frames = self.resumable
        if frames is not ResumableFrames or node.kind != 'BinaryExpression' or node.token.kind not in ['+', '-', '*']:
            return Ok(None)
        if not self.resumable_performs(node.children.get(1), frames, {}):
            return Ok(None)
        let kind = self.node_kind(node)
        if not signed(kind):
            return Err(unsupported(node))
        let left = node.children.get(0)
        let right = node.children.get(1)
        let first = try self.coerce(try self.expression(left), kind, left)
        let ty = self.layouts.llvm_type(kind)
        let slot = self.entry_slot(ty)
        self.lines.append(`    store {ty} {first}, ptr {slot}`)
        let second = try self.coerce(try self.expression(right), kind, right)
        let held = self.output(`load {ty}, ptr {slot}`)
        return Ok(try self.integer_binary(node, kind, node.token.kind, held, second))

    fn emit_resumable_handle(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let indirect = self.indirect_computation(subject, kind)
        let routine = self.resumable_routine(subject, kind)
        if routine is not Signature:
            return Err(unsupported(node))
        let id = self.next_label()
        let encoded = encoding.hex(encoding.utf8(`{self.scope}:{subject.value}:{kind}:{','.join(self.substitutions.values())}`))
        let label = `.sigil.effect.frames.{encoded}.{node.token.line}.{node.token.column}.{id}`
        let outer = self.effect_handlers
        let previous_signal = self.effect_signal
        if previous_signal == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let aborted = `effect_frames_abort{id}`
        let done = `effect_frames_done{id}`
        let identity = self.entry_slot('i8')
        let storage = self.entry_slot(kind == 'none' ? 'i8' : self.layouts.payload_type(kind))
        self.effect_exits.append(EffectExit { key: identity, label: aborted, scope_start: self.managed_slots.len(),
                                             try_depth: self.try_frames.len(), loop_depth: self.loops.len(),
                                             task_scope_depth: self.task_scopes.len() })
        let frames = ResumableFrames()
        let suspending: list[Node] = []
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if single_shot_clause(clause, result_clause=kind.starts_with('Result[')) is None:
                let reference = clause.children.get(clause.children.len() - 2)
                frames.keys.append(self.effect_key(reference))
                let names = reference.value.split('.')
                frames.effects.add(names.get(names.len() - 1))
                frames.operations.append(try self.effect_operation(reference))
                suspending.append(clause)
            else:
                self.effect_handlers := try self.install_effect_handler(clause, kind, outer, identity, storage)

        let start = self.managed_slots.len()
        let kinds = routine.parameter_types.clone()
        let computation = indirect is IndirectComputation ? indirect.subject : subject
        let request = EffectSuspension(routine, frames.operations.get(0), computation, [], [], [], 0, [], kinds, None)
        let arguments = try self.suspension_frame(request, computation)
        let environments: list[string] = []
        for clause in suspending:
            environments.append(try self.clause_environment(clause, outer))
        self.collect_frame_targets(frames)
        if indirect is IndirectComputation:
            frames.callables.add(routine.parameters.get(0).value)
        frames.root := label
        try self.emit_resumable_function(label, routine, frames)
        for index in 0..suspending.len():
            let operation = frames.operations.get(index)
            let resumption = EffectResumption { callback: `@{label}.resume{index}`, argument: operation.return_type,
                returned: kind, handlers: self.effect_handlers, signal: self.effect_signal, original_used: 'null',
                frame: 'null' }
            let _ = try self.emit_split_clause(`{label}.{index}`, suspending.get(index), resumption, outer, operation,
                                               'null', environment=environments.get(index), define_only=true)
        self.emit_resumable_driver(label, kind, frames)

        self.declare_frame_memory()
        let frame = self.output(`call ptr @{label}.alloc()`)
        self.lines.append(`    store ptr {arguments}, ptr {self.frame_header(frame, 3)}`)
        for index in 0..environments.len():
            self.lines.append(`    store ptr {environments.get(index)}, ptr {self.frame_header(frame, 6 + index)}`)
        let call = `ptr {frame}, ptr {self.effect_handlers}, ptr {self.effect_signal}`
        let value = self.invoke_split(self.layouts.llvm_type(kind), `@{label}.drive`, call)
        try self.check_effect_abort()
        self.release_temporaries(start)
        if kind != 'none':
            self.lines.append(`    store {self.layouts.payload_type(kind)} {value}, ptr {storage}`)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{aborted}:`)
        self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        let _ = self.effect_exits.pop()
        self.effect_signal := previous_signal
        self.effect_handlers := outer
        if kind == 'none':
            return Ok(Operand { kind: kind, value: '0' })
        let result = self.output(`load {self.layouts.payload_type(kind)}, ptr {storage}`)
        return Ok(Operand { kind: kind, value: result, owned: self.needs_storage(kind) })

    fn declare_frame_memory(self) -> None:
        self.native_declarations.set('calloc', 'declare ptr @calloc(i64, i64)')
        self.native_declarations.set('free', 'declare void @free(ptr)')

    # The first fields have one layout in every frame: state, operation,
    # discard flag, arguments, request payload and incoming answer. The
    # clause environments of a root frame follow.
    fn frame_header(self, frame: string, index: int64) -> string:
        let types = index < 6 ? '{ i32, i32, i1, ptr, ptr, ptr }' : `\{ i32, i32, i1, ptr, ptr, ptr, [{index - 5} x ptr] \}`
        if index < 6:
            return self.output(`getelementptr inbounds {types}, ptr {frame}, i32 0, i32 {index}`)
        return self.output(`getelementptr inbounds {types}, ptr {frame}, i32 0, i32 6, i32 {index - 6}`)

    # Every stack slot of the computation becomes a field of its frame.
    fn emit_resumable_function(self, label: string, routine: Signature,
                               frames: ResumableFrames) -> Result[None, CodegenError]:
        frames.emitted.add(label)
        let kind = routine.return_type
        let step = self.suspension_emitter(None)
        step.returns := kind
        step.effect_returns := true
        step.effect_handlers := '%handlers'
        step.effect_signal := '%signal'
        step.resumable := frames
        step.allocations.append('    %cps.state = alloca i32')
        step.allocations.append('    %cps.op = alloca i32')
        step.allocations.append('    %cps.discard = alloca i1')
        step.allocations.append('    %cps.args = alloca ptr')
        step.allocations.append('    %cps.payload = alloca ptr')
        step.allocations.append('    %cps.incoming = alloca ptr')
        # The environments follow the header as one array, which `frame_header` indexes.
        for index in 0..frames.keys.len():
            step.allocations.append(`    %cps.environment{index} = alloca ptr`)
        for index in 0..frames.keys.len():
            step.allocations.append(`    %cps.request{index} = alloca {step.effect_argument_type(frames.operations.get(index))}`)
        let arguments = step.output('load ptr, ptr %cps.args')
        step.bind_suspension_values(arguments, step.effect_storage_type(routine.parameter_types),
                                    routine.parameter_types, routine.parameters)
        if not (try step.block(routine.body, scoped=false)):
            if kind != 'none':
                return Err(CodegenError { message: `Native codegen has no lowering for a computation without a return: {routine.name}` })
            try step.emit_return_value(Operand { kind: 'none', value: '0' })

        if frames.unframed:
            return Err(CodegenError { message: `Native codegen has no lowering for an indirect effectful call in {routine.name}` })

        let types: list[string] = []
        let fields: map[string, int64] = {}
        let initial: list[string] = []
        for line in step.allocations:
            let parts = line.split(' = alloca ')
            if parts.len() != 2:
                initial.append(line)
                continue
            fields.set(parts.get(0).trim(), types.len())
            types.append(parts.get(1))
        # A literal type: LLVM needs the size at the first use in the text.
        let type_name = `\{ {', '.join(types)} \}`
        let shape = ResumableShape(type_name,
                                   `ptrtoint (ptr getelementptr ({type_name}, ptr null, i32 1) to i64)`, fields)

        let returned = step.layouts.llvm_type(kind)
        let text = [`define internal {returned} @{label}.step(ptr %cps.frame, ptr %handlers, ptr %signal) \{`, 'entry:']
        for line in shape.addresses('%cps.frame'):
            text.append(line)
        text.append('    %cps.at = load i32, ptr %cps.state')
        text.append('    store i32 0, ptr %cps.state')
        let cases: list[string] = []
        for index in 0..frames.states.len():
            cases.append(`i32 {index + 1}, label %cps_state{index + 1}`)
        text.append(`    switch i32 %cps.at, label %cps_start [ {' '.join(cases)} ]`)
        text.append('cps_start:')
        for line in initial:
            text.append(line)
        for line in step.lines:
            text.append(line)
        text.append('}')
        self.native_declarations.set(`@{label}.step`, '\n'.join(text))
        self.declare_frame_memory()
        self.native_declarations.set(`@{label}.alloc`, '\n'.join([`define internal ptr @{label}.alloc() \{`, 'entry:',
            `    %frame = call ptr @calloc(i64 1, i64 {shape.size})`, '    ret ptr %frame', '}']))
        return self.emit_resumable_copies(label, shape, frames)

    # A perform that suspends: keep the request in the frame and leave without
    # unwinding. The discard flag makes the same state unwind like a return,
    # which runs the pending finally blocks and releases the locals.
    fn suspend_frame(self, node: Node, index: int64) -> Result[Operand, CodegenError]:
        let frames = self.resumable
        if frames is not ResumableFrames:
            return Err(unsupported(node))
        let contract = frames.operations.get(index)
        let start = self.managed_slots.len()
        let shape = self.effect_argument_type(contract)
        for position in 0..contract.parameter_types.len():
            let child = node.children.get(position)
            let kind = contract.parameter_types.get(position)
            let value = self.hold_argument(try self.convert(try self.expression(child), kind, child))
            let slot = self.output(`getelementptr inbounds {shape}, ptr %cps.request{index}, i32 0, i32 {position}`)
            self.lines.append(`    store {self.layouts.payload_type(kind)} {self.retain(value)}, ptr {slot}`)
        self.release_temporaries(start)
        frames.states.append(ResumableState(self.managed_slots.clone()))
        let state = frames.states.len()
        self.lines.append(`    store i32 {index}, ptr %cps.op`)
        self.lines.append(`    store ptr %cps.request{index}, ptr %cps.payload`)
        self.leave_frame(state)
        try self.unwind_frame(state)
        self.lines.append(`cps_continue{state}:`)
        let kind = contract.return_type
        if kind == 'none':
            return Ok(Operand { kind: kind, value: '0' })
        let incoming = self.output('load ptr, ptr %cps.incoming')
        let value = self.output(`load {self.layouts.payload_type(kind)}, ptr {incoming}`)
        return Ok(Operand { kind: kind, value: value, owned: self.needs_storage(kind) })

    fn leave_frame(self, state: int64) -> None:
        self.lines.append(`    store i32 {state}, ptr %cps.state`)
        let returned = self.layouts.llvm_type(self.returns)
        self.lines.append(returned == 'void' ? '    ret void' : `    ret {returned} zeroinitializer`)
        self.lines.append(`cps_state{state}:`)
        let discard = self.output('load i1, ptr %cps.discard')
        self.lines.append(`    br i1 {discard}, label %cps_unwind{state}, label %cps_continue{state}`)
        self.lines.append(`cps_unwind{state}:`)

    fn unwind_frame(self, state: int64) -> Result[None, CodegenError]:
        let nothing = Operand { kind: self.returns, value: self.returns == 'none' ? '0' : 'zeroinitializer',
                                owned: self.needs_storage(self.returns) }
        return self.emit_control_exit(ControlExit { payload: nothing })

    # A call that may suspend runs in a child frame. While it is suspended the
    # caller is too, and a copy or a release of the caller includes the child.
    fn emit_resumable_call(self, node: Node, routine: Signature) -> Result[Operand, CodegenError]:
        let frames = self.resumable
        if frames is not ResumableFrames:
            return Err(unsupported(node))
        let receiver = node.kind == 'ClassMemberAccess' ? routine.parameter_types.get(0) : ''
        let encoded = encoding.hex(encoding.utf8(`{receiver}.{routine.name}`))
        let label = `{frames.root}.fn.{encoded}`
        let start = self.managed_slots.len()
        let kinds = routine.parameter_types.clone()
        let request = EffectSuspension(routine, frames.operations.get(0), node, [], [], [], 0, [], kinds, None)
        let arguments = try self.suspension_frame(request, node)
        if label not in frames.emitted:
            try self.emit_resumable_function(label, routine, frames.nested())
        let holder = self.entry_slot('ptr')
        let child = self.output(`call ptr @{label}.alloc()`)
        self.lines.append(`    store ptr {child}, ptr {holder}`)
        self.lines.append(`    store ptr {arguments}, ptr {self.frame_header(child, 3)}`)
        frames.states.append(ResumableState(self.managed_slots.clone(), label, holder))
        let state = frames.states.len()
        self.lines.append(`    br label %cps_run{state}`)
        self.lines.append(`cps_run{state}:`)
        let active = self.output(`load ptr, ptr {holder}`)
        let context = `ptr {active}, ptr {self.effect_handlers}, ptr {self.effect_signal}`
        let kind = routine.return_type
        let value = self.invoke_split(self.layouts.llvm_type(kind), `@{label}.step`, context)
        let status = self.output(`load i32, ptr {self.frame_header(active, 0)}`)
        let pending = self.output(`icmp ne i32 {status}, 0`)
        self.lines.append(`    br i1 {pending}, label %cps_pending{state}, label %cps_returned{state}`)
        self.lines.append(`cps_pending{state}:`)
        let operation = self.output(`load i32, ptr {self.frame_header(active, 1)}`)
        self.lines.append(`    store i32 {operation}, ptr %cps.op`)
        let payload = self.output(`load ptr, ptr {self.frame_header(active, 4)}`)
        self.lines.append(`    store ptr {payload}, ptr %cps.payload`)
        self.leave_frame(state)
        let dropped = self.output(`load ptr, ptr {holder}`)
        self.lines.append(`    store i1 true, ptr {self.frame_header(dropped, 2)}`)
        let _ = self.invoke_split(self.layouts.llvm_type(kind), `@{label}.step`,
                                  `ptr {dropped}, ptr {self.effect_handlers}, ptr {self.effect_signal}`)
        self.lines.append(`    call void @free(ptr {dropped})`)
        try self.unwind_frame(state)
        self.lines.append(`cps_continue{state}:`)
        let resumed = self.output(`load ptr, ptr {holder}`)
        let incoming = self.output('load ptr, ptr %cps.incoming')
        self.lines.append(`    store ptr {incoming}, ptr {self.frame_header(resumed, 5)}`)
        self.lines.append(`    br label %cps_run{state}`)
        self.lines.append(`cps_returned{state}:`)
        self.lines.append(`    call void @free(ptr {active})`)
        try self.check_effect_abort()
        self.release_temporaries(start)
        return Ok(Operand { kind: kind, value: value, owned: self.needs_storage(kind) })

    # The copy retains, and the release drops, what is live at each state.
    fn emit_resumable_copies(self, label: string, shape: ResumableShape,
                             frames: ResumableFrames) -> Result[None, CodegenError]:
        for retaining in [true, false]:
            let emitter = self.suspension_emitter(None)
            emitter.declare_frame_memory()
            if retaining:
                emitter.declare_frame_memory()
                emitter.native_declarations.set('llvm.memcpy.p0.p0.i64',
                    'declare void @llvm.memcpy.p0.p0.i64(ptr, ptr, i64, i1)')
                emitter.lines.append(`    %cps.frame = call ptr @calloc(i64 1, i64 {shape.size})`)
                emitter.lines.append(`    call void @llvm.memcpy.p0.p0.i64(ptr %cps.frame, ptr %cps.source, i64 {shape.size}, i1 false)`)
            for line in shape.addresses('%cps.frame'):
                emitter.lines.append(line)
            let state = emitter.output('load i32, ptr %cps.state')
            let cases: list[string] = []
            for index in 0..frames.states.len():
                cases.append(`i32 {index + 1}, label %cps_held{index + 1}`)
            emitter.lines.append(`    switch i32 {state}, label %cps_kept [ {' '.join(cases)} ]`)
            for index in 0..frames.states.len():
                emitter.lines.append(`cps_held{index + 1}:`)
                for slot in frames.states.get(index).slots:
                    let held = emitter.output(`load {emitter.layouts.llvm_type(slot.kind)}, ptr {slot.address}`)
                    emitter.track_value(Operand { kind: slot.kind, value: held }, retaining)
                let held_state = frames.states.get(index)
                if held_state.callee != '':
                    let child = emitter.output(`load ptr, ptr {held_state.child}`)
                    if retaining:
                        let copy = emitter.output(`call ptr @{held_state.callee}.copy(ptr {child})`)
                        emitter.lines.append(`    store ptr {copy}, ptr {held_state.child}`)
                    else:
                        emitter.lines.append(`    call void @{held_state.callee}.release(ptr {child})`)
                        emitter.lines.append(`    call void @free(ptr {child})`)
                emitter.lines.append('    br label %cps_kept')
            emitter.lines.append('cps_kept:')
            emitter.lines.append(retaining ? '    ret ptr %cps.frame' : '    ret void')
            let header = retaining ? `ptr @{label}.copy(ptr %cps.source)` : `void @{label}.release(ptr %cps.frame)`
            self.native_declarations.set(header, '\n'.join(emitter.defined_function(`internal {header}`, emitter.lines)))
        return Ok(None)

    fn emit_resumable_driver(self, label: string, kind: string, frames: ResumableFrames) -> None:
        let driver = self.suspension_emitter(None)
        driver.declare_frame_memory()
        let returned = self.layouts.llvm_type(kind)
        let context = 'ptr %cps.frame, ptr %handlers, ptr %signal'
        driver.lines.append('    %cps.used = alloca i1')
        let result = driver.invoke_split(returned, `@{label}.step`, context)
        let answer = returned == 'void' ? 'ret void' : `ret {returned} {result}`
        let target = driver.output('load ptr, ptr %signal')
        let stopped = driver.output(`icmp ne ptr {target}, null`)
        driver.lines.append(`    br i1 {stopped}, label %cps_finished, label %cps_check`)
        driver.lines.append('cps_check:')
        let state = driver.output(`load i32, ptr {driver.frame_header('%cps.frame', 0)}`)
        let pending = driver.output(`icmp ne i32 {state}, 0`)
        driver.lines.append(`    br i1 {pending}, label %cps_pending, label %cps_finished`)
        driver.lines.append('cps_pending:')
        let requested = driver.output(`load i32, ptr {driver.frame_header('%cps.frame', 1)}`)
        let cases: list[string] = []
        for index in 0..frames.keys.len():
            cases.append(`i32 {index}, label %cps_request{index}`)
        driver.lines.append(`    switch i32 {requested}, label %cps_finished [ {' '.join(cases)} ]`)
        for index in 0..frames.keys.len():
            let operation = frames.operations.get(index)
            driver.lines.append(`cps_request{index}:`)
            driver.lines.append('    store i1 false, ptr %cps.used')
            let environment = driver.output(`load ptr, ptr {driver.frame_header('%cps.frame', 6 + index)}`)
            let payload = driver.output(`load ptr, ptr {driver.frame_header('%cps.frame', 4)}`)
            let arguments = `ptr {environment}, ptr %handlers, ptr %signal, ptr %cps.used, ptr %cps.frame, ptr {payload}, ptr @{label}.resume{index}`
            let produced = driver.invoke_split(returned, `@{label}.{index}.clause`, arguments)
            for position in 0..operation.parameter_types.len():
                let parameter = operation.parameter_types.get(position)
                if not driver.needs_storage(parameter):
                    continue
                let slot = driver.output(`getelementptr inbounds {driver.effect_argument_type(operation)}, ptr {payload}, i32 0, i32 {position}`)
                let held = driver.output(`load {driver.layouts.payload_type(parameter)}, ptr {slot}`)
                driver.release(Operand { kind: parameter, value: held, owned: true })
            let used = driver.output('load i1, ptr %cps.used')
            driver.lines.append(`    br i1 {used}, label %cps_consumed{index}, label %cps_discarded{index}`)
            driver.lines.append(`cps_consumed{index}:`)
            driver.lines.append(`    call void @{label}.release(ptr %cps.frame)`)
            driver.lines.append(`    br label %cps_freed{index}`)
            driver.lines.append(`cps_discarded{index}:`)
            driver.lines.append(`    store i1 true, ptr {driver.frame_header('%cps.frame', 2)}`)
            let _ = driver.invoke_split(returned, `@{label}.step`, context)
            driver.lines.append(`    br label %cps_freed{index}`)
            driver.lines.append(`cps_freed{index}:`)
            driver.lines.append('    call void @free(ptr %cps.frame)')
            driver.lines.append(returned == 'void' ? '    ret void' : `    ret {returned} {produced}`)

            let resumed = driver.layouts.payload_type(operation.return_type)
            let resumer = self.suspension_emitter(None)
            resumer.lines.append(`    %copy = call ptr @{label}.copy(ptr %frame)`)
            if operation.return_type != 'none':
                let value = resumer.retain(Operand { kind: operation.return_type, value: '%answer' })
                resumer.allocations.append(`    %buffer = alloca {resumed}`)
                resumer.lines.append(`    store {resumed} {value}, ptr %buffer`)
                resumer.lines.append(`    store ptr %buffer, ptr {resumer.frame_header('%copy', 5)}`)
            let produced_again = resumer.invoke_split(returned, `@{label}.drive`, 'ptr %copy, ptr %handlers, ptr %signal')
            resumer.lines.append(returned == 'void' ? '    ret void' : `    ret {returned} {produced_again}`)
            let header = `internal {returned} @{label}.resume{index}({resumed} %answer, ptr %handlers, ptr %signal, ptr %frame, ptr %environment)`
            self.native_declarations.set(`@{label}.resume{index}`, '\n'.join(resumer.defined_function(header, resumer.lines)))
        driver.lines.append('cps_finished:')
        driver.lines.append('    call void @free(ptr %cps.frame)')
        driver.lines.append(`    {answer}`)
        let header = `internal {returned} @{label}.drive({context})`
        self.native_declarations.set(`@{label}.drive`, '\n'.join(driver.defined_function(header, driver.lines)))
