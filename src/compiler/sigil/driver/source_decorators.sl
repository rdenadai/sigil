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
    if parameters.value not in ['++', '+pure+'] or subject.children.get(3).children.len() != 0:
        return None
    let parts: list[Node] = []
    for parameter in parameters.children:
        parts.append(parameter.children.get(0))
    let returns = subject.children.get(1)
    parts.append(returns.children.get(0, Node('TypeAnnotation', 'NONE', at, [])))
    return Node('TypeAnnotation', 'CALLABLE', at, parts)

fn wrapper(subject: Node, slot: string, at: Token, effects: Node) -> Node:
    let children: list[Node] = []
    for child in subject.children:
        children.append(child)
    let arguments: list[Node] = []
    for parameter in children.get(0).children:
        arguments.append(Node('Identifier', parameter.value, parameter.token, []))
    let call = Node('CallExpression', slot, at, arguments)
    let result = Node('ReturnStatement', '', at, [call])
    children.set(2, Node('Block', '', at, [result]))
    children.set(4, effects)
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

fn callback_effects(annotation: Node) -> Node:
    if annotation.kind == 'GroupedReturnType' and annotation.children.len() == 1:
        return callback_effects(annotation.children.get(0))
    if annotation.kind == 'TypeAnnotation' and annotation.value == 'CALLABLE' and annotation.children.len() != 0:
        let last = annotation.children.get(annotation.children.len() - 1)
        if last.kind == 'EffectList':
            return last
    return Node('EffectList', '', annotation.token, [])

fn callback_type(source: Node, effects: Node) -> Node:
    if source.value != 'CALLABLE' or effects.children.len() == 0 and effects.value != 'explicit':
        return source
    return Node('TypeAnnotation', 'CALLABLE', source.token, [...source.children, effects])

fn has_effect(effects: Node, name: string) -> bool:
    for entry in effects.children:
        if entry.value == name:
            return true
    return false

# Read just the callable annotations of a named decorator or factory. The
# analyzer still checks all parameter and result types after specialization.
fn decorator_signature(expression: Node, routines: map[string, Node]) -> list[Node]:
    let routine = routines.get(expression.value)
    if routine is not Node or routine.children.get(1).children.len() == 0:
        return []
    let output = routine.children.get(1).children.get(0)
    if expression.kind == 'Identifier' and routine.children.get(0).children.len() == 1:
        let parameter = routine.children.get(0).children.get(0)
        if parameter.children.len() > 0:
            return [parameter.children.get(0), output]
    if expression.kind == 'CallExpression':
        if output.kind == 'GroupedReturnType':
            output := output.children.get(0)
        if output.kind == 'TypeAnnotation' and output.value == 'CALLABLE' and output.children.len() == 3:
            return [output.children.get(0), output.children.get(1)]
    return []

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
    if subject.kind == 'FunctionDeclaration' and subject.children.get(3).children.len() != 0:
        if generic_identity_chain(subject, decorators, routines):
            return [exported ? Node('ExportDeclaration', 'declaration', node.token, [subject]) : subject]
        return [node]
    let result = decorator_result(subject)
    if result is not Node:
        return [node]
    let setup: list[Node] = []
    let functions: list[Node] = []
    let outer = result
    let class_decorator = subject.kind == 'ClassDeclaration'
    let current = class_decorator ? Node('EffectList', '', at, []) : subject.children.get(4)
    let promised = not class_decorator and (subject.children.get(0).value == '+pure+' or
                   current.value == 'explicit' and current.children.len() == 0)
    # Evaluate decorator expressions in source order, but check the callable
    # flowing between layers in application order, from the innermost out.
    let reversed_setup: list[Node] = []
    let layer = decorators.len()
    loop layer > 0:
        layer -= 1
        let expression = decorators.get(layer)
        let name = private_name(at, `value{layer}`)
        let input = current
        let output = current
        let types: list[Node] = class_decorator ? [] : decorator_signature(expression, routines)
        if types.len() == 2:
            input := callback_effects(types.get(0))
            output := callback_effects(types.get(1))
        let expected = Node('TypeAnnotation', 'CALLABLE', at, [callback_type(result, input), callback_type(result, output)])
        let operands = [expected, expression]
        let hidden: list[Node] = []
        for requirement in current.children:
            if not has_effect(input, requirement.value):
                if requirement.value == 'Blocking':
                    if not has_effect(output, 'Blocking'):
                        hidden.append(requirement)
                else:
                    operands.append(requirement)
        let broken = layer == 0 and promised and not pure_callback(callback_type(result, output))
        let value = Node('DecoratorValue', broken ? subject.value : '', broken ? subject.token : expression.token, operands)
        reversed_setup.append(Node('ConstantDeclaration', name, expression.token, [expected, value]))
        current := hidden.len() == 0 ? output : Node('EffectList', 'explicit', output.token, [...output.children, ...hidden])
        outer := callback_type(result, output)
    let remaining = reversed_setup.len()
    loop remaining > 0:
        remaining -= 1
        setup.append(reversed_setup.get(remaining))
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
        let dispatch = wrapper(subject, slot, at, current)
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
        if node.kind == 'ConstantDeclaration' and node.children.len() > 0:
            let alias = node.children.get(node.children.len() - 1)
            if (alias.kind == 'TernaryExpression' and alias.children.get(1).kind == 'Identifier' and
                alias.children.get(2).kind == 'Identifier' and alias.children.get(1).value == alias.children.get(2).value):
                alias := alias.children.get(1)
            let named = routines.get(alias.value)
            if alias.kind == 'Identifier' and named is Node:
                routines.set(node.value, named)
    for node in nodes:
        for prepared in lower_decorated(node, routines):
            lowered.append(lower_nested_decorators(prepared))
    return lowered

# A generic identity neither executes initialization code nor replaces a
# callable. Keep the target declaration for specialization only when the
# full callable contract (including effects) is identical under renaming.
fn generic_identity_chain(subject: Node, decorators: list[Node], routines: map[string, Node]) -> bool:
    let variables = subject.children.get(3).children
    let parameters = subject.children.get(0)
    let returns = subject.children.get(1)
    if (variables.len() != 1 or variables.get(0).children.len() != 0 or parameters.value != '++' or
        returns.children.len() != 1):
        return false
    let parts: list[Node] = []
    for parameter in parameters.children:
        parts.append(parameter.children.get(0))
    parts.append(returns.children.get(0))
    parts.append(subject.children.get(4))
    let expected = Node('TypeAnnotation', 'CALLABLE', subject.token, parts)
    for expression in decorators:
        let routine = routines.get(expression.value)
        if (expression.kind != 'Identifier' or routine is not Node or routine.value != expression.value or
            routine.children.get(0).value != '++' or routine.children.get(0).children.len() != 1 or
            routine.children.get(2).children.len() != 1 or routine.children.get(4).children.len() != 0):
            return false
        let generic = routine.children.get(3).children
        let parameter = routine.children.get(0).children.get(0)
        let body = routine.children.get(2).children.get(0)
        if (generic.len() != 1 or generic.get(0).children.len() != 0 or parameter.children.len() != 1 or
            body.kind != 'ReturnStatement' or body.children.len() != 1 or body.children.get(0).kind != 'Identifier' or
            body.children.get(0).value != parameter.value):
            return false
        let annotations = decorator_signature(expression, routines)
        if annotations.len() != 2:
            return false
        for annotation in annotations:
            let matched: set[string] = {}
            if (not same_callback_shape(expected, annotation, variables.get(0).value, generic.get(0).value, matched) or
                matched.len() == 0):
                return false
    return true

fn same_callback_shape(expected: Node, actual: Node, original: string, parameter: string, matched: set[string]) -> bool:
    if actual.kind == 'GroupedReturnType' and actual.children.len() == 1:
        return same_callback_shape(expected, actual.children.get(0), original, parameter, matched)
    if expected.kind != actual.kind or expected.children.len() != actual.children.len():
        return false
    if expected.kind == 'TypeAnnotation' and expected.value == original:
        if actual.value != parameter:
            return false
        matched.add(original)
    else if expected.value != actual.value or actual.kind == 'TypeAnnotation' and actual.value == parameter:
        return false
    for index in 0..expected.children.len():
        if not same_callback_shape(expected.children.get(index), actual.children.get(index), original, parameter, matched):
            return false
    return true
