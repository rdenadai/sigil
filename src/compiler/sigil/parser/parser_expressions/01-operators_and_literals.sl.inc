from lexer_core import Token

from parser_ast import Node, ParseIssue, ParseReport, absent_location, union_token, MAX_TREE_DEPTH
from parser_operators import binding_power, collection_type, comparison, compound_assignment, expression_start, ordered_comparison, type_annotation

fn bare_wildcard(node: Node) -> bool:
    if node.kind == 'WildcardPattern':
        return true
    if node.kind == 'BindingPattern' or node.kind == 'OrPattern':
        for alternative in node.children:
            if bare_wildcard(alternative):
                return true
    return false

fn expected_name(kind: string) -> string:
    return match kind:
        'IDENTIFIER' => 'a name'
        'NEWLINE' => 'a new line'
        'INDENT' => 'an indented block'
        'DEDENT' => 'the end of the block'
        'EOF' => 'the end of the file'
        'FUNCTION' => '\'fn\''
        'IN' => '\'in\''
        'STRING' => 'a string'
        _ => kind.len() < 4 ? `'{kind}'` : kind

export fn reserved_message(token: Token) -> string:
    if token.kind in ['STRUCT', 'WITH', 'DEFER', 'REGION', 'ALLOC', 'TO_HEAP', 'TO_REGION', 'UNTIL', 'ERRDEFER', 'MIGRATE', 'GOTO', 'IMPL', 'IMPLEMENTS', 'MACRO']:
        return `Keyword '{token.value}' is reserved`
    return match token.kind:
        'VAR' => 'Keyword \'var\' is reserved. Use \'let\' to declare a variable and \':=\' to reassign it'
        'LINEAR' => '\'linear\' goes only before \'let\' or \'const\''
        'AFFINE' => '\'affine\' goes only before \'let\' or \'const\''
        _ => ''

fn actual_name(token: Token) -> string:
    if token.kind == 'NEWLINE' or token.kind == 'INDENT' or token.kind == 'DEDENT' or token.kind == 'EOF':
        return expected_name(token.kind)
    return `'{token.value}'`

fn pipe_call_end(node: Node) -> bool:
    let tail = node
    loop tail.kind == 'ClassMemberAccess' and tail.children.len() >= 1:
        tail := tail.children.get(0)
    return tail.kind == 'CallExpression'

record BracketProbe:
    opening: int64
    separated: bool = false

export class ExpressionParser:
    pub tokens: list[Token]
    pub position: int64 = 0
    pub layout_depth: int64 = 0
    pub enclosing_class: string = ''
    pub enclosing_generics: list[string] = []
    pub reported: list[ParseIssue] = []
    pub skip_next_line: bool = false
    type_argument_brackets: map[int64, bool] = {}

    pub fn new(tokens: list[Token]):
        self.tokens = tokens

    pub fn peek(self) -> Token:
        return self.tokens.get(self.position)

    pub fn advance(self) -> Token:
        let token = self.peek()
        if token.kind != 'EOF':
            self.position += 1
            if token.kind == 'INDENT':
                self.layout_depth += 1
            else if token.kind == 'DEDENT':
                self.layout_depth -= 1
        return token

    pub fn take(self, kind: string) -> Result[Token, ParseIssue]:
        let token = self.peek()
        if token.kind != kind:
            let reserved = reserved_message(token)
            let message = reserved != '' ? reserved : `Expected {expected_name(kind)} but got {actual_name(token)}`
            if reserved == '' and kind == 'IDENTIFIER' and self.taken_name(token):
                message := `{message}, a reserved word: choose another name`
            return Err(ParseIssue { message: message, token: token })
        let _ = self.advance()
        return Ok(token)

    fn taken_name(self, token: Token) -> bool:
        # These literal kinds share a token kind with their type keyword.
        # For quoted values the source span includes the delimiters.
        if (token.kind in ['SELF', 'IDENTIFIER', 'BOOLEAN', 'INTEGER', 'FLOAT', 'CUSTOM_NUMERIC',
                           'NEWLINE', 'INDENT', 'DEDENT', 'EOF'] or token.value.len() == 0 or
                (token.kind == 'COMPLEX' and token.value != 'complex') or
                (token.kind in ['CHAR', 'BYTE', 'STRING'] and token.end_column - token.column != token.value.len()) or
                self.tokens.get(self.position + 1).kind == 'IDENTIFIER'):
            return false
        for letter in token.value:
            let value = int64(letter)
            if not ((value >= 65 and value <= 90) or (value >= 97 and value <= 122) or
                    (value >= 48 and value <= 57) or value == 95):
                return false
        return true

    pub fn skip_blank_lines(self) -> None:
        loop self.peek().kind == 'NEWLINE':
            let _ = self.advance()

    fn skip_layout(self) -> None:
        loop self.peek().kind == 'NEWLINE' or self.peek().kind == 'INDENT' or self.peek().kind == 'DEDENT':
            let _ = self.advance()

    pub fn indentation_issue(self, token: Token) -> ParseIssue:
        return ParseIssue { message: 'Unexpected indentation', token: token, code: 'E0389',
            help: 'Only a line that ends with \':\' opens a block. Start this line where its block starts' }

    pub fn skip_unexpected_indentation(self, target_depth: int64) -> None:
        let first = self.peek().kind == 'INDENT' ? self.tokens.get(self.position + 1) : self.peek()
        self.reported.append(self.indentation_issue(first))
        let _ = self.advance()
        loop self.layout_depth > target_depth and self.peek().kind != 'EOF':
            let _ = self.advance()

    pub fn open_layout(self) -> Result[bool, ParseIssue]:
        let header = self.position
        let _ = try self.take('NEWLINE')
        self.skip_blank_lines()
        if self.peek().kind == 'INDENT':
            let _ = self.advance()
            self.skip_blank_lines()
            return Ok(true)
        let issue = ParseIssue { message: `Expected an indented block but got {actual_name(self.peek())}`, token: self.peek() }
        if self.skip_misplaced_line():
            self.reported.append(issue)
            return Ok(false)
        self.position := header
        return Err(issue)

    fn skip_misplaced_line(self) -> bool:
        let start = self.position
        let layout = self.layout_depth
        let brackets: int64 = 0
        loop:
            let kind = self.peek().kind
            if kind == 'NEWLINE' or kind == 'INDENT' or kind == 'DEDENT' or kind == 'EOF':
                break
            if kind == '(' or kind == '[' or kind == '{':
                brackets += 1
            else if kind == ')' or kind == ']' or kind == '}':
                brackets -= 1
            if brackets < 0:
                return true
            let _ = self.advance()
        if self.position == start or self.tokens.get(self.position - 1).kind == ':':
            return false
        self.skip_blank_lines()
        if self.peek().kind != 'INDENT':
            return false
        let _ = self.advance()
        loop self.layout_depth > layout and self.peek().kind != 'EOF':
            let _ = self.advance()
        return true

    fn skip_lambda_block(self) -> bool:
        let start = self.position
        let depth = self.layout_depth
        self.skip_blank_lines()
        if self.position == start or self.peek().kind != 'INDENT':
            self.position := start
            return false
        let _ = self.advance()
        self.reported.append(ParseIssue {
            message: `A lambda body is one expression on the line of its '=>', not a block`,
            token: self.peek(), code: 'E0389',
            help: `Declare a local function with 'fn' for a body with statements, and use its name here`
        })
        let brackets: int64 = 0
        loop self.layout_depth > depth and self.peek().kind != 'EOF':
            let token = self.peek()
            if token.kind == '(' or token.kind == '[' or token.kind == '{':
                brackets += 1
            else if token.kind == ')' or token.kind == ']' or token.kind == '}':
                brackets -= 1
            if brackets < 0:
                break
            let _ = self.advance()
        return true

    fn same_group_depth(self) -> int64:
        # A run such as (((x))) has no intermediate postfix or tuple
        # boundary. Leave the innermost group for the normal parser.
        let start = self.position
        let opening = start
        # The reference's recursion budget bounds even groups that vanish
        # from the AST. Detect the limit before recursing or indexing further.
        let grouping_limit: int64 = 2498
        loop self.tokens.get(opening).kind == '(':
            if opening - start == grouping_limit:
                return -grouping_limit
            opening += 1
        let count = opening - start
        if count < 16:
            return 1
        let depth = count
        let cursor = opening
        loop self.tokens.get(cursor).kind != 'EOF' and depth >= count:
            let kind = self.tokens.get(cursor).kind
            if kind == '(':
                depth += 1
            if kind == ')':
                depth -= 1
            cursor += 1
        if depth != count - 1:
            return 1
        for index in cursor..(cursor + count - 1):
            if self.tokens.get(index).kind != ')':
                return 1
        return count - 1


    fn grouped(self, opening: Token, depth: int64) -> Result[Node, ParseIssue]:
        let run = self.same_group_depth()
        if run < 0:
            return Err(self.expression_depth_issue(self.tokens.get(self.position - run)))
        if run > 1:
            self.position += run
            let inner = try self.primary(depth + 1)
            for _ in 0..run:
                let _ = try self.take(')')
            return Ok(inner)
        let _ = self.advance()
        if self.peek().kind == ')':
            let _ = self.advance()
            return Ok(Node('TupleLiteral', '', opening, []))
        let inner = try self.expression(1, depth + 1)
        if self.peek().kind == ',':
            let values = [inner]
            try self.more_terms(values, ')', depth)
            let _ = try self.take(')')
            return Ok(Node('TupleLiteral', '', opening, values))
        if self.peek().kind == ':=' or self.peek().kind == '=' or compound_assignment(self.peek().kind):
            let op = self.advance()
            let value = try self.expression(1, depth + 1)
            if inner.kind != 'Identifier' and inner.kind != 'ClassMemberAccess':
                return Err(ParseIssue { message: 'Invalid assignment target', token: inner.token })
            let _ = try self.take(')')
            return Ok(Node('AssignmentExpression', '', op, [inner, value]))
        let _ = try self.take(')')
        if inner.kind == 'CustomNumericLiteral' or self.peek().kind == '.':
            return Ok(Node('Parenthesized', '', opening, [inner]))
        return Ok(inner)

    fn unary(self, depth: int64) -> Result[Node, ParseIssue]:
        let operators: list[Token] = []
        loop self.peek().kind == 'NOT' or self.peek().kind == '-' or self.peek().kind == '~':
            let op = self.advance()
            if operators.len() <= MAX_TREE_DEPTH:
                operators.append(op)
        let operand = try self.expression(13, depth + 1)
        let next = operators.len()
        loop next > 0:
            next -= 1
            let op = operators.get(next)
            operand := Node('UnaryExpression', op.kind, op, [operand])
        return Ok(operand)

    pub fn expression_depth_issue(self, token: Token) -> ParseIssue:
        return ParseIssue { message: 'Source nests too deeply', token: token, code: 'E0415',
            help: 'Give a part of the expression a name, or move a part of the code to a function' }

    fn primary(self, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.peek()
        if depth >= MAX_TREE_DEPTH:
            return Err(self.expression_depth_issue(token))
        if token.kind == '(':
            return self.grouped(token, depth)
        if token.kind == 'ASYNC' and self.tokens.get(self.position + 1).kind == 'LAMBDA':
            return Err(ParseIssue { message: 'Async lambdas are not supported; declare a local async fn', token: token })
        if token.kind == 'LAMBDA' or token.kind == 'λ':
            return self.lambda_expression(depth + 1)
        if token.kind == 'IDENTIFIER' and token.value == 'm' and self.position + 2 < self.tokens.len():
            let bang = self.tokens.get(self.position + 1)
            let bracket = self.tokens.get(self.position + 2)
            if bang.kind == '!' and bracket.kind == '[' and token.line == bang.line and bang.line == bracket.line and token.end_column == bang.column and bang.end_column == bracket.column:
                let _ = self.advance()
                let _ = self.advance()
                let elements: list[Node] = []
                let shape = try self.matrix_row(elements, 1)
                elements.append(Node('MatrixShape', ','.join(shape), token, []))
                return Ok(Node('MatrixLiteral', '', token, elements))
        if token.kind == 'MATCH':
            return self.match_body(false, depth + 1)
        if token.kind == 'PERFORM':
            return self.perform_expression(depth + 1)
        if token.kind == 'HANDLE':
            return self.handle_expression(depth + 1)
        if token.kind == 'RESUME' or token.kind == 'ABORT':
            let _ = self.advance()
            let value = try self.expression(1, depth + 1)
            return Ok(Node(token.kind == 'RESUME' ? 'ResumeExpression' : 'AbortExpression', '', token, [value]))
        if token.kind == '!':
            let _ = self.advance()
            let _ = try self.take('[')
            return Ok(Node('ArrayLiteral', '', token, try self.terms(']', depth)))
        if token.kind == '$':
            let _ = self.advance()
            let placeholder = try self.take('IDENTIFIER')
            if placeholder.value != 'value':
                return Err(ParseIssue { message: 'Only \'$value\' is supported in literal declarations', token: placeholder })
            return Ok(Node('NumericValuePlaceholder', placeholder.value, token, []))
        if token.kind == 'COMPTIME':
            let _ = self.advance()
            return Ok(Node('ComptimeExpression', '', token, [try self.expression(13, depth + 1)]))
        if token.kind == '[':
            let _ = self.advance()
            let values = try self.terms(']', depth, true)
            return Ok(Node('ListLiteral', '', token, values))
        if token.kind == '{':
            return self.braces(depth)
        if token.kind == '`':
            return self.interpolation(depth)
        # The lexer uses COMPLEX for the keyword and imaginary literals.
        # Both have the same width as their spelling, even before a dot.
        if token.kind == 'COMPLEX' and token.value != 'complex':
            let _ = self.advance()
            return Ok(Node('ComplexLiteral', token.value, token, []))
        let following = self.tokens.get(self.position + 1).kind
        let type_member = token.value.len() == token.end_column - token.column and (
            (type_annotation(token.kind) and token.kind != 'NONE' and token.kind != 'ELLIPSIS' and token.kind != 'SELF_TYPE' and following == '.')
            or (collection_type(token.kind) and following == '[')
        )
        if type_member:
            let annotation = try self.annotation(0, false, false)
            if self.peek().kind != '.':
                return Err(ParseIssue { message: `Expected a member after the type '{token.value}'`, token: token })
            let types = annotation.children
            return Ok(Node('Identifier', token.value, token, types.len() == 0 ? [] : [Node('TypeArguments', '', token, types)]))
        if token.kind == 'ANY' or token.kind == 'ALL':
            let _ = self.advance()
            let _ = try self.take('(')
            let values: list[Node] = []
            if self.peek().kind != ')':
                values.append(try self.expression(1, depth + 1))
                loop self.peek().kind == ',':
                    let _ = self.advance()
                    values.append(try self.expression(1, depth + 1))
            let _ = try self.take(')')
            return Ok(Node('JunctionLiteral', token.kind, token, values))
        if token.kind == 'COMPLEX' and token.value == 'complex' and self.tokens.get(self.position + 1).kind == '(':
            return self.complex_constructor(depth)
        if type_annotation(token.kind) and token.kind != 'NONE' and self.tokens.get(self.position + 1).kind == '(' and token.end_column - token.column == token.value.len():
            let _ = self.advance()
            let _ = try self.take('(')
            let operand = try self.expression(1, depth + 1)
            let _ = try self.take(')')
            return Ok(Node('CastExpression', token.kind, token, [operand]))
        if token.kind == 'NOT' or token.kind == '-' or token.kind == '~':
            return self.unary(depth)
        if token.kind == 'AWAIT' or token.kind == 'TRY':
            let _ = self.advance()
            let operand = try self.expression(1, depth + 1)
            let kind = token.kind == 'AWAIT' ? 'AwaitExpression' : 'TryExpression'
            return Ok(Node(kind, '', token, [operand]))
        if token.kind == 'SELF_TYPE':
            if self.enclosing_class == '':
                return Err(ParseIssue { message: `'Self' names the class around it, and there is none here`, token: token })
            if self.tokens.get(self.position + 1).kind != '.':
                return Err(ParseIssue { message: '\'Self\' is no value: only a static member can follow it, as in `Self.default()`', token: token })
            let _ = self.advance()
            let arguments: list[Node] = []
            for generic in self.enclosing_generics:
                arguments.append(Node('TypeAnnotation', generic, token, []))
            let children = arguments.len() == 0 ? [] : [Node('SelfArguments', '', token, arguments)]
            return Ok(Node('Identifier', self.enclosing_class, token, children))
        let node_kind = match token.kind:
            'IDENTIFIER' => 'Identifier'
            '_' => 'Identifier'
            'SELF' => 'Identifier'
            'SUPER' => 'Identifier'
            'INTEGER' => 'IntegerLiteral'
            'FLOAT' => 'FloatLiteral'
            'CUSTOM_NUMERIC' => 'CustomNumericLiteral'
            'BOOLEAN' => 'BooleanLiteral'
            'STRING' => 'StringLiteral'
            'NONE' => 'NoneLiteral'
            'BYTE' => 'ByteLiteral'
            'CHAR' => 'CharLiteral'
            'ELLIPSIS' => token.value == '...' ? 'EllipsisLiteral' : ''
            _ => ''
        # `string`, `byte` and `char` share their token kind with their literals.
        if token.value in ['string', 'byte', 'char'] and token.end_column - token.column == token.value.len():
            node_kind := ''
        if node_kind == '':
            let reserved = reserved_message(token)
            return Err(ParseIssue { message: reserved != '' ? reserved : 'Unexpected token in expression', token: token })
        let _ = self.advance()
        return Ok(Node(node_kind, token.value, token, []))

    fn complex_constructor(self, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let _ = try self.take('(')
        if self.peek().kind == ')':
            return Err(ParseIssue { message: 'complex requires at least one component', token: self.peek() })
        let values: list[Node] = [try self.call_argument(depth)]
        loop self.peek().kind == ',':
            let _ = self.advance()
            values.append(try self.call_argument(depth))
        let _ = try self.take(')')
        let zero = Node('ImplicitFloat', '0.0', token, [])
        let real = zero
        let imag = zero
        let named = values.get(0).kind == 'NamedArgument'
        for value in values:
            if (value.kind == 'NamedArgument') != named:
                return Err(ParseIssue { message: 'complex cannot mix positional and named components', token: absent_location(token) })
            if named:
                if value.value == 'real' and real.kind == 'ImplicitFloat':
                    real := value.children.get(0)
                else if value.value == 'imag' and imag.kind == 'ImplicitFloat':
                    imag := value.children.get(0)
                else if value.value == 'real' or value.value == 'imag':
                    return Err(ParseIssue { message: `duplicate complex component: {value.value}`, token: absent_location(value.token) })
                else:
                    return Err(ParseIssue { message: `unknown complex component: {value.value}`, token: absent_location(value.token) })
        if not named:
            if values.len() > 2:
                return Err(ParseIssue { message: 'complex accepts at most two components', token: absent_location(token) })
            real := values.get(0)
            if values.len() == 2:
                imag := values.get(1)
        return Ok(Node('CastExpression', token.kind, token, [real, imag]))

    fn spread_element(self, depth: int64, finish: string) -> Result[Node, ParseIssue]:
        let token = self.peek()
        if token.value == '...':
            let next = self.tokens.get(self.position + 1).kind
            if next != finish and next != ',' and next != '|>' and next != 'IS' and next != 'NOT' and not comparison(next):
                let _ = self.advance()
                return Ok(Node('SpreadExpression', '', token, [try self.expression(1, depth + 1)]))
        return self.expression(1, depth + 1)

    fn more_terms(self, values: list[Node], finish: string, depth: int64, spread: bool = false) -> Result[None, ParseIssue]:
        loop self.peek().kind == ',':
            let _ = self.advance()
            if self.peek().kind == finish:
                break
            values.append(spread ? try self.spread_element(depth, finish) : try self.expression(1, depth + 1))
        return Ok(None)

    fn terms(self, finish: string, depth: int64, spread: bool = false) -> Result[list[Node], ParseIssue]:
        let values: list[Node] = []
        if self.peek().kind != finish:
            values.append(spread ? try self.spread_element(depth, finish) : try self.expression(1, depth + 1))
            try self.more_terms(values, finish, depth, spread)
        let _ = try self.take(finish)
        return Ok(values)

    fn braces(self, depth: int64) -> Result[Node, ParseIssue]:
        let opening = self.advance()
        if self.peek().kind == '}':
            let _ = self.advance()
            return Ok(Node('SetLiteral', '', opening, []))
        let first = try self.expression(1, depth + 1)
        if self.peek().kind != ':':
            let values = [first]
            try self.more_terms(values, '}', depth)
            let _ = try self.take('}')
            return Ok(Node('SetLiteral', '', opening, values))
        let pairs: list[Node] = []
        let key = first
        loop:
            let _ = try self.take(':')
            let value = try self.expression(1, depth + 1)
            pairs.append(Node('MapEntry', '', key.token, [key, value]))
            if self.peek().kind != ',':
                break
            let _ = self.advance()
            if self.peek().kind == '}':
                break
            key := try self.expression(1, depth + 1)
        let _ = try self.take('}')
        return Ok(Node('MapLiteral', '', opening, pairs))

    fn interpolation(self, depth: int64) -> Result[Node, ParseIssue]:
        let opening = try self.take('`')
        let full_text = try self.take('STRING_TEMPLATE')
        let parts: list[Node] = []
        loop self.peek().kind != '`':
            let part = self.peek()
            if part.kind == 'TEMPLATE_TEXT':
                let _ = self.advance()
                if part.value != '' or full_text.value == '':
                    let token = Token { kind: 'STRING', value: part.value, line: part.line, column: part.column, end_column: part.end_column }
                    parts.append(Node('TemplateText', part.value, token, []))
            else:
                parts.append(try self.expression(1, depth + 1))
                let following = self.peek()
                if following.kind != 'TEMPLATE_TEXT' and following.kind != 'STRING' and following.kind != '`':
                    return Err(ParseIssue { message: 'Unexpected token in string template', token: following })
        let _ = try self.take('`')
        return Ok(Node('StringTemplate', '', opening, parts))

    pub fn expression(self, minimum: int64, depth: int64, ternary: bool = true) -> Result[Node, ParseIssue]:
        return self.expression_tail(try self.postfix(depth), minimum, depth, ternary)

    fn expression_tail(self, left: Node, minimum: int64, depth: int64, ternary: bool) -> Result[Node, ParseIssue]:
        # A type test completes this comparison. Parentheses start a fresh
        # expression, so the shape of the left node alone cannot tell us this.
        let compared = false
        let tested = false
        loop:
            let op = self.peek()
            if tested and (op.kind in ['IS', 'NOT'] or binding_power(op.kind) >= 6):
                return Ok(left)
            if op.kind == 'IS' and minimum <= 6:
                let _ = self.advance()
                let negated = self.peek().kind == 'NOT'
                if negated:
                    let _ = self.advance()
                let label = negated ? 'is not' : 'is'
                let operand = self.peek()
                let following = self.tokens.get(self.position + 1).kind
                let initial = operand.value.slice(0, 1)
                let starts_generic = following == '[' and (operand.kind == 'ANY' or operand.kind == 'ALL' or (operand.kind == 'IDENTIFIER' and initial >= 'A' and initial <= 'Z'))
                let starts_type = ((type_annotation(operand.kind) and operand.kind != 'NONE') or collection_type(operand.kind) or operand.kind == 'UNION')
                let annotation: Option[Node] = None
                if starts_generic and not starts_type:
                    let start = self.position
                    annotation := match self.annotation(0, false, false):
                        Ok(parsed) => self.value_bar(start) ? None : parsed
                        Err(_) => None
                    if annotation is None:
                        self.position := start
                if starts_type or annotation is Node or operand.value == '...':
                    if compared:
                        return Err(ParseIssue { message: 'A type test cannot be chained', token: op })
                    let target = annotation is Node ? annotation : (operand.value == '...' ?
                        Node('TypeAnnotation', 'ELLIPSIS', self.advance(), []) : try self.annotation(0, false, false))
                    left := Node('TypeTest', label, op, [left, target])
                    tested := true
                    continue
                if compared:
                    let invalid = left.kind == 'LogicalExpression' and not ordered_comparison(left.token.kind) ? left.token : op
                    return Err(ParseIssue { message: 'Only ordered comparison operators can be chained', token: invalid })
                let right = try self.expression(7, depth + 1)
                if comparison(self.peek().kind):
                    return Err(ParseIssue { message: 'Only ordered comparison operators can be chained', token: op })
                compared := true
                left := Node('LogicalExpression', negated ? 'is not' : 'IS', op, [left, right])
                continue
            if minimum <= 1 and ternary and (op.kind == '=' or op.kind == ':=' or compound_assignment(op.kind)):
                let _ = self.advance()
                let value = try self.expression(1, depth + 1)
                if left.kind != 'Identifier' and left.kind != 'ClassMemberAccess' and left.kind != 'ReceiverMember':
                    return Err(ParseIssue { message: 'Invalid assignment target', token: left.token })
                return Ok(Node('AssignmentExpression', '', op, [left, value]))
            if op.kind == '|>' and minimum <= 1:
                let _ = self.advance()
                let first = self.peek()
                let qualified_receiver = first.kind in ['SELF', 'SUPER'] and self.tokens.get(self.position + 1).kind == '.'
                if first.kind not in ['_', 'IDENTIFIER'] and not qualified_receiver:
                    return Err(ParseIssue { message: 'Pipe RHS must be identifier, function call, or placeholder expression', token: first })
                let stage = first.kind == '_' ? try self.expression(3, depth + 1) : try self.postfix(depth + 1, true)
                let typed_stage = stage.children.len() > 0 and stage.children.get(stage.children.len() - 1).kind == 'TypeArguments'
                let unfinished = stage.kind == 'Identifier' or (self.peek().kind == '.' and pipe_call_end(stage))
                if first.kind != '_' and (stage.kind == 'IndexExpression' or (typed_stage and unfinished)):
                    return Err(ParseIssue { message: 'Brackets in a pipe stage hold the type arguments of a call or of a class, as in `f[int32]()` or `Box[int32].of`', token: first })
                if left.kind == 'Identifier' and stage.kind == 'Identifier' and stage.value == left.value:
                    return Err(ParseIssue { message: `Implicit rebind of '{first.value}' in pipe RHS; use '_' placeholder`, token: first })
                left := Node('PipeExpression', '', op, [left, stage])
                continue
            if op.kind == '?' and minimum <= 1 and ternary:
                let conditions: list[Node] = []
                let outcomes: list[Node] = []
                let questions: list[Token] = []
                loop self.peek().kind == '?':
                    let question = self.advance()
                    questions.append(question)
                    conditions.append(left)
                    self.skip_layout()
                    if self.peek().kind == 'EOF':
                        return Err(ParseIssue { message: 'Unexpected end of input in expression', token: absent_location(question) })
                    outcomes.append(try self.expression(1, depth + 1))
                    self.skip_layout()
                    if self.peek().kind == 'EOF':
                        return Err(ParseIssue { message: `Expected ':' but got the end of the file`, token: absent_location(question) })
                    let _ = try self.take(':')
                    self.skip_layout()
                    if self.peek().kind == 'EOF':
                        return Err(ParseIssue { message: 'Unexpected end of input in expression', token: absent_location(question) })
                    left := try self.expression(1, depth + 1, false)
                let index = questions.len()
                loop index > 0:
                    index -= 1
                    left := Node('TernaryExpression', '', questions.get(index), [conditions.get(index), outcomes.get(index), left])
                return Ok(left)
            if op.kind == 'NOT' and minimum <= 6 and self.tokens.get(self.position + 1).kind == 'IN':
                let _ = self.advance()
                let _ = self.advance()
                let right = try self.membership_range(try self.expression(7, depth + 1), depth + 1)
                let next = self.peek().kind
                let more_membership = next == 'NOT' and self.tokens.get(self.position + 1).kind == 'IN'
                if comparison(next) or more_membership:
                    return Err(ParseIssue { message: 'Only ordered comparison operators can be chained', token: op })
                compared := true
                left := Node('LogicalExpression', 'not in', op, [left, right])
                continue
            let power = binding_power(op.kind)
            if power < minimum:
                return Ok(left)
            if op.kind == '??':
                let values = [left]
                let separators: list[Token] = []
                loop self.peek().kind == '??':
                    separators.append(self.advance())
                    values.append(try self.expression(power + 1, depth + 1))
                let index = separators.len()
                left := values.get(index)
                loop index > 0:
                    index -= 1
                    left := Node('CoalesceExpression', '', separators.get(index), [values.get(index), left])
                continue
            let _ = self.advance()
            let right_binding = op.kind == '**' ? power : power + 1
            let operand = try self.expression(right_binding, depth + 1)
            let right = op.kind == 'IN' ? try self.membership_range(operand, depth + 1) : operand
            let logical = comparison(op.kind) or op.kind == 'AND' or op.kind == 'OR'
            compared := comparison(op.kind)
            if compared and comparison(self.peek().kind):
                if not ordered_comparison(op.kind):
                    return Err(ParseIssue { message: 'Only ordered comparison operators can be chained', token: op })
                let operators = [Node('ComparisonOperator', op.kind, op, [])]
                let operands = [left, right]
                loop comparison(self.peek().kind):
                    let next_op = self.advance()
                    if not ordered_comparison(next_op.kind):
                        return Err(ParseIssue { message: 'Only ordered comparison operators can be chained', token: next_op })
                    operators.append(Node('ComparisonOperator', next_op.kind, next_op, []))
                    operands.append(try self.expression(power + 1, depth + 1))
                left := Node('ChainedComparisonExpression', '', op, [Node('ComparisonOperators', '', op, operators), Node('ComparisonOperands', '', op, operands)])
            else if op.kind == '..' or op.kind == '..=':
                left := Node('RangeExpression', op.kind, op, [left, right])
            else:
                left := Node(logical ? 'LogicalExpression' : 'BinaryExpression', op.kind, op, [left, right])

    fn membership_range(self, start: Node, depth: int64) -> Result[Node, ParseIssue]:
        let result = start
        loop self.peek().kind in ['..', '..=']:
            let operator = self.advance()
            let stop = try self.expression(7, depth)
            result := Node('RangeExpression', operator.kind, operator, [result, stop])
        return Ok(result)
