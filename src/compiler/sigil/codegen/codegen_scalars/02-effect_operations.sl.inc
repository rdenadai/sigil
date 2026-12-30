    fn effect_operation(self, reference: Node, identity: string = '') -> Result[Signature, CodegenError]:
        let catalog = (identity == '' ? self.unit.analysis.effect_catalog.get(reference.value) :
            self.unit.analysis.exports.effect_catalog.get(identity))
        if catalog is EffectOperations:
            let operation = catalog.operations.get(reference.children.get(0).value)
            if operation is Signature:
                return Ok(operation)
        return Err(unsupported(reference))

    fn effect_key(self, reference: Node, identity: string = '') -> string:
        let operation = reference.children.get(0).value
        let definition = self.unit.analysis.effect_catalog.get(reference.value)
        let holder = (identity != '' ? identity :
            definition is EffectOperations ? definition.canonical : qualified(self.scope, reference.value))
        let qualified_name = `{holder}.{operation}`
        let label = `.sigil.effect.key.{encoding.hex(encoding.utf8(qualified_name))}`
        self.constants.set(label, qualified_name)
        return `@{label}`

    fn effect_argument_type(self, contract: Signature) -> string:
        return self.effect_storage_type(contract.parameter_types)

    fn effect_storage_type(self, kinds: list[string]) -> string:
        let types: list[string] = []
        for kind in kinds:
            types.append(self.layouts.payload_type(kind))
        return types.len() == 0 ? 'i8' : `\{ {', '.join(types)} \}`

    fn effect_lookup(self, key: string) -> string:
        if self.native_declarations.get('.sigil.find_effect') is None:
            self.native_declarations.set('.sigil.find_effect', '\n'.join([
                'define internal ptr @.sigil.find_effect(ptr %head, ptr %key) {',
                'entry:', '    br label %scan',
                'scan:', '    %frame = phi ptr [ %head, %entry ], [ %next, %step ]',
                '    %empty = icmp eq ptr %frame, null',
                '    br i1 %empty, label %absent, label %candidate',
                'candidate:', `    %address = getelementptr inbounds {EFFECT_HANDLER}, ptr %frame, i32 0, i32 1`,
                '    %current = load ptr, ptr %address', '    %matches = icmp eq ptr %current, %key',
                '    br i1 %matches, label %found, label %step',
                'step:', '    %next = load ptr, ptr %frame', '    br label %scan',
                'found:', '    ret ptr %frame',
                'absent:', '    unreachable', '}']))
        return self.output(`call ptr @.sigil.find_effect(ptr {self.effect_handlers}, ptr {key})`)

    fn check_effect_abort(self) -> Result[None, CodegenError]:
        let target = self.output(`load ptr, ptr {self.effect_signal}`)
        let aborted = self.output(`icmp ne ptr {target}, null`)
        let label = self.next_label()
        self.lines.append(`    br i1 {aborted}, label %effect_check{label}, label %effect_resume{label}`)
        self.lines.append(`effect_check{label}:`)
        let index = self.effect_exits.len()
        loop index > 0:
            index -= 1
            let exit = self.effect_exits.get(index)
            let matches = self.output(`icmp eq ptr {target}, {exit.key}`)
            self.lines.append(`    br i1 {matches}, label %effect_leave{label}.{index}, label %effect_next{label}.{index}`)
            self.lines.append(`effect_leave{label}.{index}:`)
            try self.emit_control_exit(ControlExit { payload: Operand { kind: 'none', value: '0' },
                label: exit.label, scope_start: exit.scope_start, try_depth: exit.try_depth, loop_depth: exit.loop_depth,
                task_scope_depth: exit.task_scope_depth })
            self.lines.append(`effect_next{label}.{index}:`)
        if self.effect_returns:
            let value = self.returns == 'none' ? '0' : 'zeroinitializer'
            try self.emit_return_value(Operand { kind: self.returns, value: value })
        else:
            self.lines.append('    unreachable')
        self.lines.append(`effect_resume{label}:`)
        return Ok(None)

    fn perform_effect(self, node: Node) -> Result[Operand, CodegenError]:
        if self.replaced_perform == node.token:
            return Ok(Operand { kind: self.performed_value, value: '%answer' })
        if self.effect_signal == 'null':
            return Err(unsupported(node))
        let reference = node.children.get(node.children.len() - 1)
        let annotation = self.kinds.get(key(node.kind, node.token, node.value))
        let identity = annotation is Annotation and annotation.reference_module == '@effect-operation' ? annotation.reference_name : ''
        let frames = self.resumable
        if frames is ResumableFrames:
            let requested = self.effect_key(reference, identity)
            for index in 0..frames.keys.len():
                if frames.keys.get(index) == requested:
                    return self.suspend_frame(node, index)
        let contract = try self.effect_operation(reference, identity)
        let start = self.managed_slots.len()
        let argument_type = self.effect_argument_type(contract)
        let payload = self.entry_slot(argument_type)
        for index in 0..contract.parameter_types.len():
            let child = node.children.get(index)
            let kind = contract.parameter_types.get(index)
            let value = self.hold_argument(try self.convert(try self.expression(child), kind, child))
            let slot = self.output(`getelementptr inbounds {argument_type}, ptr {payload}, i32 0, i32 {index}`)
            self.lines.append(`    store {self.layouts.payload_type(kind)} {value.value}, ptr {slot}`)
        let kind = contract.return_type
        let result = self.entry_slot(self.layouts.payload_type(kind))
        let frame = self.effect_lookup(self.effect_key(reference, identity))
        let callback_slot = self.output(`getelementptr inbounds {EFFECT_HANDLER}, ptr {frame}, i32 0, i32 2`)
        let env_slot = self.output(`getelementptr inbounds {EFFECT_HANDLER}, ptr {frame}, i32 0, i32 3`)
        let callback = self.output(`load ptr, ptr {callback_slot}`)
        let environment = self.output(`load ptr, ptr {env_slot}`)
        self.lines.append(`    call void {callback}(ptr {environment}, ptr {payload}, ptr {result})`)
        self.release_temporaries(start)
        try self.check_effect_abort()
        let value = kind == 'none' ? '0' : self.output(`load {self.layouts.payload_type(kind)}, ptr {result}`)
        return Ok(Operand { kind: kind, value: value, owned: self.needs_storage(kind) })

    fn handle_effect(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        if not self.in_task_body or not self.spawns_task(node):
            return self.handle_effect_or_frames(node, kind)
        self.native_declarations.set('sigil_task_scope_open', 'declare ptr @sigil_task_scope_open()')
        let scope = self.output('call ptr @sigil_task_scope_open()')
        self.task_scopes.append(scope)
        let result = try self.handle_effect_or_frames(node, kind)
        let _ = self.task_scopes.pop()
        let status = self.close_task_scope(scope)
        let cancelled = self.output(`icmp ne i8 {status}, 0`)
        let label = self.next_label()
        self.lines.append(`    br i1 {cancelled}, label %scope_cancel{label}, label %scope_joined{label}`)
        self.lines.append(`scope_cancel{label}:`)
        self.release(result)
        try self.emit_control_exit(ControlExit { payload: Operand { kind: 'none', value: '0' }, task_cancelled: true })
        self.lines.append(`scope_joined{label}:`)
        return Ok(result)

    # A return inside a loop normally resumes a clone. The original
    # continuation must still be discarded when it owns pending cleanup.
    # Only eliminate that clone for direct computations without such work.
    fn direct_loop_handler(self, subject: Node) -> bool:
        if subject.kind == 'PerformExpression':
            return true
        if subject.kind != 'CallExpression' or self.local_or_global(subject.value) is StorageSlot:
            return false
        let target = self.signatures.get(qualified(self.scope, subject.value))
        return (target is Signature and target.module_name == self.scope and target.body.len() > 0 and
                not target.asynchronous and self.direct_loop_body(target.body))

    fn direct_loop_body(self, body: list[Node], list_name: string = '', depth: int64 = 0) -> bool:
        for item in body:
            if item.kind == 'ForStatement' and item.children.len() == 3:
                let bindings = item.children.get(0).children
                let source = item.children.get(1)
                let types = map_parts(self.node_kind(source))
                if (types.len() == 2 and list_element(types.get(1)) != '' and bindings.len() == 2 and
                    bindings.get(1).kind == 'IdentifierPattern' and self.direct_loop_body([source], depth=depth) and
                    self.direct_loop_body(item.children.get(2).children, bindings.get(1).value, depth)):
                    continue
            if item.kind == 'ClassMemberAccess':
                if (list_name == '' or item.value != list_name or item.children.len() != 1 or
                    item.children.get(0).kind != 'CallExpression' or item.children.get(0).value != 'append'):
                    return false
            if item.kind in ['FinallyClause', 'HandleExpression', 'AwaitExpression', 'IndexedCall', 'ReceiverMember']:
                return false
            if item.kind == 'CallExpression':
                let target = self.signatures.get(qualified(self.scope, item.value))
                if target is Signature and user_effects(target) and (depth >= 4 or target.body.len() == 0 or
                    target.asynchronous or target.module_name != self.scope or not self.direct_loop_body(target.body, depth=depth + 1)):
                    return false
            if not self.direct_loop_body(item.children, list_name, depth):
                return false
        return true

    # An immediately returned binding still makes an independent copy
    # when the original continuation owns cleanup. Without cleanup an
    # exact, uncoerced answer can travel through the direct return path.
    fn direct_return_bindings(self, node: Node, kind: string) -> Node:
        let changed = false
        let parts: list[Node] = [...node.children]
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if clause.children.len() != 4:
                continue
            let local_value = clause.children.get(0)
            let last = clause.children.get(1)
            if (local_value.kind != 'VariableDeclaration' or local_value.children.len() == 0 or
                local_value.value == '_' or self.node_kind(local_value) != kind or
                last.kind != 'ReturnStatement' or last.children.len() != 1):
                continue
            let answer = local_value.children.get(local_value.children.len() - 1)
            let result = last.children.get(0)
            if (answer.kind != 'ResumeExpression' or answer.children.len() != 1 or
                result.kind != 'Identifier' or result.value != local_value.value or
                self.node_kind(result) != kind or single_shot_clause(clause) is not None):
                continue
            let direct = Node(last.kind, last.value, last.token, [answer])
            let commands = [direct, clause.children.get(2), clause.children.get(3)]
            let shortened = Node(clause.kind, clause.value, clause.token, commands)
            if single_shot_clause(shortened) is not None:
                parts.set(index, shortened)
                changed := true
        return changed ? Node(node.kind, node.value, node.token, parts) : node

    fn handle_effect_value(self, original: Node, kind: string) -> Result[Operand, CodegenError]:
        let direct_loops = self.direct_loop_handler(original.children.get(0))
        let selected = self.direct_selected_answers(self.isolated_match_handler(original, kind), kind)
        let node = direct_loops ? self.direct_return_bindings(selected, kind) : selected
        if node.children.len() > 2:
            let sequence = self.operation_sequence(node, kind)
            if sequence is EffectSuspension:
                return self.emit_suspension(node, sequence.stage_clauses.get(0), kind, sequence)
        let deferred: Option[Node] = None
        let delayed: list[Node] = []
        let settled: list[Node] = []
        let deferred_index: int64 = -1
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if single_shot_clause(clause, direct_loops, result_clause=kind.starts_with('Result[')) is None:
                if kind == 'string' and self.direct_siblings(node, index):
                    deferred := self.deferred_template(node.children.get(0), clause, delayed)
                    if deferred is Node:
                        deferred_index := index
                        break
                if self.suspension_value(kind) and self.direct_siblings(node, index):
                    if not direct_loops:
                        settled := self.loop_discard_actions(node.children.get(0), clause)
                    if direct_loops or settled.len() != 0:
                        deferred := self.deferred_loop_head(node.children.get(0), clause, kind, delayed, settled.len() != 0)
                        if deferred is Node:
                            deferred_index := index
                            break
                let direct = node.children.get(0)
                if ((direct.kind in ['PerformExpression', 'StringTemplate', 'ReceiverMember', 'ClassMemberAccess', 'EffectOperandScope'] or
                     direct.kind == 'CallExpression' and node.children.len() > 2) and self.suspension_type(kind)):
                    let handled = try self.eager_operand_handler(node, kind)
                    if handled is Operand:
                        return Ok(handled)
                if (direct.kind == 'PerformExpression' or direct.kind == 'StringTemplate' and
                    direct.children.len() > 0 and direct.children.get(0).kind == 'PerformExpression'):
                    return self.handle_direct_suspension(node, clause, kind)
                return self.handle_single_suspension(node, clause, kind)
        let outer = self.effect_handlers
        let previous_signal = self.effect_signal
        if previous_signal == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let storage = self.entry_slot(self.layouts.payload_type(kind))
        let identity = self.entry_slot('i8')
        let label = self.next_label()
        let aborted = `effect_abort{label}`
        let done = `effect_join{label}`
        let exit = EffectExit { key: identity, label: aborted, scope_start: self.managed_slots.len(),
                               try_depth: self.try_frames.len(), loop_depth: self.loops.len(),
                               task_scope_depth: self.task_scopes.len() }
        self.effect_exits.append(exit)
        let pending = deferred is Node ? self.entry_slot('i64') : ''
        if deferred is Node:
            self.lines.append(`    store i64 0, ptr {pending}`)
        for index in 1..node.children.len():
            if index == deferred_index and deferred is Node:
                self.effect_handlers := try self.install_effect_handler(deferred, kind, outer, identity, storage, pending=pending)
            else:
                let clause = node.children.get(index)
                self.effect_handlers := try self.install_effect_handler(clause, kind, outer, identity, storage, direct_loops)
        let subject = node.children.get(0)
        let value = try self.convert(try self.expression(subject), kind, subject)
        let ty = self.layouts.payload_type(kind)
        self.lines.append(`    store {ty} {self.retain(value)}, ptr {storage}`)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{aborted}:`)
        self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        if deferred is Node and node.children.len() > 2:
            try self.discard_deferred_loop(pending, settled)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        let _ = self.effect_exits.pop()
        self.effect_handlers := outer
        if deferred is Node:
            try self.finish_deferred_loop(delayed.get(0), kind, pending, storage, settled)
        self.effect_signal := previous_signal
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {storage}`), owned: self.needs_storage(kind) })

    fn install_effect_handler(self, clause: Node, kind: string, outer: string, identity: string,
                              result_slot: string, direct_loops: bool = false, pending: string = '') -> Result[string, CodegenError]:
        let body = single_shot_clause(clause, direct_loops, result_clause=kind.starts_with('Result['))
        if body is not list[Node]:
            return Err(unsupported(clause))
        let count = clause.children.len()
        let reference = clause.children.get(count - 2)
        let contract = try self.effect_operation(reference)
        let bindings = clause.children.get(count - 1).children
        let excluded: set[string] = {}
        for binding in bindings:
            excluded.add(binding.value)
        let captures: set[string] = {}
        for statement in body:
            self.collect_lambda_captures(statement, excluded, captures)
        let names: list[string] = []
        for name in captures:
            names.append(name)
        names.sort()
        let slots: list[StorageSlot] = []
        let values = [outer, self.effect_signal, identity, result_slot]
        let types: list[string] = []
        for name in names:
            let slot = self.values.get(name)
            if slot is not StorageSlot:
                return Err(unsupported(clause))
            slots.append(slot)
            values.append(slot.address)
            types.append(slot.kind)
        if pending != '':
            names.append('@deferred')
            slots.append(StorageSlot { kind: 'int64', address: pending })
            values.append(pending)
            types.append('@deferred')
        let shape = `[{values.len()} x ptr]`
        let substitutions = self.substitutions.keys()
        substitutions.sort()
        for name in substitutions:
            types.append(self.substitutions.get(name, ''))
        let encoding_types = encoding.hex(encoding.utf8(', '.join([kind, ', '.join(types)])))
        let operation = encoding.hex(encoding.utf8(`{reference.value}.{contract.name}`))
        let label = `.sigil.effect.action{self.source_label}.{clause.token.line}.{clause.token.column}.{operation}.{encoding_types}`
        if self.native_declarations.get(label) is None:
            try self.define_effect_handler(label, body, contract, bindings, kind, shape, names, slots, clause)
        let environment = self.entry_slot(shape)
        for index in 0..values.len():
            let address = self.output(`getelementptr inbounds {shape}, ptr {environment}, i32 0, i32 {index}`)
            self.lines.append(`    store ptr {values.get(index)}, ptr {address}`)
        let frame = self.entry_slot(EFFECT_HANDLER)
        let entry = [self.effect_handlers, self.effect_key(reference), `@{label}`, environment]
        for index in 0..entry.len():
            let address = self.output(`getelementptr inbounds {EFFECT_HANDLER}, ptr {frame}, i32 0, i32 {index}`)
            self.lines.append(`    store ptr {entry.get(index)}, ptr {address}`)
        return Ok(frame)

    fn define_effect_handler(self, label: string, body: list[Node], contract: Signature, bindings: list[Node], kind: string,
                             shape: string, capture_names: list[string], captures: list[StorageSlot], clause: Node) -> Result[None, CodegenError]:
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.substitutions := self.substitutions
        emitter.returns := 'none'
        emitter.effect_returns := true
        let returns = sum_parts(kind)
        emitter.effect_catch_kind := returns.len() == 2 ? returns.get(1) : ''
        emitter.effect_handlers := emitter.effect_capture(shape, 0)
        emitter.effect_signal := emitter.effect_capture(shape, 1)
        emitter.effect_clause_output := EffectClauseOutput { operation_kind: contract.return_type, computation_kind: kind,
            result_slot: emitter.effect_capture(shape, 3), key: emitter.effect_capture(shape, 2) }
        for index in 0..capture_names.len():
            let slot = emitter.effect_capture(shape, index + 4)
            if capture_names.get(index) == '@deferred':
                let depth = emitter.output(`load i64, ptr {slot}`)
                let next = emitter.output(`add i64 {depth}, 1`)
                emitter.lines.append(`    store i64 {next}, ptr {slot}`)
            else:
                self.install_capture(emitter, capture_names.get(index), captures.get(index), slot)
        let argument_type = self.effect_argument_type(contract)
        for index in 0..bindings.len():
            let parameter = contract.parameter_types.get(index)
            let slot = emitter.output(`getelementptr inbounds {argument_type}, ptr %arguments, i32 0, i32 {index}`)
            let value = emitter.output(`load {self.layouts.payload_type(parameter)}, ptr {slot}`)
            emitter.bind(bindings.get(index).value, Operand { kind: parameter, value: value })
        if not (try emitter.block(body, scoped=false)):
            return Err(unsupported(clause))
        let header = `internal void @{label}(ptr %environment, ptr %arguments, ptr %resumed)`
        self.native_declarations.set(label, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(None)

    fn emit_handler_return(self, node: Node) -> Result[None, CodegenError]:
        let output = self.effect_clause_output
        if output is not EffectClauseOutput:
            return Err(unsupported(node))
        let resumes = node.value == '@handler.resume'
        let kind = resumes ? output.operation_kind : output.computation_kind
        let source = node.children.len() == 0 ? node : node.children.get(0)
        let value = node.children.len() == 0 ? Operand { kind: 'none', value: '0' } : try self.expression(source)
        let result = try self.convert(value, kind, source)
        let slot = resumes ? '%resumed' : output.result_slot
        self.lines.append(`    store {self.layouts.payload_type(kind)} {self.retain(result)}, ptr {slot}`)
        if not resumes:
            self.lines.append(`    store ptr {output.key}, ptr {self.effect_signal}`)
        return self.emit_return_value(Operand { kind: 'none', value: '0' })

    fn effect_capture(self, shape: string, index: int64) -> string:
        let address = self.output(`getelementptr inbounds {shape}, ptr %environment, i32 0, i32 {index}`)
        return self.output(`load ptr, ptr {address}`)

    # A loop with no cleanup and an argument-free operation has no local
    # state to retain at a leading, unconditional resume. Every pending
    # clause has the same suffix and the same outer bindings. Count those
    # suffixes rather than nesting calls on the machine stack.
    fn deferred_loop_head(self, subject: Node, clause: Node, kind: string, delayed: list[Node], protected_loop: bool) -> Option[Node]:
        if subject.kind != 'CallExpression' or clause.children.len() < 3:
            return None
        let target = self.signatures.get(qualified(self.scope, subject.value))
        if target is not Signature or target.generics.names.len() != 0:
            return None
        let looping = protected_loop
        for statement in target.body:
            if statement.kind in ['LoopStatement', 'ForStatement']:
                looping := true
        let count = clause.children.len()
        let bindings = clause.children.get(count - 1)
        if not looping or bindings.children.len() != 0 or bindings.value == 'short':
            return None
        let first = clause.children.get(0)
        if count == 3:
            return self.deferred_protected_head(target, clause, kind, delayed)
        if first.kind != 'ResumeExpression':
            let unrolled = self.singleton_resume_loop(clause, kind, delayed)
            if unrolled is Node:
                return unrolled
            let prefixed = self.deferred_prefix_head(clause, kind, delayed)
            if prefixed is Node:
                return prefixed
        let action = first
        if first.kind in ['VariableDeclaration', 'ConstantDeclaration']:
            if first.children.len() == 0 or self.node_kind(first) != kind:
                return None
            action := first.children.get(first.children.len() - 1)
        if action.kind != 'ResumeExpression' or action.children.len() != 1 or not self.tail_capture_quiet(action.children.get(0)):
            return None
        for index in 1..(count - 2):
            if not self.deferred_tail_safe(clause.children.get(index)):
                return None
        delayed.append(clause)
        let short = Node(bindings.kind, 'short', bindings.token, [])
        return Node(clause.kind, clause.value, clause.token, [action, clause.children.get(count - 2), short])

    fn deferred_tail_safe(self, node: Node) -> bool:
        if node.kind in ['ResumeExpression', 'AbortExpression', 'PerformExpression', 'HandleExpression',
                         'TryExpression', 'TryStatement', 'AwaitExpression', 'LambdaExpression']:
            return false
        for child in node.children:
            if not self.deferred_tail_safe(child):
                return false
        return true

    fn finish_deferred_loop(self, clause: Node, kind: string, pending: string, storage: string, settled: list[Node]) -> Result[None, CodegenError]:
        let first = clause.children.get(0)
        let tail: list[Node] = []
        let captures: set[string] = {}
        let excluded: set[string] = {}
        if first.kind != 'ResumeExpression':
            excluded.add(first.value)
        for index in 1..(clause.children.len() - 2):
            let statement = clause.children.get(index)
            tail.append(statement)
            self.collect_lambda_captures(statement, excluded, captures)
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.substitutions := self.substitutions
        emitter.returns := kind
        emitter.effect_returns := true
        emitter.effect_handlers := '%handlers'
        emitter.effect_signal := '%signal'
        let ty = self.layouts.llvm_type(kind)
        let parameters = [`{ty} %result`, 'ptr %handlers', 'ptr %signal']
        let arguments = [`ptr {self.effect_handlers}`, `ptr {self.effect_signal}`]
        let names: list[string] = []
        for name in captures:
            names.append(name)
        names.sort()
        for index in 0..names.len():
            let name = names.get(index)
            let slot = self.values.get(name)
            if slot is not StorageSlot:
                return Err(unsupported(clause))
            let pointer = `%captured{index}`
            parameters.append(`ptr {pointer}`)
            arguments.append(`ptr {slot.address}`)
            emitter.values.set(name, StorageSlot { ...slot, address: pointer })
        if first.kind != 'ResumeExpression':
            emitter.bind(first.value, Operand { kind: kind, value: '%result', owned: self.needs_storage(kind) })
        if not (try emitter.block(tail, scoped=false)):
            if clause.value != '@pass-through':
                return Err(unsupported(clause))
            try emitter.emit_return_value(Operand { kind: kind, value: '%result' })
        let callback = `@.sigil.effect.deferred.{self.native_declarations.len()}`
        let header = `internal {ty} {callback}({', '.join(parameters)})`
        self.native_declarations.set(callback, '\n'.join(emitter.defined_function(header, emitter.lines)))
        let id = self.next_label()
        self.lines.append(`    br label %deferred_check{id}`)
        self.lines.append(`deferred_check{id}:`)
        let depth = self.output(`load i64, ptr {pending}`)
        let ready = self.output(`icmp eq i64 {depth}, 0`)
        self.lines.append(`    br i1 {ready}, label %deferred_done{id}, label %deferred_apply{id}`)
        self.lines.append(`deferred_apply{id}:`)
        let remaining = self.output(`sub i64 {depth}, 1`)
        self.lines.append(`    store i64 {remaining}, ptr {pending}`)
        let value = self.output(`load {ty}, ptr {storage}`)
        let result = self.output(`call {ty} {callback}({ty} {value}, {', '.join(arguments)})`)
        try self.check_effect_abort()
        self.lines.append(`    store {ty} {result}, ptr {storage}`)
        if settled.len() != 0 and try self.block(settled, scoped=true):
            return Err(unsupported(clause))
        self.lines.append(`    br label %deferred_check{id}`)
        self.lines.append(`deferred_done{id}:`)
        return Ok(None)

    # A loop with one statically known iteration can also use a counted
    # continuation. Preserve assignments to outer variables in the head;
    # recreate only literal locals while unwinding the deferred suffixes.
    fn singleton_resume_loop(self, clause: Node, kind: string, delayed: list[Node]) -> Option[Node]:
        let last = clause.children.len() - 2
        let index: int64 = 0
        let head: list[Node] = []
        let locals: list[Node] = []
        loop index < last:
            let part = clause.children.get(index)
            if part.kind == 'AssignmentExpression' and locals.len() == 0 and self.deferred_tail_safe(part):
                head.append(part)
            else if (part.kind in ['VariableDeclaration', 'ConstantDeclaration'] and part.children.len() != 0 and
                     self.deferred_local(part.children.get(part.children.len() - 1))):
                locals.append(part)
            else:
                break
            index += 1
        if index >= last - 1:
            return None
        let repeat_loop = clause.children.get(index)
        let name = ''
        let lower: Option[Node] = None
        let upper: Option[Node] = None
        let body: list[Node] = []
        let breaks = false
        if repeat_loop.kind == 'ForStatement' and repeat_loop.children.len() == 3:
            let patterns = repeat_loop.children.get(0).children
            let source = repeat_loop.children.get(1)
            if (patterns.len() != 1 or patterns.get(0).kind != 'IdentifierPattern' or
                source.kind != 'RangeExpression' or source.value != '..' or source.children.len() != 2):
                return None
            name := patterns.get(0).value
            lower := source.children.get(0)
            upper := source.children.get(1)
            body := repeat_loop.children.get(2).children
        else if repeat_loop.kind == 'LoopStatement' and repeat_loop.children.len() == 2 and locals.len() > 0:
            let condition = repeat_loop.children.get(0)
            if condition.kind != 'Condition' or condition.children.len() != 1:
                return None
            let comparison = condition.children.get(0)
            let counter = locals.get(locals.len() - 1)
            name := counter.value
            if comparison.kind == 'CallExpression':
                comparison := self.deferred_comparison(comparison, name)
            if (comparison.kind != 'LogicalExpression' or comparison.value != '<' or
                comparison.children.get(0).kind != 'Identifier' or comparison.children.get(0).value != name):
                return None
            lower := counter.children.get(counter.children.len() - 1)
            upper := comparison.children.get(1)
            body := [...repeat_loop.children.get(1).children]
            if body.len() < 2:
                return None
            let increment = body.get(body.len() - 1)
            breaks := increment.kind == 'BreakStatement'
            if not breaks:
                if (increment.kind != 'AssignmentExpression' or increment.token.value != ':=' or
                    increment.children.get(0).kind != 'Identifier' or increment.children.get(0).value != name):
                    return None
                let sum = increment.children.get(1)
                if (sum.kind != 'BinaryExpression' or sum.value != '+' or sum.children.get(0).kind != 'Identifier' or
                    sum.children.get(0).value != name or sum.children.get(1).kind != 'IntegerLiteral' or sum.children.get(1).value != '1'):
                    return None
            let _ = body.pop()
            let _ = locals.pop()
        else:
            return None
        if (lower is not Node or upper is not Node or lower.kind != 'IntegerLiteral' or upper.kind != 'IntegerLiteral' or
            (lower.value != '0' and not self.positive_loop_count(lower.value)) or not self.positive_loop_count(upper.value) or
            int64(upper.value) <= int64(lower.value) or body.len() == 0):
            return None
        let selected = lower
        if body.len() == 1 and body.get(0).kind == 'ConditionalStatement' and body.get(0).children.len() == 1:
            let branch = body.get(0).children.get(0)
            let test = branch.children.get(0)
            if not self.literal_index_test(test, name) or branch.children.get(1).children.len() == 0:
                return None
            selected := test.children.get(1)
            if (selected.value != '0' and not self.positive_loop_count(selected.value) or
                int64(selected.value) < int64(lower.value) or int64(selected.value) >= int64(upper.value) or
                breaks and int64(selected.value) != int64(lower.value)):
                return None
            body := branch.children.get(1).children
        else if int64(upper.value) != int64(lower.value) + 1:
            return None
        let first = body.get(0)
        if first.kind == 'AssignmentExpression' and first.token.value == ':=' and first.children.get(0).kind == 'Identifier':
            let target = first.children.get(0).value
            let retained: list[Node] = []
            for item in locals:
                if item.value == target:
                    first := Node(item.kind, item.value, item.token, [first.children.get(1)])
                else:
                    retained.append(item)
            locals := retained
        if (first.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or self.node_kind(first) != kind or
            first.children.len() == 0 or first.value == name):
            return None
        let resume_node = first.children.get(first.children.len() - 1)
        if resume_node.kind != 'ResumeExpression' or resume_node.children.len() != 1:
            return None
        let argument = self.replace_lambda_parameter(resume_node.children.get(0), name, selected)
        for item in locals:
            argument := self.replace_lambda_parameter(argument, item.value, item.children.get(item.children.len() - 1))
        if not self.stage_literal(argument, {}):
            return None
        let suffix: list[Node] = [...locals]
        for position in 1..body.len():
            suffix.append(body.get(position))
        for position in (index + 1)..last:
            suffix.append(clause.children.get(position))
        if self.references_loop_index(suffix, name):
            return None
        for part in suffix:
            if (not self.deferred_tail_safe(part) or self.deferred_loop_control(part) or
                (part.kind in ['VariableDeclaration', 'ConstantDeclaration'] and part.value == first.value)):
                return None
        let reference = clause.children.get(last)
        let bindings = clause.children.get(last + 1)
        let action = Node(resume_node.kind, resume_node.value, resume_node.token, [argument])
        head.append(Node('ReturnStatement', 'RETURN', first.token, [action]))
        let entry = Node(clause.kind, clause.value, clause.token, [...head, reference, bindings])
        if single_shot_clause(entry) is None:
            return None
        delayed.append(Node(clause.kind, clause.value, clause.token, [first, ...suffix, reference, bindings]))
        return entry

    fn deferred_loop_control(self, node: Node) -> bool:
        if node.kind in ['BreakStatement', 'ContinueStatement']:
            return true
        for child in node.children:
            if self.deferred_loop_control(child):
                return true
        return false

    # The clause's finally belongs to the suspended caller, not the loop.
    # With no arguments or local work before resume, every frame needs
    # only the later result and the shared captures. Defer one cleanup for
    # each request and run them from the innermost frame outwards.
    fn deferred_protected_head(self, target: Signature, clause: Node, kind: string,
                                delayed: list[Node]) -> Option[Node]:
        let block = clause.children.get(0)
        let reference = clause.children.get(1)
        if (block.kind != 'TryStatement' or block.children.len() != 2 or block.children.get(1).kind != 'FinallyClause' or
            not self.only_deferred_operation(target.body, self.effect_key(reference))):
            return None
        let protected = block.children.get(0)
        let finalizer = block.children.get(1)
        if protected.children.len() == 0 or not self.deferred_tail_safe(finalizer):
            return None
        let first = protected.children.get(0)
        let suffix: list[Node] = []
        let mode = clause.value
        if first.kind == 'ReturnStatement' and first.children.len() == 1 and protected.children.len() == 1:
            first := first.children.get(0)
            if first.kind != 'ResumeExpression':
                return None
            suffix := finalizer.children
            mode := '@pass-through'
        else if first.kind in ['VariableDeclaration', 'ConstantDeclaration'] and self.node_kind(first) == kind:
            let body: list[Node] = []
            for index in 1..protected.children.len():
                let statement = protected.children.get(index)
                if not self.deferred_tail_safe(statement):
                    return None
                body.append(statement)
            if body.len() == 0 or self.references_loop_index(finalizer.children, first.value):
                return None
            let remaining = Node(protected.kind, protected.value, protected.token, body)
            suffix.append(Node(block.kind, block.value, block.token, [remaining, finalizer]))
        else:
            return None
        let action = first.kind == 'ResumeExpression' ? first : first.children.get(first.children.len() - 1)
        if action.kind != 'ResumeExpression' or action.children.len() != 1 or not self.tail_capture_quiet(action.children.get(0)):
            return None
        let bindings = clause.children.get(2)
        let short = Node(bindings.kind, 'short', bindings.token, [])
        delayed.append(Node(clause.kind, mode, clause.token, [first, ...suffix, reference, bindings]))
        return Node(clause.kind, clause.value, clause.token, [action, reference, short])

    fn only_deferred_operation(self, nodes: list[Node], operation: string) -> bool:
        for node in nodes:
            if (node.kind == 'PerformExpression' and
                self.effect_key(node.children.get(node.children.len() - 1)) != operation):
                return false
            if not self.only_deferred_operation(node.children, operation):
                return false
        return true

    fn deferred_local(self, node: Node) -> bool:
        return node.kind in ['IntegerLiteral', 'StringLiteral'] or (
            node.kind == 'StringTemplate' and node.children.len() == 1 and node.children.get(0).kind == 'TemplateText')

    # A helper whose entire body is an integer comparison can be inspected
    # even when its signature permits additional effects. Never replay calls.
    fn deferred_comparison(self, call: Node, counter: string) -> Node:
        if (call.children.len() != 1 or call.children.get(0).kind != 'Identifier' or
            call.children.get(0).value != counter or self.local_or_global(call.value) is StorageSlot):
            return call
        let target = self.signatures.get(qualified(self.scope, call.value))
        if (target is not Signature or target.body.len() != 1 or target.parameters.len() != 1 or
            target.generics.names.len() != 0 or target.measure_group != '' or target.asynchronous):
            return call
        let result = target.body.get(0)
        if result.kind != 'ReturnStatement' or result.children.len() != 1:
            return call
        let test = result.children.get(0)
        if test.kind != 'LogicalExpression' or test.value != '<' or test.children.get(1).kind != 'IntegerLiteral':
            return call
        if test.children.get(0).kind != 'Identifier' or test.children.get(0).value != target.parameters.get(0).value:
            return call
        return Node(test.kind, test.value, test.token, [call.children.get(0), test.children.get(1)])

    # Execute mutations and assertions before the resume at request time.
    # No locals may cross the boundary apart from the incoming result.
    fn deferred_prefix_head(self, clause: Node, kind: string, delayed: list[Node]) -> Option[Node]:
        let last = clause.children.len() - 2
        let prefix: list[Node] = []
        for index in 0..last:
            let statement = clause.children.get(index)
            if statement.kind in ['AssignmentExpression', 'AssertStatement', 'ClassMemberAccess', 'CallExpression']:
                if not self.deferred_tail_safe(statement):
                    return None
                prefix.append(statement)
                continue
            if (prefix.len() == 0 or index + 1 == last or statement.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or
                self.node_kind(statement) != kind):
                return None
            let action = statement.children.get(statement.children.len() - 1)
            if action.kind != 'ResumeExpression' or action.children.len() != 1 or not self.tail_capture_quiet(action.children.get(0)):
                return None
            let suffix = [statement]
            for position in (index + 1)..last:
                let step = clause.children.get(position)
                if not self.deferred_tail_safe(step):
                    return None
                suffix.append(step)
            let reference = clause.children.get(last)
            let bindings = clause.children.get(last + 1)
            prefix.append(Node('ReturnStatement', 'RETURN', statement.token, [action]))
            let entry = Node(clause.kind, clause.value, clause.token, [...prefix, reference, bindings])
            if single_shot_clause(entry) is None:
                return None
            delayed.append(Node(clause.kind, clause.value, clause.token, [...suffix, reference, bindings]))
            return entry
        return None

    # A deferred clause can share its dynamic scope with direct answers.
    # A second parked suffix would need its own place in the unwind order.
    fn direct_siblings(self, handler: Node, active: int64) -> bool:
        for index in 1..handler.children.len():
            if index == active:
                continue
            let sibling = handler.children.get(index)
            if sibling.children.len() != 3 or sibling.children.get(2).value != 'short':
                return false
            let action = sibling.children.get(0)
            if (action.kind not in ['ResumeExpression', 'AbortExpression'] or action.children.len() != 1 or
                not self.tail_capture_quiet(action.children.get(0))):
                return false
        return true

    # A single outer try with no captured cleanup can reuse the pending
    # count. The active copy runs its own finally in the original routine.
    # Each parked nonterminal resume owns one additional abandoned copy.
    fn loop_discard_actions(self, subject: Node, clause: Node) -> list[Node]:
        if (subject.kind != 'CallExpression' or self.local_or_global(subject.value) is StorageSlot or
            clause.children.len() < 4 or clause.children.get(0).kind not in ['VariableDeclaration', 'ConstantDeclaration']):
            return []
        let binding = clause.children.get(0)
        if binding.children.len() == 0 or binding.children.get(binding.children.len() - 1).kind != 'ResumeExpression':
            return []
        let target = self.signatures.get(qualified(self.scope, subject.value))
        if (target is not Signature or target.module_name != self.scope or target.body.len() != 1 or
            target.asynchronous or target.generics.names.len() != 0):
            return []
        let protected_body = target.body.get(0)
        if (protected_body.kind != 'TryStatement' or protected_body.children.len() != 2 or protected_body.children.get(1).kind != 'FinallyClause' or
            not self.direct_loop_body(protected_body.children.get(0).children)):
            return []
        let cleanup = protected_body.children.get(1).children
        if not self.effect_append_cleanup(cleanup, {}):
            return []
        for action in cleanup:
            if action.children.get(0).kind != 'StringLiteral':
                return []
        for step in protected_body.children.get(0).children:
            if step.kind in ['LoopStatement', 'ForStatement']:
                return cleanup
        return []

    fn discard_deferred_loop(self, pending: string, cleanup: list[Node]) -> Result[None, CodegenError]:
        if cleanup.len() != 0:
            let id = self.next_label()
            self.lines.append(`    br label %discard_check{id}`)
            self.lines.append(`discard_check{id}:`)
            let depth = self.output(`load i64, ptr {pending}`)
            let done = self.output(`icmp eq i64 {depth}, 0`)
            self.lines.append(`    br i1 {done}, label %discard_done{id}, label %discard_step{id}`)
            self.lines.append(`discard_step{id}:`)
            let remaining = self.output(`sub i64 {depth}, 1`)
            self.lines.append(`    store i64 {remaining}, ptr {pending}`)
            if try self.block(cleanup, scoped=true):
                return Err(unsupported(cleanup.get(0)))
            self.lines.append(`    br label %discard_check{id}`)
            self.lines.append(`discard_done{id}:`)
        self.lines.append(`    store i64 0, ptr {pending}`)
        return Ok(None)
