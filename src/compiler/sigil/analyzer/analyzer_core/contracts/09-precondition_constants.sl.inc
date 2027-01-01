    fn precondition_excerpt(self, clause: Node, lines: list[string]) -> string:
        let first = clause.token
        let last = clause.children.get(1).token
        if first.line < 1 or last.line < first.line or last.line > lines.len():
            return clause.value
        let parts: list[string] = []
        for line in first.line..last.line + 1:
            let source = lines.get(line - 1)
            let start = line == first.line ? first.column - 1 : 0
            let end = line == last.line ? last.end_column - 1 : source.len()
            parts.append(source.slice(start, end).trim())
        return ' '.join(parts)

    # Keep contract and refinement evaluation on the same restricted
    # expression set. Only a false result proves a violation at this site.
    fn contract_argument(self, values: map[string, ConstantValue], name: string, kind: string, value: Node) -> None:
        if kind == 'string' and value.kind == 'StringLiteral':
            values.set(name, ConstantValue(kind, text=value.value))
        else if kind == 'bool':
            let truth = contract_truth(value, {}, {})
            if truth is bool:
                values.set(name, ConstantValue(kind, truth ? 1 : 0))
        else if integer_type(kind):
            let number = contract_integer(value, {})
            if number is int64 and fits_integer(kind, number):
                values.set(name, ConstantValue(kind, number))

    fn known_contract(self, clause: Node, values: map[string, ConstantValue]) -> Option[bool]:
        let evaluator = ConstantEvaluator({}, {}, self.records, {})
        return self.refinement_constant_condition(clause.children.get(0), evaluator, values, {}, false)

    fn check_known_preconditions(self, call: Node, signature: Signature, arguments: list[Node], positions: list[int64],
                                 bindings: map[string, string] = {}, inherited: Option[Signature] = None) -> None:
        # Spawning passes the arguments to another execution context.
        # Its entry check traps that worker and is observable through join.
        if call.kind == 'WorkerEntryCall':
            return
        let contract = inherited ?? signature
        if (contract.body.len() == 0 or contract.body.get(0).kind != 'ContractClause' or
            signature.asynchronous or signature.generator_element != ''):
            return
        let values: map[string, ConstantValue] = {}
        if contract.module_name == self.module_name:
            for key, item in self.contract_constants:
                if contract.parameter_index(key) < 0:
                    values.set(key, item)
        for index in 0..positions.len():
            let parameter = signature.parameters.get(index)
            let name = contract.parameters.get(index).value
            let at = positions.get(index)
            if at < 0 and parameter.children.len() < 2:
                continue
            let node = at < 0 ? parameter.children.get(1) : arguments.get(at)
            let value = node.kind == 'NamedArgument' ? node.children.get(0) : node
            let kind = self.records.substitute(signature.parameter_types.get(index), bindings)
            self.contract_argument(values, name, kind, value)
        let owner = self.modules.get(contract.module_name)
        let lines = (contract.module_name == self.module_name ? self.exports.contract_lines :
                    owner is ModuleExports ? owner.contract_lines : [])
        for clause in contract.body:
            if clause.kind != 'ContractClause':
                return
            if clause.value != 'requires':
                continue
            let truth = self.known_contract(clause, values)
            if truth is bool and not truth:
                let text = self.precondition_excerpt(clause, lines)
                let name = signature.class_constructor ? 'new' : signature.name
                let note = clause.children.len() > 2 ? clause.children.get(2).value : ''
                self.error(call.token, 'E0401', `This call breaks the contract of '{name}': {text}`, note=note)
                return
