    # Expand and check in source order. An empty spread can still assign to
    # a name used by the preceding step or count.
    fn iterator_operands(self, node: Node, arguments: list[Node], kinds: list[string], invalid: list[Token],
                         anchors: Option[list[Token]] = None) -> bool:
        let limit: int64 = node.value == 'range' ? 3 : 2
        for child in node.children:
            if child.kind == 'SpreadExpression':
                if not self.expand_spread(child, arguments):
                    return false
            else:
                arguments.append(child)
            loop kinds.len() < arguments.len():
                let item = arguments.get(kinds.len())
                if item.kind == 'NamedArgument':
                    self.error(item.token, 'E0306', `'{node.value}' takes no named arguments`, help='Pass the values by position')
                    return false
                if item.kind in ['TypeArguments', 'SpreadExpression']:
                    self.skip(item.token)
                    return false
                let kind = self.expression_type(item)
                if kind == '':
                    return false
                kinds.append(kind)
                if anchors is list[Token]:
                    anchors.append(child.token)
                if kinds.len() == limit and node.value in ['range', 'take', 'skip']:
                    let number = self.integer_constant(item)
                    if node.value == 'range' ? (number ?? 1) == 0 : (number ?? 0) < 0:
                        invalid.append(child.token)
        return true

    fn builtin_range(self, node: Node) -> string:
        let arguments: list[Node] = []
        let kinds: list[string] = []
        let invalid: list[Token] = []
        let anchors: list[Token] = []
        if not self.iterator_operands(node, arguments, kinds, invalid, anchors):
            return ''
        let count = arguments.len()
        if count < 1 or count > 3:
            self.error(node.token, 'E0306', `range expects 1, 2, or 3 arguments, got {count}`,
                       help='Provide one, two, or three arguments')
            return ''
        let result = 'int32'
        for index in 0..count:
            let kind = refinement_storage(kinds.get(index))
            if kind == '':
                return ''
            if kind not in ['int32', 'int64']:
                self.error(anchors.get(index), 'E0307', `range expects int32 or int64 arguments, got {self.records.shown(kind)}`)
            if index == 2 and invalid.len() > 0:
                self.error(invalid.get(0), 'E0380', 'range step cannot be zero')
                return ''
            if kind == 'int64':
                result := kind
        return self.records.apply_type('range', [result])

    fn call_signature(self, node: Node, signature: Signature, expected_result: string, parent_call: bool = false,
                      parent_pool: bool = false, parent_owners: list[string] = [], explicit_types: Option[Node] = None,
                      obligation_anchor: Option[Token] = None, origin: Option[Node] = None,
                      inherited_precondition: Option[Signature] = None, routed_receiver: string = '',
                      first_type: Option[string] = None) -> string:
        let prior_errors = self.errors.len()
        if signature.native_intrinsic == 'sigil_worker_spawn':
            return self.worker_spawn_type(node)
        if signature.proof_only and not self.check_lemma_call(node, signature, origin):
            return ''
        if signature.class_bindings.len() > 0:
            self.track_type_arguments(node.token, signature, signature.class_bindings)
        if self.check_recursion:
            self.track_recursive_call(node, signature)
        let constant = self.active_comptime_site
        if constant is Node and signature.c_import_name != '':
            self.comptime_foreign_call(constant, signature.c_import_name)
            return ''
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
                    self.error(node.token, 'E0363', 'Multiple-inheritance super requires named arguments')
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
        let surface_types = self.matrix_public(signature) and (self.matrix_source_call(signature.name) or signature.name in ['divide', 'matmul']) ? 1 : type_count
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
                    self.error(node.token, 'E0306', `Function expects at most {expected} arguments`,
                               help=`Provide no more than {expected} arguments`)
                    return signature.return_type
                position += 1
            if type_count == 0:
                let wanted = signature.parameter_types.get(parameter)
                let placed = value.kind == 'JunctionLiteral' and numeric_type(wanted) ? `@call:{wanted}` : wanted
                let actual = (source_index == 0 and first_type is not None ? (first_type ?? '') :
                              is_c_callback(wanted) ? self.c_callback_argument(value, wanted) : self.expression_type(value, placed, explicit_place=true))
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
            # The enclosing declaration names the result. An empty argument
            # has no such name and must be diagnosed at its literal.
            let outer_name = self.open_name
            if not signature.class_constructor:
                self.open_name := ''
            let inferred = self.specialize_call(node, signature, arguments, bound, type_arguments, expected_result, exact_arity, origin ?? node, inherited_precondition)
            self.open_name := outer_name
            return inferred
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
            if self.records.junction(actual) and not self.records.takes_junction(wanted, actual) and wanted != 'bool':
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
                        not signature.name.starts_with('.refinement.') and signature.name != `string.{node.value}` and
                        signature.name != 'float.to_string' or
                        signature.class_callable and not signature.class_constructor and obligation_anchor is None):
                    self.skip(value.token)
                    return ''
                if not self.junction_argument_fits(wanted, actual, value, 0):
                    let shown = self.records.shown(wanted)
                    let name = signature.parameters.get(part).value
                    self.error(value.token, 'E0307', `Argument {part + 1} expects {shown}, got {self.records.shown(actual)}`,
                               note=`Parameter '{name}' is declared as {shown}`, help=`Pass a value of type {shown}`)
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
                self.argument_type_error(self.call_argument_site(node, value), signature, part, wanted, actual, parent_pool)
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
            let rank = argument_rank(value)
            return kind == 'int64' and rank == 3 ? 2 : rank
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
        if value.kind == 'MapLiteral' and family == 'map':
            # Infer key and value independently, before insertion. This is
            # literal placement, never a conversion of an existing map.
            for entry in value.children:
                if entry.kind != 'MapEntry':
                    return false
                for index in 0..2:
                    if not self.can_place_numeric_literals(wants.get(index), kinds.get(index), entry.children.get(index)):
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
            else if self.literal_arithmetic(value) and value.kind in ['BinaryExpression', 'Parenthesized', 'UnaryExpression']:
                # Check the final value, not each intermediate operand (130 - 3 fits int8).
                if integer_type(target):
                    let fixed = self.integer_constant(value)
                    if fixed is int64:
                        if not fits_integer(target, fixed):
                            self.error(self.signed_choice_site(value, value.token), 'E0380', `Value {fixed} out of range for {target}`)
                            return false
                        self.annotate(value, target, '@junction-number', string(fixed))
                        return true
                # Re-evaluate real literals at the requested precision before rounding.
                if target == 'float64' and actual == 'float32':
                    return self.widen_float_arithmetic(value)
                return self.fit_generic_argument(target, actual, value) == target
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
                    for part in 0..2:
                        if not self.place_numeric_literals(wants.get(part), kinds.get(part), node.children.get(part)):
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
            return self.fit_int8_expression(value.children.get(0), value.token.kind == '-' ? -sign : sign, self.signed_choice_site(value, anchor))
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
        if integer_type(actual) and target != actual and (bit_literal(value) or integer_type(target) and literal_expression(value)):
            return self.place_literal_expression(value, target, actual)
        if target == 'byte' and integer_type(actual) and target != actual and argument_rank(value) >= 2 and self.is_number_operand(value, target):
            return self.adapt_junction_operand(value, actual, target)
        if target == 'int8' and integer_type(actual) and argument_rank(value) >= 2:
            let fits = self.fit_int8_expression(value, 1, value.token)
            if fits is bool:
                if fits and value.kind in ['MatchExpression', 'TernaryExpression'] and not self.place_numeric_literals(target, actual, value):
                    return ''
                return fits ? target : ''
        if target == 'list[int8]' and self.records.base(actual) == 'list' and value.kind == 'ListLiteral':
            for item in value.children:
                if signed_integer_literal(item) is None:
                    return actual
                if not self.fits_narrow_literal('int8', item):
                    return ''
            return self.place_numeric_literals(target, actual, value) ? target : ''
        if (target != actual and self.records.base(target) in ['list', 'array', 'set', 'tuple', 'map'] and
            self.can_place_numeric_literals(target, actual, value)):
            return self.place_numeric_literals(target, actual, value) ? target : ''
        return self.record_numeric_literal(target, actual, value)
