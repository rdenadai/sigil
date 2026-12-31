from injection_loans import Loans
from injection_model import Routine, issue, normalized, type_text, contains_kind
from injection_model import read_bindings, check_edges, check_resource, plan
from injection_nodes import name_node, type_node, call_node, return_node, let_node
from injection_nodes import routine_node, parameter_node
from injection_steps import step_function, check_function, report_function, report_import
from lexer_core import Token
from parser_ast import Node, ParseIssue

fn unexported(node: Node) -> Node:
    if node.kind == 'ExportDeclaration' and node.value == 'declaration':
        return node.children.get(0)
    return node

# `@inject` of the compiler, unless the module binds the name itself.
fn inject_attribute(node: Node) -> bool:
    if node.kind != 'Decorator':
        return false
    let attribute = node.children.get(0)
    return (attribute.kind == 'Identifier' or attribute.kind == 'CallExpression') and attribute.value == 'inject'

fn binds(nodes: list[Node], name: string) -> bool:
    for node in nodes:
        let subject = unexported(node)
        if subject.kind == 'ImportStatement':
            for item in subject.children:
                let bound = item.children.len() == 0 ? item.value : item.children.get(0).value
                if bound == name:
                    return true
        else if subject.value == name and subject.kind != 'Decorator':
            return true
    return false

class Injection:
    routines: map[string, Routine] = {}
    aliases: map[string, Node] = {}
    copies: map[string, int64] = {}
    emitted: set[string] = {}
    variants: list[Node] = []
    reports: bool = false
    functions: list[Node] = []
    managed_type: bool = true
    pending: list[string] = []
    masks: map[string, set[string]] = {}

    fn collect(self, nodes: list[Node]) -> Result[bool, ParseIssue]:
        let own_inject = binds(nodes, 'inject')
        self.managed_type := not binds(nodes, 'Resource')
        let found = false
        for node in nodes:
            if node.kind == 'TypeAliasDeclaration':
                self.aliases.set(node.value, node.children.get(0))
            let subject = unexported(node)
            let marker: Option[Node] = None
            if not own_inject and inject_attribute(subject):
                marker := subject
                subject := unexported(subject.children.get(1))
                found := true
                if subject.kind != 'FunctionDeclaration':
                    let at = marker ?? node
                    return Err(issue('@inject goes only before a function, with no other decorator', at.token))
            if subject.kind != 'FunctionDeclaration':
                continue
            let routine = Routine(subject.value, normalized(subject))
            routine.exported := node.kind == 'ExportDeclaration' or (node.kind == 'Decorator' and
                                                                     node.children.get(1).kind == 'ExportDeclaration')
            let returned = routine.returned()
            if self.managed_type and returned is Node and returned.value == 'Resource' and returned.kind == 'TypeAnnotation':
                found := true
                let count = returned.children.len()
                if count != 1 and count != 2:
                    return Err(issue('Resource takes a value type and an optional error type: Resource[T, E]', returned.token))
                routine.provided := returned.children.get(0)
                if count == 2:
                    routine.error := returned.children.get(1)
            if marker is Node:
                try read_bindings(routine, marker.children.get(0), marker.token)
            self.routines.set(routine.name, routine)
        return Ok(found)

    fn check_signature(self, routine: Routine) -> Result[None, ParseIssue]:
        let at = routine.marker ?? routine.node.token
        let header = routine.node.children.get(0)
        let name = routine.name
        if header.value != '++' and header.value != '+pure+':
            return Err(issue('Asynchronous injection is not implemented yet', at))
        if routine.node.children.get(3).children.len() != 0:
            return Err(issue(`'{name}' cannot be generic: injection needs concrete types`, at))
        for parameter in routine.parameters():
            if parameter.children.get(0).kind == 'Unannotated':
                return Err(issue(`Parameter '{parameter.value}' needs a type`, parameter.token))
        if not routine.resource():
            let body = routine.node.children.get(2)
            let generator = contains_kind(body, ['YieldStatement', 'YieldFromStatement'])
            if generator is Node:
                return Err(issue(`A generator cannot use injection: '{name}'`, generator.token))
        return Ok(None)

    # A user effect in the signature of a function of a resource scope could
    # leave the scope while a resource is open, and resume it twice or never.
    # Effects handled inside the function do not appear there.
    fn check_crossing(self, consumer: Routine, order: list[string]) -> Result[None, ParseIssue]:
        let members = [consumer]
        let resources = consumer.resource()
        for name in order:
            let provider = self.routines.get(name)
            if provider is Routine:
                members.append(provider)
                resources := resources or provider.resource()
        if not resources:
            return Ok(None)
        for routine in members:
            for requirement in routine.node.children.get(4).children:
                if requirement.value != 'Blocking':
                    let text = `The effect '{requirement.value}' of '{routine.name}' cannot cross a resource scope`
                    return Err(issue(text, requirement.token, help='Handle the effect inside the function'))
        return Ok(None)

    fn check_reference(self, node: Node, hidden: set[string]) -> Result[None, ParseIssue]:
        if node.kind == 'TypeAnnotation' and node.value == 'Resource' and self.managed_type:
            return Err(issue('Resource[T] is only the return type of a function of a module', node.token))
        if node.kind in ['Identifier', 'CallExpression', 'ClassMemberAccess']:
            let target = self.routines.get(node.value)
            if target is Routine and target.resource() and not hidden.contains(node.value):
                return Err(issue(`'{node.value}' provides a resource; only @inject can acquire it`, node.token))
        for child in node.children:
            try self.check_reference(child, hidden)
        return Ok(None)

    fn check_references(self, nodes: list[Node]) -> Result[None, ParseIssue]:
        for node in nodes:
            let subject = unexported(node)
            if inject_attribute(subject):
                subject := unexported(subject.children.get(1))
            let hidden: set[string] = {}
            local_names(node, hidden, false)
            let routine = subject.kind == 'FunctionDeclaration' ? self.routines.get(subject.value) : None
            if routine is not Routine:
                try self.check_reference(node, hidden)
                continue
            for parameter in routine.parameters():
                hidden.add(parameter.value)
                for part in parameter.children:
                    try self.check_reference(part, hidden)
            let returned = routine.returned()
            if returned is Node and not routine.resource():
                try self.check_reference(returned, hidden)
            for statement in routine.statements():
                local_names(statement, hidden, true)
            for statement in routine.statements():
                try self.check_reference(statement, hidden)
        return Ok(None)

    fn failures(self, order: list[string]) -> Option[Routine]:
        for name in order:
            let routine = self.routines.get(name)
            if routine is Routine and routine.error is Node:
                return routine
        return None

    # The consumer's error type, checked against what the graph can raise.
    fn consumer_error(self, consumer: Routine) -> Result[Option[Node], ParseIssue]:
        let order = try plan(self.routines, self.aliases, consumer, {})
        let failing = self.failures(order)
        if failing is not Routine:
            return Ok(None)
        let at = consumer.marker ?? consumer.node.token
        let raised = failing.error ?? consumer.node
        let returned = consumer.returned()
        if returned is not Node or returned.value != 'Result' or returned.children.len() != 2:
            let text = type_text(raised, self.aliases)
            return Err(issue(`provider '{failing.name}' can fail with {text} during setup or release`, at,
                             help=`'{consumer.name}' must return a Result whose error type accepts {text}`))
        for statement in consumer.statements():
            if statement.kind == 'ContractClause':
                return Err(issue('A function with a fallible injection cannot have contracts yet', statement.token))
        return Ok(returned.children.get(1))

    fn check_injected(self, consumer: Routine) -> Result[None, ParseIssue]:
        try check_edges(self.routines, self.aliases, consumer)
        if not consumer.resource():
            let _ = try self.consumer_error(consumer)
        let order = try plan(self.routines, self.aliases, consumer, {})
        for name in order:
            let provider = self.routines.get(name)
            if provider is Routine:
                try self.check_signature(provider)
        try self.check_crossing(consumer, order)
        return Ok(None)

    fn check_loans(self, nodes: list[Node]) -> Result[None, ParseIssue]:
        let loans = Loans(self.routines, self.aliases)
        loans.collect_classes(nodes)
        for node in nodes:
            local_names(node, loans.locals, false)
        for _, routine in self.routines:
            for parameter in routine.roots:
                let provider = self.routines.get(routine.bindings.get(parameter) ?? '')
                if provider is Routine and provider.resource():
                    try loans.check(routine, parameter, routine.resource())
        return Ok(None)

    fn body_name(self, routine: Routine) -> string:
        return routine.roots.len() == 0 ? routine.name : `.inject.{routine.name}.body`

    # A parameter can have the name of its provider and hide it.
    fn provider_call(self, routine: Routine) -> string:
        if routine.roots.len() != 0:
            return self.body_name(routine)
        let name = `.inject.{routine.name}.call`
        if not self.emitted.contains(name):
            self.emitted.add(name)
            let at = routine.node.token
            let forward = return_node(call_node(routine.name, at, []))
            self.variants.append(routine_node(name, at, [], routine.returned(), [forward]))
        return name

    # One wrapper for each set of parameters that callers supply.
    fn wrapper(self, consumer: Routine, supplied: set[string], name: string) -> Result[Node, ParseIssue]:
        let at = consumer.marker ?? consumer.node.token
        let order = try plan(self.routines, self.aliases, consumer, supplied)
        let parameters: list[Node] = []
        let arguments: list[Node] = []
        for parameter in consumer.parameters():
            let provider = consumer.bindings.get(parameter.value)
            if provider is string and not supplied.contains(parameter.value):
                arguments.append(name_node(`{name}.{provider ?? ''}`, at))
                continue
            parameters.append(Node('Parameter', parameter.value, at, parameter.children))
            arguments.append(name_node(parameter.value, at))
        let call = call_node(self.body_name(consumer), at, arguments)
        # The wrapper renames its parameters: none can hide a provider.
        let carried: list[Node] = []
        let renamed: list[Node] = []
        for parameter in parameters:
            let private = `{name}.a.{parameter.value}`
            carried.append(parameter_node(private, at, parameter.children.get(0)))
            renamed.append(let_node(private, at, [name_node(parameter.value, at)]))
        for index in 0..arguments.len():
            let argument = arguments.get(index)
            if not argument.value.starts_with(`{name}.`):
                arguments.set(index, name_node(`{name}.a.{argument.value}`, at))
        let body = [...renamed, ...self.scope(consumer, name, order, 0, call, carried)]
        let header = Node('Parameters', consumer.node.children.get(0).value, at, parameters)
        return Ok(Node('FunctionDeclaration', name == `.inject.{consumer.name}` ? consumer.name : name, consumer.node.token, [
            header,
            consumer.node.children.get(1),
            Node('Block', '', at, body),
            consumer.node.children.get(3),
            consumer.node.children.get(4),
        ]))

    fn finish(self, consumer: Routine, call: Node) -> Node:
        let returned = consumer.returned()
        if returned is not Node or returned.value == 'NONE':
            return call
        return return_node(call)

    # The statements of the graph from node `index` on. `carried` holds the
    # parameters and values that exist so far; the functions of the steps
    # take them all, so each has only its own names in scope.
    fn scope(self, consumer: Routine, prefix: string, order: list[string], index: int64, call: Node,
             carried: list[Node]) -> list[Node]:
        if index == order.len():
            return [self.finish(consumer, call)]
        let at = call.token
        let found = self.routines.get(order.get(index))
        if found is not Routine:
            return []
        let value = `{prefix}.{found.name}`
        let dependencies: list[Node] = []
        for parameter in found.parameters():
            dependencies.append(name_node(`{prefix}.{found.bindings.get(parameter.value) ?? ''}`, at))
        let provided = found.provided ?? found.returned() ?? type_node('NONE', at)
        let following = [...carried, parameter_node(value, at, provided)]
        if not found.resource():
            let acquired = let_node(value, at, [call_node(self.provider_call(found), at, dependencies)])
            return [acquired, ...self.scope(consumer, prefix, order, index + 1, call, following)]
        let next_name = `{prefix}.next{index}`
        let step_name = `{prefix}.step{index}`
        let rest = self.scope(consumer, prefix, order, index + 1, call, following)
        self.functions.append(routine_node(next_name, at, following, consumer.returned(), rest))
        let arguments: list[Node] = []
        for parameter in carried:
            arguments.append(name_node(parameter.value, at))
        arguments.append(name_node('.value', at))
        let next = call_node(next_name, at, arguments)
        let parameters: list[Node] = []
        for parameter in carried:
            parameters.append(parameter)
        for parameter in found.parameters():
            parameters.append(parameter)
        let copy = self.copies.get(found.name) ?? 1
        self.copies.set(found.name, copy + 1)
        if found.error is Node:
            self.reports := true
        self.functions.append(step_function(found, self.aliases, step_name, parameters, consumer.returned(), next, copy))
        let passed: list[Node] = []
        for parameter in carried:
            passed.append(name_node(parameter.value, at))
        for dependency in dependencies:
            passed.append(dependency)
        return [self.finish(consumer, call_node(step_name, at, passed))]

    # `f(x, db=value)` for an injected `db` calls the wrapper that skips it.
    fn overrides(self, node: Node, shadowed: set[string], piped: bool) -> Result[None, ParseIssue]:
        for index in 0..node.children.len():
            let child = node.children.get(index)
            try self.overrides(child, shadowed, node.kind == 'PipeExpression' and index == 1)
        if node.kind != 'CallExpression':
            return Ok(None)
        let found = self.routines.get(node.value)
        if found is not Routine or found.roots.len() == 0:
            return Ok(None)
        let supplied: list[string] = []
        for argument in node.children:
            if argument.kind == 'NamedArgument' and found.bindings.contains(argument.value):
                supplied.append(argument.value)
        if supplied.len() == 0:
            return Ok(None)
        if piped or shadowed.contains(node.value):
            return Err(issue(`An override of '{node.value}' needs a direct call by name`, node.token))
        let remaining: list[string] = []
        let mask: set[string] = {}
        let chosen: list[string] = []
        for parameter in found.parameters():
            if not found.bindings.contains(parameter.value):
                remaining.append(parameter.value)
            else if parameter.value in supplied:
                mask.add(parameter.value)
                chosen.append(parameter.value)
        for index in 0..node.children.len():
            let argument = node.children.get(index)
            if argument.kind in ['NamedArgument', 'TypeArguments']:
                continue
            if argument.kind == 'SpreadElement' or index >= remaining.len():
                return Err(issue(`'{node.value}' takes {remaining.len()} positional arguments here`, argument.token))
            node.children.set(index, Node('NamedArgument', remaining.get(index), argument.token, [argument]))
        let suffix = '.'.join(chosen)
        let name = `.inject.{found.name}.with.{suffix}`
        if not self.emitted.contains(name):
            self.emitted.add(name)
            self.variants.append(try self.wrapper(found, mask, name))
        node.value := name
        return Ok(None)

fn local_names(node: Node, names: set[string], nested: bool):
    if nested and node.kind in ['Parameter', 'VariableDeclaration', 'ConstantDeclaration', 'FunctionDeclaration',
                                'IdentifierPattern']:
        names.add(node.value)
    for child in node.children:
        local_names(child, names, nested or node.kind == 'FunctionDeclaration' or node.kind == 'MainDeclaration')

# Rewrites the injected functions of one module into ordinary ones.
export fn lower_injection(nodes: list[Node]) -> Result[list[Node], ParseIssue]:
    let pass_ = Injection()
    let found = try pass_.collect(nodes)
    if not found:
        return Ok(nodes)
    for name, routine in pass_.routines:
        if routine.resource():
            try pass_.check_signature(routine)
            try check_resource(routine)
            try pass_.check_crossing(routine, [])
            if routine.exported:
                return Err(issue('Exporting a resource provider is not implemented yet', routine.node.token))
            let bound = routine.roots.len()
            if bound != routine.parameters().len():
                return Err(issue(`Every parameter of provider '{name}' needs an injection binding`, routine.node.token))
        if routine.roots.len() != 0:
            try pass_.check_signature(routine)
    for _, routine in pass_.routines:
        if routine.roots.len() != 0:
            try pass_.check_injected(routine)
    try pass_.check_references(nodes)
    try pass_.check_loans(nodes)

    let lowered: list[Node] = []
    let shadowed: set[string] = {}
    for node in nodes:
        local_names(node, shadowed, false)
        let subject = unexported(node)
        let marked = inject_attribute(subject)
        if marked:
            subject := unexported(subject.children.get(1))
        let routine = subject.kind == 'FunctionDeclaration' ? pass_.routines.get(subject.value) : None
        if routine is not Routine or (not marked and not routine.resource()):
            lowered.append(node)
            continue
        if routine.resource():
            lowered.append(check_function(routine, `.inject.{routine.name}.check`))
            continue
        let body = routine.node
        lowered.append(Node(body.kind, pass_.body_name(routine), body.token, body.children))
        let wrapper = try pass_.wrapper(routine, {}, `.inject.{routine.name}`)
        if routine.exported:
            wrapper := Node('ExportDeclaration', 'declaration', node.token, [wrapper])
        lowered.append(wrapper)
    # A rewritten call can add a wrapper, whose functions are walked too.
    let walked: int64 = 0
    let steps: int64 = 0
    let wrappers: int64 = 0
    loop walked < lowered.len() or steps < pass_.functions.len() or wrappers < pass_.variants.len():
        if walked < lowered.len():
            try pass_.overrides(lowered.get(walked), shadowed, false)
            walked += 1
        else if steps < pass_.functions.len():
            lowered.append(pass_.functions.get(steps))
            steps += 1
        else:
            lowered.append(pass_.variants.get(wrappers))
            wrappers += 1
    if not pass_.reports:
        return Ok(lowered)
    let at = nodes.get(0).token
    lowered.append(report_function(at))
    let start = int64(lowered.get(0).kind == 'ModuleDeclaration' ? 1 : 0)
    lowered.insert(start, report_import(at))
    return Ok(lowered)
