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
                values.set(known.name, ConstantValue(known.type_name, value))
        for name, imported in self.imported_values:
            let shadow = only_module ? self.module_names.get(name, -1) : self.lookup(name)
            let value = imported.integer_value
            if shadow < 0 and not imported.mutable and value is int64 and integer_type(imported.type_name):
                values.set(name, ConstantValue(imported.type_name, value))
        return values

    fn comptime_expression(self, node: Node, expected: string) -> string:
        let operand = node.children.get(0)
        let errors = self.errors.len()
        let inferred = refinement_storage(self.expression_type(operand, expected))
        if inferred == '' or self.errors.len() != errors:
            return ''
        if (not integer_type(inferred) and not floating_type(inferred) and inferred not in ['bool', 'char', 'string', 'none'] and
            self.records.base(inferred) not in ['list', 'array', 'tuple', 'map', 'set', 'Option'] and
            self.records.get(inferred) is None and self.records.enum_type(inferred) is None):
            self.error(node.token, 'E0407', 'native comptime cannot embed this result type yet')
            return ''
        let evaluator = self.comptime_evaluator()
        let result = evaluator.expression(operand, self.comptime_environment(false), inferred)
        return match result:
            Ok(value) => self.record_comptime(node, inferred, value)
            Err(problem) => self.comptime_failure(node, problem)

    pub fn comptime_evaluator(self) -> ConstantEvaluator:
        let functions: map[string, Signature] = {}
        for name in self.functions.keys():
            let index = self.functions.get(name, -1)
            if index >= 0:
                functions.set(name, self.signatures.get(index))
        let math_aliases: set[string] = {}
        let encoding_aliases: set[string] = {}
        for alias in self.module_paths.keys():
            let address = self.module_paths.get(alias, '')
            if address == 'std.numbers.math':
                math_aliases.add(alias)
            else if address == 'std.formats.encoding':
                encoding_aliases.add(alias)
        let evaluator = ConstantEvaluator(functions, self.comptime_environment(true), self.records, math_aliases, encoding_aliases)
        evaluator.install_comptime_imports(self.module_name, self.modules, self.imported_functions, self.module_paths)
        evaluator.home_filename := self.exports.source_filename
        evaluator.home_numeric_expansions := self.numeric_expansions
        evaluator.home_safe_member_types := self.exports.safe_member_types
        return evaluator

    fn record_comptime(self, node: Node, kind: string, value: ConstantValue) -> string:
        let converted = constant_cast(kind, value)
        return match converted:
            Ok(named) => self.keep_comptime(node, named)
            Err(problem) => self.comptime_failure(node, problem)

    fn keep_comptime(self, node: Node, value: ConstantValue) -> string:
        let pending = [value]
        let size: int64 = 0
        loop pending.len() > 0:
            let part = pending.remove(pending.len() - 1)
            if part.regex_program is not None:
                self.error(node.token, 'E0407', 'native comptime cannot embed a compiled regex program')
                return ''
            if part.regex_match is not None:
                self.error(node.token, 'E0407', 'native comptime cannot embed a regex match')
                return ''
            if self.records.base(part.kind) == 'Result':
                self.error(node.token, 'E0407', 'native comptime cannot embed a Result inside this value yet')
                return ''
            if self.records.class_layouts.get(self.records.base(part.kind)) is ClassLayout:
                self.error(node.token, 'E0407', 'native comptime cannot embed a class inside this value yet')
                return ''
            size += 8 + part.text.len()
            if size > 1048576 or pending.len() + part.items.len() > 131072:
                self.error(node.token, 'E0409', 'the value is larger than 1 MiB')
                return ''
            for item in part.items:
                pending.append(item)
        self.comptime_values.set(constant_site(node), value)
        return value.kind

    fn comptime_failure(self, node: Node, issue: ConstantProblem) -> string:
        self.error(node.token, issue.code, issue.message, note=issue.note)
        return ''
