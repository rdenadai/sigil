    fn type_arguments(self) -> Result[list[Node], ParseIssue]:
        let _ = try self.take('[')
        let arguments = [try self.type_argument(0)]
        loop self.peek().kind == ',':
            let _ = self.advance()
            arguments.append(try self.type_argument(0))
        let _ = try self.take(']')
        return Ok(arguments)

    fn record_follows(self, start: int64) -> bool:
        # A qualified literal can place type arguments before the variant.
        # Keep ordinary xs[i].field as an index followed by a projection.
        let cursor = start
        loop self.tokens.get(cursor).kind == '.' and self.tokens.get(cursor + 1).kind == 'IDENTIFIER':
            cursor += 2
        return self.tokens.get(cursor).kind == '{'

    fn may_apply_types(self, opening: int64) -> bool:
        # A first argument that is not a name has its own disambiguation rule.
        let first = self.tokens.get(opening + 1).kind
        if first != 'IDENTIFIER':
            return type_annotation(first) or collection_type(first) or first == '{' or first == 'UNION' or first == 'ANY' or first == 'ALL'
        let second = self.tokens.get(opening + 2).kind
        if second == ']':
            let following = self.tokens.get(opening + 3).kind
            return following == '(' or self.record_follows(opening + 3)
        if second != '[' and second != '.' and second != ',' and second != '=':
            return false
        let cached = self.type_argument_brackets.get(opening)
        if cached is not None:
            return cached ?? false
        # Cache every nested pair during the same scan so nested subscripts
        # do not repeatedly traverse the rest of their enclosing expression.
        let brackets = [BracketProbe { opening: opening }]
        let cursor = opening + 1
        let latest_array: int64 = -1
        loop brackets.len() > 0:
            let kind = self.tokens.get(cursor).kind
            if kind == 'EOF':
                break
            if kind == '[':
                brackets.append(BracketProbe { opening: cursor })
            else if kind == ']':
                let pair = brackets.pop() ?? BracketProbe { opening: opening }
                let following = self.tokens.get(cursor + 1).kind
                # An array type can run the expression parser for its length.
                # Keep its original speculation even when the final result
                # would be rewound.
                let maybe = pair.separated or latest_array > pair.opening or following == '(' or self.record_follows(cursor + 1)
                self.type_argument_brackets.set(pair.opening, maybe)
            else if kind == ',' or kind == '=':
                let last = brackets.len() - 1
                let pending = brackets.get(last)
                brackets.set(last, BracketProbe { opening: pending.opening, separated: true })
            else if kind == 'ARRAY':
                latest_array := cursor
            cursor += 1
        for pending in brackets:
            self.type_argument_brackets.set(pending.opening, true)
        return self.type_argument_brackets.get(opening, true)

    fn invocation_types(self, anchor: Token, single_named: bool = true) -> Option[Node]:
        let saved = self.position
        if not self.may_apply_types(saved):
            return None
        let first = self.tokens.get(saved + 1)
        let depth = self.layout_depth
        let candidates = match self.type_arguments():
            Ok(values) => values
            Err(_) => []
        # A bar alone cannot turn an index into a generic application.
        let is_index = (first.kind == 'IDENTIFIER' and candidates.len() == 1 and
                     candidates.get(0).kind != 'TypeNamedArgument' and self.value_bar(saved))
        if candidates.len() > 0 and not is_index:
            let next = self.peek().kind
            let explicit = first.kind != 'IDENTIFIER' or candidates.len() > 1 or candidates.get(0).kind == 'TypeNamedArgument'
            let nested = self.tokens.get(saved + 2).kind == '['
            if next == '(' and (single_named or nested or explicit) or self.record_follows(self.position) or explicit:
                return Node('TypeArguments', '', anchor, candidates)
        self.position := saved
        self.layout_depth := depth
        return None

    fn record_arguments(self) -> Result[list[Node], ParseIssue]:
        let _ = try self.take('{')
        let arguments: list[Node] = []
        loop self.peek().kind != '}':
            if self.peek().value == '...':
                arguments.append(try self.spread_element(0, '}'))
            else:
                let name = try self.member_name()
                let _ = try self.take(':')
                arguments.append(Node('NamedArgument', name.value, name, [try self.expression(1, 0)]))
            if self.peek().kind != ',':
                break
            let _ = self.advance()
        let _ = try self.take('}')
        return Ok(arguments)

    fn postfix(self, depth: int64, pipe_stage: bool = false) -> Result[Node, ParseIssue]:
        return self.postfix_tail(try self.primary(depth), depth, pipe_stage)

    fn postfix_tail(self, node: Node, depth: int64, pipe_stage: bool) -> Result[Node, ParseIssue]:
        loop:
            let kind = self.peek().kind
            if pipe_stage and kind == '.' and pipe_call_end(node):
                break
            let types: Option[Node] = None
            if node.kind == 'Identifier' and kind == '[':
                let initial = node.value.slice(0, 1)
                types := self.invocation_types(node.token, initial >= 'A' and initial <= 'Z')
                if types is Node:
                    node.children.append(types)
                    kind := self.peek().kind
            if kind == '(' and node.kind == 'Identifier':
                let _ = self.advance()
                let args = try self.call_arguments(depth)
                if types is Node:
                    args.append(types)
                node := Node('CallExpression', node.value, node.token, args)
                if self.peek().kind == '(':
                    return Err(ParseIssue { message: 'Callable expression chaining is not supported', token: self.peek() })
            else if kind == '(' and node.kind == 'IndexExpression':
                let opening = self.advance()
                let args = try self.call_arguments(depth)
                args.append(node)
                node := Node('IndexedCall', '__junction_index_call', opening, args)
            else if kind == '.' and node.kind == 'Identifier':
                let _ = self.advance()
                let selector = try self.member(depth + 1)
                let children = [selector]
                for item in node.children:
                    children.append(item)
                node := Node('ClassMemberAccess', node.value, node.token, children)
            else if kind == '.' and node.kind != 'Identifier':
                let _ = self.advance()
                let selector = try self.member(depth + 1, false)
                node := Node('ReceiverMember', '', selector.token, [node, selector])
            else if kind == '{' and (node.kind == 'Identifier' or node.kind == 'ClassMemberAccess'):
                let target = node
                let name = [target.value]
                let generic: list[Node] = []
                loop:
                    let has_types = target.children.len() > 0 and target.children.get(target.children.len() - 1).kind == 'TypeArguments'
                    if has_types:
                        generic.append(target.children.get(target.children.len() - 1))
                    if target.kind == 'ClassMemberAccess' and target.children.len() > int64(has_types ? 1 : 0):
                        let member = target.children.get(0)
                        if member.kind != 'ClassMemberAccess':
                            break
                        target := member
                        name.append(target.value)
                    else:
                        break
                if target.kind == 'ClassMemberAccess' and target.children.len() > generic.len() and target.children.get(0).kind == 'CallExpression':
                    break
                let args = try self.record_arguments()
                for item in generic:
                    args.append(item)
                node := Node('RecordLiteral', '.'.join(name), node.token, args)
            else if kind == '?.':
                let opening = self.advance()
                let selector = try self.member(depth + 1)
                node := Node('SafeMemberExpression', '', opening, [node, selector])
            else if kind == '[':
                let opening = self.advance()
                let index = try self.expression(1, depth + 1)
                let _ = try self.take(']')
                node := Node('IndexExpression', '', opening, [node, index])
            else:
                break
        if self.peek().kind == '++' or self.peek().kind == '--':
            let op = self.advance()
            return Ok(Node('UnaryExpression', op.kind, op, [node]))
        return Ok(node)

    fn call_argument(self, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.peek()
        let next_kind = self.tokens.get(self.position + 1).kind
        if token.value == '...' and next_kind != ',' and next_kind != ')' and not comparison(next_kind) and next_kind != '|>' and next_kind != 'IS' and next_kind != 'NOT':
            let _ = self.advance()
            return Ok(Node('SpreadExpression', '', token, [try self.expression(1, depth + 1)]))
        if (token.kind == 'IDENTIFIER' or token.kind == '_') and next_kind == '=':
            let _ = self.advance()
            let _ = self.advance()
            return Ok(Node('NamedArgument', token.value, token, [try self.expression(1, depth + 1)]))
        return self.expression(1, depth + 1)

    pub fn call_arguments(self, depth: int64) -> Result[list[Node], ParseIssue]:
        # A first argument beginning with another direct call need not use
        # a parser stack frame. Finish its postfix and operators on the way
        # back out, before parsing any remaining arguments of its parent.
        let parents: list[Token] = []
        loop self.peek().kind == 'IDENTIFIER' and self.tokens.get(self.position + 1).kind == '(':
            let name = self.peek()
            if parents.len() >= MAX_TREE_DEPTH:
                return Err(self.expression_depth_issue(name))
            parents.append(name)
            self.position += 2
        let args: list[Node] = []
        loop:
            loop self.peek().kind != ')':
                if args.len() != 0:
                    if self.peek().kind != ',':
                        break
                    let _ = self.advance()
                    if self.peek().kind == ')':
                        break
                args.append(try self.call_argument(depth))
            let _ = try self.take(')')
            if parents.len() == 0:
                return Ok(args)
            let name = parents.get(parents.len() - 1)
            let _ = parents.pop()
            if self.peek().kind == '(':
                return Err(ParseIssue { message: 'Callable expression chaining is not supported', token: self.peek() })
            let call = Node('CallExpression', name.value, name, args)
            let value = try self.postfix_tail(call, depth + 1, false)
            args := [try self.expression_tail(value, 1, depth + 1, true)]

    pub fn member_name(self) -> Result[Token, ParseIssue]:
        let token = self.peek()
        let initial = token.value.slice(0, 1)
        if token.kind == 'SELF' or token.kind == 'SUPER' or (token.kind != 'IDENTIFIER' and (initial < 'a' or initial > 'z' or token.end_column - token.column != token.value.len())):
            return Err(ParseIssue { message: `Expected a name but got {actual_name(token)}`, token: token })
        return Ok(self.advance())

    fn member(self, depth: int64, chain: bool = true) -> Result[Node, ParseIssue]:
        if depth >= 512:
            return Err(ParseIssue { message: 'member chain limit exceeded', token: self.peek() })
        let name = try self.member_name()
        let kind = self.peek().kind
        let types: Option[Node] = None
        if kind == '[':
            types := self.invocation_types(name)
            if types is Node:
                kind := self.peek().kind
        if chain and kind == '.':
            let _ = self.advance()
            let children = [try self.member(depth + 1)]
            if types is Node:
                children.append(types)
            return Ok(Node('ClassMemberAccess', name.value, name, children))
        if kind == '(':
            let _ = self.advance()
            let args = try self.call_arguments(depth)
            if types is Node:
                args.append(types)
            return Ok(Node('CallExpression', name.value, name, args))
        let children: list[Node] = []
        if types is Node:
            children.append(types)
        return Ok(Node('ClassMemberAccess', name.value, name, children))

    fn type_argument(self, depth: int64) -> Result[Node, ParseIssue]:
        if self.peek().kind == 'IDENTIFIER' and self.tokens.get(self.position + 1).kind == '=':
            let name = self.advance()
            let _ = self.advance()
            return Ok(Node('TypeNamedArgument', name.value, name, [try self.annotation(depth)]))
        return self.annotation(depth)

    # A field is an unfinished frame until its annotation is parsed.
    # A tail or a trailing comma followed by '}' completes the entire row.
    fn next_row_field(self, frame: Node) -> Result[Node, ParseIssue]:
        if self.peek().value == '...':
            let dots = self.advance()
            let name = self.peek().kind == 'IDENTIFIER' ? self.advance().value : ''
            frame.children.append(Node('RowTail', name, dots, []))
            if self.peek().kind == ',':
                let _ = self.advance()
                if self.peek().kind != '}':
                    return Err(ParseIssue { message: 'A row tail must be the last item', token: self.peek() })
        else if self.peek().kind != '}':
            let field = try self.take('IDENTIFIER')
            let _ = try self.take(':')
            return Ok(Node('TypeRowField', field.value, field, []))
        let _ = try self.take('}')
        if frame.children.len() == 0 or frame.children.get(0).kind == 'RowTail':
            return Err(ParseIssue { message: 'A row type needs at least one field', token: frame.token })
        return Ok(Node('TypeAnnotation', '<row>', frame.token, frame.children))

    pub fn return_annotation(self) -> Result[Node, ParseIssue]:
        if self.peek().kind == '(':
            let open = self.advance()
            let part = try self.annotation(1)
            let _ = try self.take(')')
            return Ok(Node('GroupedReturnType', '', open, [part]))
        return self.annotation(0, false)

    # A type can have several nested arguments at each level. Keep unfinished
    # constructors on the heap and attach children in source order. Named
    # arguments are one-child frames, and array extents stay expressions.
    # The members of `A | B` collect in one more frame, so a chain stays flat.
    # `chain` is false where the grammar takes a single member.
    pub fn annotation(self, depth: int64 = 0, effectful: bool = true, chain: bool = true) -> Result[Node, ParseIssue]:
        let parents: list[Node] = []
        loop:
            let owner = parents.len() > 0 ? parents.get(parents.len() - 1).kind : ''
            if owner == 'OpenType' and self.peek().kind == 'IDENTIFIER' and self.tokens.get(self.position + 1).kind == '=':
                let parent = parents.get(parents.len() - 1).token.kind
                if parent != 'ANY' and parent != 'ALL' and parent != 'ARRAY':
                    let name = self.advance()
                    let _ = self.advance()
                    parents.append(Node('TypeNamedArgument', name.value, name, []))
            let part = owner == 'OpenRow' ? try self.next_row_field(parents.get(parents.len() - 1)) : try self.annotation_head(depth + parents.len())
            if owner == 'OpenRow' and part.kind == 'TypeAnnotation':
                let _ = parents.pop()
            if part.kind in ['OpenType', 'OpenRow', 'TypeRowField']:
                parents.append(part)
                continue
            loop:
                if part.kind == 'TypeAnnotation':
                    let joined = parents.len() > 0 and parents.get(parents.len() - 1).kind == 'OpenUnion'
                    if joined:
                        parents.get(parents.len() - 1).children.append(part)
                    if self.peek().kind == '|' and (chain or parents.len() > 0):
                        if not joined:
                            parents.append(Node('OpenUnion', '', union_token(part.token), [part]))
                        try self.union_bar()
                        break
                    if joined:
                        let members = parents.get(parents.len() - 1)
                        let _ = parents.pop()
                        part := Node('TypeAnnotation', 'UNION', members.token, members.children)
                if parents.len() == 0:
                    return Ok(part)
                let frame = parents.get(parents.len() - 1)
                # Keep the first excessive level for depth_issue, but avoid
                # retaining an arbitrarily deep tree during error recovery.
                if parents.len() <= MAX_TREE_DEPTH + 1:
                    frame.children.append(part)
                if frame.kind in ['TypeNamedArgument', 'TypeRowField']:
                    let _ = parents.pop()
                    part := frame
                    continue
                if frame.token.kind == 'ARRAY':
                    let _ = try self.take(',')
                    frame.children.append(Node('ArrayLength', '', frame.token, [try self.expression(1, 0)]))
                else if self.peek().kind == ',':
                    let _ = self.advance()
                    break
                let _ = try self.take(frame.kind == 'OpenRow' ? '}' : ']')
                let _ = parents.pop()
                if frame.value == 'CALLABLE' or frame.value == 'Task':
                    # In a return type, `&` after the members of a union belongs to the function.
                    let outer = parents.len() == 1 and parents.get(0).kind == 'OpenUnion'
                    if effectful or (parents.len() > 0 and not outer):
                        frame.children.append(try self.effects(frame.token))
                    else if outer or (chain and self.peek().kind == '|'):
                        frame.children.append(Node('EffectList', '', frame.token, []))
                part := Node('TypeAnnotation', frame.value, frame.token, frame.children)

    # A bar among names alone can also be a bitwise or. A type of the language
    # in the tokens read since `start` settles that they are types.
    fn value_bar(self, start: int64) -> bool:
        let bar = false
        for index in start..self.position:
            let kind = self.tokens.get(index).kind
            if kind == 'UNION' or type_annotation(kind) or collection_type(kind):
                return false
            bar := bar or kind == '|'
        return bar

    fn union_bar(self) -> Result[None, ParseIssue]:
        let _ = self.advance()
        let next = self.peek()
        # Most members are names. `_` has its own message.
        if (next.kind != 'IDENTIFIER' and not type_annotation(next.kind) and not collection_type(next.kind) and
                next.kind != '{' and next.kind != 'UNION' and next.kind != 'ANY' and next.kind != 'ALL' and next.kind != '_'):
            return Err(ParseIssue { message: 'Expected a type after \'|\'', token: next })
        return Ok(None)

    fn annotation_head(self, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.peek()
        if token.kind == '{':
            let _ = self.advance()
            return Ok(Node('OpenRow', '<row>', token, []))
        let junction = token.kind == 'ANY' or token.kind == 'ALL'
        if token.kind == '|':
            return Err(ParseIssue { message: 'Expected a type before \'|\'', token: token })
        if token.kind == '_':
            return Err(ParseIssue { message: `Placeholder '_' is not a valid type annotation`, token: token })
        if token.value == '...' and depth > 0:
            let _ = self.advance()
            return Ok(Node('TypeAnnotation', 'ELLIPSIS', token, []))
        if token.value == '...' or (not type_annotation(token.kind) and not collection_type(token.kind) and token.kind != 'IDENTIFIER' and token.kind != 'UNION' and not junction):
            let expected = depth > 0 or token.kind == '&' or token.kind == ']' ? `Expected a type but got {actual_name(token)}` : 'Expected type annotation after \':\''
            return Err(ParseIssue { message: expected, token: token })
        if junction and self.tokens.get(self.position + 1).kind != '[':
            return Err(ParseIssue { message: 'Junction types require at least one member type', token: token })
        if token.kind == 'UNION' and depth == 0 and self.tokens.get(self.position + 1).kind != '[':
            return Err(ParseIssue { message: `'{token.value}' needs its member types`, token: token,
                help: 'Write the members in brackets: `Union[int32, string]`' })
        if token.end_column - token.column != token.value.len():
            return Err(ParseIssue { message: 'Expected type annotation after \':\'', token: token })
        let _ = self.advance()
        let path = [token.value]
        if token.kind == 'IDENTIFIER':
            loop self.peek().kind == '.':
                let _ = self.advance()
                let part = try self.take('IDENTIFIER')
                path.append(part.value)
        let arguments: list[Node] = []
        let name = token.kind == 'IDENTIFIER' ? '.'.join(path) : token.kind
        if self.peek().kind != '[':
            return Ok(Node('TypeAnnotation', name, token, arguments))
        let _ = self.advance()
        if token.kind == 'TUPLE' and self.peek().kind == ']':
            let _ = self.advance()
            return Ok(Node('TypeAnnotation', name, token, [Node('EmptyTypeArguments', '', token, [])]))
        if self.peek().kind == ']':
            return Err(ParseIssue { message: 'Expected a type but got \']\'', token: self.peek() })
        return Ok(Node('OpenType', name, token, arguments))

    fn pattern_head(self, depth: int64, destructuring: bool) -> Result[Node, ParseIssue]:
        let token = self.peek()
        if depth >= 128:
            return Err(ParseIssue { message: 'pattern nesting limit exceeded', token: token })
        if token.kind == '_':
            let _ = self.advance()
            return Ok(Node('WildcardPattern', '', token, []))
        if token.kind == '(' or token.kind == '[':
            let _ = self.advance()
            let finish = token.kind == '(' ? ')' : ']'
            let parts: list[Node] = []
            let comma = false
            loop self.peek().kind != finish:
                if self.peek().kind == ',':
                    return Err(ParseIssue { message: `Expected a name but got ','`, token: self.peek() })
                if self.peek().value == '...':
                    let rest = self.advance()
                    let target = self.peek()
                    if target.kind != '_' and target.kind != 'IDENTIFIER':
                        return Err(ParseIssue { message: `Expected a name but got {actual_name(target)}`, token: target })
                    let _ = self.advance()
                    parts.append(Node('RestPattern', target.value, rest, []))
                    if self.peek().kind == ',':
                        let _ = self.advance()
                        comma := true
                    break
                parts.append(try self.pattern(depth + 1, destructuring=destructuring))
                if self.peek().kind != ',':
                    break
                let _ = self.advance()
                comma := true
            let _ = try self.take(finish)
            if token.kind == '(' and parts.len() == 1 and not comma:
                let only = parts.get(0)
                if not destructuring and only.kind == 'WildcardPattern':
                    return Err(ParseIssue { message: 'Match wildcard \'_\' must appear bare; group \'_\' inside parens is rejected', token: token })
                if only.kind == 'RestPattern':
                    return Err(ParseIssue { message: 'Rest-only tuple pattern requires a comma', token: token })
                return Ok(only)
            return Ok(Node(token.kind == '(' ? 'TuplePattern' : 'ListPattern', '', token, parts))
        if token.kind == 'IDENTIFIER' or token.kind == 'SELF':
            let _ = self.advance()
            if (token.value == 'Ok' or token.value == 'Err') and self.peek().kind == '(':
                let _ = self.advance()
                let payload = try self.pattern(depth + 1, destructuring=destructuring)
                let _ = try self.take(')')
                return Ok(Node('ResultPattern', token.value, token, [payload]))
            let path = [token.value]
            loop self.peek().kind == '.':
                let _ = self.advance()
                let part = try self.take('IDENTIFIER')
                path.append(part.value)
            if self.peek().kind == '{':
                let _ = self.advance()
                let fields: list[Node] = []
                loop self.peek().kind != '}':
                    if self.peek().value == '...':
                        let rest = self.advance()
                        let name = self.peek().kind == '_' ? self.advance() : try self.take('IDENTIFIER')
                        let annotation: list[Node] = []
                        if name.kind != '_':
                            let _ = try self.take(':')
                            annotation.append(try self.annotation())
                        fields.append(Node('RestPattern', name.value, rest, annotation))
                        if self.peek().kind == ',':
                            let _ = self.advance()
                        break
                    let name = try self.member_name()
                    let subpattern = Node('ShorthandPattern', name.value, name, [])
                    if self.peek().kind == ':':
                        let _ = self.advance()
                        subpattern := try self.pattern(depth + 1, destructuring=destructuring)
                    fields.append(Node('MapEntry', name.value, name, [subpattern]))
                    if self.peek().kind != ',':
                        break
                    let _ = self.advance()
                let _ = try self.take('}')
                return Ok(Node('StructPattern', '.'.join(path), token, fields))
            if path.len() > 1:
                return Ok(Node('BareStructPattern', '.'.join(path), token, []))
            return Ok(Node('IdentifierPattern', token.value, token, []))
        if destructuring and (token.kind == 'NEWLINE' or token.kind == 'EOF'):
            return Err(ParseIssue { message: `Expected a name but got {actual_name(token)}`, token: token })
        return self.primary(depth + 1)

    fn pattern_alternative(self, depth: int64, allow_type: bool, destructuring: bool) -> Result[Node, ParseIssue]:
        let head = try self.pattern_head(depth, destructuring)
        if allow_type and self.peek().kind == ':' and (head.kind == 'IdentifierPattern' or head.kind == 'WildcardPattern' or head.kind == 'StructPattern' or head.kind == 'TuplePattern' or head.kind == 'ListPattern'):
            let _ = self.advance()
            let pattern_type = try self.annotation()
            head := Node('TypePattern', '', head.token, [head, pattern_type])
        if self.peek().kind == '..' or self.peek().kind == '..=':
            let op = self.advance()
            let right = try self.pattern_head(depth, destructuring)
            return Ok(Node('RangePattern', op.kind, op, [head, right]))
        return Ok(head)

    pub fn pattern(self, depth: int64, allow_type: bool = true, destructuring: bool = false) -> Result[Node, ParseIssue]:
        let first = try self.pattern_alternative(depth, allow_type, destructuring)
        let alternatives = [first]
        let anchor = first.kind == 'RangePattern' ? first.token : self.peek()
        loop self.peek().kind == 'OR':
            let _ = self.advance()
            alternatives.append(try self.pattern_alternative(depth, allow_type, destructuring))
        let chosen = alternatives.len() == 1 ? first : Node('OrPattern', '', anchor, alternatives)
        if self.peek().kind == 'AS':
            let _ = self.advance()
            let binding = try self.take('IDENTIFIER')
            return Ok(Node('BindingPattern', binding.value, binding, [chosen]))
        return Ok(chosen)

    fn statement_help(self, token: Token, statement: Option[Node]) -> string:
        if token.kind == ')' or token.kind == ']' or token.kind == '}':
            return `This '{token.value}' has no opening bracket`
        if token.kind == ',':
            return 'A tuple needs parentheses: `(first, second)`'
        let fallback = 'Write each statement on its own line'
        if self.position == 0:
            return fallback
        let previous = self.tokens.get(self.position - 1)
        if previous.value == 'requires' or previous.value == 'ensures' or previous.value == 'invariant' or previous.value == 'decreases':
            return 'A contract goes before the other statements of a function or a loop, and after the fields of a record'
        if statement is Node:
            let last = statement
            loop last.children.len() > 0:
                # The body precedes type parameters and effects in a lambda.
                last := last.children.get(last.kind == 'LambdaExpression' ? 2 : last.children.len() - 1)
            if last.kind != 'Identifier' or last.token.line != previous.line or last.token.column != previous.column:
                return fallback
            let end = self.position
            loop end < self.tokens.len():
                let kind = self.tokens.get(end).kind
                if kind == 'NEWLINE' or kind == 'DEDENT' or kind == 'EOF':
                    break
                end += 1
            if self.tokens.get(end - 1).kind == ':':
                return `'{previous.value}' does not start a block`
            let k = token.kind
            if k == 'IDENTIFIER' or k == '_' or k == 'CUSTOM_NUMERIC' or k == 'INTEGER' or k == 'FLOAT' or k == 'BOOLEAN' or k == '{' or k == '`' or k == 'SELF' or k == 'AWAIT' or k == 'COMPTIME' or type_annotation(k) or collection_type(k):
                return ''.join([`To call '{previous.value}', put its arguments in parentheses: `, '`', previous.value, '(...)`'])
        return fallback

    pub fn line_end(self, statement: Option[Node] = None) -> Result[None, ParseIssue]:
        if self.peek().kind == 'NEWLINE':
            let _ = self.advance()
            return Ok(None)
        if self.position > 0 and self.tokens.get(self.position - 1).kind == 'DEDENT':
            return Ok(None)
        if self.peek().kind == 'DEDENT' or self.peek().kind == 'EOF':
            return Ok(None)
        let token = self.peek()
        let reserved = reserved_message(token)
        if reserved != '':
            return Err(ParseIssue { message: reserved, token: token })
        return Err(ParseIssue { message: `Expected a new line after the statement but got {actual_name(token)}`, token: token, code: 'E0388',
            help: self.statement_help(token, statement) })

    # `assert actual matches pattern` is an AssertMatchesCall. The message hangs
    # under the last SourceEnd, which marks the end of the assertion.
    pub fn assertion(self, depth: int64 = 0) -> Result[Node, ParseIssue]:
        let token = try self.take('ASSERT')
        if not expression_start(self.peek().kind):
            return Err(ParseIssue { message: 'assert requires a condition', token: token })
        let checked = try self.expression(1, depth)
        let asserted: list[Node] = []
        if self.peek().kind == 'IDENTIFIER' and self.peek().value == 'matches':
            let _ = self.advance()
            let start = self.peek()
            asserted.append(try self.pattern(depth))
            asserted.append(Node('SourceStart', '', start, []))
            asserted.append(Node('SourceEnd', '', self.tokens.get(self.position - 1), []))
            if self.peek().kind == 'IF':
                return Err(ParseIssue { message: 'assert matches takes no match guard', token: self.peek() })
        let message: list[Node] = []
        if self.peek().kind == ',':
            let _ = self.advance()
            let text = self.peek()
            if text.kind == '`' or text.kind == 'STRING_TEMPLATE':
                return Err(ParseIssue { message: 'The assert message must be a plain string literal, not a template', token: text })
            if text.kind != 'STRING':
                return Err(ParseIssue { message: 'The assert message must be a string literal', token: text })
            let _ = self.advance()
            message.append(Node('StringLiteral', text.value, text, []))
        let end = Node('SourceEnd', '', self.tokens.get(self.position - 1), message)
        if asserted.len() == 0:
            return Ok(Node('AssertStatement', token.kind, token, [checked, end]))
        return Ok(Node('AssertMatchesCall', 'assert', token, [checked, ...asserted, end]))

    pub fn match_body(self, statement: bool, depth: int64) -> Result[Node, ParseIssue]:
        let token = try self.take('MATCH')
        let subject = try self.expression(1, depth)
        let _ = try self.take(':')
        let parts = [subject]
        if not (try self.open_layout()):
            return Ok(Node(statement ? 'MatchStatement' : 'MatchExpression', '', token, parts))
        let match_depth = self.layout_depth
        loop self.peek().kind != 'EOF':
            if self.peek().kind == 'DEDENT':
                if self.layout_depth <= match_depth:
                    break
                let _ = self.advance()
                self.skip_blank_lines()
                continue
            if self.peek().kind == 'INDENT':
                self.skip_unexpected_indentation(match_depth)
                self.skip_blank_lines()
                continue
            let anchor = self.peek()
            let arm = [try self.pattern(depth)]
            let guarded = self.peek().kind == 'IF'
            if guarded:
                let _ = self.advance()
                arm.append(try self.expression(1, depth))
            let _ = try self.take('=>')
            let asserts = self.peek().kind == 'ASSERT'
            if asserts and not statement:
                return Err(ParseIssue { message: 'assert is a statement: it cannot be the value of a match arm', token: self.peek() })
            arm.append(asserts ? try self.assertion(depth) : try self.expression(1, depth))
            parts.append(Node('MatchArm', '', anchor, arm))
            try self.line_end()
            self.skip_blank_lines()
            if not guarded and self.peek().kind != 'DEDENT' and self.peek().kind != 'EOF' and bare_wildcard(arm.get(0)):
                return Err(ParseIssue { message: 'Match wildcard \'_\' is only valid as the final arm', token: token })
        let _ = try self.take('DEDENT')
        return Ok(Node(statement ? 'MatchStatement' : 'MatchExpression', '', token, parts))

    fn operation_reference(self) -> Result[Node, ParseIssue]:
        let owner = try self.take('IDENTIFIER')
        let _ = try self.take('.')
        let name = try self.member_name()
        return Ok(Node('OperationReference', owner.value, owner, [Node('OperationName', name.value, name, [])]))

    fn perform_expression(self, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let operation = try self.operation_reference()
        let _ = try self.take('(')
        let args = try self.terms(')', depth)
        args.append(operation)
        return Ok(Node('PerformExpression', '', token, args))

    pub fn handler_block(self, owner: Token, depth: int64) -> Result[list[Node], ParseIssue]:
        return Err(ParseIssue { message: 'handler statement block is unavailable', token: owner })

    fn handle_expression(self, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let subject = try self.expression(1, depth)
        let _ = try self.take(':')
        let parts = [subject]
        if not (try self.open_layout()):
            return Ok(Node('HandleExpression', '', token, parts))
        let block_depth = self.layout_depth
        loop self.peek().kind != 'DEDENT' and self.peek().kind != 'EOF':
            if self.peek().kind == 'INDENT':
                self.skip_unexpected_indentation(block_depth)
                self.skip_blank_lines()
                continue
            let anchor = try self.take('EFFECT')
            let op = try self.operation_reference()
            let _ = try self.take('(')
            let bindings: list[Node] = []
            loop self.peek().kind != ')':
                let name = try self.take('IDENTIFIER')
                bindings.append(Node('HandlerBinding', name.value, name, []))
                if self.peek().kind != ',':
                    break
                let _ = self.advance()
            let _ = try self.take(')')
            let clause: list[Node] = []
            let short = self.peek().kind == '=>'
            if short:
                let _ = self.advance()
                let action = self.peek()
                if action.kind != 'RESUME' and action.kind != 'ABORT':
                    return Err(ParseIssue { message: 'expected resume or abort', token: action })
                clause.append(try self.primary(depth))
                try self.line_end()
            else:
                clause := try self.handler_block(anchor, depth)
            clause.append(op)
            clause.append(Node('HandlerBindings', short ? 'short' : '', anchor, bindings))
            parts.append(Node('HandlerClause', '', anchor, clause))
            self.skip_blank_lines()
        let _ = try self.take('DEDENT')
        return Ok(Node('HandleExpression', '', token, parts))
    pub fn parameter(self, method: bool) -> Result[Node, ParseIssue]:
        let kind = self.peek().kind
        let name = kind == '_' or (method and kind == 'SELF') ? self.advance() : try self.take('IDENTIFIER')
        let fields: list[Node] = []
        if self.peek().kind == ':':
            let _ = self.advance()
            fields.append(try self.annotation())
        else:
            fields.append(Node('Unannotated', '', name, []))
        if self.peek().kind == '=':
            let _ = self.advance()
            fields.append(try self.expression(1, 0))
        return Ok(Node('Parameter', name.value, name, fields))

    pub fn effects(self, token: Token) -> Result[Node, ParseIssue]:
        let names: list[Node] = []
        let explicit = self.peek().kind == '&'
        if explicit:
            let _ = self.advance()
            let _ = try self.take('{')
            if self.peek().kind != '}':
                names.append(try self.annotation())
                loop self.peek().kind == ',':
                    let _ = self.advance()
                    names.append(try self.annotation())
            let _ = try self.take('}')
        return Ok(Node('EffectList', explicit ? 'explicit' : '', token, names))


    fn lambda_expression(self, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let params: list[Node] = []
        # The parameters take no parentheses: `parameter` reports a '(' as the reference does.
        if self.peek().kind == 'IDENTIFIER' or self.peek().kind == '(':
            params.append(try self.parameter(false))
            loop self.peek().kind == ',':
                let _ = self.advance()
                params.append(try self.parameter(false))
        let result: list[Node] = []
        if self.peek().kind == '->':
            let _ = self.advance()
            result.append(try self.return_annotation())
        let declared_effects = try self.effects(token)
        let _ = try self.take('=>')
        let body = self.skip_lambda_block() ? [] : [try self.expression(1, depth)]
        return Ok(Node('LambdaExpression', '<lambda>', token, [Node('Parameters', '', token, params), Node('ReturnType', '', token, result), Node('Block', '', token, body), Node('TypeParameters', '', token, []), declared_effects]))

    fn matrix_row(self, elements: list[Node], depth: int64) -> Result[list[string], ParseIssue]:
        let opening = try self.take('[')
        if depth > 32:
            return Err(ParseIssue { message: 'A matrix literal has at most 32 dimensions', token: opening, code: 'E0397' })
        let expected: list[string] = []
        let length: int64 = 0
        loop self.peek().kind != ']':
            let token = self.peek()
            let shape: list[string] = []
            if token.kind == '[':
                shape := try self.matrix_row(elements, depth + 1)
            else if token.value == '...':
                return Err(ParseIssue { message: 'A matrix literal cannot spread a value', token: token, code: 'E0397',
                    help: 'Write every element, or build the matrix with `matrix.from_rows` or `matrix.from_nested`' })
            else:
                elements.append(try self.expression(1, depth))
            if length == 0:
                expected := shape
            else if ','.join(shape) != ','.join(expected):
                let found_rank = shape.len()
                let expected_rank = expected.len()
                let message = 'A matrix literal cannot mix elements and rows at one level'
                if found_rank > 0 and expected_rank > 0:
                    if found_rank != expected_rank:
                        message := `The depth of this row is {found_rank}, but the depth of the first row is {expected_rank}`
                    else:
                        let found = shape.get(0)
                        let first = expected.get(0)
                        if found != first:
                            message := `This row has length {found}, but the first row has length {first}`
                        else:
                            let dimensions = ', '.join(shape)
                            let original = ', '.join(expected)
                            message := `This row has shape [{dimensions}], but the first row has shape [{original}]`
                return Err(ParseIssue { message: message, token: token, code: 'E0397',
                    help: found_rank > 0 and expected_rank > 0 ? 'Every row of a matrix has the same shape' : 'Put every element at the same depth, as in `m![[1, 2], [3, 4]]`' })
            length += 1
            if self.peek().kind != ',':
                break
            let _ = self.advance()
        let _ = try self.take(']')
        let dimensions = [length.to_string()]
        for size in expected:
            dimensions.append(size)
        return Ok(dimensions)
