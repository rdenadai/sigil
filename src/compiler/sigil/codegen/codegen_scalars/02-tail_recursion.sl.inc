    # SEP-124. Track only syntactically direct self calls. The eventual
    # callee and the instructions after each call are checked separately.
    fn prepare_tail_sites(self, signature: Signature, label: string) -> None:
        if (self.entry or self.specialized_label != '' or signature.class_callable or signature.asynchronous or
            signature.generics.names.len() != 0 or user_effects(signature) or signature.c_import_name != '' or
            signature.c_export_name != '' or signature.generator_element != ''):
            return
        let scalar = ['bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64']
        if signature.return_type != 'none' and signature.return_type not in scalar:
            return
        for kind in signature.parameter_types:
            if kind not in scalar:
                return
        let pending: list[Node] = []
        for statement in signature.body:
            pending.append(statement)
        loop pending.len() > 0:
            let item = pending.remove(pending.len() - 1)
            if item.kind == 'CallExpression' and item.value == signature.name:
                self.tail_sites.append(item)
            else if item.kind == 'TernaryExpression':
                pending.append(item.children.get(1))
                pending.append(item.children.get(2))
            else if item.kind == 'ConditionalStatement':
                for branch in item.children:
                    if branch.kind == 'ElseStatement':
                        for statement in branch.children:
                            pending.append(statement)
                    else:
                        pending.append(branch.children.get(1))
            else if item.kind in ['LoopStatement', 'ForStatement']:
                pending.append(item.children.get(item.children.len() - 1))
            else if item.kind == 'MatchStatement':
                for index in 1..item.children.len():
                    let arm = item.children.get(index)
                    pending.append(arm.children.get(arm.children.len() - 1))
            else if item.kind in ['Block', 'ReturnStatement', 'Parenthesized']:
                for child in item.children:
                    pending.append(child)
        if self.tail_sites.len() > 0:
            self.tail_label := label
            for site in self.tail_sites:
                if self.unit.verified_calls.contains(arithmetic_proof_site(site.token, 'call', signature.name)):
                    self.tail_checks := true
                    self.allocations.append('    %tail.proved = alloca i1')
                    self.allocations.append('    store i1 false, ptr %tail.proved')
                    break

    # A proven call runs the body without the checks at entry, as an edge of a proven tail call does.
    fn prepare_proven_entry(self, signature: Signature) -> None:
        if self.specialized_label != '' or not self.unit.proven_entries.contains(signature.name):
            return
        self.proven_entry := true
        if not self.tail_checks:
            self.tail_checks := true
            self.allocations.append('    %tail.proved = alloca i1')
        self.allocations.append('    store i1 %tail.start, ptr %tail.proved')

    # One body, which the function and its proven entry start in different ways.
    fn entry_functions(self, result: string, label: string, parameters: list[string]) -> list[string]:
        let taken: list[string] = ['i1 %tail.start']
        let passed: list[string] = []
        for index in 0..parameters.len():
            taken.append(parameters.get(index))
            let parameter = parameters.get(index)
            passed.append(`{parameter.slice(0, parameter.find_last(' ') ?? 0)} %a{index}`)
        let lines = self.defined_function(`{result} {label}.body({', '.join(taken)})`, self.lines)
        for suffix in ['', '.proven']:
            let arguments: list[string] = [suffix == '' ? 'i1 false' : 'i1 true']
            for argument in passed:
                arguments.append(argument)
            let call = `call {result} {label}.body({', '.join(arguments)})`
            lines.append(`define {result} {label}{suffix}({', '.join(passed)}) \{`)
            lines.append('entry:')
            if result == 'void':
                lines.append(`    {call}`)
                lines.append('    ret void')
            else:
                lines.append(`    %result = {call}`)
                lines.append(`    ret {result} %result`)
            lines.append('}')
        return lines

    fn unproven_precondition(self, node: Node) -> Result[bool, CodegenError]:
        let label = self.next_label()
        let proved = self.output('load i1, ptr %tail.proved')
        self.lines.append(`    br i1 {proved}, label %entry_proven{label}, label %entry_checked{label}`)
        self.lines.append(`entry_checked{label}:`)
        let done = try self.precondition(node)
        self.lines.append(`    br label %entry_proven{label}`)
        self.lines.append(`entry_proven{label}:`)
        return Ok(done)

    fn proven_site(self, token: Token, kind: string, operator: string) -> bool:
        return self.unit.verified_arithmetic.contains(`{arithmetic_proof_site(token, kind, operator)}{self.trap_copy}`)

    fn tail_site(self, node: Node) -> bool:
        for site in self.tail_sites:
            if site is node:
                return true
        return false

    fn tail_choice(self, node: Node) -> bool:
        if self.tail_label == '' or self.postconditions.len() != 0 or self.inherited_postconditions.len() != 0:
            return false
        if node.kind != 'TernaryExpression':
            return self.tail_site(node)
        return self.tail_choice(node.children.get(1)) or self.tail_choice(node.children.get(2))

    # A returned conditional needs no result slot or join block. Lower
    # each return separately so cleanup can disqualify either edge.
    fn return_tail_choice(self, node: Node) -> Result[None, CodegenError]:
        if node.kind != 'TernaryExpression':
            let operand = try self.expression(node)
            return self.emit_return_value(try self.convert(operand, self.returns, node))
        let condition = try self.condition(node.children.get(0))
        let group = self.next_label()
        self.lines.append(`    br i1 {condition}, label %tail.yes{group}, label %tail.no{group}`)
        self.lines.append(`tail.yes{group}:`)
        try self.return_tail_choice(node.children.get(1))
        self.lines.append(`tail.no{group}:`)
        return self.return_tail_choice(node.children.get(2))

    fn immediate_tail_exit(self, position: int64, labels: map[string, int64]) -> bool:
        let exit = self.tail_returns.get(position, '')
        let next = position + 1
        let visited: set[int64] = {}
        loop next >= 0 and next < self.lines.len() and visited.add(next):
            let line = self.lines.get(next)
            if line == exit:
                return true
            if exit != '    ret void' or not line.starts_with('    br label %'):
                return false
            next := labels.get(line.slice(14, line.len()), -1)
        return false

    # All fixed slots already precede self.lines in defined_function.
    # Store evaluated operands in parallel before restarting entry checks,
    # including the previous decreases measure and the caller location.
    fn lower_tail_edges(self, parameters: list[string]) -> None:
        if self.tail_arguments.len() == 0 or self.postconditions.len() != 0 or self.inherited_postconditions.len() != 0:
            return
        let labels: map[string, int64] = {}
        for index in 0..self.lines.len():
            let line = self.lines.get(index)
            if line.ends_with(':'):
                labels.set(line.slice(0, line.len() - 1), index + 1)
        let edges: set[int64] = {}
        for position in self.tail_arguments.keys():
            if self.immediate_tail_exit(position, labels):
                edges.add(position)
        if edges.len() == 0:
            return
        let rewritten: list[string] = []
        let loads: list[string] = []
        for index in 0..parameters.len():
            let parts = parameters.get(index).split(' ')
            let ty = parts.get(0)
            let name = parts.get(1)
            parameters.set(index, `{ty} %initial.{index}`)
            self.allocations.append(`    %tail.arg.{index} = alloca {ty}`)
            rewritten.append(`    store {ty} %initial.{index}, ptr %tail.arg.{index}`)
            loads.append(`    {name} = load {ty}, ptr %tail.arg.{index}`)
        rewritten.append('    br label %tail.entry')
        rewritten.append('tail.entry:')
        for line in loads:
            rewritten.append(line)
        let position: int64 = 0
        loop position < self.lines.len():
            if edges.contains(position):
                let arguments = self.tail_arguments.get(position, [])
                for index in 0..arguments.len():
                    rewritten.append(`    store {arguments.get(index)}, ptr %tail.arg.{index}`)
                if self.tail_checks:
                    let proved = self.tail_proved.contains(position) ? 'true' : 'false'
                    rewritten.append(`    store i1 {proved}, ptr %tail.proved`)
                rewritten.append('    br label %tail.entry')
                position += 2
            else:
                rewritten.append(self.lines.get(position))
                position += 1
        self.lines := rewritten
