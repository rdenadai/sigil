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

# The parser stores a parameterless function with no explicit return
# type as just its statements. Body length does not distinguish the forms.
fn compact_routine(node: Node) -> bool:
    return (node.kind in ['FunctionDeclaration', 'MainDeclaration'] and
            (node.children.len() == 0 or node.children.get(0).kind != 'Parameters'))

fn decorator_result(subject: Node) -> Option[Node]:
    let at = subject.token
    if subject.kind == 'ClassDeclaration' and subject.children.get(0).children.len() == 0:
        return Node('TypeAnnotation', 'ClassValue', at, [Node('TypeAnnotation', subject.value, at, [])])
    if subject.kind != 'FunctionDeclaration':
        return None
    let parameters = subject.children.get(0)
    if parameters.value not in ['++', '+pure+', 'async++', 'async+pure+'] or subject.children.get(3).children.len() != 0:
        return None
    let parts: list[Node] = []
    for parameter in parameters.children:
        parts.append(parameter.children.get(0))
    let returns = subject.children.get(1)
    let output = returns.children.get(0, Node('TypeAnnotation', 'NONE', at, []))
    parts.append(parameters.value.starts_with('async+') ? Node('TypeAnnotation', 'Task', at, [output]) : output)
    return Node('TypeAnnotation', 'CALLABLE', at, parts)

fn wrapper(subject: Node, slot: string, at: Token, effects: Node, origin: string) -> Node:
    let children: list[Node] = []
    for child in subject.children:
        children.append(child)
    let arguments: list[Node] = []
    # The original routine and its wrapper own different parameter
    # bindings. Their annotations are keyed by kind, token and name.
    let header = children.get(0)
    let parameters: list[Node] = []
    for parameter in header.children:
        parameters.append(Node(parameter.kind, parameter.value, at, parameter.children))
        arguments.append(Node('Identifier', parameter.value, parameter.token, []))
    # Calling a decorated async function returns the decorator's Task
    # directly. Only the original routine allocates the underlying task.
    let mode = header.value
    if mode.starts_with('async+'):
        mode := mode.slice(5, mode.len())
        let returns = children.get(1)
        let result_type = returns.children.get(0, Node('TypeAnnotation', 'NONE', at, []))
        let task = Node('TypeAnnotation', 'Task', at, [result_type])
        children.set(1, Node('ReturnType', '', returns.token, [task]))
    children.set(0, Node(header.kind, mode, header.token, parameters))
    let call = Node('CallExpression', slot, at, arguments)
    let result = Node('ReturnStatement', origin, at, [call])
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
        if output.kind == 'TypeAnnotation' and output.value == 'CALLABLE':
            let count = output.children.len()
            if count == 2 or count == 3 and output.children.get(2).kind == 'EffectList':
                return [output.children.get(0), output.children.get(1)]
    return []

fn holds_decorator(node: Node) -> bool:
    if node.kind == 'DerivedAttribute':
        return holds_decorator(node.children.get(1))
    if node.kind == 'ExportDeclaration' and node.value == 'declaration':
        return holds_decorator(node.children.get(0))
    return node.kind == 'Decorator'

# `@derive` writes methods into the class, so it stays on the class and the
# decorators apply to the result, in either written order.
fn lower_derived(node: Node, routines: map[string, Node], nested: bool) -> list[Node]:
    let subject = node
    let derived: Option[Node] = None
    let public: Option[Node] = None
    let decorators: list[Node] = []
    loop subject.kind in ['Decorator', 'DerivedAttribute', 'ExportDeclaration']:
        if subject.kind == 'ExportDeclaration':
            public := subject
            subject := subject.children.get(0)
        else:
            if subject.kind == 'DerivedAttribute':
                derived := subject
            else:
                decorators.append(subject)
            subject := subject.children.get(1)
    loop decorators.len() > 0:
        let decorator = decorators.get(decorators.len() - 1)
        let _ = decorators.pop()
        subject := Node('Decorator', '', decorator.token, [decorator.children.get(0), subject])
    if public is Node:
        subject := Node('ExportDeclaration', 'declaration', public.token, [subject])
    let lowered = lower_decorated(subject, routines, nested)
    if derived is Node:
        for index in 0..lowered.len():
            let item = lowered.get(index)
            let target = item.kind == 'ExportDeclaration' and item.value == 'declaration' ? item.children.get(0) : item
            if target.kind == 'ClassDeclaration':
                lowered.set(index, Node('DerivedAttribute', '', derived.token, [derived.children.get(0), item]))
    return lowered

fn lower_decorated(node: Node, routines: map[string, Node], nested: bool) -> list[Node]:
    let exported = node.kind == 'ExportDeclaration' and node.value == 'declaration'
    let subject = exported ? node.children.get(0) : node
    if subject.kind != 'Decorator':
        return [node]
    let decorators: list[Node] = []
    let at = subject.token
    loop subject.kind == 'Decorator':
        decorators.append(subject.children.get(0))
        subject := subject.children.get(1)
    if subject.kind == 'FunctionDeclaration' and compact_routine(subject):
        let returned = Node('TypeAnnotation', 'NONE', subject.token, [])
        subject := generated_routine(subject.value, subject.token, returned, subject.children)
    # Keep nested class decorators intact for the scope diagnostic.
    if nested and subject.kind == 'ClassDeclaration':
        return [node]
    if subject.kind == 'ClassDeclaration' and subject.children.get(0).children.len() != 0:
        let registration = generic_class_registration(subject, decorators)
        if registration is not Node:
            return [node]
        let declaration = exported ? Node('ExportDeclaration', 'declaration', node.token, [subject]) : subject
        return [declaration, registration]
    if subject.kind == 'FunctionDeclaration' and subject.children.get(3).children.len() != 0:
        let declaration = exported ? Node('ExportDeclaration', 'declaration', node.token, [subject]) : subject
        if generic_identity_chain(subject, decorators, routines):
            return [declaration]
        let factory = generic_factory_registration(subject, decorators, routines)
        if factory is Node:
            return [declaration, factory]
        return [node]
    let result = decorator_result(subject)
    if result is not Node:
        return [node]
    let setup: list[Node] = []
    let functions: list[Node] = []
    let outer = result
    let class_decorator = subject.kind == 'ClassDeclaration'
    let current = class_decorator ? Node('EffectList', '', at, []) : subject.children.get(4)
    let promised = not class_decorator and (subject.children.get(0).value in ['+pure+', 'async+pure+'] or
                   current.value == 'explicit' and current.children.len() == 0)
    # Evaluate decorator expressions in source order, but check the callable
    # flowing between layers in application order, from the innermost out.
    let propagate_blocking = true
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
        if has_effect(input, 'Blocking') and not has_effect(output, 'Blocking'):
            propagate_blocking := false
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
    # The variable is initialized when the decorated declaration is reached.
    # Keep the @ location on the call, but anchor initialization at the subject.
    functions.append(Node('ConstantDeclaration', slot, subject.token, [outer, Node('CallExpression', initialize, at, [])]))
    if not class_decorator:
        let dispatch = wrapper(subject, slot, at, current, propagate_blocking ? initial : '')
        functions.append(exported ? Node('ExportDeclaration', 'declaration', node.token, [dispatch]) : dispatch)
    return functions

fn lower_nested_decorators(node: Node, inherited: map[string, Node]) -> Node:
    if compact_routine(node) or node.kind in ['Block', 'ElseStatement', 'FinallyClause']:
        return Node(node.kind, node.value, node.token, lower_source_decorators(node.children, inherited, nested=true))
    if node.kind in ['FunctionDeclaration', 'MainDeclaration', 'ConditionalStatement', 'IfStatement', 'ElseIfStatement',
                     'LoopStatement', 'ForStatement', 'TryStatement', 'CatchClause', 'ClassDeclaration',
                     'ClassMethod', 'ExportDeclaration', 'Decorator', 'VerifyAttribute', 'FinishesAttribute']:
        let children: list[Node] = []
        let changed = false
        let visible = inherited
        if inherited.len() > 0 and node.kind in ['FunctionDeclaration', 'MainDeclaration']:
            visible := copy_identity_templates(inherited)
            for parameter in node.children.get(0).children:
                let _ = visible.remove(parameter.value)
        for child in node.children:
            let lowered = lower_nested_decorators(child, visible)
            children.append(lowered)
            changed := changed or lowered is not child
        if changed:
            return Node(node.kind, node.value, node.token, children)
    return node

# The exported syntax is needed only for the structural identity check.
# Do not export arbitrary private declarations or copy function bodies.
export fn generic_identity_candidate(node: Node) -> bool:
    if (node.kind != 'FunctionDeclaration' or compact_routine(node) or node.children.len() < 4 or
        node.children.get(0).children.len() != 1 or node.children.get(3).children.len() != 1 or
        node.children.get(2).children.len() != 1):
        return false
    let result = node.children.get(2).children.get(0)
    return (result.kind == 'ReturnStatement' and result.children.len() == 1 and result.children.get(0).kind == 'Identifier' and
            result.children.get(0).value == node.children.get(0).children.get(0).value)

export fn lower_source_decorators(nodes: list[Node], inherited: map[string, Node], nested: bool = false) -> list[Node]:
    let lowered: list[Node] = []
    let routines = copy_identity_templates(inherited)
    let visible = copy_identity_templates(inherited)
    for node in nodes:
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration', 'FunctionDeclaration', 'ClassDeclaration']:
            let _ = routines.remove(node.value)
            let _ = visible.remove(node.value)
    for node in nodes:
        let subject = node.kind == 'ExportDeclaration' and node.value == 'declaration' ? node.children.get(0) : node
        if subject.kind == 'FunctionDeclaration' and not compact_routine(subject):
            routines.set(subject.value, subject)
            # A nested declaration sees the same effect contract as a module
            # declaration. Retain only potential decorators and factories.
            let returned = subject.children.get(1).children
            if (generic_identity_candidate(subject) or returned.len() == 1 and
                (returned.get(0).kind == 'GroupedReturnType' or returned.get(0).value == 'CALLABLE')):
                visible.set(subject.value, subject)
    for node in nodes:
        if node.kind == 'ConstantDeclaration' and node.children.len() > 0:
            let alias = node.children.get(node.children.len() - 1)
            if (alias.kind == 'TernaryExpression' and alias.children.get(1).kind == 'Identifier' and
                alias.children.get(2).kind == 'Identifier' and alias.children.get(1).value == alias.children.get(2).value):
                alias := alias.children.get(1)
            let named = routines.get(alias.value)
            if alias.kind == 'Identifier' and named is Node:
                routines.set(node.value, named)
                if visible.contains(alias.value):
                    visible.set(node.value, named)
    for node in nodes:
        let derived = node.kind in ['Decorator', 'DerivedAttribute', 'ExportDeclaration'] and holds_decorator(node)
        for prepared in derived ? lower_derived(node, routines, nested) : lower_decorated(node, routines, nested):
            lowered.append(lower_nested_decorators(prepared, visible))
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
    let expected = callback_type(Node('TypeAnnotation', 'CALLABLE', subject.token, parts), subject.children.get(4))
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
    # A parameter annotation retains an implicit effect list whereas a
    # return annotation may omit it. Explicit purity remains significant.
    if expected.kind != actual.kind or callback_arity(expected) != callback_arity(actual):
        return false
    if expected.kind == 'TypeAnnotation' and expected.value == original:
        if actual.value != parameter:
            return false
        matched.add(original)
    else if expected.value != actual.value or actual.kind == 'TypeAnnotation' and actual.value == parameter:
        return false
    for index in 0..callback_arity(expected):
        if not same_callback_shape(expected.children.get(index), actual.children.get(index), original, parameter, matched):
            return false
    return true

# A class template has no runtime identity until its type arguments are
# known. Analyze the registration as an ordinary generic function, with
# the same parameters as the class, then instantiate it for each layout.
fn generic_class_registration(subject: Node, decorators: list[Node]) -> Option[Node]:
    let at = subject.token
    let parameters = subject.children.get(0)
    let arguments: list[Node] = []
    for parameter in parameters.children:
        arguments.append(Node('TypeAnnotation', parameter.value, parameter.token, []))
    let owner = Node('TypeAnnotation', subject.value, at, arguments)
    let annotation = Node('TypeAnnotation', 'ClassValue', at, [owner])
    let value = Node('Identifier', '.class.value', at, [])
    let index = decorators.len()
    loop index > 0:
        index -= 1
        let decorator = decorators.get(index)
        if decorator.kind != 'Identifier':
            return None
        let applied = Node('CallExpression', decorator.value, decorator.token, [value])
        value := Node('ClassDecoratorGuard', subject.value, decorator.token, [applied])
    let result = Node('ReturnStatement', 'RETURN', at, [value])
    let registration = generated_routine(`.decorator.class.{subject.value}`, at, annotation, [result])
    let argument = Node('Parameter', '.class.value', at, [annotation])
    registration.children.set(0, Node('Parameters', '++', at, [argument]))
    registration.children.set(3, parameters)
    return registration

fn copy_identity_templates(source: map[string, Node]) -> map[string, Node]:
    let copied: map[string, Node] = {}
    for name, template in source:
        copied.set(name, template)
    return copied

fn callback_arity(node: Node) -> int64:
    let size = node.children.len()
    if node.kind == 'TypeAnnotation' and node.value == 'CALLABLE' and size != 0:
        let last = node.children.get(size - 1)
        if last.kind == 'EffectList' and last.children.len() == 0 and last.value == '':
            return size - 1
    return size

# Applying a proven identity leaves the callable unchanged, but obtaining
# it from a factory can still perform observable work. Keep that evaluation
# in declaration order, once per concrete specialization, even when a
# specialized function is used more than once.
fn generic_factory_registration(subject: Node, decorators: list[Node], routines: map[string, Node]) -> Option[Node]:
    if decorators.len() != 1 or decorators.get(0).kind != 'CallExpression':
        return None
    let call = decorators.get(0)
    let factory = routines.get(call.value)
    if (factory is not Node or factory.value != call.value or factory.children.get(0).value != '++' or
        factory.children.get(3).children.len() != 1 or factory.children.get(4).children.len() != 0):
        return None
    let parameter = factory.children.get(3).children.get(0)
    let body = factory.children.get(2).children
    if parameter.children.len() != 0 or body.len() == 0:
        return None
    for index in 0..(body.len() - 1):
        if body.get(index).kind != 'CallExpression':
            return None
    let returned = body.get(body.len() - 1)
    if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
        return None
    let value = returned.children.get(0)
    if (value.kind != 'IndexExpression' or value.children.len() != 2 or value.children.get(0).kind != 'Identifier' or
        value.children.get(1).kind != 'Identifier' or value.children.get(1).value != parameter.value or
        not generic_identity_chain(subject, [value.children.get(0)], routines)):
        return None
    for item in factory.children.get(0).children:
        if item.value == value.children.get(0).value:
            return None
    let types = subject.children.get(3)
    let applied = Node('Identifier', types.children.get(0).value, parameter.token, [])
    let target = Node('IndexExpression', '', call.token, [Node('Identifier', call.value, call.token, []), applied])
    let invocation = Node('IndexedCall', '__junction_index_call', call.token, [...call.children, target])
    let evaluate = Node('VariableDeclaration', '_', call.token, [invocation])
    let empty = Node('TypeAnnotation', 'NONE', call.token, [])
    let registration = generated_routine(`.decorator.factory.{subject.value}`, call.token, empty, [evaluate])
    registration.children.set(3, types)
    return registration
