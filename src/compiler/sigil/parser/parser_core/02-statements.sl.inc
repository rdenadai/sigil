    fn statement(self, function_body: bool, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.peek()
        # Bounds the recursion of the parser; depth_issue applies the limit of the tree.
        if depth >= MAX_TREE_DEPTH:
            return Err(self.expression_depth_issue(token))
        if token.kind == '@':
            return self.decorated(function_body, depth)
        if token.kind == 'IDENTIFIER' and token.value == 'unsafe' and self.tokens.get(self.position + 1).kind == ':':
            let _ = self.advance()
            self.unsafe_depth += 1
            let parsed = self.block(token, function_body, depth)
            self.unsafe_depth -= 1
            return Ok(Node('UnsafeBlock', '', token, try parsed))
        if token.kind == 'IDENTIFIER' and token.value == 'extern' and self.tokens.get(self.position + 1).kind == 'STRING':
            let top_level = self.layout_depth == 0
            let declaration = try self.extern_decl(depth)
            if not top_level:
                let message = self.unsafe_depth > 0 ? 'extern declarations cannot appear inside \'unsafe:\'' : 'extern declarations are only allowed at module top level'
                return Err(ParseIssue { message: message, token: token })
            return Ok(declaration)
        if token.kind == 'IDENTIFIER' and token.value == 'test' and self.tokens.get(self.position + 1).kind == 'STRING':
            return self.test_decl(depth)
        if token.kind == 'RECORD':
            return self.record_decl()
        if token.kind == 'CLASS' or token.kind == 'ABSTRACT' or token.kind == 'PROTOCOL' or token.kind == 'EFFECT':
            return self.class_like(depth)
        if token.kind == 'ENUM':
            return self.enum_decl()
        if token.kind == 'TYPE':
            return self.type_declaration()
        # The module graph checks placement after the entire file parses.
        if token.kind == 'MODULE':
            return self.module_declaration()
        if token.kind == 'IMPORT' or token.kind == 'FROM':
            return self.import_statement()
        if token.kind == 'EXPORT':
            return self.export_declaration(depth)
        if token.kind == 'LITERAL':
            let _ = self.advance()
            let suffix = try self.take('IDENTIFIER')
            if not valid_numeric_suffix(suffix.value):
                return Err(ParseIssue { message: 'Numeric literal suffix must use identifier characters', token: suffix })
            let _ = try self.take(':')
            let declared = try self.annotation()
            let _ = try self.take('=')
            let content = try self.expression(1, 0)
            try self.line_end(content)
            return Ok(Node('LiteralDeclaration', suffix.value, token, [declared, content, Node('LiteralSuffix', suffix.value, suffix, [])]))
        if token.kind == 'LINEAR' or token.kind == 'AFFINE':
            let next = self.tokens.get(self.position + 1).kind
            if next == 'LET' or next == 'CONST':
                return self.owned_declaration()
        if token.kind == 'LET' or token.kind == 'CONST':
            return self.variable_decl()
        if token.kind == 'RETURN':
            let _ = self.advance()
            let values: list[Node] = []
            if self.peek().kind != 'NEWLINE' and self.peek().kind != 'EOF' and self.peek().kind != 'DEDENT':
                values.append(try self.expression(1, 0))
            try self.line_end(values.len() == 0 ? None : values.get(0))
            # `abort` is already terminal, so `return` adds nothing.
            if values.len() != 0 and values.get(0).kind == 'AbortExpression':
                return Ok(values.get(0))
            return Ok(Node('ReturnStatement', token.kind, token, values))
        if token.kind == 'YIELD':
            let _ = self.advance()
            let delegated = self.peek().kind == 'FROM'
            if delegated:
                let _ = self.advance()
            if not expression_start(self.peek().kind):
                return Err(ParseIssue { message: 'yield requires a value', token: token })
            let value = try self.expression(1, 0)
            try self.line_end(value)
            let kind = delegated ? 'YieldFromStatement' : 'YieldStatement'
            return Ok(Node(kind, '', token, [value]))
        if self.function_start():
            return self.function_decl(depth)
        if token.kind == 'TRY' and self.tokens.get(self.position + 1).kind == ':':
            return self.try_statement(function_body, depth)
        if token.kind == 'MATCH':
            return self.match_body(true, depth + 1)
        if token.kind == 'IF':
            return self.conditional(function_body, depth)
        if token.kind == 'LOOP':
            let _ = self.advance()
            let condition: list[Node] = []
            if self.peek().kind != ':':
                condition.append(try self.expression(1, 0))
            let body = try self.block(token, function_body, depth, 'loop')
            return Ok(Node('LoopStatement', '', token, [Node('Condition', '', token, condition), Node('Block', '', token, body)]))
        if token.kind == 'FOR':
            let _ = self.advance()
            let start = self.position
            let bindings = [try self.pattern(0, false, destructuring=true)]
            if self.peek().kind == ',':
                let _ = self.advance()
                bindings.append(try self.pattern(0, false, destructuring=true))
            for binding in bindings:
                if not binding_target(binding):
                    return Err(self.loop_binding_issue(binding, start))
            let _ = try self.take('IN')
            let iterable = try self.expression(1, 0)
            let body = try self.block(token, function_body, depth, 'loop')
            return Ok(Node('ForStatement', '', token, [Node('ForBindings', '', token, bindings), iterable, Node('Block', '', token, body)]))
        if token.kind == 'ASSERT':
            let _ = self.advance()
            if not expression_start(self.peek().kind):
                return Err(ParseIssue { message: 'assert requires a condition', token: token })
            let expr = try self.expression(1, 0)
            let end = Node('SourceEnd', '', self.tokens.get(self.position - 1), [])
            try self.line_end(expr)
            return Ok(Node('AssertStatement', token.kind, token, [expr, end]))
        if token.kind == 'BREAK' or token.kind == 'CONTINUE':
            let _ = self.advance()
            try self.line_end()
            let kind = token.kind == 'BREAK' ? 'BreakStatement' : 'ContinueStatement'
            return Ok(Node(kind, token.kind, token, []))
        if self.destructuring_start():
            let binding = self.assignment_pattern()
            if binding.kind != '':
                let op = self.advance()
                let value = try self.expression(1, 0)
                try self.line_end(value)
                return Ok(Node('DestructuringAssignment', '', op, [value, binding]))
        if expression_start(token.kind):
            let expr = try self.expression(1, 0)
            try self.line_end(expr)
            return Ok(expr)
        let reserved = reserved_message(token)
        return Err(ParseIssue { message: reserved != '' ? reserved : 'Unexpected token in expression', token: token })

    fn block(self, owner: Token, function_body: bool, depth: int64, clauses: string = '') -> Result[list[Node], ParseIssue]:
        let _ = try self.take(':')
        let body: list[Node] = []
        if not (try self.open_layout()):
            return Ok(body)
        let block_depth = self.layout_depth
        self.skip_blank_lines()
        loop self.contract_starts(clauses):
            body.append(try self.contract_clause())
            self.skip_blank_lines()
        let clause_count = body.len()
        let malformed = false
        loop self.peek().kind != 'EOF' and self.layout_depth >= block_depth:
            if self.peek().kind == 'DEDENT':
                if self.layout_depth == block_depth:
                    break
                let _ = self.advance()
                self.skip_blank_lines()
                continue
            if self.peek().kind == 'INDENT' or self.layout_depth > block_depth:
                if not malformed:
                    self.skip_unexpected_indentation(block_depth)
                    self.skip_blank_lines()
                    continue
                if self.peek().kind == 'INDENT':
                    let _ = self.advance()
                    self.skip_blank_lines()
                    continue
            else:
                malformed := false
            let before = self.position
            let first = self.peek()
            let parsed = self.statement(function_body, depth + 1)
            match parsed:
                Ok(node) => body.append(node)
                Err(issue) => self.reported.append(issue)
            let issue_code = match parsed:
                Ok(_) => ''
                Err(issue) => issue.code == '' ? 'error' : issue.code
            if issue_code != '':
                malformed := true
                let nested = issue_code == 'E0388' or first.kind == 'IF' or first.kind == 'LOOP' or first.kind == 'FOR' or first.kind == 'MATCH' or first.kind == 'TRY' or first.value == 'lemma'
                self.recover(before, block_depth, nested)
            self.skip_blank_lines()
        if self.layout_depth == block_depth:
            let _ = try self.take('DEDENT')
        # Every statement after the clauses may have failed to parse.
        if clause_count > 0 and body.len() == clause_count:
            self.skip_next_line := true
            return Err(self.contract_only_issue(body.get(clause_count - 1), clauses))
        return Ok(body)

    fn contract_only_issue(self, clause: Node, clauses: string) -> ParseIssue:
        let owner_name = clauses == 'fn' ? 'function' : 'loop'
        return ParseIssue { message: `A {owner_name} needs a statement after its contract`, token: clause.token, code: 'E0400' }

    fn test_decl(self, depth: int64) -> Result[Node, ParseIssue]:
        let top_level = self.layout_depth == 0
        let anchor = self.advance()
        let name = try self.take('STRING')
        let params: list[Node] = []
        let generators: list[Node] = []
        if self.peek().kind == '(':
            let _ = self.advance()
            let more = self.peek().kind != ')'
            loop more:
                let parameter = self.peek().kind == '_' ? self.advance() : try self.take('IDENTIFIER')
                if self.peek().kind != ':':
                    return Err(ParseIssue { message: `Test parameter '{parameter.value}' needs a type`, token: parameter })
                let _ = self.advance()
                params.append(Node('Parameter', parameter.value, parameter, [try self.annotation()]))
                if self.peek().kind == 'FROM':
                    let _ = self.advance()
                    generators.append(Node('TestGenerator', parameter.value, parameter, [try self.expression(1, 0)]))
                if self.peek().kind != ',':
                    break
                let _ = self.advance()
            let _ = try self.take(')')
        let body = try self.block(anchor, true, depth)
        if not top_level:
            return Err(ParseIssue { message: 'test declarations are only allowed at module top level', token: anchor })
        let fn_name = `test '{name.value}'`
        let signature = [
            Node('Parameters', '', anchor, params),
            Node('ReturnType', '', anchor, []),
            Node('Block', '', anchor, body),
            Node('TypeParameters', '', anchor, []),
            Node('EffectList', '', anchor, [])
        ]
        let tests = [Node('FunctionDeclaration', fn_name, anchor, signature)]
        for generator in generators:
            tests.append(generator)
        return Ok(Node('TestDeclaration', name.value, anchor, tests))


    fn try_statement(self, function_body: bool, depth: int64) -> Result[Node, ParseIssue]:
        let anchor = self.advance()
        let body = try self.block(anchor, function_body, depth)
        let clauses = [Node('Block', '', anchor, body)]
        self.skip_blank_lines()
        loop self.peek().kind == 'CATCH':
            let keyword = self.advance()
            let parts: list[Node] = []
            if self.peek().kind == 'AS':
                let _ = self.advance()
                let kind = self.peek().kind == '_' ? '_' : 'IDENTIFIER'
                let name = try self.take(kind)
                parts.append(Node('Identifier', name.value, name, []))
            else if self.peek().kind != ':':
                parts.append(try self.pattern(0, false))
            let statements = try self.block(keyword, function_body, depth)
            parts.append(Node('Block', '', keyword, statements))
            clauses.append(Node('CatchClause', '', keyword, parts))
            self.skip_blank_lines()
        if self.peek().kind == 'FINALLY':
            let keyword = self.advance()
            let statements = try self.block(keyword, function_body, depth)
            clauses.append(Node('FinallyClause', '', keyword, statements))
        if clauses.len() == 1:
            return Err(ParseIssue { message: 'try statement requires catch or finally', token: anchor })
        return Ok(Node('TryStatement', '', anchor, clauses))

    pub override fn handler_block(self, owner: Token, depth: int64) -> Result[list[Node], ParseIssue]:
        return self.block(owner, true, depth)

    fn conditional(self, function_body: bool, depth: int64) -> Result[Node, ParseIssue]:
        let first = self.advance()
        let condition = try self.expression(1, 0)
        let body = try self.block(first, function_body, depth)
        let branches = [Node('IfStatement', '', first, [condition, Node('Block', '', first, body)])]
        self.skip_blank_lines()
        loop self.peek().kind == 'ELSE':
            let branch = self.advance()
            if self.peek().kind != 'IF':
                let otherwise = try self.block(branch, function_body, depth)
                branches.append(Node('ElseStatement', '', branch, otherwise))
                break
            let if_token = self.advance()
            let test = try self.expression(1, 0)
            let branch_body = try self.block(if_token, function_body, depth)
            branches.append(Node('ElseIfStatement', '', if_token, [test, Node('Block', '', if_token, branch_body)]))
            self.skip_blank_lines()
        return Ok(Node('ConditionalStatement', '', first, branches))

    fn function_decl(self, depth: int64, method: bool = false, signature_only: bool = false, is_static: bool = false, extern_form: bool = false, effect_form: bool = false) -> Result[Node, ParseIssue]:
        let prefix = self.peek()
        let lemma = prefix.value == 'lemma'
        if lemma and self.layout_depth != 0:
            return Err(ParseIssue { message: 'A lemma goes at the top of a file', token: prefix, code: 'E0436',
                help: 'Move it out of the function' })
        let pure = self.peek().value == 'pure' or lemma
        if pure:
            let _ = self.advance()
        let asynchronous = self.peek().kind == 'ASYNC'
        if asynchronous:
            let _ = self.advance()
        let token = try self.take('FUNCTION')
        let name_kind = self.peek().kind == 'MAIN' or self.peek().kind == '_' ? self.peek().kind : 'IDENTIFIER'
        let name = method ? try self.member_name() : try self.take(name_kind)
        # A protocol owns the type parameters of its requirements. Leave
        # a method-level '[' for the ordinary opening-parenthesis diagnostic.
        let generics: list[Node] = []
        if not signature_only or effect_form:
            generics := try self.type_parameters()
        let _ = try self.take('(')
        let params: list[Node] = []
        if self.peek().kind != ')':
            params.append(try self.parameter(method and not is_static and params.len() == 0))
            loop self.peek().kind == ',':
                let _ = self.advance()
                if self.peek().kind == ')':
                    break
                if extern_form and self.peek().value == '...':
                    let marker = self.advance()
                    params.append(Node('Variadic', '', marker, []))
                    break
                params.append(try self.parameter(method and not is_static and params.len() == 0))
        let _ = try self.take(')')
        let result_type: list[Node] = []
        if effect_form and self.peek().kind != '->':
            let _ = try self.take('->')
        if self.peek().kind == '->':
            let _ = self.advance()
            result_type.append(effect_form ? try self.annotation() : try self.return_annotation())
        let effect_list = try self.effects(token)
        let body: list[Node] = []
        let external_only = extern_form and self.peek().kind != ':'
        if external_only:
            let _ = try self.take('NEWLINE')
        else if signature_only:
            if effect_form and self.peek().kind != ':':
                let _ = try self.take(':')
            if self.peek().kind == ':':
                let opened = try self.declaration_block_start()
                let entry = opened ? self.advance() : self.peek()
                if opened and entry.value != '...' and entry.value != 'pass':
                    return Err(ParseIssue { message: 'Signature body must contain only \'...\' or \'pass\'', token: entry })
                if opened:
                    let stub_depth = self.layout_depth
                    let _ = try self.take('NEWLINE')
                    self.skip_blank_lines()
                    loop self.peek().kind == 'INDENT':
                        self.skip_unexpected_indentation(stub_depth)
                        self.skip_blank_lines()
                    let _ = try self.take('DEDENT')
            else:
                let _ = try self.take('NEWLINE')
        else:
            body := try self.block(token, true, depth, 'fn')
        if lemma:
            if name_kind == 'MAIN':
                return Err(ParseIssue { message: '`main` cannot be a lemma, because no program runs a lemma', token: prefix, code: 'E0436' })
            if generics.len() > 0:
                return Err(ParseIssue { message: 'A lemma takes no type parameters', token: prefix, code: 'E0436',
                    help: 'Write a lemma for each type that needs one' })
            if result_type.len() > 0 and result_type.get(0).value != 'NONE':
                return Err(ParseIssue { message: 'A lemma returns nothing', token: prefix, code: 'E0436',
                    help: 'Say what it proves in its `ensures`, and end the line with `-> None:`' })
            let proves = false
            for entry in body:
                if entry.kind == 'ContractClause' and entry.value == 'ensures':
                    proves := true
                    break
            if not proves:
                return Err(ParseIssue { message: ''.join(['The lemma \'', name.value, '\' has no `ensures`, so it proves nothing']), token: prefix, code: 'E0436' })
        let kind = external_only ? 'ExternDeclaration' : (name_kind == 'MAIN' ? 'MainDeclaration' : 'FunctionDeclaration')
        let flags = '+'.join([asynchronous ? 'async' : '', pure ? 'pure' : '', lemma ? 'lemma' : ''])
        if params.len() == 0 and result_type.len() == 0 and not pure and not asynchronous and generics.len() == 0 and effect_list.value == '':
            return Ok(Node(kind, name.value, token, body))
        return Ok(Node(kind, name.value, token, [Node('Parameters', flags, token, params), Node('ReturnType', '', token, result_type), Node('Block', '', token, body), Node('TypeParameters', '', token, generics), effect_list]))

    fn recover(self, before: int64, target_depth: int64, nested: bool = false) -> None:
        # The block of a contract left without statements is closed, and the line after it is skipped.
        if self.skip_next_line:
            self.skip_next_line := false
            self.skip_line(target_depth)
            return
        if self.position > before and self.tokens.get(self.position - 1).kind == 'DEDENT' and self.layout_depth <= target_depth:
            return
        if self.position == before and (self.peek().kind != 'DEDENT' or target_depth == 0):
            let _ = self.advance()
        loop self.peek().kind != 'EOF':
            if target_depth > 0 and self.layout_depth == target_depth:
                let next = self.peek().kind
                if next == 'DEDENT' or (not nested and (next == 'LET' or next == 'CONST' or next == 'FUNCTION' or next == 'IF' or next == 'LOOP' or next == 'FOR' or next == 'RETURN' or next == 'CLASS')):
                    break
            let token = self.advance()
            if token.kind == 'NEWLINE' or (token.kind == 'DEDENT' and self.layout_depth <= target_depth):
                break
        if nested:
            self.skip_blank_lines()
            if self.peek().kind == 'INDENT':
                let _ = self.advance()
            loop self.layout_depth > target_depth and self.peek().kind != 'EOF':
                let _ = self.advance()

    # Stop at the next statement boundary, without consuming it.
    fn skip_line(self, target_depth: int64) -> None:
        loop self.peek().kind != 'EOF' and self.peek().kind != 'NEWLINE':
            let next = self.peek().kind
            if next == 'DEDENT' and (target_depth == 0 or self.layout_depth <= target_depth):
                break
            if target_depth > 0 and self.layout_depth == target_depth and next in ['LET', 'CONST', 'FUNCTION', 'IF', 'LOOP', 'FOR', 'RETURN', 'CLASS']:
                break
            let _ = self.advance()

    pub fn parse(self) -> ParseReport:
        let nodes: list[Node] = []
        self.reported := []
        self.skip_blank_lines()
        let malformed = false
        loop self.peek().kind != 'EOF':
            if self.peek().kind == 'DEDENT':
                let _ = self.advance()
                self.skip_blank_lines()
                continue
            if self.peek().kind == 'INDENT':
                if malformed:
                    let _ = self.advance()
                else:
                    self.skip_unexpected_indentation(0)
                self.skip_blank_lines()
                continue
            if self.layout_depth == 0 and self.peek().kind != 'DEDENT':
                malformed := false
            let before = self.position
            let depth = self.layout_depth
            let first = self.peek().kind
            let parsed = self.statement(false, 0)
            match parsed:
                Ok(node) => nodes.append(node)
                Err(issue) => self.reported.append(issue)
            let failed = match parsed:
                Ok(_) => false
                Err(_) => true
            if failed:
                malformed := true
                let nested = depth > 0 and (first == 'IF' or first == 'FOR' or first == 'LOOP' or first == 'MATCH' or first == 'TRY')
                self.recover(before, nested ? depth : 0, nested)
            self.skip_blank_lines()
        if self.reported.len() == 0 and self.tokens.len() > 2000:
            match depth_issue(nodes):
                issue: ParseIssue => self.reported.append(issue)
                None => None
        return ParseReport(nodes, self.reported)

    fn loop_binding_issue(self, binding: Node, start: int64) -> ParseIssue:
        if binding.kind in ['TuplePattern', 'StructPattern', 'MapEntry']:
            for child in binding.children:
                if not binding_target(child):
                    return self.loop_binding_issue(child, start)
        if binding.kind == 'BareStructPattern':
            for index in start..self.position:
                let symbol = self.tokens.get(index)
                if symbol.kind == '.' and symbol.line == binding.token.line and symbol.column > binding.token.column:
                    return ParseIssue { message: `Expected 'in' but got '.'`, token: symbol }
        return ParseIssue { message: `Expected a name but got '{binding.token.value}'`, token: binding.token }
