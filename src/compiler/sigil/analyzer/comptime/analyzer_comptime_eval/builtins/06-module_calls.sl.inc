    pub fn install_comptime_imports(self, home: string, modules: map[string, ModuleExports],
                                   imports: map[string, Signature], paths: map[string, string]) -> None:
        self.comptime_home := home
        self.comptime_module := home
        self.modules := modules
        self.home_imports := imports
        self.home_paths := paths

    pub fn evaluate_condition(self, predicate: Node, address: string, value: ConstantValue,
                              constants: map[string, Node]) -> Option[bool]:
        let before = self.comptime_module
        self.enter_comptime_module(address)
        let globals = self.comptime_globals(address)
        for name, initializer in constants:
            let candidate = match self.evaluate(initializer, globals, 0, ''):
                Ok(collection) => collection
                Err(_) => None
            if candidate is ConstantValue:
                globals.values.set(name, candidate)
        let locals = ConstantScope({'value': value}, globals, writable=false)
        let result = self.evaluate(predicate, locals, 0, 'bool')
        self.enter_comptime_module(before)
        return match result:
            Ok(known) if known.kind == 'bool' => known.number != 0
            _ => None

    fn numeric_expansion(self, node: Node) -> Option[Node]:
        let site = constant_site(node)
        if self.comptime_module == self.comptime_home:
            return self.home_numeric_expansions.get(site)
        let owner = self.modules.get(self.comptime_module)
        return owner is ModuleExports ? owner.numeric_expansions.get(site) : None

    fn call_layouts(self, address: string) -> RecordLayouts:
        let owner = self.modules.get(address)
        if address != self.comptime_home and owner is ModuleExports:
            return owner.layouts
        let home = self.home_layouts
        return home is RecordLayouts ? home : self.records

    fn enter_comptime_module(self, address: string) -> None:
        self.comptime_module := address
        self.records := self.call_layouts(address)

    fn defining_module(self, signature: Signature, fallback: string) -> string:
        # A refinement proof provides only the helpers and globals of its defining scope.
        if self.modules.len() == 0:
            return fallback
        return signature.module_name == '' ? fallback : signature.module_name

    fn constant_module_function(self, name: string, address: string) -> Option[Signature]:
        if address == self.comptime_home:
            let local_routine = self.functions.get(name)
            return local_routine is Signature ? local_routine : self.home_imports.get(name)
        let owner = self.modules.get(address)
        if owner is ModuleExports:
            let local_routine = owner.proof_functions.get(name)
            return local_routine is Signature ? local_routine : owner.comptime_imports.get(name)
        return None

    fn comptime_globals(self, address: string) -> ConstantScope:
        let known = self.module_globals.get(address)
        if known is ConstantScope:
            return known
        let values: map[string, ConstantValue] = {}
        if address == self.comptime_home:
            values := self.globals
        else:
            let owner = self.modules.get(address)
            if owner is ModuleExports:
                for binding in owner.proof_bindings:
                    if binding.scope == 'module':
                        let value = self.comptime_binding_value(binding)
                        if value is ConstantValue:
                            values.set(binding.name, value)
                for name, binding in owner.comptime_values:
                    let value = self.comptime_binding_value(binding)
                    if value is ConstantValue:
                        values.set(name, value)
        let scope = ConstantScope(values, writable=false)
        self.module_globals.set(address, scope)
        return scope

    fn comptime_binding_value(self, binding: Binding) -> Option[ConstantValue]:
        let owner = self.modules.get(binding.module_name)
        if not binding.mutable and owner is ModuleExports:
            let aggregate = owner.constant_aggregates.get(binding.name)
            if aggregate is ConstantValue:
                return aggregate
        let scalar = binding.scalar_constant
        if not binding.mutable and scalar is ScalarConstant:
            return ConstantValue(binding.type_name, scalar.number, scalar.real, scalar.text)
        let value = binding.integer_value
        if not binding.mutable and value is int64 and integer_type(binding.type_name):
            return ConstantValue(binding.type_name, value)
        return None

    fn constant_call_body(self, signature: Signature, locals: ConstantScope, depth: int64,
                          result_kind: string, defining_module: string, trace: bool) -> Result[ConstantControl, ConstantProblem]:
        let previous = self.comptime_module
        # The reference traces source functions, excluding generic specializations and synthesized functions.
        let named = trace and signature.generics.names.len() == 0 and not signature.name.contains('$') and not signature.name.starts_with('.')
        if named:
            self.call_trace.append(signature.name)
            if self.trace_fd >= 0:
                push_frame(self.trace_fd, self.trace_offsets, signature.name)
        self.enter_comptime_module(defining_module)
        let outer_tail = self.tail_function
        self.tail_function := self.constant_tail_candidate(signature)
        let outcome = self.execute_constant_entries(signature, locals, depth, result_kind)
        self.tail_function := outer_tail
        let reported: Result[ConstantControl, ConstantProblem] = match outcome:
            Err(problem) => Err(self.note_call_trace(problem))
            _ => outcome
        self.enter_comptime_module(previous)
        if named:
            if self.trace_fd >= 0:
                pop_frame(self.trace_fd, self.trace_offsets)
            let _ = self.call_trace.pop()
        return reported

    fn module_route(self, node: Node) -> Option[Node]:
        let owner = self.modules.get(self.comptime_module)
        let paths = self.comptime_module == self.comptime_home ? self.home_paths :
                    (owner is ModuleExports ? owner.comptime_paths : {})
        let label = node.value
        let member = node.children.get(0)
        let address = paths.get(label, '')
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            let parent = self.modules.get(address)
            label := `{label}.{member.value}`
            address := paths.get(label, '')
            if address == '' and parent is ModuleExports:
                address := parent.namespaces.get(member.value, '')
            member := member.children.get(0)
        return address == '' ? None : Node('ClassMemberAccess', address, node.token, [member])

    fn module_expression(self, route: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let address = route.value
        let member = route.children.get(0)
        if address == 'std.numbers.math':
            return self.module_math(member, locals, depth)
        if address == 'std.formats.encoding':
            return self.module_encoding(member, locals, depth)
        let owner = self.modules.get(address)
        if owner is ModuleExports:
            if member.kind in ['CallExpression', 'IndexedCall']:
                let target = owner.named_types.get(member.value, '')
                if self.constant_alias_cast(member, target):
                    let source = try self.evaluate(member.children.get(0), locals, depth + 1, target)
                    return constant_cast(target, source)
                let symbol = owner.functions.get(member.value)
                if symbol is Signature:
                    return self.evaluate_signature(member, symbol, locals, depth, self.defining_module(symbol, address))
            else if member.kind == 'ClassMemberAccess' and member.children.len() == 0:
                let binding = owner.values.get(member.value)
                if binding is Binding:
                    let value = self.comptime_binding_value(binding)
                    if value is ConstantValue:
                        return Ok(value)
        return Err(ConstantProblem { message: `cannot evaluate '{address}.{member.value}' at compile time` })

    fn constant_alias_cast(self, node: Node, target: string) -> bool:
        return (node.kind == 'CallExpression' and node.children.len() == 1 and
                target in ['int8', 'int32', 'int64', 'float32', 'float64', 'bool', 'byte', 'char', 'string'])
