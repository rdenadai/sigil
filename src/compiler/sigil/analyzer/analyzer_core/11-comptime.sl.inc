    fn comptime_environment(self, only_module: bool) -> map[string, ConstantValue]:
        let values: map[string, ConstantValue] = {}
        let seen: set[string] = {}
        for binding in self.bindings:
            if not seen.add(binding.name):
                continue
            let index = only_module ? self.module_names.get(binding.name, -1) : self.lookup(binding.name)
            if index < 0:
                continue
            let known = self.bindings.get(index)
            let value = known.integer_value
            if not known.mutable and value is int64 and integer_type(known.type_name):
                values.set(known.name, ConstantValue { kind: known.type_name, number: value })
        if not only_module:
            for name in self.imported_values.keys():
                if self.lookup(name) < 0:
                    let imported = self.imported_values.get(name)
                    if imported is Binding:
                        let value = imported.integer_value
                        if not imported.mutable and value is int64 and integer_type(imported.type_name):
                            values.set(name, ConstantValue { kind: imported.type_name, number: value })
        return values

    fn comptime_expression(self, node: Node, expected: string) -> string:
        let operand = node.children.get(0)
        let inferred = self.expression_type(operand, expected)
        if inferred == '':
            return ''
        if not integer_type(inferred) and not floating_type(inferred) and inferred != 'bool':
            self.error(node.token, 'E0407', 'native comptime can currently embed numbers and booleans')
            return ''
        let functions: map[string, Signature] = {}
        for name in self.functions.keys():
            let index = self.functions.get(name, -1)
            if index >= 0:
                functions.set(name, self.signatures.get(index))
        let evaluator = ConstantEvaluator(functions, self.comptime_environment(true))
        let result = evaluator.expression(operand, self.comptime_environment(false), inferred)
        return match result:
            Ok(value) => self.record_comptime(node, inferred, value)
            Err(problem) => self.comptime_failure(node, problem)

    fn record_comptime(self, node: Node, kind: string, value: ConstantValue) -> string:
        let converted = constant_cast(kind, value)
        return match converted:
            Ok(named) => self.keep_comptime(node, named)
            Err(problem) => self.comptime_failure(node, problem)

    fn keep_comptime(self, node: Node, value: ConstantValue) -> string:
        self.comptime_values.set(constant_site(node), value)
        return value.kind

    fn comptime_failure(self, node: Node, issue: ConstantProblem) -> string:
        self.error(node.token, issue.code, issue.message)
        return ''
