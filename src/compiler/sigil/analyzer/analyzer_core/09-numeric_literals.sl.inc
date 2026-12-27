    fn declares_literal_value(self, node: Node) -> bool:
        if node.kind == 'NumericValuePlaceholder':
            return true
        for child in node.children:
            if self.declares_literal_value(child):
                return true
        return false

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
            self.numeric_literals.set(suffix, node)
            self.validate_numeric_template(node)

    fn closed_numeric_conversion(self, node: Node) -> bool:
        # These nodes have no names to capture from the caller. Record names
        # identify types and NamedArgument children are field initializers.
        if node.kind not in ['NumericValuePlaceholder', 'IntegerLiteral', 'FloatLiteral', 'StringLiteral',
                             'BooleanLiteral', 'NoneLiteral', 'CharLiteral', 'ByteLiteral', 'Parenthesized',
                             'UnaryExpression', 'BinaryExpression', 'RecordLiteral', 'NamedArgument', 'TernaryExpression']:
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
        let declared = self.annotation(declaration.children.get(0), self.empty_generics)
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
        let declared = self.annotation(declaration.children.get(0), self.empty_generics)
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
        if checked != '':
            self.numeric_expansions.set(site, Node('NumericExpansion', declared, origin.token, [expanded]))
        return checked
