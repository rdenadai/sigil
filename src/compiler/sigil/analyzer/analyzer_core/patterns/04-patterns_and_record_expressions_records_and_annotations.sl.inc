    fn record_literal(self, node: Node, expected: string) -> string:
        let alias = match self.records.alias_type(node.value):
            Ok(kind) => kind
            Err(issue) => self.annotation_issue(issue)
        let kind = (alias != '' ? alias : node.value == 'PipelineError' and not self.records.contains(node.value) ?
                    'sigil_module_3_std_8_language_4_core___PipelineError' : node.value)
        let layout = self.records.get(kind)
        if self.lookup(node.value) >= 0:
            self.skip(node.token)
            return ''
        if layout is RecordLayout:
            if kind == PIPELINE_ERROR_KIND and not self.module_name.starts_with('std.'):
                self.error(node.token, 'E0300', 'A program cannot build a PipelineError',
                           help='Declare a record with a `message`, and return it as an Error')
                return ''
            let enumeration = self.records.owner_of_variant(layout.name)
            if enumeration is EnumLayout:
                if layout.fields.len() == 0:
                    self.error(node.token, 'E0308', `Variant '{layout.source_name}' has no fields`,
                               help=self.variant_construction(layout))
                    return ''
                for field in node.children:
                    if field.kind == 'SpreadExpression':
                        self.error(field.token, 'E0300', `Variant '{layout.source_name}' takes no spread: the variant of a value is known only in a match`,
                                   help='Write each field')
                        return ''
                let parts = layout.source_name.split('.')
                let variant = parts.get(parts.len() - 1)
                let path = node.value.split('.')
                let _ = path.pop()
                let applied = match self.records.alias_type('.'.join(path)):
                    Ok(underlying) => underlying
                    Err(issue) => self.annotation_issue(issue)
                let placed = self.expected_enum(applied == '' ? expected : applied, enumeration)
                let construction = node
                let count = node.children.len()
                if count > 0 and node.children.get(count - 1).kind == 'TypeArguments':
                    let written = node.children.get(count - 1)
                    let explicit = self.explicit_arguments(node, layout, written)
                    if explicit == '':
                        return ''
                    placed := self.records.apply_type(enumeration.name, self.records.arguments(explicit))
                    let fields: list[Node] = []
                    for index in 0..(count - 1):
                        fields.append(node.children.get(index))
                    construction := Node(node.kind, node.value, node.token, fields)
                let arguments = placed == '' ? None : self.records.variant_arguments(enumeration, variant, placed)
                if (placed != '' and not placed.contains('$') and arguments is None and
                    enumeration.variant_results.contains(variant)):
                    let result = enumeration.variant_results.get(variant, '')
                    let _ = self.check_variant_destination(enumeration, variant, result, placed, node.token)
                    return ''
                let hint = arguments is list[string] ? self.records.apply_type(layout.name, arguments) : ''
                let built = self.construct_record(construction, layout, hint)
                if built == '':
                    return ''
                let result = self.records.variant_result(enumeration, variant, self.records.arguments(built))
                if not self.check_variant_destination(enumeration, variant, result, placed, node.token):
                    return ''
                if self.records.arguments(result).contains('Unknown'):
                    self.open_variants.append(self.open_variant(layout, enumeration, result, node.token))
                self.annotate(node, result, variant=variant)
                return result
            if node.value.contains('.'):
                # The reference compiler builds a record only from a plain name, and the native one agrees.
                let parts = layout.source_name.split('.')
                let plain = parts.get(parts.len() - 1)
                self.error(node.token, 'E0438', `'{node.value}' is not a plain name`,
                           help=`A record literal takes a plain name: import '{plain}' by name to build it`)
                return ''
            return self.construct_record(node, layout, alias == '' ? expected : alias)
        let enumeration = self.records.enum_type(node.value)
        if enumeration is EnumLayout:
            self.error(node.token, 'E0300', `'{node.value}' is an enum: a value needs one of its variants`,
                       note=self.variant_names(enumeration), help=self.enum_construction(enumeration))
            return ''
        let names = node.value.split('.')
        if names.len() > 1:
            let variant = names.pop() ?? ''
            let owner = self.records.enum_type('.'.join(names))
            if owner is EnumLayout:
                self.error(node.token, 'E0362', `Enum '{owner.source_name}' has no variant '{variant}'`,
                           help=self.variant_names(owner))
                return ''
        if (names.len() == 1 and self.unresolved_name(node.value) or
            names.len() > 1 and self.module_paths.get(names.get(0)) is None and self.lookup(names.get(0)) < 0 and self.unresolved_name(names.get(0))):
            self.error(node.token, 'E0361', `Unknown record '{node.value}'`)
        else:
            self.skip(node.token)
        return ''

    fn expected_enum(self, expected: string, enumeration: EnumLayout) -> string:
        return self.expected_nominal(expected, enumeration.name)

    fn expected_nominal(self, expected: string, name: string) -> string:
        let placed = self.records.base(expected) == 'Option' ? self.records.arguments(expected).get(0) : expected
        if self.records.base(placed) == 'Union':
            let candidate = ''
            for member in self.records.arguments(placed):
                if self.records.base(member) == name:
                    # Two instantiations of the same type need explicit arguments.
                    if candidate != '':
                        return ''
                    candidate := member
            return candidate
        return self.records.base(placed) == name ? placed : ''

    fn open_variant(self, layout: RecordLayout, enumeration: EnumLayout, result: string, token: Token) -> OpenVariant:
        let arguments: list[string] = []
        for kind in self.records.arguments(result):
            arguments.append(kind == 'Unknown' ? 'int32' : self.records.shown(kind, source_types=true))
        let example = `{enumeration.source_name}[{', '.join(arguments)}]`
        let label = layout.source_name
        let variant = label.split('.').pop() ?? label
        let advice = ''.join(['Give it a type, as in `let empty: ', example, ' = ', label, '`'])
        if layout.fields.len() > 0:
            advice := ''.join(['Give its type arguments: write `', example, '.', variant, '` in place of `', label, '`'])
        return OpenVariant { label: label, token: token, advice: advice }

    fn enum_access(self, node: Node, expected: string, origin: Option[Node] = None) -> Option[string]:
        let owner = node.value
        let member = node.children.get(0)
        let written = node.children.get(node.children.len() - 1)
        let enumeration = self.records.enum_type(owner)
        loop enumeration is None and member.kind == 'ClassMemberAccess' and member.children.len() > 0:
            if member.children.len() == 2 and member.children.get(1).kind == 'TypeArguments':
                written := member.children.get(1)
            else if member.children.len() != 1:
                return None
            owner := `{owner}.{member.value}`
            enumeration := self.records.enum_type(owner)
            member := member.children.get(0)
        if enumeration is EnumLayout:
            let layout = self.records.get(enumeration.records.get(member.value, ''))
            if layout is not RecordLayout:
                self.error(member.token, 'E0362', `Enum '{enumeration.source_name}' has no variant '{member.value}'`,
                           help=self.variant_names(enumeration))
                return ''
            if member.kind == 'CallExpression':
                if layout.fields.len() == 0:
                    self.error(node.token, 'E0308', `Variant '{layout.source_name}' has no fields`,
                               help=self.variant_construction(layout))
                else:
                    self.error(member.token, 'E0302', `Variant '{layout.source_name}' is built with braces`,
                               help=self.variant_construction(layout))
                return ''
            let selector = member.kind == 'ClassMemberAccess' and member.children.len() == 1 ? member.children.get(0) : None
            if selector is None and member.children.len() != 0:
                self.skip(member.token)
                return ''
            if layout.fields.len() != 0:
                self.error(node.token, 'E0302', `Variant '{layout.source_name}' has fields`,
                           help=self.variant_construction(layout))
                return ''
            let placed = selector is None ? self.expected_enum(expected, enumeration) : ''
            let result = placed
            if written.kind == 'TypeArguments':
                let arity = enumeration.generics.names.len()
                if written.children.len() != arity:
                    self.error(node.token, 'E0372', `Variant '{layout.source_name}' expects {arity} type argument(s), got {written.children.len()}`)
                    return ''
                let arguments: list[string] = []
                for argument in written.children:
                    let before = self.errors.len()
                    let kind = self.annotation(argument)
                    if kind == '':
                        if self.errors.len() == before + 1:
                            let problem = self.errors.get(before)
                            if problem.code == 'E0361' and self.lookup(problem.token.value) >= 0:
                                self.errors.set(before, AnalysisIssue { token: argument.token, code: 'E0372',
                                    message: 'Generic type argument must name a type, not a value' })
                        return ''
                    arguments.append(kind)
                if enumeration.generics.bounds.len() != 0:
                    let applied = self.records.apply_type(enumeration.name, arguments)
                    let failure = self.records.type_bound_issue(applied, self.active_generics, node.token)
                    if failure is AnalysisIssue:
                        return self.annotation_issue(failure)
                result := self.records.variant_result(enumeration, member.value, arguments)
            else if result == '' or enumeration.variant_results.contains(member.value):
                let possible = placed == '' ? None : self.records.variant_arguments(enumeration, member.value, placed)
                let arguments = possible ?? []
                if possible is None:
                    for _ in enumeration.generics.names:
                        arguments.append('Unknown')
                result := self.records.variant_result(enumeration, member.value, arguments)
                if self.records.arguments(result).contains('Unknown'):
                    self.open_variants.append(self.open_variant(layout, enumeration, result, node.token))
            if not self.check_variant_destination(enumeration, member.value, result, placed, node.token):
                return ''
            if selector is Node:
                let projected = self.projected_member(member, result, selector, expected)
                if projected != '':
                    self.annotate(member, result, '@enum-receiver', variant=member.value)
                    self.annotate(origin ?? node, projected, '@enum-projection')
                return projected
            self.annotate(origin ?? node, result, variant=member.value)
            return result
        return None

    fn holds_comptime(self, node: Node) -> bool:
        if node.kind == 'ComptimeExpression':
            return true
        for child in node.children:
            if self.holds_comptime(child):
                return true
        return false

    fn resolve_array_lengths(self, node: Node) -> Node:
        if node.kind == 'ArrayLength':
            let operand = node.children.get(0)
            if not self.signature_phase and self.holds_comptime(operand):
                let before = self.errors.len()
                let _ = self.expression_type(operand)
                if self.errors.len() > before and self.errors.get(before).code == 'E0361':
                    let failure = self.errors.get(before)
                    loop self.errors.len() > before:
                        let _ = self.errors.pop()
                    self.error(operand.token, 'E0405', `cannot evaluate this expression: {failure.message}`, note=failure.note)
            if self.pending_integer(operand):
                return Node(node.kind, '?', node.token, node.children)
            let length = self.integer_constant(operand)
            if length is None and self.literal_arithmetic(operand):
                return Node(node.kind, '-1', node.token, node.children)
            return length is None ? node : Node(node.kind, string(length ?? 0), node.token, node.children)
        if node.children.len() == 0 or node.kind not in ['TypeAnnotation', 'TypeNamedArgument', 'TypeRowField']:
            return node
        let parts: list[Node] = []
        let changed = false
        for child in node.children:
            let resolved = self.resolve_array_lengths(child)
            parts.append(resolved)
            changed := changed or resolved is not child
        return changed ? Node(node.kind, node.value, node.token, parts) : node

    fn annotation(self, node: Node, scope: Option[GenericParameters] = None, storage: Option[Token] = None,
                  field: Option[Token] = None) -> string:
        if node.kind == 'ResolvedType':
            return node.value
        if node.kind == 'Unannotated':
            self.annotate(node, 'none')
            return 'none'
        if node.kind == 'GroupedReturnType':
            let kind = self.annotation(node.children.get(0), scope)
            self.annotate(node, kind)
            return kind
        if node.value == 'ARRAY' and node.children.len() == 2:
            let shape = node.children.get(1)
            if shape.kind == 'ArrayLength' and shape.children.len() == 1:
                let expression = shape.children.get(0)
                if expression.kind == 'Identifier' and not self.signature_phase:
                    let index = self.lookup(expression.value)
                    if index == FAILED_BINDING or self.failed_initializers.contains(index):
                        return ''
                if (expression.kind == 'CallExpression' or expression.kind == 'BinaryExpression' and expression.children.get(0).kind == 'Identifier' and
                    self.lookup(expression.children.get(0).value) < 0 and not self.module_number_names.contains(expression.children.get(0).value)) or (expression.kind == 'Identifier' and not self.pending_integer(expression) and self.integer_constant(expression) is None and
                    (not self.signature_phase or self.module_number_names.contains(expression.value))):
                    self.error(node.token, 'E0380', 'Array length must be a non-negative compile-time integer',
                               help=self.comptime_length_help(expression))
                    return ''
        let generics = scope ?? self.active_generics
        let receiver = self.current_class == '' ? '' : self.self_kind
        let result = self.records.annotation(self.resolve_array_lengths(node), generics.names, generics.aliases, receiver)
        let inferred = match result:
            Ok(kind) => self.static_protocol_value(node, kind) ? '' : self.annotated_type(self.gadt_kind(kind), generics, node.token, storage)
            Err(problem) => self.annotation_issue(problem, field)
        self.annotate(node, inferred)
        return inferred

    fn static_protocol_value(self, node: Node, kind: string) -> bool:
        let layout = self.records.protocol_layout(kind)
        if layout is RecordLayout:
            for method in layout.methods.values():
                if method.is_static:
                    let name = layout.source_name
                    self.error(node.token, 'E0386', `Protocol '{name}' has a static method, so it can only be a bound`,
                        note='A value does not carry the type that the static method is called on',
                        help=`Use a type parameter: [T: {name}]`)
                    return true
        let parts = self.records.arguments(kind)
        if parts.len() == node.children.len():
            for index in 0..parts.len():
                if self.static_protocol_value(node.children.get(index), parts.get(index)):
                    return true
        return false

    fn annotated_type(self, kind: string, generics: GenericParameters, token: Token, storage: Option[Token]) -> string:
        let failure = self.records.type_bound_issue(kind, generics, token)
        if failure is AnalysisIssue:
            return self.annotation_issue(failure)
        if self.records.base(kind) != kind and self.classes.get(self.records.base(kind)) is not None and not kind.contains('$'):
            if self.annotated_classes.get(kind) is None:
                self.annotated_classes.set(kind, token)
        # An @repr(C) struct may itself contain pointers. The restriction
        # applies when storing it in a Sigil aggregate or crossing the ABI.
        if not self.records.c_memory_kind(kind) and self.records.stores_c_pointer(kind):
            self.stored_pointer_error('A value', kind, storage ?? token)
            return ''
        return self.checked_collection(kind, token)

    fn annotation_issue(self, problem: AnalysisIssue, field: Option[Token] = None) -> string:
        if problem.code == '':
            self.skip(problem.token)
        else:
            self.error(problem.token, problem.code, problem.message, note=problem.note, help=problem.help)
        # Record layout validation has its own diagnostic in addition to
        # the invalid union member reported at the type annotation.
        if field is Token and problem.rejected_union != '' and not self.records.record_unions_supported(problem.rejected_union, {}):
            self.error(field, 'E0381', 'Record field cannot store unsupported value ABI')
        return ''

    fn explicit_arguments(self, node: Node, layout: RecordLayout, written: Node) -> string:
        let required = layout.generics.names.len()
        let supplied = written.children.len()
        if required != supplied:
            self.error(node.token, 'E0372', `Record '{layout.source_name}' expects {required} type argument(s), got {supplied}`)
            return ''
        let arguments: list[string] = []
        for argument in written.children:
            let kind = self.annotation(argument)
            if kind == '':
                return ''
            arguments.append(kind)
        return self.records.apply_type(layout.name, arguments)

    # A fieldless variant such as Tree.Leaf contributes no type evidence.
    # Check it after fields that can determine the enclosing element type.
    # Only analysis changes order. Code generation visits the source fields.
    fn record_inference_order(self, node: Node, count: int64, generic: bool) -> list[int64]:
        let order = record_argument_order(node.children, count)
        if not generic or count < 2:
            return order
        let early: list[int64] = []
        let deferred: list[int64] = []
        for index in order:
            let value = node.children.get(index).children.get(0)
            if self.needs_collection_context(value):
                deferred.append(index)
                continue
            if value.kind == 'ClassMemberAccess' and value.children.len() == 1:
                let owner = self.records.enum_type(value.value)
                let member = value.children.get(0)
                if (owner is EnumLayout and owner.generics.names.len() > 0 and member.children.len() == 0 and
                    owner.records.contains(member.value) and not owner.variant_results.contains(member.value)):
                    deferred.append(index)
                    continue
            early.append(index)
        for index in deferred:
            early.append(index)
        return early

    fn construct_record(self, node: Node, layout: RecordLayout, expected: string) -> string:
        let count = node.children.len()
        let generic = layout.generics.names.len() > 0
        let member = generic ? self.expected_nominal(expected, layout.name) : ''
        let contextual = member != '' ? member : layout.name
        let explicit = count > 0 and node.children.get(count - 1).kind == 'TypeArguments'
        if explicit:
            let written = node.children.get(count - 1)
            count -= 1
            contextual := self.explicit_arguments(node, layout, written)
            if contextual == '':
                return ''
        let fixed = self.records.bindings(layout, contextual, not explicit)
        let found = self.records.bindings(layout, contextual, not explicit)
        let spread = false
        for index in 0..count:
            let argument = node.children.get(index)
            if argument.kind == 'SpreadExpression':
                spread := true
            else if argument.kind != 'NamedArgument':
                self.skip(argument.token)
                return ''
        let supplied: set[string] = {}
        let field_types: map[int64, string] = {}
        for index in self.record_inference_order(node, count, generic):
            let argument = node.children.get(index)
            let value = argument.children.get(0)
            if argument.kind == 'SpreadExpression':
                let source = self.expression_type(value)
                if source == '':
                    return ''
                if self.records.base(source) != layout.name:
                    self.error(argument.token, 'E0300', 'Record spread requires the same nominal record type')
                    return ''
                if generic:
                    if not self.merge_spread(layout, source, argument, found):
                        return ''
                    field_types.set(index, source)
                continue
            let name = argument.value
            if not spread and supplied.contains(name):
                self.error(argument.token, 'E0360', `Duplicate field '{name}'`)
                return ''
            supplied.add(name)
            let entry = layout.field(name)
            if entry is None:
                if self.records.owner_of_variant(layout.name) is not None:
                    self.unknown_variant_field(argument.token, layout, name, `Unknown field '{name}'`)
                else:
                    self.unknown_record_field(layout, argument, `Unknown field '{name}'`)
                return ''
            if entry is RecordField:
                # Initializers run through generated functions after the full layout
                # is available. Preserve declaration order for inferred field types.
                let caller = self.current_signature
                let inferred = layout.inferred_fields.get(name)
                if (inferred is Token and caller is Signature and caller.token.line < inferred.line and
                    caller.name.starts_with(self.record_initializer_name(layout, '')) and
                    self.records.ordered.contains(layout)):
                    self.error(inferred, 'E0373', `The type of field '{name}' of '{layout.source_name}' is not known yet`,
                               help=`Write the type of '{name}'`)
                    return ''
                let hint = generic ? self.records.substitute(entry.kind, found) : entry.kind
                let gather = (generic and hint.contains('$') and (value.kind == 'RecordLiteral' or
                              value.children.len() > 0 and value.kind in ['ListLiteral', 'MapLiteral', 'SetLiteral', 'TupleLiteral']))
                let unbound = gather or generic and self.open_depth > 0 and hint.contains('$') and self.needs_collection_context(value)
                if gather:
                    self.open_depth += 1
                let actual = self.expression_type(value, unbound ? '' : hint)
                if gather:
                    self.open_depth -= 1
                if actual == '':
                    return ''
                let placed = generic and not self.is_open(actual) ? self.fit_generic_argument(hint, actual, value) : actual
                if placed == '':
                    return ''
                let template = entry.kind
                if generic and self.records.base(template) == 'Option' and placed != 'none' and self.records.base(placed) != 'Option':
                    template := self.records.arguments(template).get(0)
                let empty = generic and value.children.len() == 0 and value.kind in ['ListLiteral', 'MapLiteral', 'SetLiteral'] and hint.contains('$')
                let conflict = generic and not empty and not self.is_open(placed) ? self.records.infer(template, placed, fixed, found) : ''
                if conflict != '':
                    self.error(argument.token, 'E0373', conflict)
                    return ''
                field_types.set(index, placed)
        if not spread:
            for entry in layout.fields:
                if not supplied.contains(entry.name):
                    if not entry.has_default:
                        if self.records.owner_of_variant(layout.name) is not None:
                            self.error(node.token, 'E0302', `Missing required field '{entry.name}'`,
                                       note=`Variant '{layout.source_name}' declares '{entry.name}' without a default`,
                                       help=`Provide a value for '{entry.name}'`)
                        else:
                            self.error(node.token, 'E0302', `Missing required field '{entry.name}'`,
                                       note=`Record '{layout.source_name}' declares '{entry.name}' without a default`,
                                       help=`Provide a value for '{entry.name}'`)
                        return ''
                    let initializer = layout.default_routines.get(entry.name)
                    if initializer is Signature:
                        self.track_blocking_call(node, initializer)
                        self.record_initializer_use(initializer)
                        for required in initializer.inherited_defaults:
                            self.note_omission(node.token, required, initializer)
        if generic and self.open_depth > 0:
            for index in 0..count:
                let actual = field_types.get(index, '')
                if not self.is_open(actual):
                    continue
                let entry = layout.field(node.children.get(index).value)
                if entry is RecordField:
                    let slots: map[string, string] = {}
                    # Empty braces start as an open set. A declared map
                    # supplies the shape even before a sibling fixes K or V.
                    let shape = actual
                    if actual == 'set[@open]' and self.records.base(entry.kind) == 'map':
                        let holes: map[string, string] = {}
                        for parameter in layout.generics.names:
                            let key = `${parameter}`
                            holes.set(key, found.get(key, '@open'))
                        shape := self.records.substitute(entry.kind, holes)
                    let _ = self.records.infer(entry.kind, shape, fixed, slots)
                    for key in slots.keys():
                        if found.get(key) is None or (found.get(key, '') == key and fixed.get(key) is None):
                            found.set(key, slots.get(key, ''))
        let result = generic ? self.finish_specialization(layout, node, found) : layout.name
        if result == '':
            return ''
        if generic:
            let failure = self.records.validate_bounds(layout.generics, found, self.active_generics, node.token)
            if failure is AnalysisIssue:
                return self.annotation_issue(failure)
        for index in 0..count:
            let argument = node.children.get(index)
            let actual = field_types.get(index, '')
            if actual == '':
                continue
            if argument.kind == 'SpreadExpression':
                if actual != result:
                    self.error(argument.token, 'E0300', 'Record spread requires the same specialized type')
                    return ''
                continue
            let entry = layout.field(argument.value)
            if entry is RecordField:
                let target = generic ? self.records.substitute(entry.kind, found) : entry.kind
                if generic:
                    let caller = self.current_signature
                    if target.contains('$') and caller is Signature:
                        if not caller.stored_fields.contains(target):
                            caller.stored_fields.append(target)
                    else if not self.check_record_storage(target, argument.token):
                        return ''
                let value = argument.children.get(0)
                # A bare sibling such as Tree.Leaf initially received the
                # field template. Its type follows the payload inferred later.
                if (self.is_open(target) and actual == entry.kind and value.kind == 'ClassMemberAccess' and
                    value.children.len() == 1 and self.records.enum_type(value.value) is EnumLayout):
                    self.open_literals.set(self.open_literal_site(value), target)
                    actual := target
                if self.is_open(actual):
                    self.close_literal(value, target)
                    actual := self.close_type(actual, target)
                if target == 'int8' and not self.fits_narrow_literal(target, value):
                    return ''
                let placed = generic ? self.record_numeric_literal(target, actual, value) : actual
                if not self.can_store(target, placed, value):
                    let noun = self.records.owner_of_variant(layout.name) is not None ? 'Variant' : 'Record'
                    let wanted = self.records.shown(target, source_types=true)
                    let supplied = self.records.shown(placed, source_types=true)
                    self.error(argument.token, 'E0303', `Cannot assign {supplied} to {wanted}`,
                               note=`{noun} field '{argument.value}' is declared as {wanted}`,
                               help=self.place_help(value, placed, target, `Pass a value of type {wanted}`))
                    return ''
        if not spread and layout.invariants.len() > 0 and self.records.ordered.contains(layout):
            self.known_invariants(node, layout)
        return result

    fn finish_specialization(self, layout: RecordLayout, node: Node, found: map[string, string]) -> string:
        let arguments: list[string] = []
        for parameter in layout.generics.names:
            let concrete = found.get(`${parameter}`, '')
            if concrete == '':
                if self.records.owner_of_variant(layout.name) is not None:
                    arguments.append('Unknown')
                    continue
                self.error(node.token, 'E0373', `Could not infer type parameter '{parameter}'`)
                return ''
            if self.records.stores_c_pointer(concrete):
                self.error(node.token, 'E0338', `Type argument {parameter} of '{layout.source_name}' is {concrete}; a C pointer cannot be a type argument`,
                           help='Pass the C pointer to a function that is not generic')
                return ''
            arguments.append(concrete)
        return self.records.apply_type(layout.name, arguments)

    fn merge_spread(self, layout: RecordLayout, source: string, argument: Node, found: map[string, string]) -> bool:
        let arguments = self.records.arguments(source)
        for index in 0..arguments.len():
            let key = `${layout.generics.names.get(index)}`
            let kind = arguments.get(index)
            let previous = found.get(key, '')
            if previous != '' and previous != kind:
                self.error(argument.token, 'E0300', 'Record spread requires the same specialized type')
                return false
            found.set(key, kind)
        return true

    fn record_numeric_literal(self, target: string, actual: string, value: Node) -> string:
        if target == actual or not numeric_type(target) or not numeric_type(actual):
            return actual
        let rank = argument_rank(value)
        if rank >= 2 and (floating_type(target) or target == 'int64'):
            return target
        if floating_type(target) and compatible(target, actual):
            if target == 'float64' and actual == 'float32' and rank == 1:
                if self.literal_arithmetic(value) and value.kind in ['BinaryExpression', 'Parenthesized', 'UnaryExpression']:
                    return self.widen_float_arithmetic(value) ? target : ''
                let _ = self.adapt_junction_operand(value, actual, target)
            return target
        return actual

    fn literal_field_default(self, node: Node) -> bool:
        if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
            let owner = node.value
            let member = node.children.get(0)
            loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
                owner := `{owner}.{member.value}`
                member := member.children.get(0)
            return member.kind == 'ClassMemberAccess' and member.children.len() == 0 and self.records.enum_type(owner) is EnumLayout
        let constructor = self.records.class_types.get(node.value, '')
        let value_constructor = node.kind == 'CallExpression' and (
            self.records.persistent_collection(constructor) or self.records.standard_value_class(constructor))
        if node.kind == 'CallExpression' and node.value not in ['Ok', 'Err'] and not value_constructor:
            return false
        if node.kind == 'CastExpression':
            let target = type_name(node.token.kind)
            if target not in ['byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64'] or node.children.len() != 1:
                return false
        if node.kind not in ['IntegerLiteral', 'FloatLiteral', 'StringLiteral', 'BooleanLiteral', 'NoneLiteral',
            'ByteLiteral', 'CharLiteral', 'ListLiteral', 'ArrayLiteral', 'TupleLiteral', 'SetLiteral',
            'MapLiteral', 'MapEntry', 'Parenthesized', 'BinaryExpression', 'LogicalExpression', 'RangeExpression',
            'UnaryExpression', 'CallExpression', 'CastExpression']:
            return false
        if node.kind == 'UnaryExpression' and node.token.kind not in ['-', 'NOT', '~']:
            return false
        for child in node.children:
            if value_constructor and child.kind == 'TypeArguments':
                continue
            if not self.literal_field_default(child):
                return false
        return true

    fn define_record(self, node: Node, layout: RecordLayout) -> None:
        for member in node.children:
            if member.kind == 'TypeParameters':
                continue
            if member.kind == 'ContractClause' and member.value == 'invariant':
                if layout.c_layout:
                    self.error(member.token, 'E0400', 'C code can build a value of a @repr(C) record, so it has no invariant')
                    return
                layout.invariants.append(member)
                continue
            if member.kind != 'RecordField':
                self.skip(member.token)
                return
            if layout.field(member.value) is not None:
                let noun = self.records.owner_of_variant(layout.name) is None ? 'record' : 'variant'
                self.error(member.token, 'E0360', `Duplicate {noun} field '{member.value}'`)
                return
            if member.children.len() == 0:
                self.error(member.token, 'E0373', `Record field '{member.value}' requires a type or default value`)
                return
            let first = member.children.get(0)
            let written = first.kind == 'TypeAnnotation'
            if written and self.reject_row_fields(first, 'record'):
                return
            let kind = written ? self.annotation(first, layout.generics, field=member.token) : ''
            if written and kind == '':
                return
            let has_default = not written or member.children.len() == 2
            if has_default:
                let initializer = member.children.get(written ? 1 : 0)
                if kind.contains('$'):
                    let variant = self.records.enum_type(layout.source_name.split('.').get(0)) is not None
                    let noun = variant ? 'variant' : 'record'
                    self.error(member.token, 'E0372', `Generic {noun} field default for '{member.value}' cannot depend on a type parameter`)
                    return
                if self.literal_field_default(initializer):
                    if not kind.contains('.refined.'):
                        kind := self.literal_default_type(layout, member, initializer, kind)
                        if kind == '':
                            return
                else:
                    if layout.c_layout:
                        self.skip(initializer.token)
                        return
                    if written:
                        self.generate_record_initializer(layout, member, [first], initializer)
                    else:
                        kind := self.expression_type(initializer)
                        if kind == '':
                            return
                        self.generate_record_initializer(layout, member, [], initializer)
                        self.inferred_initializers.set(self.record_initializer_name(layout, member.value), kind)
                if not written:
                    layout.inferred_fields.set(member.value, member.token)
                layout.defaults.set(member.value, initializer)
            if not self.records.record_unions_supported(kind, {}):
                let noun = self.records.owner_of_variant(layout.name) is None ? 'Record' : 'Variant'
                self.error(member.token, 'E0381', `{noun} field cannot store unsupported value ABI`)
                return
            let unsupported = self.records.unsupported_record_class(kind)
            if unsupported != '':
                let noun = self.records.owner_of_variant(layout.name) is None ? 'Record' : 'Variant'
                self.error(member.token, 'E0381', `{noun} field cannot store '{self.records.shown(unsupported, source_types=true)}'`)
                return
            if not layout.c_layout and self.records.stores_c_pointer(kind):
                self.stored_pointer_error(`Field '{member.value}' of '{layout.source_name}'`, kind, node.token)
                return
            layout.add(RecordField { name: member.value, kind: kind, has_default: has_default })
        if layout.c_layout:
            self.validate_c_record(node, layout)

    fn literal_default_type(self, layout: RecordLayout, member: Node, initializer: Node, kind: string) -> string:
        let actual = self.expression_type(initializer, kind)
        if kind == '' or actual == '':
            return actual
        if not self.can_store(kind, actual, initializer):
            let noun = self.records.owner_of_variant(layout.name) is not None ? 'Variant' : 'Record'
            self.error(member.token, 'E0303', `Cannot assign {self.records.shown(actual, source_types=true)} to {self.records.shown(kind, source_types=true)}`,
                       note=`{noun} field '{member.value}' is declared as {self.records.shown(kind, source_types=true)}`,
                       help=self.place_help(initializer, actual, kind, `Provide a value of type {self.records.shown(kind, source_types=true)}`))
            return ''
        return kind

    # Layout registration knows the field type but not all the functions
    # and module constants used by its predicate. Prove the literal once,
    # when the declaration is visited in source order.
    fn check_refined_defaults(self, node: Node) -> None:
        let layout = self.records.get(node.value)
        if layout is not RecordLayout:
            return
        for member in node.children:
            if member.kind != 'RecordField' or member.children.len() != 2:
                continue
            let field = layout.field(member.value)
            let initializer = member.children.get(1)
            if field is RecordField and field.kind.contains('.refined.') and self.literal_field_default(initializer):
                if self.literal_default_type(layout, member, initializer, field.kind) == '':
                    return

    fn generate_record_initializer(self, layout: RecordLayout, member: Node, kind: list[Node], initializer: Node) -> None:
        let anchor = member.token
        let name = self.record_initializer_name(layout, member.value)
        let returned = Node('ReturnStatement', '', initializer.token, [initializer])
        self.generated_functions.append(Node('FunctionDeclaration', name, anchor, [
            Node('Parameters', '++', anchor, []),
            Node('ReturnType', '', anchor, kind),
            Node('Block', '', anchor, [returned]),
            Node('TypeParameters', '', anchor, []),
            Node('EffectList', '', anchor, []),
        ]))

    fn record_initializer_name(self, layout: RecordLayout, field: string) -> string:
        return record_static_name(layout.source_name, `field_default.{field}`)

    fn bind_record_initializers(self) -> None:
        for layout in self.records.ordered:
            for field in layout.fields:
                if not field.has_default:
                    continue
                let name = self.record_initializer_name(layout, field.name)
                let index = self.functions.get(name, -1)
                if index >= 0:
                    let routine = self.signatures.get(index)
                    # Keep a shared set for callers checked before the initializer.
                    let required: set[string] = {}
                    routine.inherited_defaults.append(required)
                    layout.default_routines.set(field.name, routine)

    # A dependency exists only when a literal actually omits the field.
    # A spread or an explicitly supplied value must not create an edge.
    fn record_initializer_use(self, initializer: Signature) -> None:
        let caller = self.current_signature
        if caller is not Signature or not caller.name.starts_with('.record.') or not caller.name.contains('.field_default.'):
            return
        if initializer.module_name != self.module_name:
            return
        let dependencies = self.initializer_dependencies.get(caller.name, [])
        dependencies.append(initializer.name)
        self.initializer_dependencies.set(caller.name, dependencies)

    fn check_initializer_cycles(self) -> None:
        if self.initializer_dependencies.len() == 0:
            return
        for layout in self.records.ordered:
            for field in layout.fields:
                let initial = layout.default_routines.get(field.name)
                if initial is not Signature or initial.module_name != self.module_name:
                    continue
                let work = self.initializer_dependencies.get(initial.name, []).clone()
                let seen: set[string] = {}
                loop work.len() > 0:
                    let next = work.get(work.len() - 1)
                    let _ = work.pop()
                    if next == initial.name:
                        let owner = layout.source_name
                        self.error(initial.token, 'E0379', `The default of field '{field.name}' of '{owner}' needs itself`,
                                   note='A record or variant built without the field evaluates its default again, without an end',
                                   help=`Use a default that does not build '{owner}', or remove it`)
                        return
                    if seen.add(next):
                        for dependency in self.initializer_dependencies.get(next, []):
                            work.append(dependency)
