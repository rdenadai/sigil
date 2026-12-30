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
    if parameters.value not in ['++', '+pure+'] or subject.children.get(3).children.len() != 0 or effects.children.len() != 0:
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

# The input promise belongs to the original routine. The output promise
# belongs to the decorator. They need not be the same.
fn pure_callback(annotation: Node) -> bool:
    if annotation.kind == 'GroupedReturnType' and annotation.children.len() == 1:
        return pure_callback(annotation.children.get(0))
    if annotation.kind != 'TypeAnnotation' or annotation.value != 'CALLABLE' or annotation.children.len() == 0:
        return false
    let last = annotation.children.get(annotation.children.len() - 1)
    return last.kind == 'EffectList' and last.value == 'explicit' and last.children.len() == 0

fn callback_type(source: Node, annotation: Node) -> Node:
    if not pure_callback(annotation) or source.value != 'CALLABLE':
        return source
    let effects = Node('EffectList', 'explicit', source.token, [])
    return Node('TypeAnnotation', 'CALLABLE', source.token, [...source.children, effects])

fn lower_decorated(node: Node, routines: map[string, Node]) -> list[Node]:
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
    let outer = result
    let class_decorator = subject.kind == 'ClassDeclaration'
    let promised = not class_decorator and (subject.children.get(0).value == '+pure+' or subject.children.get(4).value == 'explicit')
    for index in 0..decorators.len():
        let expression = decorators.get(index)
        let name = private_name(at, `value{index}`)
        let input = result
        let output = result
        let routine = routines.get(expression.value)
        if (not class_decorator and expression.kind == 'Identifier' and routine is Node and
            routine.children.get(0).children.len() == 1 and routine.children.get(1).children.len() > 0):
            let parameter = routine.children.get(0).children.get(0)
            if parameter.children.len() > 0:
                input := callback_type(result, parameter.children.get(0))
            output := callback_type(result, routine.children.get(1).children.get(0))
        if index == 0:
            outer := output
        let expected = Node('TypeAnnotation', 'CALLABLE', at, [input, output])
        let broken = index == 0 and promised and not pure_callback(output)
        let value = Node('DecoratorValue', broken ? subject.value : '', broken ? subject.token : expression.token, [expected, expression])
        setup.append(Node('ConstantDeclaration', name, expression.token, [expected, value]))
    let initial = private_name(at, `{subject.value}.original`)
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
    functions.append(generated_routine(initialize, at, outer, setup))
    let slot = private_name(at, `{subject.value}.slot`)
    functions.append(Node('ConstantDeclaration', slot, at, [outer, Node('CallExpression', initialize, at, [])]))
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
    let routines: map[string, Node] = {}
    for node in nodes:
        let subject = node.kind == 'ExportDeclaration' and node.value == 'declaration' ? node.children.get(0) : node
        if subject.kind == 'FunctionDeclaration':
            routines.set(subject.value, subject)
    for node in nodes:
        for prepared in lower_decorated(node, routines):
            lowered.append(lower_nested_decorators(prepared))
    return lowered
