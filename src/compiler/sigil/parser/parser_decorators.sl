from lexer_core import Token
from parser_ast import Node, ParseIssue

fn modifier_target(node: Node) -> Node:
    if node.kind == 'ExportDeclaration' and node.children.len() == 1 and node.value == 'declaration':
        return node.children.get(0)
    return node

export fn attribute_wrapper(kind: string) -> bool:
    return kind == 'Decorator' or kind == 'DerivedAttribute' or kind == 'FinishesAttribute' or kind == 'VerifyAttribute' or kind == 'ReprAttribute'

fn has_attribute(node: Node, kind: string) -> bool:
    let current = modifier_target(node)
    loop attribute_wrapper(current.kind):
        if current.kind == kind:
            return true
        current := modifier_target(current.children.get(1))
    return false

fn declaration_under(node: Node) -> Node:
    let current = modifier_target(node)
    loop attribute_wrapper(current.kind):
        current := modifier_target(current.children.get(1))
    return current

fn literal_argument(expr: Node, name: string) -> bool:
    if expr.kind != 'CallExpression' or expr.children.len() != 1:
        return false
    let child = expr.children.get(0)
    return child.kind == 'Identifier' and child.value == name

export fn decorate(expr: Node, target: Node, token: Token, layout: int64, unsafe_depth: int64) -> Result[Node, ParseIssue]:
    let subject = modifier_target(target)
    if expr.value == 'derive' and (expr.kind == 'Identifier' or expr.kind == 'CallExpression'):
        let concrete = declaration_under(subject)
        if layout != 0 or (concrete.kind != 'ClassDeclaration' and concrete.kind != 'RecordDeclaration' and concrete.kind != 'EnumDeclaration'):
            return Err(ParseIssue { message: '@derive goes only before a class, record or enum of a module', token: token })
        if expr.kind != 'CallExpression' or expr.children.len() == 0:
            return Err(ParseIssue { message: '@derive takes the names of protocols: @derive(Equatable, Hashable)', token: token })
        for argument in expr.children:
            if argument.kind != 'Identifier':
                return Err(ParseIssue { message: '@derive takes the names of protocols: @derive(Equatable, Hashable)', token: token })
        if has_attribute(subject, 'DerivedAttribute'):
            return Err(ParseIssue { message: 'Name every protocol in one @derive', token: token })
        return Ok(Node('DerivedAttribute', '', token, [expr, target]))

    if expr.value == 'finishes' and (expr.kind == 'Identifier' or expr.kind == 'CallExpression'):
        if subject.kind == 'Decorator' or has_attribute(subject, 'FinishesAttribute'):
            return Err(ParseIssue { message: 'A function with @finishes takes no other decorator', token: token })
        let routine = subject.kind == 'ExternWrapper' ? subject.children.get(subject.children.len() - 1) : subject
        if routine.kind != 'FunctionDeclaration' and routine.kind != 'ExternDeclaration':
            return Err(ParseIssue { message: '@finishes goes only before a function or a method', token: token })
        if expr.kind != 'CallExpression' or expr.children.len() != 1 or expr.children.get(0).kind != 'Identifier':
            return Err(ParseIssue { message: 'Before a function, @finishes names one parameter: @finishes(name)', token: token })
        let argument = expr.children.get(0)
        if routine.children.len() != 0 and routine.children.get(0).kind == 'Parameters':
            for param in routine.children.get(0).children:
                if param.value == argument.value:
                    return Ok(Node('FinishesAttribute', '', token, [expr, target]))
        return Err(ParseIssue { message: `'{routine.value}' has no parameter '{argument.value}'`, token: argument.token })

    if expr.value == 'verify' and literal_argument(expr, 'strict'):
        let routine = subject.kind == 'FinishesAttribute' ? declaration_under(subject) : subject
        if routine.kind != 'FunctionDeclaration' and routine.kind != 'MainDeclaration':
            return Err(ParseIssue { message: '@verify(strict) goes only before a function', token: token })
        if layout != 0:
            let detail = unsafe_depth != 0 ? 'cannot appear inside \'unsafe:\'' : 'are only allowed at module top level'
            return Err(ParseIssue { message: `@verify(strict) functions {detail}`, token: token })
        return Ok(Node('VerifyAttribute', '', token, [expr, target]))

    if has_attribute(subject, 'FinishesAttribute'):
        return Err(ParseIssue { message: 'A function with @finishes takes no other decorator', token: token })
    # `@inject` goes before an optional `export`.
    if expr.value == 'inject' and target.kind == 'ExportDeclaration' and subject.kind == 'FunctionDeclaration':
        return Ok(Node('Decorator', '', token, [expr, target]))
    let inner = target
    loop inner.kind == 'Decorator':
        inner := inner.children.get(1)
    if target.kind == 'TestDeclaration' or (inner.kind == 'TestDeclaration' and expr.value != 'inject'):
        # SEP-122: a test takes injection, and no decorator of the program.
        if expr.value != 'inject' or expr.kind != 'CallExpression':
            return Err(ParseIssue { message: 'A test takes only the attribute @inject(...)', token: token })
        return Ok(Node('Decorator', '', token, [expr, target]))
    let concrete = declaration_under(subject)
    if concrete.kind == 'RecordDeclaration' and (subject.kind == 'RecordDeclaration' or attribute_wrapper(subject.kind)):
        if expr.value != 'repr' or not literal_argument(expr, 'C'):
            return Err(ParseIssue { message: 'A record takes only the attributes @repr(C) and @derive', token: token })
        if layout != 0:
            let detail = unsafe_depth != 0 ? 'cannot appear inside \'unsafe:\'' : 'are only allowed at module top level'
            return Err(ParseIssue { message: `@repr(C) records {detail}`, token: token })
        return Ok(Node('ReprAttribute', '', token, [expr, target]))
    if target.kind == 'MainDeclaration':
        return Err(ParseIssue { message: 'Decorators cannot be applied to main', token: token })
    let decorated = target.kind == 'DerivedAttribute' or target.kind == 'VerifyAttribute' ? concrete : target
    if decorated.kind == 'ExternWrapper':
        decorated := decorated.children.get(decorated.children.len() - 1)
    if decorated.kind != 'ClassDeclaration' and decorated.kind != 'FunctionDeclaration' and decorated.kind != 'Decorator':
        return Err(ParseIssue { message: 'Decorators may only precede function or class declarations', token: token })
    if decorated.kind == 'FunctionDeclaration' and decorated.children.len() > 0:
        let header = decorated.children.get(0)
        if header.kind == 'Parameters' and 'lemma' in header.value.split('+'):
            return Err(ParseIssue { message: 'A lemma takes no decorator but `@verify(strict)`', token: token, code: 'E0436' })
    return Ok(Node('Decorator', '', token, [expr, target]))
