from lexer_core import Token
from parser_ast import Node

fn private_name(anchor: Token, part: string) -> string:
    return `.decorator.{anchor.line}.{anchor.column}.{part}`

fn generated_routine(name: string, token: Token, returned: Node, body: list[Node]) -> Node:
    return Node('FunctionDeclaration', name, token, [
        Node('Parameters', '++', token, []),
        Node('ReturnType', '', token, [returned]),
        Node('Block', '', token, body),
        Node('TypeParameters', '', token, []),
        Node('EffectList', '', token, []),
    ])

fn decorator_result(subject: Node) -> Option[Node]:
    let at = subject.token
    if subject.kind == 'ClassDeclaration' and subject.children.get(0).children.len() == 0:
        return Node('TypeAnnotation', 'ClassValue', at, [Node('TypeAnnotation', subject.value, at, [])])
    if subject.kind != 'FunctionDeclaration':
        return None
    let parameters = subject.children.get(0)
    let effects = subject.children.get(4)
    if parameters.value != '++' or subject.children.get(3).children.len() != 0 or effects.children.len() != 0 or effects.value == 'explicit':
        return None
    let parts: list[Node] = []
    for parameter in parameters.children:
        parts.append(parameter.children.get(0))
    let returns = subject.children.get(1)
    parts.append(returns.children.get(0, Node('TypeAnnotation', 'NONE', at, [])))
    return Node('TypeAnnotation', 'CALLABLE', at, parts)

fn wrapper(subject: Node, slot: string, at: Token) -> Node:
    let children: list[Node] = []
    for child in subject.children:
        children.append(child)
    let arguments: list[Node] = []
    for parameter in children.get(0).children:
        arguments.append(Node('Identifier', parameter.value, parameter.token, []))
    let call = Node('CallExpression', slot, at, arguments)
    let result = Node('ReturnStatement', '', at, [call])
    children.set(2, Node('Block', '', at, [result]))
    return Node(subject.kind, subject.value, subject.token, children)

fn lower_decorated(node: Node) -> list[Node]:
    let exported = node.kind == 'ExportDeclaration' and node.value == 'declaration'
    let subject = exported ? node.children.get(0) : node
    if subject.kind != 'Decorator':
        return [node]
    let decorators: list[Node] = []
    let at = subject.token
    loop subject.kind == 'Decorator':
        decorators.append(subject.children.get(0))
        subject := subject.children.get(1)
    let result = decorator_result(subject)
    if result is not Node:
        return [node]
    let setup: list[Node] = []
    let functions: list[Node] = []
    let expected = Node('TypeAnnotation', 'CALLABLE', at, [result, result])
    for index in 0..decorators.len():
        let expression = decorators.get(index)
        let name = private_name(at, `value{index}`)
        let value = Node('DecoratorValue', '', expression.token, [expected, expression])
        setup.append(Node('ConstantDeclaration', name, expression.token, [expected, value]))
    let class_decorator = subject.kind == 'ClassDeclaration'
    let initial = private_name(at, 'original')
    let value = Node('Identifier', initial, at, [])
    if class_decorator:
        functions.append(exported ? Node('ExportDeclaration', 'declaration', node.token, [subject]) : subject)
        value := Node('ClassValueExpression', subject.value, at, [])
    else:
        functions.append(Node(subject.kind, initial, subject.token, subject.children))
    let index = decorators.len()
    loop index > 0:
        index -= 1
        let expression = decorators.get(index)
        let applied = Node('CallExpression', private_name(at, `value{index}`), expression.token, [value])
        value := class_decorator ? Node('ClassDecoratorGuard', subject.value, expression.token, [applied]) : applied
    setup.append(Node('ReturnStatement', '', at, [value]))
    let initialize = private_name(at, 'initialize')
    functions.append(generated_routine(initialize, at, result, setup))
    let slot = private_name(at, `{subject.value}.slot`)
    functions.append(Node('ConstantDeclaration', slot, at, [result, Node('CallExpression', initialize, at, [])]))
    if not class_decorator:
        let dispatch = wrapper(subject, slot, at)
        functions.append(exported ? Node('ExportDeclaration', 'declaration', node.token, [dispatch]) : dispatch)
    return functions

fn lower_nested_decorators(node: Node) -> Node:
    if node.kind in ['Block', 'ElseStatement', 'FinallyClause']:
        return Node(node.kind, node.value, node.token, lower_source_decorators(node.children))
    if node.kind in ['FunctionDeclaration', 'MainDeclaration', 'ConditionalStatement', 'IfStatement', 'ElseIfStatement',
                     'LoopStatement', 'ForStatement', 'TryStatement', 'CatchClause', 'ClassDeclaration',
                     'ClassMethod', 'ExportDeclaration', 'Decorator', 'VerifyAttribute', 'FinishesAttribute']:
        let children: list[Node] = []
        let changed = false
        for child in node.children:
            let lowered = lower_nested_decorators(child)
            children.append(lowered)
            changed := changed or lowered is not child
        if changed:
            return Node(node.kind, node.value, node.token, children)
    return node

export fn lower_source_decorators(nodes: list[Node]) -> list[Node]:
    let lowered: list[Node] = []
    for node in nodes:
        for prepared in lower_decorated(node):
            lowered.append(lower_nested_decorators(prepared))
    return lowered
