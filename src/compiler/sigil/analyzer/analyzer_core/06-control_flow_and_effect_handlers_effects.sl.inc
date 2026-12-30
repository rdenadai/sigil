    fn register_effect_names(self, nodes: list[Node]) -> None:
        for node in nodes:
            if node.kind == 'EffectDeclaration':
                if node.value == 'Blocking' or self.effect_catalog.get(node.value) is not None or self.records.named_type(node.value) or self.imported_name(node.value):
                    self.error(node.token, 'E0360', `Effect '{node.value}' is reserved or already declared`)
                else:
                    let identity = self.module_name == '' ? node.value : `{self.module_name}.{node.value}`
                    let definition = EffectOperations(node.value, identity)
                    self.effect_catalog.set(node.value, definition)
                    self.records.effect_names.set(node.value, identity)
                    self.exports.effect_catalog.set(definition.canonical, definition)

    fn operation_type(self, written: Node, anchor: Token) -> string:
        let before = self.errors.len()
        let kind = self.annotation(written)
        if kind == '' and self.errors.len() > before and self.errors.get(before).code == 'E0361':
            let issue = self.errors.get(before)
            self.errors.set(before, AnalysisIssue { ...issue, token: anchor, message: `Unknown type '{type_source(written)}'` })
        return kind

    fn declare_effect(self, node: Node) -> None:
        let catalog = self.effect_catalog.get(node.value)
        if catalog is not EffectOperations:
            return
        for index in 2..node.children.len():
            let operation = node.children.get(index)
            if operation.kind != 'EffectOperation' or operation.children.len() != 2:
                self.skip(operation.token)
                return
            if catalog.operations.get(operation.value) is not None:
                self.error(operation.token, 'E0360', `Duplicate effect operation '{operation.value}'`)
                return
            let header = operation.children.get(1).children
            if (header.len() != 5 or header.get(0).value != '++' or header.get(3).children.len() != 0 or
                header.get(4).value != '' or header.get(1).children.len() != 1):
                self.skip(operation.token)
                return
            let parameters = header.get(0).children
            let kinds: list[string] = []
            for parameter in parameters:
                let written = parameter.children.get(0)
                # A plain parameter names the missing type directly. A
                # composite annotation is diagnosed on the operation.
                let kind = written.children.len() == 0 ? self.annotation(written) : self.operation_type(written, operation.token)
                if kind == '':
                    return
                kinds.append(kind)
            let result = header.get(1).children.get(0)
            let returned = self.operation_type(result, operation.token)
            if returned == '':
                return
            catalog.operations.set(operation.value, Signature(operation.value, operation.token, parameters,
                                                              kinds, returned, [], self.empty_generics))

    fn covered_operation(self, effect_name: string, name: string) -> bool:
        for coverage in self.effect_coverage:
            let names = coverage.operations.get(effect_name)
            if names is not None and (names ?? {}).contains(name):
                return true
        return false

    fn require_effect(self, effect_name: string, token: Token, operation: string = '') -> bool:
        if effect_name != 'Blocking' and self.effect_coverage.len() > 0:
            self.effect_coverage.get(self.effect_coverage.len() - 1).suspension(token)
        let assertion = self.asserting_pattern
        if assertion is Token:
            self.error(assertion, 'E0375', 'An assert_matches pattern cannot perform an effect; bind the value with let first')
            return false
        let current = self.current_signature
        if current is None and self.current_class != '' and self.collecting_effects is None:
            self.skip(token)
            return false
        let catalog = self.effect_catalog.get(effect_name)
        if catalog is None:
            catalog := self.exports.effect_catalog.get(effect_name)
        let identity = catalog is EffectOperations ? catalog.canonical : effect_name
        if operation != '':
            if self.covered_operation(identity, operation):
                return true
        else:
            if catalog is EffectOperations and self.effect_coverage.len() != 0:
                let all_covered = true
                for name in catalog.operations.keys():
                    if not self.covered_operation(identity, name):
                        all_covered := false
                        break
                if all_covered:
                    return true
        let collecting = self.collecting_effects
        if collecting is set[string]:
            collecting.add(identity)
            return true
        if self.lambda_depth > 0:
            if self.lambda_effects.contains(identity):
                return true
        else if current is Signature and current.effects.contains(identity):
            return true
        if effect_name == 'Blocking':
            if self.in_async_function():
                self.error(token, 'E0374', 'Blocking call in async fn would stop every Task',
                           help='The call reads input, uses files, or computes for long. Await io.read_line(), io.read_text() or io.write_text() instead, or do it in a worker')
                return false
            if self.lambda_depth > 0:
                self.skip(token)
                return false
            if current is Signature:
                current.blocking := true
            return true
        let display = catalog is EffectOperations and effect_name == identity ? catalog.name : effect_name
        self.error(token, 'E0375', `Unhandled effect '{display}'`)
        return false

    fn get_operation(self, reference: Node, token: Token) -> Option[Signature]:
        let effect_name = reference.value
        let name = reference.children.get(0).value
        let catalog = self.effect_catalog.get(effect_name)
        if catalog is EffectOperations:
            let signature = catalog.operations.get(name)
            if signature is Signature:
                return signature
        self.error(token, 'E0362', `Unknown effect operation '{effect_name}.{name}'`)
        return None

    fn perform_effect(self, node: Node) -> string:
        if self.finally_depth != 0:
            self.error(node.token, 'E0375', 'finally cannot suspend')
            return ''
        let count = node.children.len() - 1
        let reference = node.children.get(count)
        let contract = self.get_operation(reference, node.token)
        if contract is not Signature:
            return ''
        if count != contract.parameters.len():
            self.error(node.token, 'E0306', `Effect operation '{reference.value}.{contract.name}' expects {contract.parameters.len()} arguments`)
            return ''
        for index in 0..count:
            let argument = node.children.get(index)
            let wanted = contract.parameter_types.get(index)
            let actual = self.expression_type(argument, wanted)
            if actual == '':
                return ''
            if not self.can_store(wanted, actual, argument):
                self.error(argument.token, 'E0307', `Effect operation '{reference.value}.{contract.name}' argument type mismatch`)
                return ''
        if not self.require_effect(reference.value, node.token, contract.name):
            return ''
        let definition = self.effect_catalog.get(reference.value)
        let identity = definition is EffectOperations ? definition.canonical : reference.value
        self.annotate(node, contract.return_type, '@effect-operation', identity)
        return contract.return_type

    fn in_handler_clause(self) -> bool:
        return (self.handler_computation_result != '' and self.handler_scope == self.scope and
                self.handler_lambda_depth == self.lambda_depth)

    fn handler_action_type(self, node: Node) -> string:
        let resumes = node.kind == 'ResumeExpression'
        let verb = resumes ? 'resume' : 'abort'
        if self.finally_depth != 0:
            self.error(node.token, 'E0375', `{verb} is not allowed inside finally`)
            return ''
        if not self.in_handler_clause():
            self.error(node.token, 'E0375', `{verb} requires a handler clause`)
            return ''
        if resumes and self.effect_subject_depth > self.handler_subject_depth:
            self.error(node.token, 'E0430', '\'resume\' is not allowed in the computation of a `handle`',
                       help='Bind the value of the `resume` with a `let` before this statement')
            return ''
        let wanted = self.gadt_kind(resumes ? self.handler_operation_result : self.handler_computation_result)
        let value = node.children.get(0)
        let actual = self.expression_type(value, wanted)
        if actual == '':
            return ''
        if not self.can_store(wanted, actual, value):
            let reason = resumes ? 'resume value does not match operation return type' : 'abort value does not match handle result type'
            self.error(node.token, 'E0375', reason)
            return ''
        return self.gadt_kind(self.handler_computation_result)

    fn check_handler_return(self, node: Node) -> None:
        if self.finally_depth != 0:
            self.error(node.token, 'E0370', 'return is not allowed inside finally')
            return
        let resumes = node.value == '@handler.resume'
        let wanted = self.gadt_kind(resumes ? self.handler_operation_result : self.handler_computation_result)
        let value = node.children.len() == 0 ? node : node.children.get(0)
        let actual = node.children.len() == 0 ? 'none' : self.expression_type(value, wanted)
        if actual != '' and not self.can_store(wanted, actual, value):
            let reason = resumes ? 'resume value does not match operation return type' : 'abort value does not match handle result type'
            self.error(node.token, 'E0375', reason)

    fn handle_effect(self, node: Node, expected: string) -> string:
        if self.lambda_depth == 0 and self.generator_type() != '':
            let generated = first_yield(node.children)
            if generated is Node:
                let label = generated.kind == 'YieldFromStatement' ? 'yield from' : 'yield'
                self.error(generated.token, 'E0328', `{label} is not allowed inside a handle in a generator`,
                           help='Move the yield out of the handled computation and its clauses')
                return ''
        let coverage = HandlerCoverage()
        let clauses: list[Signature] = []
        let subject = node.children.get(0)
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            let count = clause.children.len()
            let references = clause.children.get(count - 2)
            let bindings = clause.children.get(count - 1)
            let contract = self.get_operation(references, clause.token)
            if contract is not Signature:
                return ''
            let definition = self.effect_catalog.get(references.value)
            let identity = definition is EffectOperations ? definition.canonical : references.value
            if not coverage.add(identity, contract.name):
                self.error(clause.token, 'E0360', `Duplicate handler for '{references.value}.{contract.name}'`)
                return ''
            if bindings.children.len() != contract.parameters.len():
                self.error(clause.token, 'E0375', `Handler for '{references.value}.{contract.name}' has incorrect binding count`)
                return ''
            clauses.append(contract)
        let call = subject
        loop call.kind == 'ClassMemberAccess' and call.children.len() > 0:
            call := call.children.get(0)
        if call.kind == 'CallExpression':
            coverage.direct_call := call.token
        self.effect_coverage.append(coverage)
        self.effect_subject_depth += 1
        let result = self.expression_type(subject, expected)
        self.effect_subject_depth -= 1
        let _ = self.effect_coverage.pop()
        if coverage.propagation is not None:
            self.propagating_computations.append(coverage)
        if result == '':
            return ''
        if node.value == 'property-generator' and result != expected:
            # A generator literal is placed as a typed binding before it is
            # returned. Keep computed generators strict, especially for unions.
            let explicit_literal = (subject.kind in ['IntegerLiteral', 'FloatLiteral', 'CharLiteral', 'ByteLiteral',
                                                     'StringLiteral', 'BooleanLiteral', 'NoneLiteral', 'ListLiteral',
                                                     'ArrayLiteral', 'SetLiteral', 'MapLiteral', 'TupleLiteral'] or
                                    subject.kind == 'UnaryExpression' and signed_integer_literal(subject) is not None)
            let target = (self.records.base(expected) == 'Option' and result != 'none' ?
                          self.records.arguments(expected).get(0) : expected)
            let wraps = self.records.base(expected) in ['Option', 'Union']
            if (wraps and not explicit_literal) or not self.can_store(target, result, subject):
                let wanted = self.records.shown(expected, source_types=true)
                let tick = '`'
                let hint = wraps ? `Call a function that returns {wanted}: give its value a name with {tick}let value: {wanted} = ...{tick}, then return that` : ''
                self.error(subject.token, 'E0300', `The generator gives {self.records.shown(result, source_types=true)}, not {wanted}`, help=hint)
                return ''
            result := expected
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            let count = clause.children.len()
            let bindings = clause.children.get(count - 1)
            let contract = clauses.get(index - 1)
            let lowered = single_shot_clause(clause)
            let body: list[Node] = []
            if lowered is list[Node]:
                body := lowered
            else:
                for statement in 0..(count - 2):
                    body.append(clause.children.get(statement))
            let missing_result = bindings.value != 'short' and block_falls_through(body)
            self.enter_scope()
            for part in 0..bindings.children.len():
                let parameter = bindings.children.get(part)
                let kind = contract.parameter_types.get(part)
                let location = self.bindings.len()
                self.local_names.set(parameter.value, location)
                self.bindings.append(Binding { name: parameter.value, type_name: kind, scope: `{self.scope}.handler`,
                                              token: parameter.token, mutable: false })
            let enclosing_loop = self.loop_depth
            let outer_operation = self.handler_operation_result
            let outer_computation = self.handler_computation_result
            let outer_scope = self.handler_scope
            let outer_lambda = self.handler_lambda_depth
            let outer_subject = self.handler_subject_depth
            self.loop_depth := 0
            self.handler_operation_result := contract.return_type
            self.handler_computation_result := result
            self.handler_scope := self.scope
            self.handler_lambda_depth := self.lambda_depth
            self.handler_subject_depth := self.effect_subject_depth
            let aborted = false
            for statement in body:
                if aborted:
                    self.error(statement.token, 'E0375', 'abort is terminal within a handler clause')
                    break
                let _ = self.statement(statement)
                aborted := statement.kind == 'AbortExpression'
            self.handler_operation_result := outer_operation
            self.handler_computation_result := outer_computation
            self.handler_scope := outer_scope
            self.handler_lambda_depth := outer_lambda
            self.handler_subject_depth := outer_subject
            self.loop_depth := enclosing_loop
            self.leave_scope()
            if missing_result:
                self.error(clause.token, 'E0375', 'Handler clause must return a handle result or abort')
                return ''
            self.annotate(clause, result, '@effect-clause', clause.children.get(count - 2).value)
        return result

    fn declared_effects(self, effects: Node, protocol_requirement: bool = false) -> Option[list[string]]:
        let required: list[string] = []
        for name in effects.children:
            if name.value == 'Blocking':
                # Protocols track blocking separately when comparing
                # implementations. Ordinary callables retain the promise
                # even when their current body does no blocking work.
                if not protocol_requirement and not required.contains('Blocking'):
                    required.append('Blocking')
                continue
            let definition = self.effect_catalog.get(name.value)
            if definition is not EffectOperations:
                self.error(effects.token, 'E0361', `Unknown effect '{name.value}'`)
                if self.signature_phase or protocol_requirement or self.scope == '':
                    # The other declarations and the bodies are still checked.
                    self.invalid_overrides += 1
                return None
            required.append(definition.canonical)
        return required

    fn require_call_effects(self, required: list[string], token: Token) -> bool:
        for name in required:
            if self.finally_depth != 0 and name != 'Blocking':
                self.error(token, 'E0375', 'finally cannot suspend')
                return false
            if not self.require_effect(name, token):
                return false
        return true

    rejected_parameters: list[AnalysisIssue] = []

    fn register(self, node: Node) -> None:
        let name = node.value
        if self.records.named_type(name):
            self.error(node.token, 'E0360', `Function '{name}' already declared`)
            return
        if self.records.contains(name) or self.records.class_types.get(name) is not None:
            self.skip(node.token)
            return
        if self.functions.get(name, -1) >= 0 or self.imported_name(name):
            self.error(node.token, 'E0360', `Function '{name}' already declared`)
            return
        let body = node.children
        let parameters: list[Node] = []
        let parameter_types: list[string] = []
        let result = 'none'
        let asynchronous = false
        let pure = false
        let required_effects: list[string] = []
        let proof_only = false
        let generics = self.empty_generics
        if body.len() != 0 and body.get(0).kind == 'Parameters':
            let params = body.get(0)
            let returns = body.get(1)
            let effects = body.get(4)
            asynchronous := params.value.starts_with('async+')
            proof_only := params.value == '+pure+lemma'
            pure := proof_only or params.value in ['+pure+', 'async+pure+'] or effects.value == 'explicit' and effects.children.len() == 0
            if asynchronous and body.get(4).children.len() != 0:
                # The reference checks this after all signatures, and stops before it on an error there.
                if self.errors.len() == 0:
                    self.error(node.token, 'E0374', 'async functions cannot declare effects',
                           help='Handle the effects inside the async function body')
                return
            if params.value not in ['++', '+pure+', '+pure+lemma', 'async++', 'async+pure+'] or pure and effects.children.len() != 0:
                self.skip(node.token)
                return
            let declared = self.declared_effects(effects)
            if declared is not list[string]:
                return
            required_effects := declared
            if node.kind == 'MainDeclaration' and required_effects.len() != 0 and required_effects != ['Blocking']:
                self.error(node.token, 'E0375', 'User effects cannot escape the program entry point')
                return
            let header = body.get(3)
            if header.children.len() > 0:
                generics := self.generic_names(header, node.token)
                self.function_row_bounds(header, params, returns, generics)
                self.set_generic_bounds(header, node.token, generics, routine=true)
            if returns.children.len() > 0:
                let before = self.errors.len()
                let written = self.rewrite_signature_row(returns.children.get(0), generics)
                result := self.annotation(written, generics)
                if result == '':
                    # A missing result type prevents registration, but names in
                    # its parameters remain independent errors in the body pass.
                    for parameter in params.children:
                        let resolved = self.records.annotation(parameter.children.get(0), generics.names, generics.aliases, '')
                        let failure: Option[AnalysisIssue] = match resolved:
                            Err(issue) => issue
                            _ => None
                        if failure is AnalysisIssue and failure.code == 'E0361':
                            # These two end the signature at the parameter, so the result is not read.
                            if (self.errors.len() > before and (failure.message.starts_with('Unknown effect ') or
                                                                failure.message.starts_with('Unknown generic type '))):
                                let _ = self.errors.pop()
                                let _ = self.annotation_issue(failure)
                                return
                            self.rejected_parameters.append(failure)
                    return
            for param in params.children:
                let written = self.rewrite_signature_row(param.children.get(0), generics)
                let kind = self.annotation(written, generics)
                if kind == '':
                    return
                parameters.append(param)
                parameter_types.append(kind)
            body := body.get(2).children
        let entry = node.kind == 'MainDeclaration'
        let entry_result = entry and self.main_result(result, asynchronous)
        if entry and not entry_result and result not in ['none', 'int32']:
            let message = asynchronous ?
                'async main must return None, int32, Result[None, PipelineError], Result[None, IoError], Result[None, NetError], Result[None, ProcessError], Result[None, SharedError], Result[None, WorkerError], Result[None, MatrixError], Result[None, RandomError], or Result[None, Error]' :
                'main must return None, int32, Result[None, PipelineError], Result[None, IoError], Result[None, SharedError], Result[None, WorkerError], Result[None, MatrixError], Result[None, RandomError], or Result[None, Error]'
            self.error(node.token, 'E0369', message)
            return
        self.functions.set(name, self.signatures.len())
        let generator_element = self.generator_result(node, body, result, asynchronous, required_effects, entry and not entry_result)
        if generator_element is not string:
            return
        let output = asynchronous and node.kind != 'MainDeclaration' ? self.records.apply_type('Task', [result]) : result
        let signature = Signature(name, node.token, parameters, parameter_types, output, body, generics)
        signature.asynchronous := asynchronous
        signature.generator_element := generator_element
        signature.pure := pure
        signature.proof_only := proof_only
        signature.effects := required_effects
        signature.blocking := required_effects.contains('Blocking')
        signature.finish_parameter := self.finish_parameters.get(name, '')
        signature.module_name := self.module_name
        # The decorator initializer stores a callable and does not execute
        # its body. Only the dispatch wrapper inherits inferred blocking.
        if body.len() == 1 and body.get(0).kind == 'ReturnStatement' and body.get(0).value.starts_with('.decorator.'):
            let dispatch = body.get(0)
            let original = self.functions.get(dispatch.value, -1)
            if original >= 0 and original < self.signatures.len():
                self.blocking_calls.append(BlockingEdge(signature, self.signatures.get(original), dispatch.token, true))
                self.tracked_references.add(`{dispatch.token.line}.{dispatch.token.column}`)
        self.signatures.append(signature)
        self.annotate(node, output)

    fn generator_result(self, node: Node, body: list[Node], result: string, asynchronous: bool,
                        required_effects: list[string], main_result: bool) -> Option[string]:
        let generated = first_yield(body)
        let generator_element = ''
        if generated is Node:
            if asynchronous:
                self.error(generated.token, 'E0326', 'yield is not allowed in an async function')
                return None
            if self.records.base(result) != 'Iterator':
                let declared = main_result ? 'int32' : self.records.shown(result)
                self.error(generated.token, 'E0326', `A function containing yield must return Iterator[T], not {declared}`,
                           help='Declare the return type as Iterator[T]')
                return None
            generator_element := self.records.arguments(result).get(0)
            if generator_element == 'none':
                self.error(node.token, 'E0326', 'A generator cannot produce None values')
                return None
            if required_effects.len() > 0:
                self.error(node.token, 'E0328', 'A generator cannot declare effects',
                           note='Pulling a value from an Iterator cannot perform an effect')
                return None
        return generator_element

    fn already_spawned(self, node: Node) -> bool:
        if node.kind in ['TernaryExpression', 'MatchExpression']:
            for index in 1..node.children.len():
                let arm = node.children.get(index)
                let branch = node.kind == 'MatchExpression' ? arm.children.get(arm.children.len() - 1) : arm
                if not self.already_spawned(branch):
                    return false
            return true
        let target = node.kind == 'PipeExpression' ? node.children.get(1) : node
        return target.kind in ['CallExpression', 'Identifier'] and target.value == 'spawn' and self.lookup('spawn') < 0 and self.functions.get('spawn') is None

    fn check_discarded_value(self, node: Node, result: string, match_arm: bool = false) -> None:
        let read = self.method_value_reads.get(purity_site(node))
        if read is string:
            let name = node.kind == 'ClassMemberAccess' ? `{node.value}.{read}` : read
            let call = self.records.arguments(result).len() == 1 ? `{name}()` : `{name}(...)`
            let member = node.children.get(node.kind == 'ClassMemberAccess' ? 0 : node.children.len() - 1)
            self.error(member.token, 'E0371', `The method '{read}' is not called`, help=''.join(['Did you mean `', call, '`?']))
            return
        let task = self.records.base(result) == 'Task'
        let spawned = task and self.already_spawned(node)
        let source = node.kind in ['CallExpression', 'IndexedCall', 'ClassMemberAccess', 'ReceiverMember', 'AwaitExpression',
                                   'PipeExpression', 'MatchExpression', 'HandleExpression', 'CoalesceExpression', 'TernaryExpression']
        if task and not spawned and source:
            self.error(node.token, 'E0309', 'Task is discarded without running',
                note='Calling an async function creates a cold Task; its body runs only when awaited or spawned',
                help='await it, spawn it, or discard it explicitly with \'let _ = ...\'')
        let returned = task and spawned ? self.records.arguments(result).get(0) : result
        if self.records.base(returned) == 'Result' and (source or node.kind in ['PerformExpression', 'TryExpression']):
            let place = match_arm ? '`let _ = match ...`' : '`let _ = ...`'
            self.error(node.token, 'E0437', 'A failure would go unseen: this Result is discarded',
                help=''.join(['Pass the error on with `try`, look at it with `match`, or discard it on purpose with ', place]))

    fn main_result(self, result: string, asynchronous: bool) -> bool:
        if self.records.base(result) != 'Result':
            return false
        let types = self.records.arguments(result)
        if types.get(0) != 'none':
            return false
        let failure = types.get(1)
        if failure in [PIPELINE_ERROR_KIND, 'sigil_module_3_std_8_language_4_core___Error',
            'sigil_module_3_std_5_files_2_io___IoError', 'sigil_module_3_std_6_system_6_shared___SharedError',
            'sigil_module_3_std_10_concurrent_6_worker___WorkerError', 'sigil_module_3_std_7_numbers_6_matrix___MatrixError',
            'sigil_module_3_std_7_numbers_6_random___RandomError']:
            return true
        return asynchronous and failure in ['sigil_module_3_std_7_network_3_net___NetError',
            'sigil_module_3_std_6_system_7_process___ProcessError']
