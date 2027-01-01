from lexer_core import Token, valid_numeric_suffix

from parser_ast import Node, ParseIssue, ParseReport, depth_issue, MAX_TREE_DEPTH
from parser_operators import binding_power, collection_type, comparison, compound_assignment, expression_start, type_annotation

from parser_expressions import ExpressionParser, reserved_message
from parser_decorators import decorate, attribute_wrapper

fn binding_target(node: Node) -> bool:
    if node.kind == 'IdentifierPattern' or node.kind == 'WildcardPattern' or node.kind == 'RestPattern' or node.kind == 'TypePattern' or node.kind == 'ShorthandPattern':
        return true
    if node.kind != 'TuplePattern' and node.kind != 'StructPattern' and node.kind != 'MapEntry' and node.kind != 'ShorthandPattern':
        return false
    for child in node.children:
        if not binding_target(child):
            return false
    return true

export class Parser(ExpressionParser):
    unsafe_depth: int64 = 0

    pub fn new(tokens: list[Token]):
        super(tokens)

    fn variable_decl(self) -> Result[Node, ParseIssue]:
        let keyword = self.advance()
        if self.destructuring_start():
            let binding = try self.pattern(0, destructuring=true)
            if not binding_target(binding):
                return Err(ParseIssue { message: 'Invalid declaration binding', token: binding.token })
            let _ = try self.take('=')
            let source = try self.expression(1, 0)
            try self.line_end(source)
            return Ok(Node('DestructuringDeclaration', keyword.kind == 'CONST' ? 'const' : '', binding.token, [source, binding]))
        let name_kind = self.peek().kind == '_' ? '_' : 'IDENTIFIER'
        let name = try self.take(name_kind)
        let parts: list[Node] = []
        if self.peek().kind == ':':
            let _ = self.advance()
            parts.append(try self.annotation())
        if self.peek().kind == '=':
            let _ = self.advance()
            parts.append(try self.expression(1, 0))
        try self.line_end(parts.len() == 0 ? None : parts.get(parts.len() - 1))
        let kind = keyword.kind == 'CONST' ? 'ConstantDeclaration' : 'VariableDeclaration'
        return Ok(Node(kind, name.value, name, parts))

    fn owned_declaration(self) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let decl = try self.variable_decl()
        let reason = ''
        if decl.kind == 'DestructuringDeclaration':
            reason := 'declares one name, not a pattern'
        else if decl.value == '_':
            reason := `needs a name, and '_' is not one`
        else if decl.children.len() == 0 or (decl.children.len() == 1 and decl.children.get(0).kind == 'TypeAnnotation'):
            reason := 'needs a value'
        if reason != '':
            return Err(ParseIssue { message: `'{token.value}' {reason}`, token: token })
        return Ok(Node('OwnedDeclaration', token.value, token, [decl]))

    fn destructuring_start(self) -> bool:
        let token = self.peek()
        return token.kind == '(' or (token.kind == 'IDENTIFIER' and self.tokens.get(self.position + 1).kind == '{')

    fn assignment_pattern(self) -> Node:
        let start = self.position
        let indentation = self.layout_depth
        let parsed = self.pattern(0, false, destructuring=true)
        let missing = Node('', '', self.tokens.get(start), [])
        let candidate = match parsed:
            Ok(pattern) => pattern
            Err(_) => missing
        if self.peek().kind == ':=' and candidate.kind != 'IdentifierPattern' and candidate.kind != 'WildcardPattern' and binding_target(candidate):
            return candidate
        self.position := start
        self.layout_depth := indentation
        return missing

    fn module_name(self) -> Result[string, ParseIssue]:
        let name = try self.take('IDENTIFIER')
        let parts = [name.value]
        loop self.peek().kind == '.':
            let _ = self.advance()
            let next = try self.take('IDENTIFIER')
            parts.append(next.value)
        return Ok('.'.join(parts))

    fn import_statement(self) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let address = try self.module_name()
        let names: list[Node] = []
        if token.kind == 'IMPORT':
            if self.peek().kind == 'AS':
                let _ = self.advance()
                let alias_token = try self.take('IDENTIFIER')
                names.append(Node('ModuleAlias', alias_token.value, alias_token, []))
        else:
            let _ = try self.take('IMPORT')
            loop:
                let name = try self.take('IDENTIFIER')
                let alias: list[Node] = []
                if self.peek().kind == 'AS':
                    let _ = self.advance()
                    let alias_token = try self.take('IDENTIFIER')
                    alias.append(Node('ModuleAlias', alias_token.value, alias_token, []))
                names.append(Node('ImportedName', name.value, name, alias))
                if self.peek().kind != ',':
                    break
                let _ = self.advance()
        try self.line_end()
        return Ok(Node('ImportStatement', address, token, names))

    fn module_declaration(self) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let address = try self.module_name()
        let _ = try self.take('NEWLINE')
        return Ok(Node('ModuleDeclaration', address, token, []))

    fn export_declaration(self, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let next = self.peek()
        if next.kind == 'IDENTIFIER' and not self.function_start() and next.value != 'extern':
            let names: list[Node] = []
            loop:
                let name = try self.take('IDENTIFIER')
                names.append(Node('Identifier', name.value, name, []))
                if self.peek().kind != ',':
                    break
                let _ = self.advance()
            let _ = try self.take('NEWLINE')
            return Ok(Node('ExportDeclaration', 'names', token, names))
        let declaration = try self.statement(false, depth + 1)
        # `export @repr(C)` means the same as `@repr(C) export`: the attribute stays outside.
        let wrappers: list[Node] = []
        loop declaration.kind != 'Decorator' and attribute_wrapper(declaration.kind):
            wrappers.append(declaration)
            declaration := declaration.children.get(1)
        if declaration.kind != 'DestructuringDeclaration' and declaration.kind != 'FunctionDeclaration' and declaration.kind != 'VariableDeclaration' and declaration.kind != 'ConstantDeclaration' and declaration.kind != 'RecordDeclaration' and declaration.kind != 'EnumDeclaration' and declaration.kind != 'ClassDeclaration' and declaration.kind != 'ProtocolDeclaration' and declaration.kind != 'LiteralDeclaration' and declaration.kind != 'ExternWrapper' and declaration.kind != 'RefinementDeclaration' and declaration.kind != 'TypeAliasDeclaration':
            return Err(ParseIssue { message: 'export must wrap a declaration or list of names', token: token })
        let exported = Node('ExportDeclaration', 'declaration', token, [declaration])
        loop wrappers.len() > 0:
            let wrapper = wrappers.get(wrappers.len() - 1)
            let _ = wrappers.pop()
            exported := Node(wrapper.kind, wrapper.value, wrapper.token, [wrapper.children.get(0), exported])
        return Ok(exported)

    fn type_parameters(self) -> Result[list[Node], ParseIssue]:
        let parameters: list[Node] = []
        if self.peek().kind != '[':
            return Ok(parameters)
        let _ = self.advance()
        loop:
            let name = try self.take('IDENTIFIER')
            let bound: list[Node] = []
            if self.peek().kind == ':':
                let _ = self.advance()
                let anchor = self.peek()
                let bounds = [try self.annotation()]
                loop self.peek().kind == '&':
                    let _ = self.advance()
                    bounds.append(try self.annotation())
                bound.append(bounds.len() == 1 ? bounds.get(0) : Node('BoundTypes', '', anchor, bounds))
            parameters.append(Node('TypeParameter', name.value, name, bound))
            if self.peek().kind != ',':
                break
            let _ = self.advance()
        let _ = try self.take(']')
        return Ok(parameters)

    fn record_field(self) -> Result[Node, ParseIssue]:
        let name = self.peek().kind == '_' ? self.advance() : try self.member_name()
        let parts: list[Node] = []
        if self.peek().kind == ':':
            let _ = self.advance()
            parts.append(try self.annotation())
        if self.peek().kind == '=':
            let _ = self.advance()
            parts.append(try self.expression(1, 0))
        return Ok(Node('RecordField', name.value, name, parts))

    fn declaration_block_start(self) -> Result[bool, ParseIssue]:
        let _ = try self.take(':')
        return self.open_layout()

    fn contract_starts(self, family: string) -> bool:
        let token = self.peek()
        if token.kind != 'IDENTIFIER' or family == '':
            return false
        let word = token.value
        let allowed = (family == 'fn' and (word == 'requires' or word == 'ensures' or word == 'decreases')) or (family == 'loop' and (word == 'invariant' or word == 'decreases')) or (family == 'record' and word == 'invariant')
        let following = self.tokens.get(self.position + 1).kind
        return allowed and following != 'NEWLINE' and following != 'EOF' and following != ':' and following != '.' and following != '=' and following != ':=' and following != ',' and following != '[' and not compound_assignment(following)

    fn contract_clause(self) -> Result[Node, ParseIssue]:
        let word = self.advance()
        let content = [try self.expression(1, 0)]
        content.append(Node('SourceEnd', '', self.tokens.get(self.position - 1), []))
        if word.value != 'decreases' and self.peek().kind == ',':
            let _ = self.advance()
            let message = try self.take('STRING')
            content.append(Node('ContractMessage', message.value, message, []))
        try self.line_end()
        return Ok(Node('ContractClause', word.value, word, content))

    fn record_decl(self) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let name = try self.take('IDENTIFIER')
        let params = try self.type_parameters()
        let fields = [Node('TypeParameters', '', token, params)]
        if not (try self.declaration_block_start()):
            return Ok(Node('RecordDeclaration', name.value, token, fields))
        let field_depth = self.layout_depth
        let contract = false
        loop self.peek().kind != 'DEDENT' and self.peek().kind != 'EOF':
            if self.peek().kind == 'INDENT':
                self.skip_unexpected_indentation(field_depth)
                self.skip_blank_lines()
                continue
            if self.contract_starts('record'):
                contract := true
                fields.append(try self.contract_clause())
            else:
                if contract:
                    return Err(ParseIssue { message: 'The fields of a record go before its invariants', token: self.peek(), code: 'E0400' })
                fields.append(try self.record_field())
                let _ = try self.take('NEWLINE')
            self.skip_blank_lines()
        let _ = try self.take('DEDENT')
        return Ok(Node('RecordDeclaration', name.value, token, fields))

    fn enum_decl(self) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let name = try self.take('IDENTIFIER')
        let params = try self.type_parameters()
        let variants = [Node('TypeParameters', '', token, params)]
        if not (try self.declaration_block_start()):
            return Ok(Node('EnumDeclaration', name.value, token, variants))
        loop self.peek().kind != 'DEDENT' and self.peek().kind != 'EOF':
            let variant = try self.take('IDENTIFIER')
            if variant.value == 'pass':
                return Err(ParseIssue { message: `'pass' cannot name a variant: enum '{name.value}' needs at least one`, token: variant,
                    help: 'Write each variant by its name: an enum without variants has no values' })
            let fields: list[Node] = []
            if self.peek().kind == '{':
                let opening = self.advance()
                if self.peek().kind == '}':
                    return Err(ParseIssue { message: `Variant '{variant.value}' has no fields`, token: opening,
                        help: ''.join(['Write a variant without fields as a plain name: `', variant.value, '`']) })
                loop:
                    fields.append(try self.record_field())
                    if self.peek().kind != ',':
                        break
                    let _ = self.advance()
                    if self.peek().kind == '}':
                        break
                let _ = try self.take('}')
            if self.peek().kind == '->':
                let _ = self.advance()
                fields.append(Node('VariantResult', '', variant, [try self.annotation(1)]))
            let _ = try self.take('NEWLINE')
            variants.append(Node('EnumVariant', '.'.join([name.value, variant.value]), variant, fields))
            self.skip_blank_lines()
        let _ = try self.take('DEDENT')
        return Ok(Node('EnumDeclaration', name.value, token, variants))

    fn function_start(self) -> bool:
        let tok = self.peek()
        if tok.kind == 'FUNCTION':
            return true
        if tok.kind == 'ASYNC':
            return self.tokens.get(self.position + 1).kind == 'FUNCTION'
        if tok.value == 'pure' or tok.value == 'lemma':
            let following = self.tokens.get(self.position + 1)
            return following.kind == 'FUNCTION' or following.kind == 'ASYNC'
        return false

    fn class_like(self, depth: int64) -> Result[Node, ParseIssue]:
        let abstract_class = self.peek().kind == 'ABSTRACT'
        if abstract_class:
            let _ = self.advance()
        let leader = self.advance()
        let name = try self.take('IDENTIFIER')
        let params = try self.type_parameters()
        let parents: list[Node] = []
        if self.peek().kind == '(':
            let _ = self.advance()
            parents.append(try self.annotation(1))
            loop self.peek().kind == ',':
                let _ = self.advance()
                parents.append(try self.annotation(1))
            let _ = try self.take(')')
        let kind = match leader.kind:
            'CLASS' => 'ClassDeclaration'
            'PROTOCOL' => 'ProtocolDeclaration'
            _ => 'EffectDeclaration'
        let members = [Node('TypeParameters', '', leader, params), Node('Parents', abstract_class ? 'abstract' : '', leader, parents)]
        if not (try self.declaration_block_start()):
            return Ok(Node(kind, name.value, leader, members))
        let member_depth = self.layout_depth
        loop self.peek().kind != 'DEDENT' and self.peek().kind != 'EOF':
            if self.peek().kind == 'INDENT':
                self.skip_unexpected_indentation(member_depth)
                self.skip_blank_lines()
                continue
            let parent = self.enclosing_class
            let parent_generics = self.enclosing_generics
            if leader.kind == 'CLASS':
                self.enclosing_class := name.value
                let own: list[string] = []
                for parameter in params:
                    own.append(parameter.value)
                self.enclosing_generics := own
            let member = self.peek().kind == '@' and leader.kind != 'EFFECT' ? self.decorated_member(leader.kind, depth) : self.class_member(leader.kind, depth)
            self.enclosing_class := parent
            self.enclosing_generics := parent_generics
            members.append(try member)
            self.skip_blank_lines()
        let _ = try self.take('DEDENT')
        return Ok(Node(kind, name.value, leader, members))

    fn decorated_member(self, category: string, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let attribute = try self.expression(1, 0)
        if attribute.value != 'finishes' or (attribute.kind != 'Identifier' and attribute.kind != 'CallExpression'):
            return Err(ParseIssue { message: 'A method takes no decorator, only @finishes', token: token })
        if attribute.kind == 'CallExpression':
            return Err(ParseIssue { message: 'Before a method, @finishes takes no name: it ends the object', token: token })
        let _ = try self.take('NEWLINE')
        self.skip_blank_lines()
        let member = try self.class_member(category, depth)
        if member.kind != 'ClassMethod' and member.kind != 'ProtocolMethod':
            return Err(ParseIssue { message: '@finishes goes only before a function or a method', token: token })
        let is_static = false
        for modifier in member.children.get(0).children:
            if modifier.value == 'STATIC':
                is_static := true
        if member.value == 'new' or is_static:
            return Err(ParseIssue { message: `@finishes ends an object, and '{member.value}' is not called on one`, token: token })
        return Ok(Node('FinishingMethod', '', token, [member]))

    fn class_member(self, category: string, depth: int64) -> Result[Node, ParseIssue]:
        let flags: list[Node] = []
        let marker = self.peek()
        loop self.peek().kind == 'PUB' or self.peek().kind == 'STATIC' or self.peek().kind == 'OVERRIDE' or self.peek().kind == 'CONST':
            # A modifier followed by a colon is the field's own name.
            if self.tokens.get(self.position + 1).kind == ':':
                break
            let flag = self.advance()
            for seen in flags:
                if seen.value == flag.kind:
                    return Err(ParseIssue { message: `Duplicate modifier '{flag.value}'`, token: flag })
            flags.append(Node('Modifier', flag.kind, flag, []))
        let modifiers = Node('Modifiers', '', marker, flags)
        if self.function_start() and self.tokens.get(self.position + 1).kind != ':':
            let is_static = false
            for flag in flags:
                if flag.value == 'CONST':
                    return Err(ParseIssue { message: '\'const\' cannot modify a method', token: flag.token })
                if flag.value == 'STATIC':
                    is_static := true
            let fn_node = try self.function_decl(depth, true, category != 'CLASS', is_static, effect_form=category == 'EFFECT')
            let kind = match category:
                'CLASS' => 'ClassMethod'
                'PROTOCOL' => 'ProtocolMethod'
                _ => 'EffectOperation'
            return Ok(Node(kind, fn_node.value, fn_node.token, [modifiers, fn_node]))
        if category == 'EFFECT':
            let _ = try self.take('FUNCTION')
        if category == 'PROTOCOL' and self.peek().kind == 'TYPE' and self.tokens.get(self.position + 1).kind != ':':
            let _ = self.advance()
            let name = try self.take('IDENTIFIER')
            let _ = try self.take('NEWLINE')
            return Ok(Node('ProtocolAssociatedType', name.value, name, []))
        if (self.peek().value == 'pass' or self.peek().value == '...') and self.tokens.get(self.position + 1).kind == 'NEWLINE':
            let stub = self.advance()
            let _ = try self.take('NEWLINE')
            return Ok(Node('EmptyMember', '', stub, []))
        for flag in flags:
            if category == 'PROTOCOL' and flag.value == 'STATIC':
                let _ = try self.take('FUNCTION')
            if flag.value == 'OVERRIDE':
                return Err(ParseIssue { message: '\'override\' cannot modify an attribute', token: flag.token })
        if self.peek().kind != 'IDENTIFIER' and self.tokens.get(self.position + 1).kind != ':':
            let token = self.peek()
            let _ = try self.take('IDENTIFIER')
        let field = try self.record_field()
        try self.line_end()
        let kind = category == 'CLASS' ? 'ClassAttribute' : 'ProtocolField'
        field.children.append(modifiers)
        return Ok(Node(kind, field.value, field.token, field.children))

    fn extern_decl(self, depth: int64) -> Result[Node, ParseIssue]:
        let token = self.advance()
        let abi = try self.take('STRING')
        let names = [Node('ExternABI', abi.value, abi, [])]
        if self.peek().kind == 'AS':
            let _ = self.advance()
            let name = try self.take('STRING')
            names.append(Node('ExternName', name.value, name, []))
        if self.peek().kind != 'FUNCTION':
            return Err(ParseIssue { message: 'extern ABI string must be followed by \'fn\'', token: self.peek() })
        let extern_fn = try self.function_decl(depth, extern_form=true)
        names.append(extern_fn)
        return Ok(Node('ExternWrapper', extern_fn.value, token, names))

    fn type_declaration(self) -> Result[Node, ParseIssue]:
        let keyword = self.advance()
        let name = try self.take('IDENTIFIER')
        if self.peek().kind == '[':
            return Err(ParseIssue { message: `The type '{name.value}' cannot have parameters`, token: self.peek(), code: 'E0400',
                help: 'Write the whole type after the `=`, or declare a record, an enum or a class with parameters' })
        let _ = try self.take('=')
        let base = try self.annotation()
        if self.peek().value != 'where':
            try self.line_end()
            return Ok(Node('TypeAliasDeclaration', name.value, keyword, [base]))
        let where = self.advance()
        let first = self.peek()
        let condition = try self.expression(1, 0)
        let end = Node('SourceEnd', '', self.tokens.get(self.position - 1), [])
        let start = Node('SourceStart', '', first, [])
        try self.line_end(condition)
        return Ok(Node('RefinementDeclaration', name.value, keyword, [base, Node('ContractClause', 'where', where, [condition, end, start])]))

    # `case` is a reserved word everywhere but after `@`.
    fn attribute_expression(self, depth: int64) -> Result[Node, ParseIssue]:
        if self.peek().kind != 'CASE' or self.tokens.get(self.position + 1).kind != '(':
            return self.expression(1, 0)
        let name = self.advance()
        let _ = self.advance()
        return Ok(Node('CallExpression', 'case', name, try self.call_arguments(depth)))

    fn decorated(self, function_body: bool, depth: int64) -> Result[Node, ParseIssue]:
        let marker = self.advance()
        let expression = try self.attribute_expression(depth)
        let _ = try self.take('NEWLINE')
        self.skip_blank_lines()
        if self.peek().kind == 'INDENT':
            let issue = self.indentation_issue(self.tokens.get(self.position + 1))
            let layout = self.layout_depth
            let _ = self.advance()
            loop self.layout_depth > layout and self.peek().kind != 'EOF':
                let _ = self.advance()
            return Err(issue)
        if self.peek().kind == 'EOF' or self.peek().kind == 'DEDENT':
            return Err(ParseIssue { message: 'Decorator must precede a declaration', token: marker })
        let target = try self.statement(function_body, depth + 1)
        return decorate(expression, target, marker, self.layout_depth, self.unsafe_depth)
