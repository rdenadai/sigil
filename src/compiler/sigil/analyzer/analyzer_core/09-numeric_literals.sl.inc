    fn declares_literal_value(self, node: Node) -> bool:
        if node.kind == 'NumericValuePlaceholder':
            return true
        for child in node.children:
            if self.declares_literal_value(child):
                return true
        return false

    fn numeric_needs_values(self, node: Node) -> bool:
        if node.kind == 'Identifier':
            return true
        for child in node.children:
            if self.numeric_needs_values(child):
                return true
        return false

    # Walk source templates before substituting synthetic positions. A
    # cycle is diagnosed at the edge back into the active expansion.
    fn numeric_dependencies(self, node: Node, templates: map[string, Node],
                            active: set[string], completed: set[string]) -> bool:
        if node.kind == 'CustomNumericLiteral':
            let parsed = self.numeric_payload(node)
            if parsed is None:
                self.skip(node.token)
                return false
            let (_, _, suffix) = parsed ?? ('', '', '')
            if active.contains(suffix):
                self.error(node.token, 'E0379', `Recursive numeric literal expansion for suffix '{suffix}'`)
                return false
            let template = templates.get(suffix)
            if template is Node and not completed.contains(suffix):
                active.add(suffix)
                if not self.numeric_dependencies(template, templates, active, completed):
                    return false
                let _ = active.remove(suffix)
                completed.add(suffix)
            return true
        for child in node.children:
            if not self.numeric_dependencies(child, templates, active, completed):
                return false
        return true

    fn check_numeric_dependencies(self, nodes: list[Node]) -> bool:
        let templates: map[string, Node] = {}
        for node in nodes:
            if node.kind == 'LiteralDeclaration':
                templates.set(node.value, node.children.get(1))
        let completed: set[string] = {}
        for node in nodes:
            if node.kind == 'LiteralDeclaration' and not completed.contains(node.value):
                if not self.numeric_dependencies(node.children.get(1), templates, {node.value}, completed):
                    return false
                completed.add(node.value)
        return true

    fn declare_numeric_literal(self, node: Node) -> None:
        let suffix = node.value
        let location = Token { ...node.children.get(2).token, end_column: 0 }
        if suffix == 'i':
            self.error(Token { ...node.token, end_column: 0 }, 'E0383', 'Numeric literal suffix \'i\' is reserved for complex literals')
        else if self.numeric_literals.get(suffix) is not None:
            self.error(location, 'E0360', `Numeric literal suffix '{suffix}' already declared or imported`)
        else if not self.declares_literal_value(node.children.get(1)):
            self.errors.append(AnalysisIssue { token: location, code: 'E0383',
                                               message: 'Numeric literal conversion must contain \'$value\'' })
        else:
            let known = self.errors.len()
            let declared = self.annotation(node.children.get(0), self.empty_generics)
            if declared == '':
                if self.errors.len() > known and self.errors.get(known).message.starts_with('Unknown type '):
                    let failure = self.errors.get(known)
                    let _ = self.errors.pop()
                    self.error(Token { ...node.token, end_column: 0 }, 'E0361', `Unknown result type for numeric literal suffix '{suffix}'`)
                    self.errors.append(failure)
                return
            let before = self.errors.len()
            let template = self.bind_numeric_names(node.children.get(1))
            if self.errors.len() != before:
                return
            let conversion = Node('NumericTemplate', declared, node.token, [node.children.get(0), template])
            self.numeric_literals.set(suffix, conversion)
            self.validate_numeric_template(conversion)

    fn bind_numeric_names(self, node: Node) -> Node:
        # A conversion expands in a different lexical scope. Retain the
        # provider's identities without exposing private names to the caller.
        let name = node.value
        if node.kind == 'Identifier':
            let index = self.module_names.get(name, -1)
            let binding = index < 0 ? self.imported_values.get(name) : self.bindings.get(index)
            if binding is Binding:
                name := `.literal.{binding.module_name}.{binding.name}`
                self.imported_values.set(name, binding)
            else if self.unresolved_name(name) and not self.functions.contains(name) and not self.imported_functions.contains(name):
                self.error(node.token, 'E0361', `Undefined variable '{name}'`)
        else if node.kind == 'CallExpression':
            let index = self.functions.get(name, -1)
            let helper = index < 0 ? self.imported_functions.get(name) : self.signatures.get(index)
            if helper is Signature:
                name := `.literal.{helper.module_name}.{helper.name}`
                self.imported_functions.set(name, helper)
            else:
                let refinement = self.records.named_refinement(name)
                if refinement is RefinementLayout:
                    # The template may be imported alone or expanded under
                    # a caller-local declaration with the same source name.
                    name := refinement.kind
        let children: list[Node] = []
        for child in node.children:
            children.append(self.bind_numeric_names(child))
        return Node(node.kind, name, node.token, children)

    fn publish_numeric_names(self, node: Node) -> None:
        if node.kind == 'Identifier':
            let binding = self.imported_values.get(node.value)
            if binding is Binding:
                self.exports.numeric_globals.set(node.value, binding)
        else if node.kind == 'CallExpression':
            let helper = self.imported_functions.get(node.value)
            if helper is Signature:
                self.exports.numeric_helpers.set(node.value, helper)
        for child in node.children:
            self.publish_numeric_names(child)

    # Two imports of the same conversion are idempotent. Identical source
    # text from distinct modules still denotes two different conversions.
    numeric_import_origins: map[string, string] = {}

    fn import_numeric_suffix(self, alias: string, item: Node, template: Node, exported: ModuleExports, address: string) -> None:
        let identity = `{address}:{item.value}`
        if alias == 'i':
            self.error(item.token, 'E0383', `Numeric literal suffix 'i' is reserved for complex literals`)
        else if alias == '' or not valid_numeric_suffix(alias):
            self.error(item.token, 'E0383', 'Numeric literal suffix must use identifier characters')
        else if self.numeric_literals.get(alias) is Node:
            if self.numeric_import_origins.get(alias, '') != identity:
                self.error(item.token, 'E0360', `Numeric literal suffix '{alias}' already imported`)
        else:
            self.numeric_import_origins.set(alias, identity)
            self.import_numeric_literal(alias, template, exported)

    fn import_numeric_literal(self, alias: string, template: Node, exported: ModuleExports) -> None:
        self.numeric_literals.set(alias, template)
        self.records.import_type(template.value, exported.layouts)
        for name in exported.numeric_helpers.keys():
            let helper = exported.numeric_helpers.get(name)
            if helper is Signature:
                self.import_signature_types(helper, exported.layouts)
                self.imported_functions.set(name, helper)
        for name in exported.numeric_globals.keys():
            let binding = exported.numeric_globals.get(name)
            if binding is Binding:
                self.records.import_type(binding.type_name, exported.layouts)
                self.imported_values.set(name, binding)

    fn closed_numeric_conversion(self, node: Node) -> bool:
        # Only expand direct helper calls when the declaration is available
        # in the defining module and no local would capture the reference.
        if node.kind == 'CallExpression':
            if self.imported_functions.get(node.value) is None and self.records.refinements.get(node.value) is None:
                return false
        else if node.kind == 'Identifier':
            return self.imported_values.get(node.value) is not None
        else if node.kind not in ['MatchExpression', 'MatchArm', 'WildcardPattern', 'TypeArguments', 'TypeAnnotation', 'NumericValuePlaceholder', 'IntegerLiteral', 'FloatLiteral', 'StringLiteral',
                             'ComplexLiteral', 'CastExpression', 'StringTemplate', 'TemplateText',
                             'BooleanLiteral', 'NoneLiteral', 'CharLiteral', 'ByteLiteral', 'Parenthesized',
                             'UnaryExpression', 'BinaryExpression', 'RecordLiteral', 'TupleLiteral', 'NamedArgument', 'TernaryExpression']:
            return false
        for child in node.children:
            if not self.closed_numeric_conversion(child):
                return false
        return true

    fn numeric_payload(self, node: Node) -> Option[tuple[string, string, string]]:
        # The lexer supplies one already validated numeric token. Keep the
        # greedy base/exponent portion and preserve the spelling of the suffix.
        let pattern = regex.compile(r'^(0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+|[0-9][0-9_]*(\.[0-9_]*)?([eE][+-]?[0-9][0-9_]*)?)(.+)$')
        let parsed = pattern.find(node.value)
        if parsed is regex.Match:
            let value = parsed.get(1) ?? ''
            let suffix = parsed.get(4) ?? ''
            if value != '' and valid_numeric_suffix(suffix):
                let prefixed = value.slice(0, min(value.len(), 2)).lower() in ['0x', '0o', '0b']
                let real = not prefixed and (value.contains('.') or value.lower().contains('e'))
                return (real ? 'FloatLiteral' : 'IntegerLiteral', value, suffix)
        return None

    fn expand_numeric_template(self, template: Node, payload: Node, negative: bool, offset: int64) -> Node:
        let token = Token { ...template.token, line: template.token.line + offset }
        if template.kind == 'NumericValuePlaceholder':
            let number = Node(payload.kind, payload.value, Token { ...token, kind: payload.token.kind, value: payload.value }, [])
            if not negative:
                return number
            let sign = Token { ...token, kind: '-', value: '-' }
            return Node('UnaryExpression', '-', sign, [number])
        let children: list[Node] = []
        for child in template.children:
            children.append(self.expand_numeric_template(child, payload, negative, offset))
        return Node(template.kind, template.value, token, children)

    fn numeric_conversion(self, template: Node, payload: Node, negative: bool) -> Node:
        let lines = self.exports.contract_lines.len() + 1
        let offset = lines + self.generated_positions
        self.generated_positions += lines
        return self.expand_numeric_template(template, payload, negative, offset)

    # Expansion positions keep annotations distinct, but a delayed
    # overflow must still reference the original token. A duplicated
    # $value therefore only reports once at the suffix's source location.
    fn numeric_float_origins(self, template: Node, expanded: Node, written: Token, declared: string) -> None:
        if self.large_floats.len() == 0:
            return
        if template.kind in ['NumericValuePlaceholder', 'FloatLiteral']:
            let payload = expanded.kind == 'UnaryExpression' ? expanded.children.get(0) : expanded
            let key = purity_site(payload)
            let entry = self.large_floats.get(key)
            if entry is LargeFloat:
                let site = template.kind == 'NumericValuePlaceholder' ? written : template.token
                self.large_floats.set(key, LargeFloat { ...entry, token: site, explicit: entry.explicit or floating_type(declared) })
            return
        for index in 0..template.children.len():
            self.numeric_float_origins(template.children.get(index), expanded.children.get(index), written, declared)

    fn numeric_conversion_type(self, expanded: Node, declared: string, location: Token) -> string:
        let first_error = self.errors.len()
        let initial_missing = self.unsupported
        let actual = self.expression_type(expanded, declared)
        for index in first_error..self.errors.len():
            let issue = self.errors.get(index)
            self.errors.set(index, AnalysisIssue { ...issue, token: location })
        if initial_missing is None and self.unsupported is not None:
            self.unsupported := location
        if actual == '':
            return ''
        if not self.can_store(declared, actual, expanded):
            self.error(location, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(declared)}`)
            return ''
        return declared

    fn validate_numeric_template(self, declaration: Node) -> None:
        let template = declaration.children.get(1)
        if not self.closed_numeric_conversion(template):
            self.skip(declaration.token)
            return
        let declared = declaration.value
        if declared == '':
            return
        let before = self.errors.len()
        let previous = self.unsupported
        let issue: Option[AnalysisIssue] = None
        for family in ['IntegerLiteral', 'FloatLiteral']:
            let value = family == 'IntegerLiteral' ? '1' : '1.0'
            let token = Token { ...declaration.token, kind: family == 'IntegerLiteral' ? 'INTEGER' : 'FLOAT', value: value }
            let payload = Node(family, value, token, [])
            let expanded = self.numeric_conversion(template, payload, false)
            let checked = self.numeric_conversion_type(expanded, declared, template.token)
            self.numeric_float_origins(template, expanded, token, declared)
            if checked != '' and self.errors.len() == before and self.unsupported == previous:
                return
            if issue is None and self.errors.len() > before:
                issue := self.errors.get(before)
            loop self.errors.len() > before:
                let _ = self.errors.pop()
            self.unsupported := previous
        if issue is AnalysisIssue:
            self.errors.append(issue)
        else:
            self.skip(declaration.token)

    fn custom_numeric_type(self, origin: Node, written: Node, negative: bool) -> string:
        let parsed = self.numeric_payload(written)
        if parsed is None:
            self.skip(written.token)
            return ''
        let (family, text, suffix) = parsed ?? ('', '', '')
        let declaration = self.numeric_literals.get(suffix)
        if declaration is not Node:
            self.error(written.token, 'E0361', `Unknown numeric literal suffix '{suffix}'`)
            return ''
        let template = declaration.children.get(1)
        if not self.closed_numeric_conversion(template):
            self.skip(written.token)
            return ''
        if family == 'IntegerLiteral':
            let magnitude = integer_literal(text)
            let limit: int64 = negative ? 2147483648 : 2147483647
            if magnitude is None or (magnitude ?? 0) > limit:
                let shown = negative ? `-{text}` : text
                self.error(written.token, 'E0380', `Value {shown} out of range for int32`)
                return ''
        let declared = declaration.value
        if declared == '':
            return ''
        let site = constant_site(origin)
        let cached = self.numeric_expansions.get(site)
        if cached is Node:
            return cached.value
        let token = Token { ...written.token, kind: family == 'FloatLiteral' ? 'FLOAT' : 'INTEGER' }
        let payload = Node(family, text, token, [])
        let expanded = self.numeric_conversion(template, payload, negative)
        let checked = self.numeric_conversion_type(expanded, declared, origin.token)
        self.numeric_float_origins(template, expanded, written.token, declared)
        if checked != '':
            self.numeric_expansions.set(site, Node('NumericExpansion', declared, origin.token, [expanded]))
        return checked
