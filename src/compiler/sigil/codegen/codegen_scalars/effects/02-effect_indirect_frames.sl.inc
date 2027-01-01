    # A call through a function value inside a frame. Most values are only known
    # at run time, so the call runs one routine for each callable type, which is
    # written after every function value of the program is known.
    fn collect_frame_names(self, frames: ResumableFrames) -> None:
        for unit in self.layouts.modules.values():
            for node in unit.nodes:
                self.collect_callable_names(node, frames, false)

    # Whether a local function names itself, which its frame routine cannot resolve.
    fn names_itself(self, body: list[Node], name: string) -> bool:
        for node in body:
            if node.value == name or self.names_itself(node.children, name):
                return true
        return false

    fn suspending_kind(self, kind: string, frames: ResumableFrames) -> bool:
        for required in callable_effects(kind):
            let parts = required.split('.')
            if parts.get(parts.len() - 1) in frames.effects:
                return true
        return false

    # The names that may hold a value that suspends, and the names of local
    # functions, which are read before their slots exist.
    fn collect_callable_names(self, node: Node, frames: ResumableFrames, nested: bool) -> None:
        if node.kind == 'Decorator':
            frames.decorated := true
        if node.kind in ['FunctionDeclaration', 'ClassMethod']:
            let signature = self.signatures.get(qualified(self.scope, node.value))
            if signature is Signature:
                for index in 0..signature.parameters.len():
                    if self.suspending_kind(signature.parameter_types.get(index), frames):
                        frames.callables.add(signature.parameters.get(index).value)
        if node.kind == 'VariableDeclaration' and node.children.len() != 0:
            let initial = node.children.get(node.children.len() - 1)
            if self.suspending_kind(self.node_kind(initial), frames):
                frames.callables.add(node.value)
        if node.kind == 'ForStatement' and node.children.len() == 3:
            for binding in node.children.get(0).children:
                if binding.kind == 'IdentifierPattern':
                    frames.callables.add(binding.value)
        let declares = node.kind == 'FunctionDeclaration'
        if declares and nested and self.suspending_kind(self.node_kind(node), frames):
            frames.closures.add(node.value)
        for child in node.children:
            self.collect_callable_names(child, frames, nested or declares)

    # Whether this call reads a value that may suspend.
    fn may_call_value(self, node: Node, frames: ResumableFrames) -> bool:
        if node.kind != 'CallExpression':
            return false
        let slot = self.local_or_global(node.value)
        if slot is StorageSlot and callable_kind(slot.kind) and self.suspending_kind(slot.kind, frames):
            return true
        if self.signatures.contains(qualified(self.scope, node.value)):
            return false
        return node.value in frames.closures or node.value in frames.callables

    # `handle f()`, where f is a value: the computation is a function that only
    # returns the call, with the value and the arguments as its parameters.
    fn indirect_computation(self, subject: Node, kind: string) -> Option[IndirectComputation]:
        if subject.kind != 'CallExpression':
            return None
        let slot = self.local_or_global(subject.value)
        if slot is not StorageSlot or self.local_callables.contains(slot.address):
            return None
        if not callable_kind(slot.kind) or not has_callable_user_effects(slot.kind):
            return None
        let parameters = [Node('Parameter', subject.value, subject.token, [])]
        let kinds = [slot.kind]
        let arguments = [Node('EffectValueRead', subject.value, subject.token, [])]
        let parts = callable_parts(slot.kind)
        if parts.len() != subject.children.len() + 1:
            return None
        for index in 0..subject.children.len():
            let child = subject.children.get(index)
            if child.kind in ['IntegerLiteral', 'BooleanLiteral']:
                continue
            if child.kind != 'Identifier' or self.local_or_global(child.value) is not StorageSlot:
                return None
            if child.value != subject.value:
                parameters.append(Node('Parameter', child.value, child.token, []))
                kinds.append(parts.get(index))
                arguments.append(child)
        let name = `.indirect.{subject.token.line}.{subject.token.column}`
        let body = [kind == 'none' ? subject : Node('ReturnStatement', '', subject.token, [subject])]
        let routine = Signature(name, subject.token, parameters, kinds, kind, body, GenericParameters())
        routine.module_name := self.scope
        routine.effects := callable_effects(slot.kind)
        return IndirectComputation(routine, Node('CallExpression', name, subject.token, arguments))

    # The computation of a handle as one routine. A subject that is not a call
    # of a named routine becomes a routine that returns it, with the locals that
    # it reads as parameters, so its requests run inside a frame as well.
    fn handled_computation(self, subject: Node, kind: string) -> Option[IndirectComputation]:
        let indirect = self.indirect_computation(subject, kind)
        if indirect is IndirectComputation:
            return indirect
        let named = self.resumable_routine(subject, kind)
        if named is Signature:
            return IndirectComputation(named, subject)
        # A call of a local function value keeps its own lowering, and no such
        # value moves into the routine: its requests would not stop the frame.
        if subject.kind == 'CallExpression' and self.values.contains(subject.value):
            return None
        let names: list[string] = []
        self.read_locals(subject, names, {})
        let parameters: list[Node] = []
        let kinds: list[string] = []
        let arguments: list[Node] = []
        # The routine would keep a copy of a local that a clause can write.
        for name in names:
            if name in self.clause_names:
                return None
        for name in names:
            let slot = self.values.get(name)
            if (slot is not StorageSlot or self.local_callables.contains(slot.address) or
                callable_kind(slot.kind) and has_callable_user_effects(slot.kind)):
                return None
            parameters.append(Node('Parameter', name, subject.token, []))
            kinds.append(slot.kind)
            arguments.append(Node('EffectValueRead', name, subject.token, []))
        let name = `.subject.{subject.token.line}.{subject.token.column}`
        let body = [kind == 'none' ? subject : Node('ReturnStatement', '', subject.token, [subject])]
        let routine = Signature(name, subject.token, parameters, kinds, kind, body, GenericParameters())
        routine.module_name := self.scope
        return IndirectComputation(routine, Node('CallExpression', name, subject.token, arguments))

    fn read_locals(self, node: Node, names: list[string], seen: set[string]) -> None:
        if (node.kind in ['Identifier', 'CallExpression', 'ClassMemberAccess', 'IndexedCall'] and
            self.values.contains(node.value) and node.value not in seen):
            seen.add(node.value)
            names.append(node.value)
        for child in node.children:
            self.read_locals(child, names, seen)

    # A call of a local function runs as a child frame: a routine that takes
    # what the function captured as more parameters.
    fn frame_closure_call(self, node: Node, slot: StorageSlot, closure_kind: string) -> Result[Option[Operand], CodegenError]:
        let frames = self.resumable
        let declared = self.local_callables.get(slot.address)
        if frames is not ResumableFrames or declared is not LocalCallable or not self.frames_closure(node, declared):
            return Ok(None)
        return self.run_closure_frame(node, slot, closure_kind, declared)

    # Whether this call of a local function can run as a child frame.
    fn frames_closure(self, node: Node, declared: LocalCallable) -> bool:
        let written = declared.signature
        if (not self.closure_captures.contains(declared.label) or self.substitutions.len() != 0 or
            written.asynchronous or written.generator_element != '' or self.has_precondition(written) or
            node.children.len() != written.parameters.len()):
            return false
        for child in node.children:
            if child.kind in ['NamedArgument', 'SpreadExpression']:
                return false
        return true

    fn run_closure_frame(self, node: Node, slot: StorageSlot, closure_kind: string,
                         declared: LocalCallable) -> Result[Option[Operand], CodegenError]:
        let frames = self.resumable
        let captures = self.closure_captures.get(declared.label)
        let written = declared.signature
        if frames is not ResumableFrames or captures is not LocalCaptures:
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let closure = self.hold_argument(self.load_slot(slot, closure_kind))
        let environment = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 1`)
        let parameters = [...written.parameters]
        let kinds = written.parameter_types.clone()
        let arguments: list[Node] = [...node.children]
        for index in 0..captures.names.len():
            let kind = captures.slots.get(index).kind
            let address = self.output(`getelementptr inbounds {captures.shape}, ptr {environment}, i32 0, i32 {index}`)
            let alias = `@capture{self.next_label()}`
            self.values.set(alias, StorageSlot { kind: kind, address: address })
            parameters.append(Node('Parameter', captures.names.get(index), node.token, []))
            kinds.append(kind)
            arguments.append(Node('EffectValueRead', alias, node.token, []))
        # A function that calls itself takes its own value as well.
        if self.names_itself(written.body, written.name):
            let alias = `@self{self.next_label()}`
            if self.local_callables.contains(slot.address):
                self.values.set(alias, slot)
            else:
                # The value was picked at run time: keep it where it is known.
                let own = self.entry_slot(CALLABLE_VALUE)
                self.lines.append(`    store {CALLABLE_VALUE} {closure.value}, ptr {own}`)
                self.local_callables.set(own, declared)
                self.values.set(alias, StorageSlot { kind: closure_kind, address: own })
            parameters.append(Node('Parameter', written.name, node.token, []))
            kinds.append(closure_kind)
            arguments.append(Node('EffectValueRead', alias, node.token, []))
        let name = `.closure{declared.label.slice(1, declared.label.len())}`
        let routine = Signature(name, written.token, parameters, kinds, written.return_type, written.body, written.generics)
        routine.module_name := self.scope
        routine.effects := callable_effects(closure_kind)
        let call = Node('CallExpression', name, node.token, arguments)
        for statement in routine.body:
            if not self.resumable_clause(statement, frames):
                return Err(unsupported(node))
        let result = try self.emit_resumable_call(call, routine)
        self.release_temporaries(start)
        return Ok(result)

    # The routine that calls a value of this type, as a child frame of the caller.
    fn frame_dispatch_call(self, node: Node, slot: StorageSlot, closure_kind: string) -> Result[Option[Operand], CodegenError]:
        let frames = self.resumable
        let parts = callable_parts(closure_kind)
        if (frames is not ResumableFrames or frames.decorated or node.kind != 'CallExpression' or
            not self.suspending_kind(closure_kind, frames) or self.local_callables.contains(slot.address) or
            parts.len() != node.children.len() + 1 or junction_kind(self.node_kind(node))):
            return Ok(None)
        for child in node.children:
            if child.kind in ['NamedArgument', 'SpreadExpression']:
                return Ok(None)
        let parameters = [Node('Parameter', '.value', node.token, [])]
        let kinds = [closure_kind]
        for index in 0..node.children.len():
            parameters.append(Node('Parameter', `.argument{index}`, node.token, []))
            kinds.append(parts.get(index))
        let name = `.value.{encoding.hex(encoding.utf8(closure_kind))}`
        let routine = Signature(name, node.token, parameters, kinds, parts.get(parts.len() - 1), [], GenericParameters())
        routine.module_name := self.scope
        routine.effects := callable_effects(closure_kind)
        let alias = `@value{self.next_label()}`
        self.values.set(alias, slot)
        let arguments = [Node('EffectValueRead', alias, node.token, []), ...node.children]
        let result = try self.emit_resumable_call(Node('CallExpression', name, node.token, arguments), routine)
        return Ok(result)

    # The body of that routine. The function pointer picks the frame of each
    # value that can suspend. Any other value is called directly.
    fn dispatch_value(self, routine: Signature) -> Result[None, CodegenError]:
        let frames = self.resumable
        let slot = self.values.get('.value')
        if frames is not ResumableFrames or slot is not StorageSlot:
            return Err(CodegenError { message: 'Native codegen lost the value of an indirect call' })
        let closure_kind = slot.kind
        let parts = callable_parts(closure_kind)
        let kind = routine.return_type
        let arguments: list[Node] = []
        for index in 1..routine.parameters.len():
            arguments.append(Node('EffectValueRead', routine.parameters.get(index).value, routine.token, []))
        let node = Node('CallExpression', '.value', routine.token, arguments)
        let closure = self.load_slot(slot, closure_kind)
        let target = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 0`)
        let environment = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 1`)
        let answer = kind == 'none' ? '' : self.entry_slot(self.layouts.llvm_type(kind))
        let id = self.next_label()
        let done = `value_done{id}`
        for index in 0..self.layouts.function_values.len():
            let value = self.layouts.function_values.get(index)
            if not self.value_suspends(value, parts, frames):
                continue
            let matched = self.output(`icmp eq ptr {target}, {value.pointer}`)
            self.lines.append(`    br i1 {matched}, label %value_found{id}_{index}, label %value_miss{id}_{index}`)
            self.lines.append(`value_found{id}_{index}:`)
            # Method values of one receiver type share a thunk, so compare the method too.
            if value.method != '':
                let shape = `\{ {self.layouts.payload_type(value.receiver)}, ptr \}`
                let stored = self.output(`getelementptr inbounds {shape}, ptr {environment}, i32 0, i32 1`)
                let called = self.output(`load ptr, ptr {stored}`)
                let same = self.output(`icmp eq ptr {called}, {value.dispatched}`)
                self.lines.append(`    br i1 {same}, label %value_hit{id}_{index}, label %value_miss{id}_{index}`)
                self.lines.append(`value_hit{id}_{index}:`)
            let result = try self.run_value_frame(node, value, slot, environment)
            self.keep_answer(answer, result)
            self.lines.append(`    br label %{done}`)
            self.lines.append(`value_miss{id}_{index}:`)
        let operands = [`ptr {environment}`, `ptr {self.effect_handlers}`, `ptr {self.effect_signal}`]
        for index in 0..arguments.len():
            let held = self.values.get(arguments.get(index).value)
            if held is not StorageSlot:
                return Err(unsupported(node))
            let value = self.load_slot(held, held.kind)
            operands.append(`{self.layouts.payload_type(held.kind)} {value.value}`)
        let call = `call {self.layouts.llvm_type(kind)} {target}({', '.join(operands)})`
        let direct = '0'
        if kind == 'none':
            self.lines.append(`    {call}`)
        else:
            direct := self.output(call)
        try self.check_effect_abort()
        self.keep_answer(answer, Operand { kind: kind, value: direct, owned: self.needs_storage(kind) })
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        let value = kind == 'none' ? '0' : self.output(`load {self.layouts.llvm_type(kind)}, ptr {answer}`)
        return self.emit_return_value(Operand { kind: kind, value: value, owned: self.needs_storage(kind) })

    # Whether a function value of this type can request a suspending operation.
    fn value_suspends(self, value: FunctionValue, parts: list[string], frames: ResumableFrames) -> bool:
        # A lowering that was discarded leaves no definition behind.
        if self.native_declarations.get(value.definition) is None:
            return false
        if ','.join(callable_parts(value.kind)) != ','.join(parts):
            return false
        let routine = value.routine
        if value.captures is None and value.method == '' and routine is Signature:
            return self.resumable_reaches(routine, frames)
        return self.suspending_kind(value.kind, frames)

    fn run_value_frame(self, node: Node, value: FunctionValue, slot: StorageSlot,
                       environment: string) -> Result[Operand, CodegenError]:
        let frames = self.resumable
        let routine = value.routine
        let named = routine is Signature ? `'{routine.name}'` : `a function made in module '{value.module_name}'`
        if value.captures is not None or value.method != '':
            named := `a lambda, local function or method of module '{value.module_name}'`
        let refused = CodegenError { message: `Native codegen cannot compile an indirect effectful call that may run {named}. {UNNAMED_FUNCTION_HINT}` }
        if frames is not ResumableFrames or value.module_name != self.scope:
            return Err(refused)
        if value.method != '':
            return match self.run_method_frame(node, value, environment):
                Ok(result) => Ok(result)
                Err(_) => Err(refused)
        if routine is not Signature:
            return Err(refused)
        let captures = value.captures
        if captures is not CapturedValues:
            for statement in routine.body:
                if not self.resumable_clause(statement, frames):
                    return Err(refused)
            return self.emit_resumable_call(Node('CallExpression', routine.name, node.token, node.children), routine)
        let slots: list[StorageSlot] = []
        for captured in captures.kinds:
            slots.append(StorageSlot { kind: captured, address: '' })
        let declared = LocalCallable(routine, value.pointer)
        self.closure_captures.set(value.pointer, LocalCaptures { names: captures.names, slots: slots, values: [], shape: captures.shape })
        self.local_callables.set(slot.address, declared)
        let result = try self.run_closure_frame(node, slot, value.kind, declared)
        let _ = self.local_callables.remove(slot.address)
        if result is not Operand:
            return Err(refused)
        return Ok(result)

    # The receiver of a method value is in its environment, which the caller holds.
    fn run_method_frame(self, node: Node, value: FunctionValue, environment: string) -> Result[Operand, CodegenError]:
        let frames = self.resumable
        if frames is not ResumableFrames:
            return Err(unsupported(node))
        let received = self.load_element(environment, value.receiver)
        let own = self.entry_slot(self.layouts.payload_type(value.receiver))
        self.lines.append(`    store {self.layouts.payload_type(value.receiver)} {received}, ptr {own}`)
        let hidden = `@method{self.next_label()}`
        self.values.set(hidden, StorageSlot { kind: value.receiver, address: own })
        let parts = callable_parts(value.kind)
        let call = Node('CallExpression', value.method, node.token, node.children)
        let subject = Node('ClassMemberAccess', hidden, node.token, [call])
        let routine = self.suspension_method(subject, parts.get(parts.len() - 1))
        if routine is not Signature or node.children.len() + 1 != routine.parameter_types.len():
            return Err(unsupported(node))
        for statement in routine.body:
            if not self.resumable_clause(statement, frames):
                return Err(unsupported(node))
        return self.emit_resumable_call(subject, routine)

    # The dispatch routine of one handler, written once the program is lowered.
    fn define_value_dispatch(self, pending: PendingDispatch) -> Result[None, CodegenError]:
        let frames = ResumableFrames()
        frames.keys := pending.keys
        frames.effects := pending.effects
        frames.operations := pending.operations
        frames.emitted := pending.emitted
        frames.root := pending.root
        self.collect_frame_names(frames)
        return self.emit_resumable_function(pending.label, pending.routine, frames)

    # A lambda or a local function, as a value that a frame may have to run.
    fn register_closure_value(self, kind: string, pointer: string, routine: Option[Signature],
                              names: list[string], slots: list[StorageSlot], shape: string) -> None:
        let kinds: list[string] = []
        for slot in slots:
            kinds.append(slot.kind)
        let value = FunctionValue(kind, self.scope, pointer, pointer.slice(1, pointer.len()))
        if routine is Signature and self.substitutions.len() == 0:
            if (not routine.asynchronous and routine.generator_element == '' and
                not self.has_precondition(routine)):
                value.routine := routine
        value.captures := CapturedValues { names: names, kinds: kinds, shape: shape }
        self.layouts.register_function_value(value)

    # The value of a named function, whose wrapper calls it directly.
    fn register_named_value(self, kind: string, wrapper: string, callee: Signature, generic: bool) -> None:
        let value = FunctionValue(kind, callee.module_name, wrapper, wrapper)
        if (not generic and not callee.asynchronous and callee.c_import_name == '' and
            callee.generator_element == '' and callee.measure_group == '' and not self.has_precondition(callee)):
            value.routine := callee
        self.layouts.register_function_value(value)

    fn keep_answer(self, answer: string, result: Operand) -> None:
        if answer == '':
            return
        let value = self.needs_storage(result.kind) and not result.owned ? self.retain(result) : result.value
        self.lines.append(`    store {self.layouts.llvm_type(result.kind)} {value}, ptr {answer}`)
