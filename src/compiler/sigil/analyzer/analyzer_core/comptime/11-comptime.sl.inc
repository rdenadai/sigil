    # Signature registration precedes normal analysis of initializers.
    # Only use immutable values available at this point. The full pass still
    # checks the expression and emits diagnostics at its original site.
    fn signature_constant(self, node: Node) -> Option[ConstantValue]:
        if self.deferred_comptime:
            return None
        let cached = self.check_budget.cached.get(constant_site(node))
        if cached is ConstantValue:
            return cached
        if self.check_budget.checking and self.check_budget.expired():
            self.deferred_comptime := true
            return None
        let evaluator = self.comptime_evaluator()
        return match self.isolated_expression(node, node.children.get(0), evaluator, self.signature_constants, '', speculative=true):
            Ok(value) => value
            Err(problem) => self.missing_signature_constant(problem)

    fn missing_signature_constant(self, issue: ConstantProblem) -> Option[ConstantValue]:
        if self.check_budget.checking and issue.code == 'E0409':
            self.deferred_comptime := true
        return None

    # Fold only value syntax here. A mutable aggregate or an arbitrary
    # function call needs the separate read and effect analysis.
    fn literal_binding_value(self, source: Node, kind: string) -> Option[ConstantValue]:
        if source.kind == 'ComptimeExpression':
            return self.comptime_values.get(constant_site(source))
        if source.kind not in ['IntegerLiteral', 'StringLiteral', 'CharLiteral', 'ByteLiteral', 'BooleanLiteral',
                               'FloatLiteral', 'CastExpression', 'TupleLiteral', 'Parenthesized', 'UnaryExpression']:
            return None
        let evaluator = ConstantEvaluator({}, {}, self.records, {})
        return match evaluator.expression(source, {}, kind):
            Ok(value) => value
            Err(_) => None

    constant_aggregates: map[int64, ConstantValue] = {}

    # A read-only snapshot prevents an evaluator from changing an embedded
    # value through another name. The module write analysis still checks
    # every use of a constant after scanning the whole program.
    fn remember_constant_aggregate(self, initializer: Node, kind: string) -> None:
        let value = self.comptime_values.get(constant_site(initializer))
        let storage = refinement_storage(kind)
        if value is None and storage != kind and text_scalar(storage):
            # Retain only the payload. A later conversion still proves the refinement.
            value := self.literal_binding_value(initializer, storage)
        if value is None and initializer.kind != 'RecordLiteral' and not self.literal_collection(initializer):
            return
        if text_scalar(kind) or self.records.class_layouts.contains(self.records.base(kind)):
            return
        let evaluator = ConstantEvaluator({}, {}, self.records, {})
        if value is None:
            value := match evaluator.expression(initializer, {}, kind):
                Ok(known) => known
                Err(_) => None
        if value is ConstantValue and value.kind == storage:
            let snapshot = match evaluator.snapshot(value, 0):
                Ok(frozen) => frozen
                Err(_) => None
            if snapshot is ConstantValue:
                let index = self.bindings.len() - 1
                let binding = self.bindings.get(index)
                self.constant_aggregates.set(index, snapshot)
                if binding.scope == 'module':
                    self.exports.constant_aggregates.set(binding.name, snapshot)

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
            let collection = self.constant_aggregates.get(index)
            if not known.mutable and collection is ConstantValue:
                values.set(known.name, collection)
                continue
            let scalar = known.scalar_constant
            if not known.mutable and scalar is ScalarConstant:
                values.set(known.name, ConstantValue(known.type_name, scalar.number, scalar.real, scalar.text))
                continue
            let value = known.integer_value
            if not known.mutable and value is int64 and integer_type(known.type_name):
                values.set(known.name, ConstantValue(known.type_name, value))
        for name, imported in self.imported_values:
            let shadow = only_module ? self.module_names.get(name, -1) : self.lookup(name)
            let owner = self.modules.get(imported.module_name)
            let aggregate = owner is ModuleExports ? owner.constant_aggregates.get(imported.name) : None
            if shadow < 0 and not imported.mutable and aggregate is ConstantValue:
                values.set(name, aggregate)
                continue
            let scalar = imported.scalar_constant
            if shadow < 0 and not imported.mutable and scalar is ScalarConstant:
                values.set(name, ConstantValue(imported.type_name, scalar.number, scalar.real, scalar.text))
                continue
            let value = imported.integer_value
            if shadow < 0 and not imported.mutable and value is int64 and integer_type(imported.type_name):
                values.set(name, ConstantValue(imported.type_name, value))
        return values

    evaluation_time: EvaluationTime = EvaluationTime()

    fn comptime_expression(self, node: Node) -> string:
        let operand = node.children.get(0)
        let errors = self.errors.len()
        let outer = self.active_comptime_site
        self.active_comptime_site := node
        # The operand is evaluated at its own type. Place each refined part
        # only once, at the comptime site, after its value becomes available.
        let inferred = refinement_storage(self.expression_type(operand, ''))
        self.active_comptime_site := outer
        if inferred == '' or self.errors.len() != errors:
            return ''
        if not self.embeddable_constant(inferred, {}, 0):
            let shown = self.records.shown(inferred, source_types=true)
            self.error(node.token, 'E0407', ''.join(['a `comptime` value cannot have the type ', shown]),
                       help='Return a number, bool, byte, char or string, or a collection, tuple, record, enum or Option of them')
            return ''
        # The evaluation budget changes when a value is computed, never
        # which names and effects are legal in the operand.
        if not self.check_constant_reads(operand, node, true, {}):
            return ''
        if self.check_budget.checking:
            let cached = self.check_budget.cached.get(constant_site(node))
            if cached is ConstantValue and cached.kind == inferred:
                return self.keep_comptime(node, cached)
            if self.deferred_comptime or self.check_budget.expired():
                self.deferred_comptime := true
                return self.embedded_type(inferred)
        let evaluator = self.comptime_evaluator()
        # A surrounding annotation constrains the embedded value. Evaluate
        # the storage payload first, leaving unprovable destination predicates
        # for codegen. Explicit checks inside the operand still run here.
        let storage = self.embedded_type(inferred)
        let environment = self.comptime_environment(false)
        let result = self.isolated_expression(node, operand, evaluator, environment, storage, speculative=self.check_budget.checking)
        return match result:
            Ok(value) => self.record_comptime(node, inferred, value)
            Err(problem) if self.check_budget.checking and problem.code == 'E0409' => self.pending_comptime_value(inferred)
            Err(problem) => self.comptime_failure(node, problem)

    fn pending_comptime_value(self, inferred: string) -> string:
        self.deferred_comptime := true
        return inferred

    # Check the declared shape even for empty containers and unselected variants.
    fn embeddable_constant(self, kind: string, seen: set[string], depth: int64) -> bool:
        if depth > 128:
            return false
        # Json has a dedicated recursive representation in the native emitter.
        if kind == JSON_TYPE:
            return true
        let storage = refinement_storage(kind)
        if integer_type(storage) or floating_type(storage) or storage in ['bool', 'char', 'string', 'none']:
            return true
        if not seen.add(kind):
            return true
        let family = self.records.base(kind)
        if family in ['list', 'set', 'map', 'array', 'tuple', 'tuple...', 'Option']:
            let parts = self.records.arguments(kind)
            for part in parts:
                if not self.embeddable_constant(part, seen, depth + 1):
                    return false
                if family == 'array':
                    break
            return true
        let enumeration = self.records.enum_type(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                let layout = self.records.get(enumeration.records.get(variant, ''))
                if layout is RecordLayout:
                    let applied = self.records.variant_storage(enumeration, variant, kind)
                    if applied != '' and not self.embeddable_fields(layout, applied, seen, depth):
                        return false
            return true
        let layout = self.records.get(kind)
        return layout is RecordLayout and self.embeddable_fields(layout, kind, seen, depth)

    fn embeddable_fields(self, layout: RecordLayout, kind: string, seen: set[string], depth: int64) -> bool:
        let bindings = self.records.bindings(layout, kind)
        for field in layout.fields:
            let part = self.records.substitute(field.kind, bindings)
            if not self.embeddable_constant(part, seen, depth + 1):
                return false
        return true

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
        if self.check_budget.checking:
            evaluator.check_budget := self.check_budget
        evaluator.home_filename := self.exports.source_filename
        evaluator.home_numeric_expansions := self.numeric_expansions
        evaluator.home_safe_member_types := self.exports.safe_member_types
        return evaluator

    # A completed comptime expression carries its storage type, including
    # the type arguments of containers. Nominal field declarations stay
    # unchanged and the evaluator still proves refinements before embedding.
    fn embedded_type(self, kind: string) -> string:
        if not kind.contains('.refined.'):
            return kind
        if kind.starts_with('.refined.'):
            return refinement_storage(kind)
        let arguments = self.records.arguments(kind)
        if arguments.len() == 0:
            return kind
        let parts: list[string] = []
        for argument in arguments:
            parts.append(self.embedded_type(argument))
        return self.records.apply_type(self.records.base(kind), parts)

    fn embedded_constant(self, value: ConstantValue) -> ConstantValue:
        let storage = self.embedded_type(value.kind)
        if storage == value.kind:
            return value
        let items: list[ConstantValue] = []
        for child in value.items:
            items.append(self.embedded_constant(child))
        return ConstantValue(storage, value.number, value.real, value.text, items, value.fields, value.variant, value.frozen)

    fn record_comptime(self, node: Node, kind: string, value: ConstantValue) -> string:
        let target = self.embedded_type(kind)
        let stored = self.embedded_constant(value)
        # Numeric stdlib calls can have a narrower result at a concrete call
        # site than the tagged return type of the function body.
        if self.records.base(stored.kind) == 'Union' and stored.items.len() == 1 and stored.items.get(0).kind == target:
            return self.keep_comptime(node, stored.items.get(0))
        let converted = constant_cast(target, stored)
        return match converted:
            Ok(named) => self.keep_comptime(node, named)
            Err(problem) => self.comptime_failure(node, problem)

    fn keep_comptime(self, node: Node, value: ConstantValue) -> string:
        if self.check_constant_size(node.token, value, 0, 1048576) < 0:
            return ''
        self.comptime_values.set(constant_site(node), value)
        return value.kind

    fn comptime_failure(self, node: Node, issue: ConstantProblem) -> string:
        self.error(node.token, issue.code, issue.message, note=issue.note)
        return ''

    fn isolated_expression(self, node: Node, operand: Node, evaluator: ConstantEvaluator,
                           environment: map[string, ConstantValue], storage: string,
                           speculative: bool = false) -> Result[ConstantValue, ConstantProblem]:
        # A failed signature probe must not consume the module's build budget.
        let budget = speculative ? EvaluationTime() : self.evaluation_time
        if budget.remaining <= 0:
            return Err(ConstantProblem { code: 'E0409', message: 'the evaluations of this module take longer than 10 seconds of processor time together' })
        let stream = evaluation_stream()
        let pid = begin_evaluation(stream, budget.remaining)
        if pid == 0:
            if not speculative:
                evaluator.cpu_budget := budget
                evaluator.trace_fd := trace_descriptor(stream)
            let result = evaluator.expression(operand, environment, storage)
            let _ = evaluation_timer(0)
            # Validate before encoding so shared trees never expand past
            # the result budget in either process.
            let checked = match result:
                Ok(value) => self.worker_value(node.token, value)
                Err(problem) => Err(problem)
            send_evaluation(stream, budget.remaining, checked)
        let ticks = [budget.remaining]
        let outcome = receive_evaluation(stream, pid, ticks)
        budget.remaining := ticks.get(0)
        return outcome

    fn worker_value(self, token: Token, value: ConstantValue) -> Result[ConstantValue, ConstantProblem]:
        if self.check_constant_size(token, value, 0, 1048576) < 0:
            let issue = self.errors.get(self.errors.len() - 1)
            return Err(ConstantProblem { code: issue.code, message: issue.message, note: issue.note })
        return Ok(value)
