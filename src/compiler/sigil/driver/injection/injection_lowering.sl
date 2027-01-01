from injection_checks import Checks
from injection_loans import SCALARS
from injection_model import Routine, ModuleInjection, issue, normalized, type_text, contains_kind
from injection_model import read_bindings, check_edges, check_resource, plan
from injection_nodes import name_node, type_node, call_node, return_node, let_node, fresh_token, success_test
from injection_nodes import unexported, inject_attribute, local_names, MEMBERS, selector_index
from injection_nodes import COPY_COLUMNS, WAITING, await_node, drained
from injection_nodes import routine_node, parameter_node, result_match, discard_none
from injection_providers import with_function, forwarder, exported, type_export
from injection_providers import barrier_import, lost_check, entering
from lexer_core import Token
from parser_ast import Node, ParseIssue

export class Lowered:
    pub nodes: list[Node]
    pub injection: ModuleInjection

    fn new(nodes: list[Node], injection: ModuleInjection):
        self.nodes = nodes
        self.injection = injection

fn imported_as(item: Node) -> string:
    return item.children.len() == 0 ? item.value : item.children.get(0).value

fn binds(nodes: list[Node], name: string) -> bool:
    for node in nodes:
        let subject = unexported(node)
        if subject.kind == 'ImportStatement':
            for item in subject.children:
                if imported_as(item) == name:
                    return true
        else if subject.value == name and subject.kind != 'Decorator':
            return true
    return false

# A static attribute that is not a plain copy lives as long as the program.
fn held_by_class(attribute: Node, aliases: map[string, Node]) -> bool:
    let is_static = false
    for flag in attribute.children.get(attribute.children.len() - 1).children:
        if flag.value == 'STATIC':
            is_static := true
    return is_static and type_text(attribute.children.get(0), aliases) not in SCALARS

export class Injection:
    unit: ModuleInjection
    # The modules loaded before this one.
    units: map[string, ModuleInjection] = {}
    emitted: set[string] = {}
    functions: list[Node] = []
    # The passes of the modules loaded before, and the nodes that this one gives
    # to the analyzer: an override of an imported function adds a wrapper there.
    passes: map[string, Injection] = {}
    lowered: list[Node] = []
    # The names that the module imports from each module, beyond its own.
    needed: map[string, set[string]] = {}
    managed_type: bool = true
    barrier: Option[Token] = None
    found: bool = false
    serial: int64 = 0

    fn new(unit: ModuleInjection):
        self.unit = unit

    fn named(self, name: string) -> Option[Routine]:
        let own = self.unit.routines.get(name)
        if own is Routine:
            return own
        return self.unit.visible.get(name)

    fn import_names(self, node: Node, dependency: ModuleInjection):
        let qualified = node.children.len() == 0 ? node.value : ''
        for item in node.children:
            if item.kind == 'ModuleAlias':
                qualified := item.value
                continue
            let routine = dependency.routines.get(item.value)
            if routine is Routine and dependency.exports.contains(item.value):
                self.unit.visible.set(imported_as(item), routine)
                self.found := self.found or routine.resource() or routine.roots.len() != 0
        if qualified != '':
            for name in dependency.exports:
                let routine = dependency.routines.get(name)
                if routine is Routine:
                    self.unit.visible.set(`{qualified}.{name}`, routine)
                    self.found := self.found or routine.roots.len() != 0

    fn import_values(self, node: Node, dependency: ModuleInjection):
        for item in node.children:
            if item.kind == 'ModuleAlias':
                continue
            let name = imported_as(item)
            let declared = dependency.classes.get(item.value)
            # The standard classes are known by their listed methods only.
            if declared is Node and not dependency.name.starts_with('std.'):
                self.unit.classes.set(name, declared)
                self.unit.class_owners.set(name, dependency.class_owners.get(item.value) ?? dependency.name)
            if dependency.globals.contains(item.value):
                self.unit.globals.add(name)
            let prefix = `{item.value}.`
            for held in dependency.globals:
                if held.starts_with(prefix):
                    self.unit.globals.add(`{name}.{held.slice(prefix.len(), held.len())}`)

    # The classes, records and module values that the loan checks need.
    fn collect_values(self, nodes: list[Node]):
        let derived: set[string] = {}
        for node in nodes:
            let subject = unexported(node)
            if subject.kind == 'ImportStatement' and subject.value == 'std.files.io':
                for item in subject.children:
                    if item.value == 'File' and item.children.len() == 0:
                        self.unit.standard_file := true
            if subject.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                let first = subject.children.get(0)
                let copied = first.kind == 'TypeAnnotation' and type_text(first, self.unit.aliases) in SCALARS
                if not copied and first.kind not in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'StringLiteral']:
                    self.unit.globals.add(subject.value)
            if subject.kind == 'RecordDeclaration':
                self.unit.classes.set(subject.value, subject)
                self.unit.class_owners.set(subject.value, self.unit.name)
            if subject.kind != 'ClassDeclaration':
                continue
            for entry in subject.children:
                if entry.kind == 'ClassMethod':
                    let named = self.unit.methods.get(entry.value) ?? []
                    named.append(entry.children.get(1))
                    self.unit.methods.set(entry.value, named)
                if entry.kind == 'ClassAttribute' and held_by_class(entry, self.unit.aliases):
                    self.unit.globals.add(`{subject.value}.{entry.value}`)
            let parents = subject.children.get(1)
            for parent in parents.children:
                derived.add(parent.value)
            if subject.children.get(0).children.len() == 0 and parents.children.len() == 0 and parents.value == '':
                self.unit.classes.set(subject.value, subject)
                self.unit.class_owners.set(subject.value, self.unit.name)
        for name in derived:
            let _ = self.unit.classes.remove(name)

    fn collect(self, nodes: list[Node], dependencies: map[string, ModuleInjection]) -> Result[None, ParseIssue]:
        self.units := dependencies
        let own_inject = binds(nodes, 'inject')
        self.managed_type := not binds(nodes, 'Resource')
        for node in nodes:
            if node.kind == 'TypeAliasDeclaration':
                self.unit.aliases.set(node.value, node.children.get(0))
            if node.kind == 'ImportStatement':
                let dependency = dependencies.get(node.value)
                if dependency is ModuleInjection:
                    self.import_names(node, dependency)
                    self.import_values(node, dependency)
            if node.kind == 'ExportDeclaration' and node.value == 'names':
                for item in node.children:
                    self.unit.exports.add(item.value)
            let subject = unexported(node)
            let marker: Option[Node] = None
            # A test knows only the attributes of the compiler.
            if inject_attribute(subject) and (not own_inject or subject.children.get(1).kind == 'TestDeclaration'):
                marker := subject
                subject := unexported(subject.children.get(1))
                self.found := true
                if subject.kind == 'TestDeclaration':
                    try self.collect_test(subject, marker ?? subject)
                    continue
                if subject.kind != 'FunctionDeclaration':
                    let at = marker ?? node
                    return Err(issue('@inject goes only before a function, with no other decorator', at.token))
            if subject.kind == 'Decorator' and subject.children.get(1).kind == 'TestDeclaration':
                return Err(issue('A test takes only the attribute @inject(...)', subject.token))
            if subject.kind != 'FunctionDeclaration':
                continue
            let routine = Routine(subject.value, normalized(subject))
            routine.owner := self.unit.name
            routine.aliases := self.unit.aliases
            if node.kind == 'ExportDeclaration' or node.kind == 'Decorator' and node.children.get(1).kind == 'ExportDeclaration':
                self.unit.exports.add(routine.name)
            try self.classify(routine)
            if marker is Node:
                try read_bindings(routine, marker.children.get(0), marker.token)
            self.unit.routines.set(routine.name, routine)
        self.collect_values(nodes)
        for name, routine in self.unit.routines:
            self.unit.visible.set(name, routine)
        for node in nodes:
            local_names(node, self.unit.locals, false)
        try self.link()
        for _, routine in self.unit.routines:
            if routine.test:
                try self.set_mode(routine)
        return Ok(None)

    fn collect_test(self, declaration: Node, marker: Node) -> Result[None, ParseIssue]:
        let written = declaration.children.get(0)
        if self.unit.routines.contains(written.value):
            return Err(issue(`Duplicate test name '{declaration.value}'`, declaration.token))
        let routine = Routine(written.value, written)
        routine.test := true
        routine.owner := self.unit.name
        routine.aliases := self.unit.aliases
        try read_bindings(routine, marker.children.get(0), marker.token)
        for index in 1..declaration.children.len():
            let generator = declaration.children.get(index)
            if routine.bindings.contains(generator.value):
                return Err(issue(`parameter '{generator.value}' has two sources, @inject and from`, generator.token))
        self.unit.routines.set(routine.name, routine)
        return Ok(None)

    # A test is asynchronous when its body awaits or a provider of its graph does.
    fn set_mode(self, routine: Routine) -> Result[None, ParseIssue]:
        let waits = contains_kind(routine.node.children.get(2), ['AwaitExpression']) is Node
        for provider in try plan(routine, {}):
            waits := waits or provider.waits()
        if not waits:
            return Ok(None)
        let header = routine.node.children.get(0)
        let parts = [Node('Parameters', WAITING, header.token, header.children)]
        for index in 1..routine.node.children.len():
            parts.append(routine.node.children.get(index))
        routine.node := Node('FunctionDeclaration', routine.node.value, routine.node.token, parts)
        return Ok(None)

    fn classify(self, routine: Routine) -> Result[None, ParseIssue]:
        let returned = routine.returned()
        if not self.managed_type or returned is not Node or returned.value != 'Resource' or returned.kind != 'TypeAnnotation':
            return Ok(None)
        self.found := true
        let count = returned.children.len()
        if count != 1 and count != 2:
            return Err(issue('Resource takes a value type and an optional error type: Resource[T, E]', returned.token))
        routine.provided := returned.children.get(0)
        if count == 2:
            routine.error := returned.children.get(1)
        return Ok(None)

    fn link(self) -> Result[None, ParseIssue]:
        for _, routine in self.unit.routines:
            for parameter in routine.roots:
                let provider = routine.bindings.get(parameter) ?? ''
                let target = self.named(provider)
                if target is not Routine:
                    let at = routine.marker ?? routine.node.token
                    return Err(issue(`'{provider}' is not a function of this module or an import`, at))
                routine.links.set(parameter, target)
        return Ok(None)

    # A hidden name of another module needs an import.
    fn reach(self, routine: Routine, part: string) -> string:
        let name = routine.hidden(part)
        if routine.owner != self.unit.name:
            let names = self.needed.get(routine.owner) ?? {}
            names.add(name)
            self.needed.set(routine.owner, names)
        return name

    # The name under which this module can call a plain provider, if any.
    fn spelled(self, routine: Routine) -> Option[string]:
        if routine.owner == self.unit.name:
            return routine.name
        for name, seen in self.unit.visible:
            if seen.id() == routine.id() and not name.contains('.'):
                return name
        return None

    # A parameter can have the name of its provider and hide it.
    fn provider_call(self, routine: Routine) -> string:
        if routine.roots.len() != 0:
            return self.reach(routine, 'body')
        let callee = self.spelled(routine)
        if callee is not string:
            return self.reach(routine, 'forward')
        let name = routine.hidden('call')
        if not self.emitted.contains(name):
            self.emitted.add(name)
            self.functions.append(forwarder(routine, name, callee))
        return name

    fn carried_type(self, routine: Routine, at: Token) -> Node:
        if routine.owner == self.unit.name:
            return routine.provided_type()
        return type_node(self.reach(routine, 'type'), at)

    fn finish(self, consumer: Routine, call: Node) -> Node:
        let returned = consumer.returned()
        if returned is not Node or returned.value == 'NONE':
            return call
        return return_node(call)

    fn fresh(self, at: Token) -> Token:
        self.serial += 1
        return fresh_token(at, self.serial)

    # Annotations are keyed by position, so every node that was made at `at`
    # takes one of its own.
    fn place(self, node: Node, at: Token):
        if node.token.line == at.line and node.token.column % COPY_COLUMNS == at.column % COPY_COLUMNS:
            node.token := self.fresh(at)
        for child in node.children:
            self.place(child, at)

    fn placed(self, node: Node, at: Token) -> Node:
        self.place(node, at)
        return node

    # The statements of the graph from node `index` on. The rest of a
    # resource's scope is a local function, which its provider calls.
    fn scope(self, consumer: Routine, prefix: string, order: list[Routine], index: int64, at: Token) -> list[Node]:
        if index == order.len():
            let ran = self.body_call(consumer, prefix, at)
            if consumer.test:
                return self.tested(consumer, `{prefix}.body`, ran, at)
            return self.ran(consumer, `{prefix}.body`, ran, at)
        let found = order.get(index)
        let value = `{prefix}.v.{found.id()}`
        let dependencies: list[Node] = []
        for parameter in found.parameters():
            let link = found.links.get(parameter.value)
            if link is Routine:
                dependencies.append(name_node(`{prefix}.v.{link.id()}`, at))
        if not found.resource():
            let produced = call_node(self.provider_call(found), at, dependencies)
            let steps = found.waits() ? drained(`{prefix}.t{index}`, produced) : []
            let acquired = found.waits() ? await_node(name_node(`{prefix}.t{index}`, at)) : produced
            steps.append(let_node(value, at, [acquired]))
            if consumer.test:
                # A failed assertion in this setup names its provider.
                steps := [entering(found.name, at), ...steps, call_node('.test_leave', at, [])]
            return [...steps, ...self.scope(consumer, prefix, order, index + 1, at)]
        let inside = self.fresh(at)
        let rest = `{prefix}.s{index}`
        let parameters = [parameter_node(value, inside, self.carried_type(found, inside))]
        let waits = consumer.waits()
        if consumer.test and found.error is Node:
            return self.tested_scope(consumer, prefix, order, index, at, inside, dependencies, parameters)
        let inner = routine_node(rest, inside, parameters, consumer.returned(),
                                 self.scope(consumer, prefix, order, index + 1, at), mode=waits ? WAITING : '++')
        let acquire = self.reach(found, waits ? 'awith' : 'with')
        dependencies.append(name_node(rest, inside))
        let returned = consumer.returned()
        if found.error is not Node or returned is not Node:
            let scoped = call_node(acquire, inside, dependencies)
            return [inner, ...self.ran(consumer, `{prefix}.t{index}`, scoped, inside)]
        let succeeded = `{prefix}.ok{index}`
        dependencies.append(name_node(succeeded, inside))
        let carried = `{prefix}.c{index}`
        let result = `{prefix}.r{index}`
        let test = success_test(succeeded, self.fresh(at), returned)
        let scoped = call_node(acquire, inside, dependencies)
        let steps = waits ? drained(`{prefix}.t{index}`, scoped) : []
        if waits:
            let lost = lost_check(consumer, found, `{prefix}.t{index}`, inside)
            if lost is Node:
                steps.append(self.placed(lost, lost.token))
        let produced = waits ? await_node(name_node(`{prefix}.t{index}`, inside)) : scoped
        let acquired = let_node(carried, inside, [produced])
        let opened = let_node(result, inside, [Node('TryExpression', '', inside, [name_node(carried, inside)])])
        self.barrier := at
        let mark = `{prefix}.m{index}`
        let marked = let_node(mark, inside, [call_node('.test_mark', inside, [])])
        let reset = call_node('.test_reset', inside, [name_node(mark, inside)])
        return [inner, test, marked, ...steps, acquired, reset, opened, return_node(name_node(result, inside))]

    # The body of a test, which owns the Tasks that it starts: they end before
    # the releases.
    fn tested(self, consumer: Routine, task: string, call: Node, at: Token) -> list[Node]:
        if not consumer.waits():
            return [call_node('.test_body', at, []), call]
        let tasks = `{task}.tasks`
        let steps = [call_node('.test_own', at, []), call_node('.test_body', at, []),
                     let_node(tasks, at, [call_node('.test_tasks_open', at, [])])]
        for step in drained(task, call):
            steps.append(step)
        steps.append(call_node('.test_tasks_close', at, [name_node(tasks, at)]))
        steps.append(await_node(name_node(task, at)))
        return steps

    # A fallible provider of a test: its error is a failure of the fixture,
    # which the runtime reports. Nothing that depends on it runs.
    fn tested_scope(self, consumer: Routine, prefix: string, order: list[Routine], index: int64, at: Token,
                    inside: Token, dependencies: list[Node], parameters: list[Node]) -> list[Node]:
        let found = order.get(index)
        let waits = consumer.waits()
        let rest = `{prefix}.s{index}`
        let entered = `{prefix}.entered{index}`
        let flag = Node('BooleanLiteral', 'true', inside, [])
        let mark = Node('ClassMemberAccess', entered, inside, [call_node('append', inside, [flag])])
        let body = [mark, ...self.scope(consumer, prefix, order, index + 1, at),
                    return_node(Node('BooleanLiteral', 'true', inside, []))]
        let done = type_node('BOOL', inside)
        let inner = routine_node(rest, inside, parameters, done, body, mode=waits ? WAITING : '++')
        let succeeded = `{prefix}.ok{index}`
        let answer = routine_node(succeeded, inside, [parameter_node('.outcome', inside, done)], done,
                                  [return_node(Node('BooleanLiteral', 'true', inside, []))])
        dependencies.append(name_node(rest, inside))
        dependencies.append(name_node(succeeded, inside))
        let scoped = call_node(self.reach(found, waits ? 'awith' : 'with'), inside, dependencies)
        let carried = `{prefix}.c{index}`
        let depth = `{prefix}.m{index}`
        let steps: list[Node] = [let_node(entered, inside, [type_node('LIST', inside, [type_node('BOOL', inside)]),
                                                            Node('ListLiteral', '', inside, [])]), inner, answer,
                                 let_node(depth, inside, [call_node('.test_mark', inside, [])])]
        if waits:
            for step in drained(`{prefix}.t{index}`, scoped):
                steps.append(step)
            steps.append(let_node(carried, inside, [await_node(name_node(`{prefix}.t{index}`, inside))]))
        else:
            steps.append(let_node(carried, inside, [scoped]))
        steps.append(call_node('.test_reset', inside, [name_node(depth, inside)]))
        let raised = found.error ?? consumer.node
        let fields = [Node('StringLiteral', found.name, inside, []),
                      Node('StringLiteral', type_text(raised, found.aliases), inside, []),
                      Node('ClassMemberAccess', entered, inside, [call_node('len', inside, [])]),
                      Node('IntegerLiteral', `{found.node.token.line}`, inside, [])]
        steps.append(result_match(name_node(carried, inside), discard_none(inside),
                                  call_node('.test_fixture', inside, fields)))
        return steps

    # The call of the rest of a scope, awaited in an asynchronous one.
    fn ran(self, consumer: Routine, task: string, call: Node, at: Token) -> list[Node]:
        if not consumer.waits():
            return [self.finish(consumer, call)]
        let steps = drained(task, call)
        let lost = lost_check(consumer, None, task, at)
        if lost is Node:
            steps.append(self.placed(lost, lost.token))
        steps.append(self.finish(consumer, await_node(name_node(task, at))))
        return steps

    fn body_call(self, consumer: Routine, prefix: string, at: Token) -> Node:
        let arguments: list[Node] = []
        for parameter in consumer.parameters():
            let link = consumer.links.get(parameter.value)
            if link is Routine and not self.emitted.contains(`{prefix}!{parameter.value}`):
                arguments.append(name_node(`{prefix}.v.{link.id()}`, at))
            else:
                arguments.append(name_node(parameter.value, at))
        return call_node(self.reach(consumer, consumer.test ? 'testbody' : 'body'), at, arguments)

    # One wrapper for each set of parameters that callers supply.
    fn wrapper(self, consumer: Routine, supplied: set[string], name: string, at: Token) -> Result[Node, ParseIssue]:
        let order = try plan(consumer, supplied)
        if consumer.waits():
            self.barrier := at
        let parameters: list[Node] = []
        for parameter in consumer.parameters():
            if consumer.links.contains(parameter.value):
                if not supplied.contains(parameter.value):
                    continue
                self.emitted.add(`{name}!{parameter.value}`)
            parameters.append(Node('Parameter', parameter.value, at, parameter.children))
        let body = self.scope(consumer, name, order, 0, at)
        if consumer.test:
            self.barrier := at
            # The body is a function of the module with every parameter, so that `--verify` can read it.
            let written = consumer.node
            let parts = [Node('Parameters', consumer.waits() ? WAITING : '++', written.token, written.children.get(0).children)]
            for index in 1..written.children.len():
                parts.append(written.children.get(index))
            let private = Node('FunctionDeclaration', consumer.hidden('testbody'), written.token, parts)
            self.functions.append(private)
            body := [call_node('.test_begin', at, []), ...body]
        let spelled = name == consumer.hidden('entry') ? consumer.name : name
        let header = Node('Parameters', consumer.node.children.get(0).value, at, parameters)
        return Ok(Node('FunctionDeclaration', spelled, at, [
            header,
            consumer.node.children.get(1),
            Node('Block', '', at, body),
            consumer.node.children.get(3),
            consumer.node.children.get(4),
        ]))

    # `f(x, db=value)` for an injected `db` calls the wrapper that skips it.
    fn overrides(self, node: Node, shadowed: set[string], piped: bool) -> Result[None, ParseIssue]:
        for index in 0..node.children.len():
            let child = node.children.get(index)
            if node.kind in MEMBERS and index == selector_index(node):
                try self.selected(child, shadowed)
                continue
            try self.overrides(child, shadowed, node.kind == 'PipeExpression' and index == 1)
        self.qualified_override(node, shadowed)
        if node.kind != 'CallExpression':
            return Ok(None)
        let found = self.named(node.value)
        if found is not Routine or found.roots.len() == 0:
            return Ok(None)
        let supplied: list[string] = []
        for argument in node.children:
            if argument.kind == 'NamedArgument' and found.links.contains(argument.value):
                supplied.append(argument.value)
        if supplied.len() == 0:
            return Ok(None)
        if piped or shadowed.contains(node.value):
            return Err(issue(`An override of '{node.value}' needs a direct call by name`, node.token))
        let remaining: list[string] = []
        let mask: set[string] = {}
        let chosen: list[string] = []
        for parameter in found.parameters():
            if not found.links.contains(parameter.value):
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
        let name = `{found.hidden('with')}.{suffix}`
        if found.owner == self.unit.name:
            if not self.emitted.contains(name):
                self.emitted.add(name)
                let start = self.fresh(node.token)
                self.functions.append(self.placed(try self.wrapper(found, mask, name, start), start))
        else:
            # The defaults and the names of the providers are read where the
            # function is declared.
            let owner = self.passes.get(found.owner)
            if owner is not Injection:
                return Err(issue(`'{node.value}' cannot be overridden here`, node.token))
            try owner.variant(found, mask, name)
            let names = self.needed.get(found.owner) ?? {}
            names.add(name)
            self.needed.set(found.owner, names)
        node.value := name
        return Ok(None)

    # The member of a value or module: only its arguments are calls by name.
    fn selected(self, node: Node, shadowed: set[string]) -> Result[None, ParseIssue]:
        if node.kind in MEMBERS:
            for index in 0..node.children.len():
                if node.kind == 'ClassMemberAccess' or index == selector_index(node):
                    try self.selected(node.children.get(index), shadowed)
                else:
                    try self.overrides(node.children.get(index), shadowed, false)
            return Ok(None)
        for child in node.children:
            try self.overrides(child, shadowed, false)
        return Ok(None)

    fn variant(self, consumer: Routine, mask: set[string], name: string) -> Result[None, ParseIssue]:
        if not self.emitted.contains(name):
            self.emitted.add(name)
            let start = self.fresh(consumer.marker ?? consumer.node.token)
            self.lowered.append(exported(self.placed(try self.wrapper(consumer, mask, name, start), start)))
        return Ok(None)

    # `storage.save(x, db=value)` is the call of one function, like `save`.
    fn qualified_override(self, node: Node, shadowed: set[string]):
        if node.kind != 'ClassMemberAccess' or node.children.len() != 1 or shadowed.contains(node.value):
            return
        let member = node.children.get(0)
        if member.kind != 'CallExpression':
            return
        let written = `{node.value}.{member.value}`
        let found = self.named(written)
        if found is not Routine:
            return
        let overridden = false
        for argument in member.children:
            if argument.kind == 'NamedArgument' and found.links.contains(argument.value):
                overridden := true
        if not overridden:
            return
        node.kind := 'CallExpression'
        node.value := written
        let _ = node.children.pop()
        for argument in member.children:
            node.children.append(argument)

    # What importers can reach: the providers and bodies behind the exports.
    fn published(self) -> set[string]:
        let pending: list[Routine] = []
        for name in self.unit.exports:
            let routine = self.unit.routines.get(name)
            if routine is Routine and (routine.resource() or routine.roots.len() != 0):
                pending.append(routine)
        let reached: set[string] = {}
        loop pending.len() != 0:
            let routine = pending.get(pending.len() - 1)
            let _ = pending.pop()
            if routine.owner != self.unit.name or not reached.add(routine.name):
                continue
            for _, link in routine.links:
                pending.append(link)
        return reached

    fn publish(self, routine: Routine, declaration: Node, output: list[Node], reached: set[string]):
        if reached.contains(routine.name):
            output.append(exported(declaration))
            if self.emitted.add(routine.hidden('type')):
                output.append(type_export(routine))
        else:
            output.append(declaration)

    # An import or export of a resource provider names a function that is gone.
    fn without_resources(self, node: Node) -> Option[Node]:
        let kept: list[Node] = []
        for item in node.children:
            let target = self.named(node.kind == 'ImportStatement' ? imported_as(item) : item.value)
            if item.kind == 'ModuleAlias' or target is not Routine or not target.resource():
                kept.append(item)
        if kept.len() == node.children.len():
            return node
        if kept.len() == 0:
            return None
        return Node(node.kind, node.value, node.token, kept)

    fn rewrite(self, nodes: list[Node]) -> Result[list[Node], ParseIssue]:
        let lowered: list[Node] = []
        let reached = self.published()
        for node in nodes:
            if node.kind == 'ImportStatement' or node.kind == 'ExportDeclaration' and node.value == 'names':
                let kept = self.without_resources(node)
                if kept is Node:
                    lowered.append(kept)
                continue
            let subject = unexported(node)
            let marked = inject_attribute(subject)
            if marked:
                subject := unexported(subject.children.get(1))
            if marked and subject.kind == 'TestDeclaration':
                lowered.append(try self.test_declaration(subject))
                continue
            let routine = subject.kind == 'FunctionDeclaration' ? self.unit.routines.get(subject.value) : None
            if routine is not Routine or (not marked and not routine.resource()):
                lowered.append(node)
                continue
            if routine.resource():
                if not routine.waits():
                    let provider = self.placed(with_function(routine, false), routine.node.token)
                    self.publish(routine, provider, lowered, reached)
                let asynchronous = self.placed(with_function(routine, true), routine.node.token)
                self.publish(routine, asynchronous, lowered, reached)
                self.barrier := routine.node.token
                self.barrier := routine.node.token
                continue
            let body = routine.node
            let private = Node(body.kind, routine.hidden('body'), body.token, body.children)
            self.publish(routine, private, lowered, reached)
            let at = routine.marker ?? body.token
            let wrapper = self.placed(try self.wrapper(routine, {}, routine.hidden('entry'), at), at)
            # `@inject` goes before `export`, so look at what it wraps.
            if node.kind == 'ExportDeclaration' or node.kind == 'Decorator' and node.children.get(1).kind == 'ExportDeclaration':
                wrapper := exported(wrapper)
            lowered.append(wrapper)
        for name in reached:
            let routine = self.unit.routines.get(name)
            if routine is Routine and not routine.resource() and routine.roots.len() == 0:
                lowered.append(exported(forwarder(routine, routine.hidden('forward'), routine.name)))
                lowered.append(type_export(routine))
        return self.complete(lowered)

    # An injected test keeps the parameters that are generated.
    fn test_declaration(self, declaration: Node) -> Result[Node, ParseIssue]:
        let written = declaration.children.get(0)
        let routine = self.unit.routines.get(written.value) ?? Routine(written.value, written)
        let at = routine.marker ?? written.token
        let wrapper = self.placed(try self.wrapper(routine, {}, routine.hidden('entry'), at), at)
        let parts = [wrapper]
        for index in 1..declaration.children.len():
            parts.append(declaration.children.get(index))
        return Ok(Node('TestDeclaration', declaration.value, declaration.token, parts))

    fn complete(self, lowered: list[Node]) -> Result[list[Node], ParseIssue]:
        let shadowed: set[string] = {}
        for node in lowered:
            local_names(node, shadowed, false)
        # A rewritten call can add a wrapper, whose functions are walked too.
        let walked: int64 = 0
        let added: int64 = 0
        loop walked < lowered.len() or added < self.functions.len():
            if walked < lowered.len():
                try self.overrides(lowered.get(walked), shadowed, false)
                walked += 1
            else:
                lowered.append(self.functions.get(added))
                added += 1
        let start: int64 = 0
        if lowered.len() != 0 and lowered.get(0).kind == 'ModuleDeclaration':
            start := 1
        let managed = self.barrier
        if managed is Token:
            lowered.insert(start, barrier_import(managed))
        for source, names in self.needed:
            let items: list[Node] = []
            let at = lowered.get(0).token
            for name in names:
                items.append(Node('ImportedName', name, at, []))
            lowered.insert(start, Node('ImportStatement', source, at, items))
        self.lowered := lowered
        return Ok(lowered)

# Rewrites the injected functions of one module into ordinary ones.
export fn lower_injection(nodes: list[Node], name: string, dependencies: map[string, ModuleInjection],
                          passes: map[string, Injection]) -> Result[Lowered, ParseIssue]:
    let pass_ = Injection(ModuleInjection(name))
    pass_.passes := passes
    try pass_.collect(nodes, dependencies)
    if not pass_.found:
        return Ok(Lowered(nodes, pass_.unit))
    passes.set(name, pass_)
    let checks = Checks(pass_.unit, pass_.units, pass_.managed_type)
    for name, routine in pass_.unit.routines:
        if routine.resource():
            try checks.check_signature(routine)
            try check_resource(routine)
            try checks.check_crossing(routine, [])
            if routine.roots.len() != routine.parameters().len():
                return Err(issue(`Every parameter of provider '{name}' needs an injection binding`, routine.node.token))
        if routine.roots.len() != 0:
            try checks.check_signature(routine)
    for _, routine in pass_.unit.routines:
        if routine.roots.len() != 0:
            try checks.check_injected(routine)
    try checks.check_references(nodes)
    try checks.check_loans()
    return Ok(Lowered(try pass_.rewrite(nodes), pass_.unit))
