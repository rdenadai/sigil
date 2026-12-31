    fn install_refinement_error(self, nodes: list[Node]) -> None:
        let standard = self.modules.get('std.language.refinement')
        if standard is not ModuleExports:
            return
        let kind = standard.record_types.get('RefinementError', '')
        if kind == '':
            return
        self.records.import_named_type(REFINEMENT_ISSUE, kind, standard.layouts)
        if self.imported_name('RefinementError'):
            return
        for node in nodes:
            if node.value == 'RefinementError':
                return
        self.records.import_alias('RefinementError', kind, standard.layouts)

    fn refinement_symbol(self, layout: RefinementLayout, method: string) -> string:
        return `.refinement.{layout.canonical}.{method}`

    fn predicate_owner(self, name: string) -> string:
        if name.starts_with('.refinement.') and name.ends_with('.predicate'):
            for layout in self.records.refinements.values():
                if self.refinement_symbol(layout, 'predicate') == name:
                    return layout.source_name
        return ''

    fn refinement_clause_text(self, node: Node) -> string:
        let clause = self.precondition_excerpt(node.children.get(1), self.exports.contract_lines)
        return clause.starts_with('where ') ? clause.slice(6, clause.len()) : clause

    fn refinement_pattern_declares(self, node: Node, name: string) -> bool:
        if node.kind in ['IdentifierPattern', 'RestPattern', 'ShorthandPattern'] and node.value == name:
            return true
        for child in node.children:
            if self.refinement_pattern_declares(child, name):
                return true
        return false

    fn refinement_functions(self, nodes: list[Node]) -> list[Node]:
        let generated: list[Node] = []
        let definitions: list[RefinementLayout] = []
        let builtin_length = not self.imported_name('len')
        for node in nodes:
            if node.value == 'len' or (node.kind == 'DestructuringDeclaration' and self.refinement_pattern_declares(node.children.get(1), 'len')):
                builtin_length := false
        for node in nodes:
            if node.kind == 'RefinementDeclaration':
                let written = contract_write(node.children.get(1).children.get(0))
                if written is PurityFailure:
                    let tick = '`'
                    self.error(written.token, written.code,
                        `The {tick}where{tick} clause of '{node.value}' must be pure but {written.description}`,
                        help='A contract only reads values, so do this work outside of it')
                    return generated
                let layout = self.records.named_refinement(node.value)
                if layout is RefinementLayout:
                    layout.clause := self.refinement_clause_text(node)
                    layout.builtin_length := builtin_length
                    definitions.append(layout)
        for layout in definitions:
            for routine in self.refinement_node_functions(layout):
                generated.append(routine)
        return generated

    fn refinement_node_functions(self, layout: RefinementLayout) -> list[Node]:
        let declaration = layout.node
        if not self.records.named_type(REFINEMENT_ISSUE):
            self.skip(declaration.token)
            return []
        let raw = refinement_storage(layout.kind)
        let raw_alias = self.refinement_symbol(layout, 'base')
        self.records.import_named_type(raw_alias, raw, self.records)
        let names = {'GeneratedBase': raw_alias, 'GeneratedRefined': layout.source_name, 'GeneratedRefinementError': REFINEMENT_ISSUE,
                     'refinement_predicate': self.refinement_symbol(layout, 'predicate'),
                     'refinement_from': self.refinement_symbol(layout, 'from'),
                     'refinement_parse': self.refinement_symbol(layout, 'parse')}
        let originals: map[string, Node] = {'refinement_condition': declaration.children.get(1).children.get(0)}
        let source = [
            'pure fn refinement_predicate(value: GeneratedBase) -> bool:',
            '    return refinement_condition',
            '',
            'pure fn refinement_from(value: GeneratedBase) -> Result[GeneratedRefined, GeneratedRefinementError]:',
        ]
        let checks: list[RefinementLayout] = [layout]
        let immediate_base = self.records.refinements.get(layout.parent)
        let parent = immediate_base
        loop parent is RefinementLayout:
            checks.append(parent)
            parent := self.records.refinements.get(parent.parent)
        let index = checks.len()
        loop index > 0:
            index -= 1
            let part = checks.get(index)
            let predicate = self.refinement_symbol(part, 'predicate')
            let name = `refinement_check{index}`
            let imported = part.predicate
            if imported is Signature:
                self.imported_functions.set(predicate, imported)
            names.set(name, predicate)
            let reason = `refinement_message{index}`
            let explanation = `requires {part.clause}`.replace('\\', '\\\\').replace('\'', '\\\'')
            originals.set(reason, Node('StringLiteral', explanation, declaration.token, []))
            source.append(`    if not {name}(value):`)
            source.append(`        return Err(GeneratedRefinementError \{ type_name: '{layout.source_name}', message: {reason} \})`)
        let checked = Node('Identifier', 'value', declaration.token, [])
        originals.set('refinement_verified', Node('VerifiedRefinement', layout.kind, declaration.token, [checked]))
        source.append('    return Ok(refinement_verified)')
        source.append('')
        if numeric_type(raw) or raw in ['bool', 'char', 'string']:
            self.refinement_parse_source(source, names, immediate_base, raw)
        let scanned = scan(source)
        let parsed = Parser(scanned.tokens).parse()
        if scanned.errors.len() != 0 or parsed.errors.len() != 0:
            self.skip(declaration.token)
            return []
        let offset = self.exports.contract_lines.len() + self.generated_positions
        self.generated_positions += source.len() + 1
        let routines: list[Node] = []
        let issue = match self.records.alias_type(REFINEMENT_ISSUE):
            Ok(kind) => kind
            Err(problem) => self.annotation_issue(problem)
        names.set('GeneratedRefinementError', issue)
        for routine in parsed.nodes:
            routines.append(self.derived_source_node(routine, names, originals, offset))
        return routines

    fn refinement_parse_source(self, source: list[string], names: map[string, string], immediate_base: Option[RefinementLayout], raw: string) -> None:
        source.append('pure fn refinement_parse(text: string) -> Result[GeneratedRefined, string]:')
        if immediate_base is RefinementLayout:
            let parser_name = self.refinement_symbol(immediate_base, 'parse')
            let imported = immediate_base.parsing
            if imported is Signature:
                let owner = self.modules.get(imported.module_name)
                if owner is ModuleExports:
                    self.records.import_type(imported.return_type, owner.layouts)
                self.imported_functions.set(parser_name, imported)
            names.set('parse_refinement_base', parser_name)
            source.append('    let parsed_value = try parse_refinement_base(text)')
        else:
            source.append(`    let parsed_value = try {raw}.parse(text)`)
        source.append('    return match refinement_from(parsed_value):')
        source.append('        Ok(result) => Ok(result)')
        source.append('        Err(problem) => Err(`{problem.type_name} {problem.message}`)')

    fn bind_refinement_functions(self, nodes: list[Node]) -> None:
        for node in nodes:
            if node.kind != 'RefinementDeclaration':
                continue
            let layout = self.records.named_refinement(node.value)
            if layout is RefinementLayout:
                let predicate = self.functions.get(self.refinement_symbol(layout, 'predicate'), -1)
                let conversion = self.functions.get(self.refinement_symbol(layout, 'from'), -1)
                let parsing = self.functions.get(self.refinement_symbol(layout, 'parse'), -1)
                if predicate >= 0 and conversion >= 0:
                    layout.predicate := self.signatures.get(predicate)
                    layout.has_default := self.prove_refinement_default(layout)
                    layout.conversion := self.signatures.get(conversion)
                    if parsing >= 0:
                        layout.parsing := self.signatures.get(parsing)

    fn prove_refinement_default(self, layout: RefinementLayout) -> bool:
        # Only inherit a default if the base value proves every condition.
        let raw = refinement_storage(layout.kind)
        if not self.records.has_primitive_static(raw):
            return false
        let value = ConstantValue(raw)
        let current: Option[RefinementLayout] = layout
        loop current is RefinementLayout:
            let proven = raw in ['byte', 'char'] ? None : self.refinement_constant_proof(current, value, for_default=true)
            if proven is not bool or not proven:
                let reason = proven is bool ? 'breaks its condition' : 'is not known to meet its condition'
                layout.default_reason := `The default of {raw} {reason}: {current.source_name} requires {current.clause}`
                return false
            current := self.records.refinements.get(current.parent)
        return true

    fn refinement_member(self, node: Node, member: Node, layout: RefinementLayout, expected: string) -> string:
        if member.kind == 'CallExpression' and member.value in ['lowest', 'highest']:
            let raw = refinement_storage(layout.kind)
            self.error(member.token, 'E0362', `The type '{layout.source_name}' has no '{member.value}'`,
                       note=`The ends of {raw} can break the condition of '{layout.source_name}'`,
                       help=''.join(['Use `', raw, '.', member.value, '()`']))
            return ''
        if member.kind == 'CallExpression' and member.value == 'default':
            if not layout.has_default:
                self.error(member.token, 'E0362', `The type '{layout.source_name}' has no 'default'`, note=layout.default_reason)
                return ''
            if member.children.len() != 0:
                self.error(member.token, 'E0306', `{layout.source_name}.default expects no arguments`)
                return ''
            self.annotate(node, layout.kind, '@refined-default')
            return layout.kind
        if member.kind == 'ClassMemberAccess' and member.children.len() == 0 and member.value in ['from', 'parse']:
            let routine = member.value == 'from' ? layout.conversion : layout.parsing
            if routine is Signature:
                return self.named_function_value(node, routine, expected)
        if member.kind != 'CallExpression' or member.value not in ['from', 'parse']:
            let tick = '`'
            let name = layout.source_name
            self.error(member.token, 'E0362', `The type '{name}' has no member '{member.value}'`,
                       help=`{tick}{name}.from(x){tick} returns a Result, and {tick}{name}(x){tick} stops the program when x is not valid`)
            return ''
        if member.children.len() != 1:
            let action = member.value == 'from' ? 'check' : 'parse'
            self.error(member.token, 'E0306', `'{layout.source_name}.{member.value}' takes one value to {action}`)
            return ''
        let conversion = member.value == 'from' ? layout.conversion : layout.parsing
        if conversion is not Signature:
            self.error(member.token, 'E0362', `The type '{layout.source_name}' has no member '{member.value}'`)
            return ''
        let owner = self.modules.get(conversion.module_name)
        if owner is ModuleExports:
            self.records.import_type(conversion.return_type, owner.layouts)
        let result = self.call_signature(member, conversion, expected)
        self.annotate(node, result, conversion.module_name, conversion.name)
        return result

    fn refinement_target(self, expected: string) -> string:
        let target = expected
        loop self.records.base(target) == 'Option':
            target := self.records.arguments(target).get(0)
        return target

    fn refinement_storage_hint(self, expected: string) -> string:
        if not expected.contains('.refined.'):
            return expected
        let target = self.refinement_target(expected)
        let raw = refinement_storage(target)
        return target == raw ? expected : raw

    fn refinement_real_spelling(self, node: Node) -> Option[string]:
        if node.kind == 'FloatLiteral':
            return node.value
        if node.kind == 'Parenthesized':
            return self.refinement_real_spelling(node.children.get(0))
        if node.kind == 'UnaryExpression' and node.token.kind in ['+', '-']:
            let spelling = self.refinement_real_spelling(node.children.get(0))
            if spelling is string:
                if node.token.kind == '+':
                    return spelling
                return spelling.starts_with('-') ? spelling.slice(1, spelling.len()) : `-{spelling}`
        let whole = signed_integer_literal(node)
        return whole is int64 ? whole.to_string() : None

    fn refinement_literal(self, node: Node, expected: string, actual: string) -> string:
        if actual == '' or node.kind == 'CoalesceExpression' or not expected.contains('.refined.'):
            return actual
        if node.kind == 'ComptimeExpression' and not expected.starts_with('.refined.') and expected != actual:
            let value = self.comptime_values.get(constant_site(node))
            if value is ConstantValue:
                let before = self.errors.len()
                let placed = self.place_constant_part(node, expected, value, 0)
                if placed is ConstantValue:
                    self.comptime_values.set(constant_site(node), placed)
                    return expected
                if self.errors.len() != before:
                    return ''
            else if self.deferred_comptime and self.check_budget.checking and self.can_place_constant_part(expected, actual):
                # The check has no value to prove. A build still visits every
                # part and reports failed predicates before emitting code.
                return expected
        let target = self.refinement_target(expected)
        if self.records.base(target) == 'Union':
            # An unrefined literal may enter exactly one compatible member.
            let selected = ''
            for member in self.records.arguments(target):
                if self.records.accepts(member, actual):
                    return actual
                if refinement_storage(member) == actual:
                    if selected != '':
                        return actual
                    selected := member
            if selected == '':
                return actual
            target := selected
        let layout = self.records.refinements.get(target)
        if layout is not RefinementLayout or self.records.accepts(target, actual) or actual == 'none':
            return actual
        let raw = refinement_storage(target)
        if self.pending_integer(node) and (raw == actual or integer_type(raw) and integer_type(actual)):
            return target
        if node.kind == 'ComptimeExpression' and actual == raw:
            let given = self.comptime_values.get(constant_site(node))
            if given is ConstantValue and given.kind == raw:
                return self.refine_constant_value(node, layout, given)
        if floating_type(raw) and numeric_type(actual):
            let spelling = self.refinement_real_spelling(node)
            if spelling is string:
                let evaluator = ConstantEvaluator({}, {}, self.records, {})
                let written = Node('FloatLiteral', spelling, node.token, [])
                let given = match evaluator.expression(written, {}, raw):
                    Ok(value) => value
                    Err(_) => None
                return self.refine_constant_value(node, layout, given, '@refinement-real', '@check-refinement-real', spelling)
        if actual == raw and ((raw == 'string' and node.kind == 'StringLiteral') or
                             (raw == 'char' and node.kind == 'CharLiteral') or
                             (raw == 'byte' and node.kind == 'ByteLiteral') or
                             (raw == 'bool' and node.kind == 'BooleanLiteral')):
            return self.refine_primitive_literal(node, layout, raw)
        let number = contract_integer(node, {})
        if number is None and integer_type(raw) and integer_type(actual) and self.fixed_integer(node):
            number := self.integer_constant(node)
        if number is None and integer_type(raw) and integer_type(actual) and (self.literal_arithmetic(node) or bit_literal(node)):
            let evaluator = ConstantEvaluator({}, {}, self.records, {})
            number := match evaluator.expression(node, {}, actual):
                Ok(value) => integer_type(value.kind) ? value.number : None
                Err(_) => None
        if (number is int64 and integer_type(raw) and integer_type(actual) and
            (raw == 'byte' ? number >= 0 and number <= 255 : fits_integer(raw, number))):
            let known = {'value': number}
            let given = ConstantValue(raw, number)
            let runtime = false
            let current: Option[RefinementLayout] = layout
            loop current is RefinementLayout:
                let predicate = current.node.children.get(1).children.get(0)
                let folded = contract_truth(predicate, known, {})
                let proof = folded is bool ? folded : self.refinement_constant_proof(current, given)
                if proof is bool and not proof:
                    let actual_clause = current.clause == '' ? self.refinement_clause_text(current.node) : current.clause
                    let note = current is layout ? '' : `The condition is part of '{current.source_name}'`
                    self.error(node.token, 'E0401', `{number} is not a valid {layout.source_name}: requires {actual_clause}`, note=note)
                    return ''
                runtime := runtime or proof is None
                current := self.records.refinements.get(current.parent)
            self.annotate(node, target, runtime ? '@check-refinement-number' : '@refinement-literal', number.to_string())
            return target
        if self.records.accepts(raw, actual):
            let given = self.records.shown(actual, source_types=true)
            self.unchecked_refinement(node.token, given, layout.source_name)
            return ''
        return actual

    fn unchecked_refinement(self, token: Token, given: string, name: string) -> None:
        let tick = '`'
        self.error(token, 'E0300', `Cannot use {given} as {name} without a check`,
                   help=`{tick}{name}(...){tick} stops the program when the value is not valid, and {tick}{name}.from(...){tick} returns a Result`)

    fn refinement_cast(self, node: Node, layout: RefinementLayout, origin: Option[Node] = None) -> string:
        if node.children.len() != 1:
            self.error(node.token, 'E0306', `'{layout.source_name}' takes one value to check`)
            return ''
        let conversion = layout.conversion
        if conversion is not Signature:
            self.skip(node.token)
            return ''
        # A checked cast traps on failure. Its distributed result wraps
        # the refined value, unlike .from which wraps a Result.
        let cast = Signature(node.value, node.token, conversion.parameters, conversion.parameter_types,
                             layout.kind, [], conversion.generics)
        cast.module_name := conversion.module_name
        let actual = self.call_signature(node, cast, '')
        if actual == '':
            return ''
        self.annotate(origin ?? node, actual, '@refinement-cast')
        return actual

    fn checked_junction_update(self, node: Node, target: string, changed: string) -> string:
        if changed != '' and target != changed:
            let supplied = self.records.shown(changed, source_types=true)
            let expected = self.records.shown(target, source_types=true)
            self.error(node.token, 'E0300', `Cannot assign {supplied} to {expected}`)
            return ''
        return changed

    fn refinement_assignment_error(self, kind: string, token: Token) -> string:
        let name = self.records.shown(kind, source_types=true)
        self.error(token, 'E0300', `Cannot assign {refinement_storage(kind)} to {name}`)
        return ''

    fn refine_primitive_literal(self, node: Node, layout: RefinementLayout, raw: string) -> string:
        let evaluator = ConstantEvaluator({}, {}, self.records, {})
        let given = match evaluator.expression(node, {}, raw):
            Ok(value) => value
            Err(_) => None
        return self.refine_constant_value(node, layout, given)

    fn refine_constant_value(self, node: Node, layout: RefinementLayout, given: Option[ConstantValue],
                             proved: string = '@primitive-refinement', checked: string = '@check-refinement-literal',
                             spelling: string = '') -> string:
        let runtime = given is not ConstantValue
        let current: Option[RefinementLayout] = layout
        loop given is ConstantValue and current is RefinementLayout:
            let proof = self.refinement_constant_proof(current, given)
            if proof is bool and not proof:
                let clause = current.clause == '' ? self.refinement_clause_text(current.node) : current.clause
                let value = node.kind in ['CharLiteral', 'ByteLiteral'] ? 'This value' : self.refinement_constant_description(given)
                let note = current is layout ? '' : `The condition is part of '{current.source_name}'`
                self.error(node.token, 'E0401', `{value} is not a valid {layout.source_name}: requires {clause}`, note=note)
                return ''
            runtime := runtime or proof is None
            current := self.records.refinements.get(current.parent)
        self.annotate(node, layout.kind, runtime ? checked : proved, spelling)
        return layout.kind
