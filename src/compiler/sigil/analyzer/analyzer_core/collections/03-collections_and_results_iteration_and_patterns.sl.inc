    fn yield_statement(self, node: Node) -> None:
        let wanted = self.generator_type()
        let delegates = node.kind == 'YieldFromStatement'
        let label = delegates ? 'yield from' : 'yield'
        if self.lambda_depth != 0:
            self.error(node.token, 'E0326', `{label} is not allowed in a lambda`)
            return
        if wanted == '':
            if self.current_class != '':
                self.skip(node.token)
                return
            let message = self.in_async_function() ? 'yield is not allowed in an async function' : `{label} is only allowed in a function body`
            self.error(node.token, 'E0326', message)
            return
        if self.finally_depth != 0:
            self.error(node.token, 'E0326', `{label} is not allowed inside finally`)
            return
        let operand = node.children.get(0)
        let actual = self.expression_type(operand, delegates ? '' : wanted)
        if actual == '':
            return
        let kind = delegates ? self.iterator_element(actual) : actual
        if kind == '':
            self.error(operand.token, 'E0300', `yield from requires an Iterator or a source accepted by iter(), not {self.records.shown(actual)}`)
            return
        if delegates and not self.check_iteration_element(kind, node.token):
            return
        if delegates ? kind != wanted : not self.can_store(wanted, kind, operand):
            let help = delegates ? `Delegate to a source of {wanted} values` : `Yield a value of type {wanted}`
            self.error(operand.token, 'E0300', `Cannot yield {self.records.shown(kind)} from a generator of Iterator[{wanted}]`, help=help)
            return
        if delegates:
            self.annotate(node, 'none', '@yield-source', kind)
        else:
            self.annotate(node, 'none')

    fn iterator_callback(self, node: Node) -> string:
        let name = node.value
        let reducing = name == 'reduce'
        let terminal = reducing or name == 'each'
        let count: int64 = reducing ? 3 : 2
        let arguments: list[Node] = []
        let anchors: list[Token] = []
        let spread = false
        for argument in node.children:
            if argument.kind == 'SpreadExpression':
                if not self.expand_spread(argument, arguments):
                    return ''
                spread := true
                loop anchors.len() < arguments.len():
                    anchors.append(argument.token)
            else if argument.kind in ['NamedArgument', 'TypeArguments']:
                self.skip(argument.token)
                return ''
            else:
                arguments.append(argument)
                anchors.append(argument.token)
        if arguments.len() != count:
            self.error(node.token, 'E0306', `{name} expects {count} argument(s), got {arguments.len()}`,
                       help=`Provide {count} arguments`)
            return ''
        let argument = arguments.get(0)
        let source = self.expression_type(argument)
        if source == '':
            for index in 1..arguments.len():
                let other = arguments.get(index)
                if other.kind == 'Identifier' and self.unresolved_name(other.value) and not self.functions.contains(other.value):
                    let _ = self.expression_type(other)
            return ''
        let detail = terminal ? '' : ' as its first argument'
        let layout = self.classes.get(self.records.base(source))
        if layout is ClassLayout:
            source := self.class_iterator(argument, source, layout, 'iter', `{name} expects an iterable source{detail}`, 'E0307')
            if source == '':
                return ''
        let element = self.iterator_element(source)
        if element == '':
            self.error(node.token, 'E0307', `{name} expects an iterable source{detail}`)
            return ''
        if not self.check_iteration_element(element, node.token):
            return ''
        let seed = reducing ? self.expression_type(arguments.get(1)) : 'none'
        if seed == '':
            return ''
        let callback = arguments.get(count - 1)
        let anchor = anchors.get(count - 1)
        if callback.kind == 'LambdaExpression' and callback.children.get(0).children.len() != count - 1:
            self.error(anchor, 'E0307', `{name} expects a {reducing ? 'binary' : 'unary'} callback`)
            return ''
        let family = 'Callable'
        if callback.kind == 'Identifier' and self.lookup(callback.value) < 0:
            let index = self.functions.get(callback.value, -1)
            let target = index < 0 ? self.imported_functions.get(callback.value) : self.signatures.get(index)
            if target is Signature:
                if terminal:
                    # Eager consumers execute in the caller. Carry a
                    # blocking callback's declared effects through type
                    # inference instead of checking it as a pure value.
                    family := callable_effect_family('Callable', target.effects)
                    self.track_blocking_call(node, target)
                else if target.effects.len() > 0 or target.blocking:
                    self.error(anchor, 'E0375', `{name} callback must be effect-set pure`)
                    return ''
        let parts = reducing ? [seed, element, seed] : [element, name == 'filter' ? 'bool' : (terminal ? 'none' : '')]
        let contextual = self.records.apply_type(family, parts)
        let kind = self.expression_type(callback, contextual)
        if kind == '':
            return ''
        let types = self.records.arguments(kind)
        if not self.records.is_callable_kind(kind) or types.len() != count:
            self.error(anchor, 'E0307', `{name} expects a {reducing ? 'binary' : 'unary'} callback`)
            return ''
        let required = callable_effects(kind)
        if terminal:
            for requirement in required:
                if requirement == 'Blocking':
                    if self.in_async_function():
                        self.error(node.token, 'E0374', 'Blocking call in async fn would stop every Task')
                        return ''
                else:
                    if self.finally_depth != 0:
                        self.error(node.token, 'E0375', 'finally cannot suspend')
                        return ''
                    if not self.require_effect(requirement, node.token):
                        return ''
            if reducing and (types.get(0) != seed or types.get(1) != element):
                self.error(anchor, 'E0307', 'reduce callback parameters do not match seed and element types')
                return ''
            if reducing and types.get(2) != seed:
                self.error(anchor, 'E0307', 'reduce callback must return the accumulator type')
                return ''
            if not reducing and (types.get(0) != element or types.get(1) != 'none'):
                self.error(anchor, 'E0307', 'each callback must be T -> None')
                return ''
            let result = self.records.apply_type('Result', [seed, PIPELINE_ERROR_KIND])
            if spread:
                self.annotate(node, result, '@builtin-spread')
            return result
        if required.len() != 0:
            self.error(anchor, 'E0375', `{name} callback must be effect-set pure`)
            return ''
        if types.get(0) != element:
            self.error(anchor, 'E0307', `{name} callback parameter does not match element type`)
            return ''
        let result = types.get(1)
        if name == 'transform' and result == 'none':
            self.error(anchor, 'E0307', 'transform callback must return a value')
            return ''
        if name == 'filter' and result != 'bool':
            self.error(anchor, 'E0307', 'filter callback must return bool')
            return ''
        if not self.check_iteration_element(result, callback.token):
            return ''
        let output = self.records.apply_type('Iterator', [name == 'filter' ? element : result])
        if spread:
            self.annotate(node, output, '@builtin-spread')
        return output

    fn iterator_call(self, call: Node) -> string:
        let arguments: list[Node] = []
        let kinds: list[string] = []
        let invalid: list[Token] = []
        let anchors: list[Token] = []
        if not self.iterator_operands(call, arguments, kinds, invalid, anchors):
            return ''
        let node = Node(call.kind, call.value, call.token, arguments)
        let builtin = node.value
        let expected: int64 = builtin in ['take', 'skip'] ? 2 : 1
        if node.children.len() != expected:
            if (builtin in ['iter', 'to_list', 'next'] and call.children.len() == 1 and call.children.get(0).kind == 'SpreadExpression'):
                self.error(call.children.get(0).token, 'E0300', `{builtin} spread requires a one-element tuple`)
                return ''
            self.error(node.token, 'E0306', `{builtin} expects {expected} argument(s), got {node.children.len()}`,
                       help=`Provide {expected} arguments`)
            return ''
        let source = kinds.get(0)
        if source == '':
            return ''
        let layout = self.classes.get(self.records.base(source))
        if builtin != 'next' and layout is ClassLayout:
            let message = builtin == 'iter' ? 'iter requires a variadic tuple, list, set, array, range, or string' :
                          `{builtin} expects an iterable source`
            source := self.class_iterator(arguments.get(0), source, layout, 'iter', message, 'E0307')
            if source == '':
                return ''
        let element = self.iterator_element(source)
        if builtin != 'next' and element == '':
            element := self.records.iteration_bound_element(source, CORE_ITERABLE, self.active_generics)
        if builtin == 'next':
            if self.records.base(source) != 'Iterator':
                self.error(node.token, 'E0307', 'next expects Iterator')
                return ''
        else if element == '':
            if builtin == 'iter':
                self.error(node.token, 'E0307', 'iter requires a variadic tuple, list, set, array, range, or string',
                           help=self.records.base(source) == 'Matrix' ?
                               'Use `m.to_flat_list()` for the elements of a matrix, or `m.to_rows()` for one list per row' : '')
            else:
                self.error(node.token, 'E0307', `{builtin} expects an iterable source, got {self.records.shown(kinds.get(0), source_types=true)}`,
                           help=self.records.base(source) == 'Matrix' ?
                               'Use `m.to_flat_list()` for the elements of a matrix, or `m.to_rows()` for one list per row' : '')
            return ''
        if self.records.base(source) != 'Iterator' and not self.check_iteration_element(element, node.token):
            return ''
        if builtin == 'next' or builtin == 'to_list':
            let contents = self.records.apply_type(builtin == 'next' ? 'Option' : 'list', [element])
            return self.records.apply_type('Result', [contents, PIPELINE_ERROR_KIND])
        if expected == 2:
            let kind = kinds.get(1)
            if kind not in ['int8', 'int32', 'int64']:
                self.error(anchors.get(1), 'E0307', `{builtin} expects an integer count`)
                return ''
            if invalid.len() > 0:
                self.error(invalid.get(0), 'E0380', `{builtin} count cannot be negative`)
                return ''
        return self.records.apply_type('Iterator', [element])

    fn reversed_call(self, node: Node) -> string:
        if node.children.len() != 1 or node.children.get(0).kind == 'NamedArgument':
            self.error(node.token, 'E0306', 'reversed expects exactly one value')
            return ''
        let source = node.children.get(0)
        if source.kind == 'SpreadExpression':
            self.error(node.token, 'E0381', 'reversed cannot spread its argument')
            return ''
        if source.kind == 'TypeArguments':
            self.skip(node.token)
            return ''
        let kind = self.expression_type(source)
        if kind == '':
            return ''
        let family = self.records.base(kind)
        if refinement_storage(kind) == 'string' or family in ['list', 'array', 'range', 'tuple...']:
            let element = self.iterator_element(kind)
            return self.check_iteration_element(element, node.token) ? self.records.apply_type('Iterator', [element]) : ''
        let layout = self.classes.get(family)
        if layout is ClassLayout:
            if self.unordered_collection(node, kind, layout):
                return ''
            return self.class_iterator(node, kind, layout, 'reversed', `reversed does not support {self.records.shown(kind, source_types=true)}`, 'E0307')
        if kind.starts_with('$') or self.records.protocol_layout(kind) is RecordLayout:
            let bound = self.records.iteration_bound_element(kind, CORE_REVERSIBLE, self.active_generics)
            if bound != '':
                return self.check_iteration_element(bound, node.token) ? self.records.apply_type('Iterator', [bound]) : ''
            let name = self.records.shown(kind)
            self.error(node.token, 'E0307', `reversed does not support {name}`,
                       help=`Give '{name}' a bound such as [{name}: Reversible[int32]]`)
            return ''
        let help = family == 'Matrix' ? 'Use `to_flat_list()` for its elements, or `to_rows()` for its rows' :
                   'Use a list, an array, a tuple[T, ...], a string, or a range'
        self.error(node.token, 'E0307', `reversed does not support {self.records.shown(kind)}`, help=help)
        return ''

    # Two std collections have no order to read backwards: say what to do instead.
    fn unordered_collection(self, node: Node, kind: string, layout: ClassLayout) -> bool:
        let reason = ''
        let help = ''
        if layout.module_name == 'std.data.collections.queues' and layout.node.value == 'PriorityQueue':
            reason := 'it gives the smallest item first and keeps no order that can be reversed'
            help := 'For the largest first, build a queue with descending=true, for example PriorityQueue[T](queue.to_list(), descending=true), and take the items with pop()'
        else if layout.module_name == 'std.data.collections.cache' and layout.node.value == 'LruCache':
            reason := 'its order of use has no reverse view'
            help := 'Collect the entries in a list and reverse that: reversed(try to_list(cache.iter()))'
        else:
            return false
        self.error(node.token, 'E0307', `reversed does not support {self.records.shown(kind, source_types=true)}: {reason}`,
                   help=help)
        return true

    fn in_async_function(self) -> bool:
        let signature = self.current_signature
        return signature is Signature and signature.asynchronous and self.lambda_depth == 0 and not self.checking_default

    fn task_builtin(self, node: Node) -> string:
        let name = node.value
        if node.children.len() != 1 or node.children.get(0).kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']:
            self.error(node.token, 'E0306', `{name} expects one positional Task argument`)
            return ''
        if name == 'spawn' and not self.in_async_function():
            self.error(node.token, 'E0374', 'spawn is only valid inside async fn',
                       help='Spawn from an async function, or await the Task there')
            return ''
        let kind = self.expression_type(node.children.get(0))
        if kind == '':
            return ''
        if self.records.base(kind) != 'Task':
            self.error(node.token, 'E0307', `{name} expects a Task, got {self.records.shown(kind)}`)
            return ''
        let result = name == 'spawn' ? kind : 'none'
        self.annotate(node, result, '@task-builtin', name)
        return result

    fn await_task(self, node: Node) -> string:
        if not self.in_async_function():
            self.error(node.token, 'E0374', 'await is only valid inside async fn')
            return ''
        if self.finally_depth != 0:
            self.error(node.token, 'E0374', 'await is not allowed inside finally')
            return ''
        if self.effect_subject_depth > 0 or self.in_handler_clause():
            self.error(node.token, 'E0374', 'await is not allowed inside a handle expression',
                       note='A Task cannot suspend while an effect handler is active',
                       help='await before the handle, and pass the result in')
            return ''
        let task = self.expression_type(node.children.get(0))
        if task == '':
            return ''
        if self.records.base(task) != 'Task':
            self.error(node.token, 'E0300', `await expects a Task, got {self.records.shown(task)}`)
            return ''
        return self.records.arguments(task).get(0)

    fn try_expression(self, node: Node, expected: string) -> string:
        if self.effect_coverage.len() > 0:
            let coverage = self.effect_coverage.get(self.effect_coverage.len() - 1)
            if coverage.propagation is None:
                coverage.propagation := node.token
        if self.finally_depth != 0 and not self.finally_caught:
            self.error(node.token, 'E0300', 'try in finally requires an exhaustive catch')
            return ''
        let result = self.try_return_kind()
        let returns_result = self.records.base(result) == 'Result'
        let hint = expected
        if returns_result and expected != '' and self.records.base(expected) != 'Result':
            hint := self.records.apply_type('Result', [expected, self.records.arguments(result).get(1)])
        let operand = node.children.get(0)
        let before = self.errors.len()
        let source = self.expression_type(operand, hint)
        # Only a ternary goes on to report the try: other operands stop at their own error.
        if source == '' and (self.errors.len() == before or operand.kind != 'TernaryExpression'):
            return ''
        if self.records.base(source) != 'Result':
            self.error(node.token, 'E0300', 'try expression requires Result value')
            return ''
        if not returns_result:
            self.error(node.token, 'E0300', 'try expression requires enclosing function to return Result')
            return ''
        if self.try_scope_depth > 0:
            # Capture after the operand, before stores that depend on success.
            self.failed_integer_paths.append(self.copy_integers())
        let given = self.records.arguments(source)
        if given.get(1) == 'Unknown' and operand.kind == 'CallExpression' and operand.value == 'Ok':
            # The surrounding function supplies the error type even when
            # an arithmetic expression provides no success context.
            let completed = self.records.apply_type('Result', [given.get(0), self.records.arguments(result).get(1)])
            if not self.close_result_choice(operand, source, completed):
                return ''
        if given.get(1) in ['Unknown', self.records.arguments(result).get(1)]:
            return given.get(0)
        let required = self.records.arguments(result).get(1)
        if required == 'sigil_module_3_std_8_language_4_core___Error':
            let reason = given.get(1) == PIPELINE_ERROR_KIND ? '' : self.records.value_conformance(given.get(1), required, self.active_generics)
            if reason != '':
                self.error(node.token, 'E0305', reason)
                return ''
        else if not self.records.accepts(required, given.get(1)):
            self.error(node.token, 'E0300', 'try expression error type is incompatible with enclosing Result')
            return ''
        return given.get(0)

    fn safe_member_expression(self, node: Node, expected: string) -> string:
        let receiver = self.option_storage_type(node.children.get(0))
        if receiver == '':
            return ''
        if self.records.base(receiver) != 'Option':
            self.error(node.token, 'E0300', 'Receiver of ?. must be Option')
            return ''
        let selector = node.children.get(1)
        let inner = self.records.arguments(receiver).get(0)
        self.conditional_value_depth += 1
        let before = self.copy_integers()
        let fields = self.branch_fields()
        let value = self.projected_member(node, inner, selector, expected)
        self.restore_fields(fields)
        self.known_integers := self.common_integers([before, self.known_integers], self.bindings.len())
        self.conditional_value_depth -= 1
        if value == '':
            return ''
        let result = self.records.base(value) == 'Option' ? value : self.records.apply_type('Option', [value])
        self.exports.safe_member_types.set(constant_site(node), result)
        self.annotate(node, result, '@safe-member')
        return result

    fn open_result_issue(self, node: Node, kind: string) -> Option[AnalysisIssue]:
        if self.records.base(kind) != 'Result' or not self.records.arguments(kind).contains('Unknown'):
            return None
        if node.kind != 'CallExpression' or (node.value != 'Ok' and node.value != 'Err'):
            return None
        let missing = node.value == 'Ok' ? 'error' : 'success'
        let tick = '`'
        return AnalysisIssue { token: node.token, code: 'E0373', message: `Cannot infer the {missing} type of '{node.value}'`,
            help: `Give the value a Result type, such as {tick}let value: Result[int32, string] = {node.value}(...){tick}` }

    fn result_constructor(self, node: Node, expected: string) -> string:
        let arguments: list[Node] = []
        for argument in node.children:
            if argument.kind == 'NamedArgument':
                self.error(argument.token, 'E0306', `'{node.value}' takes no named arguments`)
                return ''
            if argument.kind == 'SpreadExpression':
                if not self.expand_spread(argument, arguments, node.children.len() == 1 ? node.value : ''):
                    return ''
            else if argument.kind != 'TypeArguments':
                arguments.append(argument)
        if arguments.len() != 1:
            self.error(node.token, 'E0306', `{node.value} expects one argument`)
            return ''
        let ok = node.value == 'Ok'
        # The surrounding conversion wraps the constructed result in Option.
        # Both variants still need the full result type to infer the other arm.
        let result = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : expected
        let typed = self.records.base(result) == 'Result'
        let kinds = typed ? self.records.arguments(result) : []
        let value = arguments.get(0)
        let required = typed ? kinds.get(ok ? 0 : 1) : ''
        let infer_payload = typed and self.lambda_open_result(required)
        if not typed:
            self.open_depth += 1
        let actual = self.expression_type(value, infer_payload ? '' : required)
        if not typed:
            self.open_depth -= 1
        if actual == '':
            return ''
        if infer_payload:
            return self.records.apply_type('Result', ok ? [actual, kinds.get(1)] : [kinds.get(0), actual])
        if not typed:
            let kind = self.records.apply_type('Result', ok ? [actual, 'Unknown'] : ['Unknown', actual])
            let issue = self.open_result_issue(node, kind)
            if issue is AnalysisIssue:
                self.open_results.append(issue)
            return kind
        return self.check_result_payload(node.value, value, actual, required) ? result : ''

    fn contextual_match(self, node: Node) -> bool:
        # Defer a wrapped match until earlier arguments fix the generic
        # parameter. The wrapper supplies the payload context to its arms.
        let expression = node
        loop expression.kind in ['Parenthesized', 'TryExpression', 'HandleExpression']:
            expression := expression.children.get(0)
        if expression.kind == 'TernaryExpression':
            return self.contextual_match(expression.children.get(1)) or self.contextual_match(expression.children.get(2))
        if expression.kind == 'CoalesceExpression':
            return self.contextual_match(expression.children.get(1))
        return expression.kind == 'MatchExpression'

    fn needs_collection_context(self, node: Node, direct: bool = false) -> bool:
        let value = node
        loop value.kind == 'Parenthesized':
            value := value.children.get(0)
        if not direct and value.kind == 'TernaryExpression':
            return self.needs_collection_context(value.children.get(1)) and self.needs_collection_context(value.children.get(2))
        return value.kind in ['ListLiteral', 'ArrayLiteral', 'MapLiteral', 'SetLiteral'] and value.children.len() == 0

    fn collection_context(self, expected: string) -> string:
        let payload = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : expected
        return self.records.base(payload) in ['list', 'array', 'map', 'set'] ? payload : ''

    # A naked junction is not a Union variant. When the declared place
    # takes one through an Option, coerce branches separately before joining.
    fn junction_destination(self, expected: string) -> bool:
        if self.records.base(expected) == 'Option':
            return self.records.junction_parameter(expected)
        if self.records.base(expected) == 'Union':
            for member in self.records.arguments(expected):
                if self.records.junction_parameter(member):
                    return true
        return false

    fn joins_junction_arms(self, expected: string, kinds: list[string]) -> bool:
        if kinds.len() < 2 or not self.junction_destination(expected):
            return false
        let different = false
        let junction = false
        for kind in kinds:
            if not self.records.accepts(expected, kind):
                return false
            different := different or kind != kinds.get(0)
            junction := junction or self.records.junction(kind)
        return different and junction

    fn conditional_value(self, node: Node, expected: string) -> string:
        let before_condition = self.errors.len()
        let condition = self.expression_type(node.children.get(0))
        if condition == '':
            # The reference reads both branches after a condition that fails.
            if self.errors.len() > before_condition:
                let _ = self.expression_type(node.children.get(1))
                let _ = self.expression_type(node.children.get(2))
            return ''
        if not self.records.accepts('bool', condition):
            self.error(node.token, 'E0300', 'Ternary condition requires bool')
            return ''
        let wide_choice = expected in ['@wide-float', 'float64'] and self.is_numeric_choice(node, 'float64')
        let refined_choice = self.records.refinements.get(self.refinement_target(expected)) is RefinementLayout
        let hint = (wide_choice ? '@wide-float' : expected == 'int8' ? expected :
                    refined_choice or matrix_element(matrix_context(expected, self.records)) or expected == JSON_TYPE or self.records.junction(expected) or
                    self.records.class_layouts.contains(self.records.base(expected)) or
                    self.records.base(expected) in ['Result', 'PureCallable'] ? expected : '')
        let collection_hint = self.collection_context(expected)
        let left_arm = node.children.get(1)
        let right_arm = node.children.get(2)
        let left_empty = self.needs_collection_context(left_arm)
        let right_empty = self.needs_collection_context(right_arm)
        let contextual = (left_empty or right_empty or collection_hint.contains('.refined.') or
                          collection_hint.contains('Option[') or collection_hint.contains('Union['))
        let numeric_union = self.tagged_numbers(expected)
        let arm_hint = (self.junction_destination(expected) or numeric_union != '' ? expected :
                        collection_hint != '' and contextual ? collection_hint : hint)
        let previous = self.copy_narrowing(self.narrowed)
        self.apply_condition_facts(node.children.get(0), true)
        let left_context = self.choice_arm_context(left_arm, expected, arm_hint)
        let before = self.copy_integers()
        let fields = self.branch_fields()
        let left = self.expression_type(left_arm, left_context)
        let positive_fields = self.initialized_fields
        let positive_assigned = self.assigned_fields
        self.restore_fields(fields)
        let positive_numbers = self.known_integers
        self.known_integers := before
        let positive = self.copy_narrowing(self.narrowed)
        self.narrowed := previous
        self.apply_condition_facts(node.children.get(0), false)
        let right_context = self.choice_arm_context(right_arm, expected, arm_hint)
        let right = self.expression_type(right_arm, right_context)
        if self.constructor:
            self.initialized_fields := self.common_fields([positive_fields, self.initialized_fields])
            self.assigned_fields := self.common_fields([positive_assigned, self.assigned_fields])
        let predicate = node.children.get(0)
        if predicate.kind == 'BooleanLiteral':
            if predicate.value == 'true':
                self.known_integers := positive_numbers
        else:
            self.known_integers := self.common_integers([positive_numbers, self.known_integers], self.bindings.len())
        let negative = self.narrowed
        if self.is_open(left) or self.is_open(right):
            let kinds = [left, right]
            self.close_open_arms([left_arm, right_arm], kinds)
            left := kinds.get(0)
            right := kinds.get(1)
        self.narrowed := self.common_narrowing([positive, negative])
        if left == 'none' and node.children.get(1).kind == 'CallExpression':
            self.error(node.children.get(1).token, 'E0300', 'This branch of the ternary has no value',
                       help='Use an `if` statement to choose what runs, or give the branch a value')
            return ''
        if right == 'none' and node.children.get(2).kind == 'CallExpression':
            self.error(node.children.get(2).token, 'E0300', 'This branch of the ternary has no value',
                       help='Use an `if` statement to choose what runs, or give the branch a value')
            return ''
        if left == '' or right == '':
            return ''
        if left == 'none' and right == 'none':
            self.error(node.token, 'E0373', 'Ternary result cannot be none')
            return ''
        let left_junction = self.records.junction(left)
        let right_junction = self.records.junction(right)
        if (left_junction or right_junction) and self.joins_junction_arms(expected, [left, right]):
            return expected
        if left_junction != right_junction:
            self.error(node.token, 'E0382', 'Ternary branches must both be junctions or both be scalar values')
            return ''
        if left_junction:
            let mode = self.records.base(left)
            if mode != self.records.base(right):
                self.error(node.token, 'E0382', 'Ternary junction branches must use the same mode')
                return ''
            if hint != '':
                if not self.records.accepts(hint, left) or not self.records.accepts(hint, right):
                    self.error(node.token, 'E0382', `Ternary branch type is not allowed by expected junction type {hint}`)
                    return ''
                return hint
            let members: list[string] = []
            for member in self.records.arguments(left):
                members.append(member)
            for member in self.records.arguments(right):
                members.append(member)
            return self.records.apply_type(mode, members)
        left := self.narrow_choice_operand(expected, left, left_arm)
        right := self.narrow_choice_operand(expected, right, right_arm)
        if left == '' or right == '':
            return ''
        if self.protocol_choice(expected, [left_arm, right_arm], [left, right]):
            return expected
        if self.records.base(expected) == 'PureCallable':
            if self.can_store(expected, left, left_arm) and self.can_store(expected, right, right_arm):
                return expected
        if (left != right and self.records.is_callable_kind(left) and self.records.is_callable_kind(right)
            and self.records.arguments(left) == self.records.arguments(right)
            and callable_effects(left) == callable_effects(right)):
            # A choice of two routines retains the signature. Neither
            # parameter names nor defaults belong to the common type.
            let family = callable_effect_family('Callable', callable_effects(left))
            return self.records.apply_type(family, self.records.arguments(left))
        if left == right:
            # Arms that are both written wait for the type of the context.
            if left != 'int32' or self.is_number_operand(left_arm, left) and self.is_number_operand(right_arm, left):
                return left
            return self.place_joined_literals([left_arm, right_arm], [left, right], left) ? left : ''
        if self.records.base(left) == 'Result' and self.records.base(right) == 'Result' and self.lambda_open_result(expected):
            if self.lambda_open_result(left) and not self.lambda_open_result(right) and self.close_result_choice(left_arm, left, right):
                return right
            if self.lambda_open_result(right) and not self.lambda_open_result(left) and self.close_result_choice(right_arm, right, left):
                return left
        if self.records.base(left) == 'Result' or self.records.enum_type(left) is not None:
            let joined = self.close_result_choices([left_arm, right_arm], [left, right], node.token)
            if joined is string:
                return joined
        if numeric_type(left) and numeric_type(right):
            if numeric_union != '' and self.records.accepts(numeric_union, left) and self.records.accepts(numeric_union, right):
                return numeric_union
            for kind in ['complex', 'float64', 'float32', 'int64', 'int32', 'int8', 'byte']:
                if left == kind or right == kind:
                    if kind in ['float64', 'complex'] and not self.widen_stored_floats([left_arm, right_arm], [left, right], 'float64'):
                        return ''
                    if not self.place_joined_literals([left_arm, right_arm], [left, right], kind):
                        return ''
                    return kind
        if left == 'none' or right == 'none':
            let payload = left == 'none' ? right : left
            return self.records.accepts(payload, 'none') ? payload : self.records.apply_type('Option', [payload])
        if self.records.base(left) == 'Option' and self.records.arguments(left).get(0) == right:
            return left
        if self.records.base(right) == 'Option' and self.records.arguments(right).get(0) == left:
            return right
        if self.errors.len() == 0 and self.unsupported is None:
            return self.join_disjoint_branches([left, right], node.token)
        return ''
