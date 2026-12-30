
    # Discarded unit operations and named answers can alternate. The
    # callback frame grows only for names. The final protected statement
    # still executes inside its original cleanup region on every resume.
    fn mixed_unit_sequence(self, routine: Signature, handlers: map[string, Node]) -> Option[EffectSuspension]:
        let prefix: list[Node] = []
        let stages: list[EffectAppendStage] = []
        let actions: list[Node] = []
        let seen: set[string] = {}
        let used: set[string] = {}
        let captures: set[string] = {}
        let kinds = routine.parameter_types.clone()
        for param in routine.parameters:
            used.add(param.value)
        let suffix: list[Node] = []
        let protected = false
        for index in 0..routine.body.len():
            let step = routine.body.get(index)
            let declared = step.kind in ['ConstantDeclaration', 'VariableDeclaration'] and step.children.len() != 0
            let input = declared ? step.children.get(step.children.len() - 1) : step
            if declared and (used.contains(step.value) or step.value == '_' or not self.suspension_type(self.node_kind(step))):
                return None
            if stages.len() == 0 and declared and self.suspension_input_call(input):
                used.add(step.value)
                prefix.append(step)
                kinds.append(self.node_kind(step))
                continue
            if step.kind == 'TryStatement' and step.children.len() == 2 and step.children.get(1).kind == 'FinallyClause':
                let block = step.children.get(0)
                if block.children.len() != 1:
                    return None
                # The only discarded work allowed here is a local slot
                # reassignment from another held slot of the same type.
                # There is no observable cleanup to run on earlier stages.
                for command in step.children.get(1).children:
                    if (command.kind != 'AssignmentExpression' or command.token.value != ':=' or
                        command.children.get(0).kind != 'Identifier' or command.children.get(1).kind != 'Identifier' or
                        not used.contains(command.children.get(0).value) or not used.contains(command.children.get(1).value)):
                        return None
                protected := true
                input := block.children.get(0)
            if input.kind != 'PerformExpression' or input.children.len() == 0:
                return None
            let operation = self.effect_key(input.children.get(input.children.len() - 1))
            let clause = handlers.get(operation)
            if clause is not Node or not declared and self.node_kind(input) != 'none':
                return None
            for argument in 0..(input.children.len() - 1):
                if not self.suspension_input_call(input.children.get(argument)):
                    return None
            for name in self.clause_capture_names(clause):
                captures.add(name)
            stages.append(self.binding_stage([protected ? input : step], [], input))
            actions.append(clause)
            seen.add(operation)
            if protected:
                suffix := self.suspension_remainder(None, routine.body, index)
                break
            if declared:
                used.add(step.value)
                kinds.append(self.node_kind(step))
        if not protected or seen.len() != handlers.len() or suffix.len() < 2:
            return None
        for index in 1..suffix.len():
            if not self.suspension_input_call(suffix.get(index)):
                return None
        let initial = stages.get(0).request
        let contract = match self.effect_operation(initial.children.get(initial.children.len() - 1)):
            Ok(signature) => signature
            Err(_) => None
        if contract is not Signature:
            return None
        let suspension = EffectSuspension(routine, contract, initial, [], prefix, prefix, 0, suffix, kinds, None)
        suspension.stages := stages
        suspension.stage_clauses := actions
        let shared: list[string] = []
        for name in captures:
            shared.append(name)
        shared.sort()
        suspension.stage_captures := shared
        return suspension

    # An operation not present in a straight-line wrapper cannot suspend
    # the wrapper through an ordinary operand either. Keep the original
    # handler for the terminal request, including all payload conversions.
    fn inactive_argument_bindings(self, commands: list[Node], operation: string) -> bool:
        if commands.len() == 0:
            return false
        let returned = commands.get(commands.len() - 1)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return false
        let request = returned.children.get(0)
        if (request.kind != 'PerformExpression' or request.children.len() == 0 or
            self.effect_key(request.children.get(request.children.len() - 1)) == operation):
            return false
        for index in 0..(commands.len() - 1):
            let step = commands.get(index)
            if (step.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or step.children.len() == 0 or
                not self.suspension_input_call(step.children.get(step.children.len() - 1))):
                return false
        for index in 0..(request.children.len() - 1):
            if not self.suspension_input_call(request.children.get(index)):
                return false
        return true
