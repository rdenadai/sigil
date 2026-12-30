    # Expand and check in source order. An empty spread can still assign to
    # a name used by the preceding step or count.
    fn iterator_operands(self, node: Node, arguments: list[Node], kinds: list[string], invalid: list[Token]) -> bool:
        let limit: int64 = node.value == 'range' ? 3 : 2
        for child in node.children:
            if child.kind == 'SpreadExpression':
                if not self.expand_spread(child, arguments):
                    return false
            else:
                arguments.append(child)
            loop kinds.len() < arguments.len():
                let item = arguments.get(kinds.len())
                if item.kind in ['TypeArguments', 'NamedArgument', 'SpreadExpression']:
                    self.skip(item.token)
                    return false
                let kind = self.expression_type(item)
                if kind == '':
                    return false
                kinds.append(kind)
                if kinds.len() == limit and node.value in ['range', 'take', 'skip']:
                    let number = self.integer_constant(item)
                    if node.value == 'range' ? (number ?? 1) == 0 : (number ?? 0) < 0:
                        invalid.append(child.token)
        return true

    fn builtin_range(self, node: Node) -> string:
        let arguments: list[Node] = []
        let kinds: list[string] = []
        let invalid: list[Token] = []
        if not self.iterator_operands(node, arguments, kinds, invalid):
            return ''
        let count = arguments.len()
        if count < 1 or count > 3:
            self.error(node.token, 'E0306', `range expects 1, 2, or 3 arguments, got {count}`)
            return ''
        let result = 'int32'
        for index in 0..count:
            let argument = arguments.get(index)
            let kind = refinement_storage(kinds.get(index))
            if kind == '':
                return ''
            if kind not in ['int32', 'int64']:
                self.error(argument.token, 'E0307', `range expects int32 or int64 arguments, got {self.records.shown(kind)}`)
            if index == 2 and invalid.len() > 0:
                self.error(invalid.get(0), 'E0380', 'range step cannot be zero')
                return ''
            if kind == 'int64':
                result := kind
        return self.records.apply_type('range', [result])

    fn call_signature(self, node: Node, signature: Signature, expected_result: string, parent_call: bool = false,
                      parent_pool: bool = false, parent_owners: list[string] = [], explicit_types: Option[Node] = None,
                      obligation_anchor: Option[Token] = None, origin: Option[Node] = None,
                      inherited_precondition: Option[Signature] = None, routed_receiver: string = '') -> string:
        let prior_errors = self.errors.len()
        if signature.native_intrinsic == 'sigil_worker_spawn':
            return self.worker_spawn_type(node)
        if signature.proof_only and not self.check_lemma_call(node, signature, origin):
            return ''
        if signature.class_bindings.len() > 0:
            self.track_type_arguments(node.token, signature, signature.class_bindings)
        if self.check_recursion:
            self.track_recursive_call(node, signature)
        if signature.c_import_name != '' and self.unsafe_depth == 0:
            self.error(node.token, 'E0353', `The call of the C function '{signature.c_import_name}' needs an unsafe: block`,
                       help='The compiler cannot see what C does with its arguments; mark the call with unsafe:')
            return ''
        if not self.require_call_effects(signature.effects, node.token):
            return ''
        for effects in signature.inherited_defaults:
            self.note_omission(node.token, effects)
        let arguments: list[Node] = []
        let written_types = explicit_types
        for argument in node.children:
            if argument.kind == 'TypeArguments':
                written_types := argument
            else if argument.kind == 'SpreadExpression' and not signature.c_variadic:
                if parent_pool:
                    self.skip(argument.token)
                    return ''
                if not self.expand_spread(argument, arguments):
                    return ''
            else if argument.kind != 'SourceEnd':
                arguments.append(argument)
        let type_count = signature.generics.names.len()
        if type_count == 0:
            if signature.class_bindings.len() > 0:
                self.copy_calls.append(CopyCall(self.current_signature, signature, {}, node.token))
            for kind in signature.type_uses:
                if self.checked_collection(kind, obligation_anchor ?? node.token) == '':
                    return ''
            for kind in signature.hash_uses:
                if not self.check_hashed_value(kind, node.token):
                    return ''
            if not self.validate_print_uses(signature, signature.class_bindings, obligation_anchor ?? node.token):
                return ''
        let surface_types = self.matrix_public(signature) and (self.matrix_source_call(signature.name) or signature.name == 'divide') ? 1 : type_count
        if written_types is Node and written_types.children.len() != surface_types:
            let noun = signature.class_constructor ? 'Class' : 'Function'
            let message = signature.class_constructor and type_count == 0 ? `Class '{node.value}' is not generic` : `{noun} '{node.value}' expects {surface_types} type argument(s), got {written_types.children.len()}`
            self.error(node.token, 'E0372', message)
            return ''
        let supplied = arguments.len()
        let expected = signature.parameters.len()
        let has_defaults = false
        for param in signature.parameters:
            if param.children.len() > 1:
                has_defaults := true
        let has_named = false
        for argument in arguments:
            if signature.c_variadic and argument.kind in ['NamedArgument', 'SpreadExpression']:
                self.error(argument.token, 'E0334', 'A variadic C call takes positional arguments only')
                return ''
            if argument.kind == 'NamedArgument':
                has_named := true
            else if argument.kind == 'SpreadExpression':
                for kind in signature.parameter_types:
                    if is_c_callback(kind):
                        self.error(argument.token, 'E0350', 'A call that passes a C callback cannot spread its arguments')
                        return ''
                self.skip(argument.token)
                return ''
        let exact_arity = not has_named and not has_defaults and not parent_pool
        if type_count == 0 and exact_arity and (supplied < expected or supplied > expected and not signature.c_variadic):
            self.arity_error(node, signature, supplied)
            return signature.return_type
        let bound: list[int64] = []
        let actual_types: list[string] = []
        for _ in 0..expected:
            bound.append(-1)
        let position: int64 = 0
        let source_index: int64 = 0
        let named_seen = false
        for argument in arguments:
            let value = argument
            let parameter = position
            if argument.kind == 'NamedArgument':
                named_seen := true
                parameter := signature.parameter_index(argument.value)
                if parameter < 0:
                    let noun = parent_pool ? 'super argument' : 'argument'
                    self.error(argument.token, 'E0363', `Unknown {noun} '{argument.value}'`)
                    return signature.return_type
                if bound.get(parameter) >= 0:
                    self.error(argument.token, 'E0363', `Argument '{argument.value}' was provided more than once`)
                    return signature.return_type
                value := argument.children.get(0)
            else:
                if named_seen:
                    self.error(argument.token, 'E0363', 'Positional argument cannot follow named argument')
                    return signature.return_type
                if position >= expected:
                    if signature.c_variadic:
                        if self.c_variadic_argument(value, signature.return_type) == '':
                            return ''
                        source_index += 1
                        continue
                    if exact_arity and type_count != 0:
                        break
                    self.error(node.token, 'E0306', `Function expects at most {expected} arguments`)
                    return signature.return_type
                position += 1
            if type_count == 0:
                let wanted = signature.parameter_types.get(parameter)
                let placed = value.kind == 'JunctionLiteral' and numeric_type(wanted) ? `@call:{wanted}` : wanted
                let actual = is_c_callback(wanted) ? self.c_callback_argument(value, wanted) : self.expression_type(value, placed)
                if (actual == 'string' and wanted == 'char' and value.kind == 'StringLiteral' and
                    signature.name in ['string.pad_start', 'string.pad_end'] and single_string_scalar(value.value)):
                    self.annotate(value, 'char', '@char-literal')
                    actual := 'char'
                actual_types.append(actual)
            bound.set(parameter, source_index)
            source_index += 1
        if has_defaults:
            for index in 0..expected:
                let parameter = signature.parameters.get(index)
                if bound.get(index) < 0 and parameter.children.len() > 1:
                    self.note_omission(node.token, self.parameter_effects(signature, parameter.value))
        if type_count != 0:
            let type_arguments = match written_types:
                written: Node => written.children
                None => []
            return self.specialize_call(node, signature, arguments, bound, type_arguments, expected_result, exact_arity, origin ?? node, inherited_precondition)
        if self.capture_types and parent_call:
            let names: list[string] = []
            let types: list[string] = []
            let owners: list[string] = []
            let placement: list[int64] = []
            for index in 0..signature.parameters.len():
                let position = bound.get(index)
                if parent_pool and position < 0:
                    continue
                names.append(signature.parameters.get(index).value)
                types.append(signature.parameter_types.get(index))
                owners.append(parent_owners.get(index))
                placement.append(position)
            self.call_placements.append(CallPlacement { kind: node.kind, token: node.token, value: node.value,
                                                        positions: placement, names: names, types: types, owners: owners })
        else if self.capture_types and signature.class_callable:
            self.capture_specialized_call(node, bound, [], signature.parameter_types, signature.class_bindings)
        else if self.capture_types and (has_named or has_defaults):
            self.call_placements.append(CallPlacement { kind: node.kind, token: node.token, value: node.value, positions: bound })
        let distributed: list[int64] = []
        let routed: list[string] = []
        if routed_receiver != '':
            if self.records.holds_task(signature.return_type):
                return self.junction_task_error(node.token)
            routed.append(routed_receiver)
        for part in 0..expected:
            let selected = bound.get(part)
            if selected < 0:
                let param = signature.parameters.get(part)
                if param.children.len() == 1:
                    let noun = parent_pool ? 'super argument' : 'argument'
                    self.error(node.token, 'E0306', `Missing required {noun} '{param.value}'`, help=`Provide argument '{param.value}'`)
                    break
                continue
            let argument = arguments.get(selected)
            let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
            let actual = actual_types.get(selected)
            let wanted = signature.parameter_types.get(part)
            if signature.module_name == 'std.formats.regex' and signature.name == 'compile' and actual == 'string':
                self.check_regex_argument(value)
            if (actual != wanted and self.records.base(actual) in ['list', 'set'] and
                self.records.arguments(actual).get(0) == 'int64' and self.float64_standard_module(signature.module_name)):
                self.error(value.token, 'E0307', `{signature.name} computes in float64, which does not hold every int64`,
                           help='Convert the list where the numbers are small enough: `let numbers: list[float64] = values`')
                break
            if signature.name in ['matrix.set', 'matrix.clip', 'matrix.pow'] and actual != '' and matrix_element(wanted) and signed_integer_literal(value) is None:
                let help = matrix_conversion(actual, wanted)
                if help != '':
                    self.error(value.token, 'E0300', `Cannot use {self.records.shown(actual)} as an element of Matrix[{wanted}]`, help=help)
                    break
            if self.records.junction(actual) and not self.records.junction_parameter(wanted) and wanted != 'bool':
                if self.records.base(signature.return_type) == 'Task':
                    return self.junction_task_error(node.token)
                let refined = self.records.refinements.get(wanted)
                if refined is RefinementLayout:
                    for item in self.records.arguments(actual):
                        if item == refinement_storage(wanted):
                            self.unchecked_refinement(value.token, item, refined.source_name)
                            return ''
                if signature.name.ends_with('.append'):
                    self.error(value.token, 'E0307', `Argument {part + 1} expects {wanted}, got {actual}`)
                    return ''
                if (parent_call or parent_pool or
                        signature.name != node.value and self.imported_functions.get(node.value) is None and
                        not signature.name.starts_with('.refinement.') or
                        signature.class_callable and not signature.class_constructor and obligation_anchor is None or
                        not self.junction_argument_fits(wanted, actual, value, 0)):
                    self.skip(value.token)
                    return ''
                distributed.append(part)
                routed.append(actual)
                continue
            if (wanted == 'int8' or wanted == 'int32') and actual != '':
                if not self.fits_narrow_literal(wanted, value):
                    break
                if (wanted == 'int8' or signed_integer_literal(value) is not None) and self.can_store(wanted, actual, value):
                    continue
            if floating_type(wanted) and integer_type(actual) and signed_integer_literal(value) is not None:
                continue
            let needed = self.records.base(wanted) == 'Option' and self.records.base(actual) != 'Option' ? self.records.arguments(wanted).get(0) : wanted
            let protocol_target = self.records.protocol_layout(needed)
            if actual != '' and actual != 'none' and protocol_target is RecordLayout and protocol_target.name == self.records.base(needed):
                if needed != actual:
                    self.place_protocol(value, actual, needed, protocol_target, value.token)
                continue
            if self.records.junction(actual) and self.records.junction_parameter(wanted) and self.can_store(wanted, actual, value):
                continue
            if (actual != '' and not self.records.accepts(wanted, actual) and not self.defer_pure_callback(needed, actual, value) and
                not self.place_container_protocols(value, actual, wanted, value.token)):
                let message = parent_pool ? `Super argument '{signature.parameters.get(part).value}' type mismatch` : `Argument {part + 1} expects {self.records.shown(wanted)}, got {self.records.shown(actual)}`
                let note = signature.native_intrinsic == '' ? '' : `Parameter '{signature.parameters.get(part).value}' is declared as {wanted}`
                let help = signature.native_intrinsic == '' ? '' : `Pass a value of type {wanted}`
                self.error(value.token, 'E0307', message, note=note, help=help)
                break
        if routed.len() != 0:
            if not self.junction_method_defaults(node, signature, bound, routed_receiver != ''):
                return ''
            if has_named:
                routed := []
                if routed_receiver != '':
                    routed.append(routed_receiver)
                for index in 0..arguments.len():
                    for part in distributed:
                        if bound.get(part) == index:
                            routed.append(actual_types.get(index))
            self.group_junction_arguments(routed_receiver, routed)
            let result = self.junction_call_result(routed, signature.return_type, 0)
            if result == '':
                self.skip(node.token)
                return ''
            let indices: list[string] = []
            for index in distributed:
                indices.append(string(index))
            if indices.len() > 0:
                self.distributed_calls.add(purity_site(node))
            self.annotate(node, result, '@junction-call', ','.join(indices))
            return result
        if not parent_pool and self.errors.len() == prior_errors:
            self.check_known_preconditions(node, signature, arguments, bound, inherited=inherited_precondition)
        if signature.module_name in ['std.numbers.linalg', 'std.numbers.series']:
            return self.numeric_standard_call_result(signature, bound, actual_types)
        return signature.return_type

    fn junction_argument_fits(self, target: string, source: string, argument: Node, depth: int64) -> bool:
        if depth >= 32:
            return false
        if self.records.junction(source):
            for member in self.records.arguments(source):
                if not self.junction_argument_fits(target, member, argument, depth + 1):
                    return false
            return true
        let payload = self.records.base(target) == 'Option' ? self.records.arguments(target).get(0) : target
        if source.starts_with('$') and self.records.protocol_layout(payload) is RecordLayout:
            return self.records.covers(source, payload, self.active_generics)
        if self.records.protocol_layout(target) is RecordLayout:
            return self.can_store(target, source, argument)
        if self.records.accepts(target, source):
            return true
        let family = self.records.base(target)
        if family in ['tuple', 'list', 'Result'] and self.records.base(source) == family:
            let expected = self.records.arguments(target)
            let given = self.records.arguments(source)
            if given.len() != expected.len():
                return false
            for index in 0..expected.len():
                if self.records.junction(given.get(index)) or not self.junction_argument_fits(
                        expected.get(index), given.get(index), argument, depth + 1):
                    return false
            return true
        return false

    fn junction_call_result(self, arguments: list[string], returns: string, depth: int64) -> string:
        if depth >= 32:
            return ''
        let mode = ''
        for part in arguments:
            if self.records.junction(part):
                mode := self.records.base(part)
                break
        if mode == '':
            return returns
        let members: list[string] = []
        if not self.junction_call_combinations(arguments, returns, depth, 0, [], members):
            return ''
        return self.records.apply_type(mode, members)

    fn junction_call_combinations(self, arguments: list[string], returns: string, depth: int64,
                                  parameter: int64, selected: list[string], output: list[string]) -> bool:
        if output.len() >= 1024:
            return false
        if parameter == arguments.len():
            let result = self.junction_call_result(selected, returns, depth + 1)
            if result == '':
                return false
            output.append(result)
            return true
        let given = arguments.get(parameter)
        let alternatives = self.records.junction(given) ? self.records.arguments(given) : [given]
        for part in alternatives:
            selected.append(part)
            let done = self.junction_call_combinations(arguments, returns, depth, parameter + 1, selected, output)
            let _ = selected.pop()
            if not done:
                return false
        return true

    fn generic_numeric_rank(self, kind: string, value: Node) -> int32:
        if numeric_type(kind) or self.records.base(kind) in ['array', 'list', 'set', 'tuple', 'map']:
            return argument_rank(value)
        return 4

    fn collect_numeric_hints(self, pattern: string, actual: string, value: Node,
                             hints: map[string, string], ranks: map[string, int32]) -> None:
        if pattern.starts_with('$'):
            let rank = self.generic_numeric_rank(actual, value)
            if rank < ranks.get(pattern, 4):
                hints.set(pattern, actual)
                ranks.set(pattern, rank)
            return
        let family = self.records.base(pattern)
        if family != self.records.base(actual) or family not in ['list', 'set', 'array', 'tuple', 'map']:
            return
        let templates = self.records.arguments(pattern)
        let kinds = self.records.arguments(actual)
        if templates.len() != kinds.len():
            return
        if value.kind in ['ListLiteral', 'SetLiteral', 'ArrayLiteral']:
            for child in value.children:
                self.collect_numeric_hints(templates.get(0), kinds.get(0), child, hints, ranks)
        else if value.kind == 'TupleLiteral' and value.children.len() == kinds.len():
            for index in 0..kinds.len():
                self.collect_numeric_hints(templates.get(index), kinds.get(index), value.children.get(index), hints, ranks)
        else if value.kind == 'MapLiteral':
            for entry in value.children:
                if entry.kind == 'MapEntry':
                    for index in 0..2:
                        self.collect_numeric_hints(templates.get(index), kinds.get(index), entry.children.get(index), hints, ranks)
        else:
            for index in 0..kinds.len():
                self.collect_numeric_hints(templates.get(index), kinds.get(index), value, hints, ranks)

    fn can_place_numeric_literals(self, target: string, actual: string, value: Node) -> bool:
        if target == actual:
            return true
        if numeric_type(target) and numeric_type(actual):
            return (target in ['int8', 'int32', 'int64', 'float32', 'float64'] and argument_rank(value) > 0 and
                    (floating_type(target) or integer_type(actual)))
        let family = self.records.base(target)
        if family != self.records.base(actual):
            return false
        let kinds = self.records.arguments(actual)
        let wants = self.records.arguments(target)
        if kinds.len() != wants.len():
            return false
        if value.kind in ['ListLiteral', 'SetLiteral', 'ArrayLiteral'] and family in ['list', 'set', 'array']:
            if family == 'array' and kinds.get(1) != wants.get(1):
                return false
            for child in value.children:
                if not self.can_place_numeric_literals(wants.get(0), kinds.get(0), child):
                    return false
            return true
        if value.kind == 'TupleLiteral' and family == 'tuple' and value.children.len() == kinds.len():
            for index in 0..kinds.len():
                if not self.can_place_numeric_literals(wants.get(index), kinds.get(index), value.children.get(index)):
                    return false
            return true
        if value.kind == 'MapLiteral' and family == 'map' and kinds.get(0) == wants.get(0):
            for entry in value.children:
                if entry.kind != 'MapEntry' or not self.can_place_numeric_literals(wants.get(1), kinds.get(1), entry.children.get(1)):
                    return false
            return true
        return false

    fn place_numeric_literals(self, target: string, actual: string, value: Node) -> bool:
        if target == actual:
            return true
        if numeric_type(target) and numeric_type(actual):
            if value.kind == 'MatchExpression':
                for index in 1..value.children.len():
                    let arm = value.children.get(index)
                    if not self.place_numeric_literals(target, actual, arm.children.get(arm.children.len() - 1)):
                        return false
            else if value.kind == 'TernaryExpression':
                if (not self.place_numeric_literals(target, actual, value.children.get(1)) or
                    not self.place_numeric_literals(target, actual, value.children.get(2))):
                    return false
            else:
                let placed = self.adapt_junction_operand(value, actual, target)
                if placed != target:
                    if placed != '':
                        self.skip(value.token)
                    return false
                return true
        else:
            let wants = self.records.arguments(target)
            let kinds = self.records.arguments(actual)
            for index in 0..value.children.len():
                let node = value.children.get(index)
                if value.kind == 'MapLiteral':
                    if not self.place_numeric_literals(wants.get(1), kinds.get(1), node.children.get(1)):
                        return false
                else:
                    let position = value.kind == 'TupleLiteral' ? index : 0
                    if not self.place_numeric_literals(wants.get(position), kinds.get(position), node):
                        return false
        self.annotate(value, target, '@junction-number')
        return true

    fn fit_int8_expression(self, value: Node, sign: int64, anchor: Token) -> Option[bool]:
        if value.kind == 'Parenthesized' and value.children.len() == 1:
            return self.fit_int8_expression(value.children.get(0), sign, anchor)
        if value.kind == 'UnaryExpression' and value.token.kind in ['+', '-']:
            return self.fit_int8_expression(value.children.get(0), value.token.kind == '-' ? -sign : sign, anchor)
        if value.kind == 'TernaryExpression':
            let left = self.fit_int8_expression(value.children.get(1), sign, anchor)
            if left is None or not (left ?? false):
                return left
            return self.fit_int8_expression(value.children.get(2), sign, anchor)
        if value.kind == 'MatchExpression':
            for index in 1..value.children.len():
                let arm = value.children.get(index)
                let result = arm.children.get(arm.children.len() - 1)
                let fits = self.fit_int8_expression(result, sign, result.token)
                if fits is None or not (fits ?? false):
                    return fits
            return true
        let number = self.integer_constant(value)
        if number is None:
            return None
        let actual = sign * (number ?? 0)
        if not fits_integer('int8', actual):
            self.error(anchor, 'E0380', `Value {actual} out of range for int8`)
            return false
        return true

    fn fit_generic_argument(self, target: string, actual: string, value: Node) -> string:
        if target == 'int8' and integer_type(actual) and argument_rank(value) >= 2:
            let fits = self.fit_int8_expression(value, 1, value.token)
            if fits is bool:
                return fits ? target : ''
        if target == 'list[int8]' and self.records.base(actual) == 'list' and value.kind == 'ListLiteral':
            for item in value.children:
                if signed_integer_literal(item) is None:
                    return actual
                if not self.fits_narrow_literal('int8', item):
                    return ''
            return target
        if (target != actual and self.records.base(target) in ['list', 'array', 'set', 'tuple', 'map'] and
            self.can_place_numeric_literals(target, actual, value)):
            return self.place_numeric_literals(target, actual, value) ? target : ''
        return self.record_numeric_literal(target, actual, value)

    fn specialize_call(self, node: Node, signature: Signature, arguments: list[Node], positions: list[int64], type_arguments: list[Node], expected: string, exact_arity: bool, origin: Node, inherited_precondition: Option[Signature]) -> string:
        let prior_errors = self.errors.len()
        for kind in signature.parameter_types:
            if self.records.contains_junction(kind) and not self.records.junction_parameter(kind):
                self.skip(node.token)
                return ''
        let bindings: map[string, string] = {}
        let fixed: map[string, string] = {}
        for index in 0..type_arguments.len():
            let kind = self.annotation(type_arguments.get(index))
            if kind == '':
                return ''
            let key = `${signature.generics.names.get(index)}`
            fixed.set(key, kind)
            bindings.set(key, kind)
        # Class parameters were bound when choosing the receiver. Inferring
        # a method's own parameters must not replace them with a junction.
        for key in signature.class_bindings.keys():
            if signature.class_bindings.get(key, '') == key:
                fixed.set(key, key)
        let matrix = self.matrix_public(signature)
        if matrix:
            self.matrix_call_context(signature, arguments, positions, expected, bindings, fixed)
        let infer_remaining = bindings.len() < signature.generics.names.len()
        let actual_types: list[string] = []
        let dependent: list[int64] = []
        let numeric_hints: map[string, string] = {}
        let numeric_ranks: map[string, int32] = {}
        let contextual: map[string, string] = {}
        if infer_remaining and expected != '':
            let _ = self.records.infer(signature.return_type, expected, fixed, contextual)
        for index in 0..positions.len():
            let position = positions.get(index)
            let actual = ''
            if position >= 0:
                let written = signature.parameter_types.get(index)
                let argument = arguments.get(position)
                let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
                let resolved = self.records.substitute(written, bindings)
                # Contextualize a collection of JSON literals before generic inference visits its mixed elements.
                let json = (written == resolved and written.starts_with('$') and
                            (value.kind in ['ListLiteral', 'MapLiteral', 'TernaryExpression'] or self.is_number_operand(value, 'float64')) and
                            self.records.covers(written, TO_JSON, signature.generics) and
                            self.json_literal_tree(value))
                if infer_remaining and self.unplaced_variant(value) and written.contains('$'):
                    actual := self.expression_type(value)
                    if actual == '':
                        return ''
                    if actual.contains('Unknown'):
                        dependent.append(index)
                        actual_types.append(actual)
                        continue
                    actual_types.append(actual)
                    continue
                if infer_remaining and (value.kind == 'LambdaExpression' or
                    value.kind == 'JunctionLiteral' and value.children.len() == 0 and self.records.junction(written) or
                    not json and written.contains('$') and (self.needs_collection_context(value) or self.contextual_match(value) or self.needs_variant_context(value))):
                    dependent.append(index)
                    actual_types.append('')
                    continue
                let hint = json ? JSON_TYPE :
                    (value.kind == 'MatrixLiteral' and matrix_context(resolved, self.records).starts_with('$') ? '' : resolved)
                actual := self.expression_type(value, hint)
                if actual == '':
                    return ''
                if json:
                    bindings.set(written, JSON_TYPE)
                    fixed.set(written, JSON_TYPE)
                else if infer_remaining:
                    self.collect_numeric_hints(written, actual, value, numeric_hints, numeric_ranks)
            actual_types.append(actual)
        if infer_remaining:
            for index in 0..positions.len():
                let actual = actual_types.get(index)
                if actual == '' or dependent.contains(index):
                    continue
                let written = signature.parameter_types.get(index)
                let argument = arguments.get(positions.get(index))
                let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
                let inferred_hint = self.records.substitute(written, numeric_hints)
                let dominant = inferred_hint.contains('$') ? '' : inferred_hint
                let suggested = contextual.get(written, '')
                let numeric_hint = compatible(suggested, dominant) ? suggested : dominant
                let placed = self.fit_generic_argument(numeric_hint, actual, value)
                if placed == '':
                    return ''
                actual_types.set(index, placed)
                if written.contains('$') and self.records.protocol_layout(written) is RecordLayout:
                    self.records.infer_protocol_application(written, placed, signature.generics, bindings, self.active_generics)
                let conflict = self.infer_call_argument(written, placed, fixed, bindings)
                if conflict != '':
                    self.error(node.token, 'E0373', conflict)
                    return ''
            for index in dependent:
                let argument = arguments.get(positions.get(index))
                let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
                let template = signature.parameter_types.get(index)
                let inferred = self.records.substitute(template, bindings)
                let wanted = self.records.substitute(inferred, contextual)
                let actual = actual_types.get(index)
                if actual != '':
                    let resolved = self.join_enum_choices(actual, wanted)
                    if resolved != '' and not resolved.contains('Unknown') and not resolved.contains('$'):
                        actual := resolved
                        self.place_enum_choice(value, actual)
                    else:
                        self.error(value.token, 'E0373', `Cannot infer the type of '{value.value}.{value.children.get(0).value}'`)
                        return ''
                else:
                    actual := self.expression_type(value, wanted)
                if actual == '':
                    return ''
                actual_types.set(index, actual)
                let conflict = self.infer_call_argument(template, actual, fixed, bindings)
                if conflict != '':
                    self.error(node.token, 'E0373', conflict)
                    return ''
            self.records.infer_protocol_arguments(signature.generics, bindings, self.active_generics)
            if matrix and signature.name == 'divide' and bindings.get('$T', '') != '':
                bindings.set('$Q', matrix_reduction_element('mean', bindings.get('$T', '')))
            let missing: set[string] = {}
            for name in signature.generics.names:
                let key = `${name}`
                if bindings.get(key, '') == '':
                    let hint = contextual.get(key, '')
                    if hint != '' and (signature.class_callable or not hint.contains('$')):
                        bindings.set(key, hint)
                    else:
                        missing.add(key)
            for index in 0..positions.len():
                let actual = actual_types.get(index)
                if actual == '' or actual == 'none' or self.records.base(actual) == 'Option':
                    continue
                let written = signature.parameter_types.get(index)
                if self.records.base(written) != 'Option':
                    continue
                let payload = self.records.arguments(written).get(0)
                if missing.contains(payload):
                    let conflict = self.records.infer(payload, actual, fixed, bindings)
                    if conflict != '':
                        self.error(node.token, 'E0373', conflict)
                        return ''
        for name in signature.generics.names:
            if bindings.get(`${name}`, '') == '':
                let note = ''
                for owner in signature.generics.names:
                    let actual = bindings.get(`${owner}`, '')
                    if actual != '':
                        for bound in signature.generics.bounds.get(owner, []):
                            let layout = self.records.protocol_layout(bound)
                            if layout is RecordLayout and self.records.arguments(bound) == [`${name}`]:
                                let tick = '`'
                                let given = self.records.shown(actual, source_types=true)
                                note := `'{name}' comes from the bound {tick}{layout.source_name}[{name}]{tick} of '{owner}', and {given} does not satisfy it`
                self.error(node.token, 'E0373', `Could not infer type parameter '{name}'`, note=note)
                return ''
        if matrix and self.matrix_source_call(signature.name) and positions.get(0) >= 0:
            let source = collection_argument(arguments.get(positions.get(0)))
            if not self.matrix_source_valid(signature.name, bindings.get('$T', ''), bindings.get('$V', ''), source):
                return ''
        if matrix and not self.matrix_elements_valid(signature.name, bindings.get('$T', ''), self.matrix_operation_requirement(signature.name), node.token):
            return ''
        if signature.native_intrinsic == 'sigil_worker_channel' and not self.worker_sendable(bindings.get('$T', ''), node.token):
            return ''
        if signature.native_intrinsic != '' and not signature.class_callable and signature.native_intrinsic not in [
            'sigil_list_held_once', 'sigil_item_held_once', 'sigil_object_held_once',
            'sigil_value_hash', 'sigil_value_secret_hash', 'sigil_values_equal', 'sigil_value_clone'
        ]:
            for key in bindings.keys():
                let kind = bindings.get(key, '')
                if self.records.contains_class(kind):
                    let supported = signature.hash_uses.contains(key)
                    for bound in signature.generics.bounds.get(key.slice(1, key.len()), []):
                        let interface_layout = self.records.protocol_layout(bound)
                        if bound in ['Cloneable', 'Comparable', 'Equatable', 'Hashable'] or interface_layout is RecordLayout and interface_layout.methods.len() > 0:
                            supported := true
                    if not supported:
                        self.skip(node.token)
                        return ''
        for name in signature.generics.names:
            let argument = bindings.get(`${name}`, '')
            if refinement_storage(argument) != argument and fixed.get(`${name}`) is None:
                for bound in signature.generics.bounds.get(name, []):
                    if bound in ['Addable', 'Subtractable', 'Multipliable', 'Divisible', 'Negatable']:
                        bindings.set(`${name}`, refinement_storage(argument))
                        break
            if self.records.stores_c_pointer(argument):
                self.error(node.token, 'E0338', `Type argument {name} of '{signature.name}' is {argument}; a C pointer cannot be a type argument`,
                           help='Pass the C pointer to a function that is not generic')
                return ''
        let failure = self.records.validate_bounds(signature.generics, bindings, self.active_generics, node.token)
        if failure is AnalysisIssue:
            return self.annotation_issue(failure)
        if signature.generics.bounds.len() > 0:
            self.bound_checks.append(BoundUse(signature.generics, bindings, self.active_generics, node.token))
        let current = self.current_signature
        self.track_type_arguments(node.token, signature, bindings)
        let same_declaration = (current is Signature and
                               current.token == signature.token and current.module_name == signature.module_name)
        let recursive = (same_declaration or signature.module_name == self.module_name and signature.name == self.scope or
                        (signature.class_constructor and self.records.base(signature.return_type) == self.current_class))
        if recursive and self.records.grows_recursively(signature.generics.names, bindings):
            self.error(node.token, 'E0379', `Generic specialization of '{signature.name}' recursively expands type arguments`)
            return ''
        for kind in signature.type_uses:
            if self.checked_collection(self.records.substitute(kind, bindings), node.token) == '':
                return ''
        for kind in signature.hash_uses:
            if not self.check_hashed_value(self.records.substitute(kind, bindings), node.token):
                return ''
        self.copy_calls.append(CopyCall(self.current_signature, signature, bindings, node.token))
        self.collection_checks.append(CollectionCheck(signature, bindings, signature.type_uses.len(),
                                                       signature.hash_uses.len(), node.token))
        for kind in signature.comparison_uses:
            let compared = self.records.substitute(kind, bindings)
            if not self.supports_comparing_tasks(compared, node.token):
                return ''
        for kind in signature.iteration_uses:
            if not self.check_iteration_element(self.records.substitute(kind, bindings), node.token):
                return ''
        if not self.validate_print_uses(signature, bindings, node.token):
            return ''
        let specialized = self.records.substitute(signature.return_type, bindings)
        if self.records.base(specialized) == 'Union':
            for member in self.records.arguments(specialized):
                if self.records.protocol_layout(member) is not None:
                    self.error(node.token, 'E0300', `{self.records.shown(specialized)} has protocol member {self.records.shown(member)}`)
                    return ''
        let result = self.checked_collection(specialized, node.token)
        if result == '':
            return ''
        if exact_arity and arguments.len() != positions.len():
            self.arity_error(node, signature, arguments.len())
            return result
        let routed: list[string] = []
        for index in 0..positions.len():
            let position = positions.get(index)
            if position < 0:
                let parameter = signature.parameters.get(index)
                if parameter.children.len() == 1:
                    self.error(node.token, 'E0306', `Missing required argument '{parameter.value}'`)
                    return ''
                continue
            let wanted = self.records.substitute(signature.parameter_types.get(index), bindings)
            let argument = arguments.get(position)
            let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
            let actual = actual_types.get(index)
            if (matrix and self.matrix_operation(signature.name) and signature.name != 'matmul' and
                (signature.name != 'where' or index != 0) and self.records.base(wanted) == 'Matrix' and matrix_element(actual)):
                if not self.matrix_argument_scalar(value, actual, wanted):
                    return ''
                continue
            if (signature.native_intrinsic == '' and
                self.records.junction(actual) and not self.records.junction_parameter(wanted) and wanted != 'bool' and
                self.junction_argument_fits(wanted, actual, value, 0)):
                if self.records.holds_task(result):
                    return self.junction_task_error(node.token)
                routed.append(actual)
                continue
            if wanted == 'int8' and not self.fits_narrow_literal(wanted, value):
                return ''
            let adapted = self.record_numeric_literal(wanted, actual, value)
            let placed = self.refinement_literal(value, wanted, adapted)
            if placed == '':
                return ''
            if not self.can_store(wanted, placed, value):
                let note = signature.native_intrinsic == '' ? '' : `Parameter '{signature.parameters.get(index).value}' is declared as {wanted}`
                let help = signature.native_intrinsic == '' ? '' : `Pass a value of type {wanted}`
                self.error(value.token, 'E0307', `Argument {index + 1} expects {wanted}, got {actual}`, note=note, help=help)
                return ''
        if self.capture_types or self.capture_purity or origin.kind in ['WorkerEntryCall', 'DecoratorValue']:
            let resolved: list[string] = []
            let types: list[string] = []
            for name in signature.generics.names:
                resolved.append(bindings.get(`${name}`, ''))
            for kind in signature.parameter_types:
                types.append(self.records.substitute(kind, bindings))
            for key in signature.class_bindings.keys():
                if bindings.get(key) is None:
                    bindings.set(key, signature.class_bindings.get(key, ''))
            self.capture_specialized_call(origin, positions, resolved, types, bindings)
        if routed.len() != 0:
            if not self.junction_method_defaults(node, signature, positions, false):
                return ''
            return self.junction_call_result(routed, result, 0)
        if self.errors.len() == prior_errors:
            self.check_known_preconditions(origin, signature, arguments, positions, bindings, inherited=inherited_precondition)
        return result
