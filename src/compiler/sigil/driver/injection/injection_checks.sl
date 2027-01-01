from injection_loans import Loans
from injection_sharing import Sharing
from injection_model import Routine, ModuleInjection, issue, type_text, contains_kind, check_edges, plan
from injection_nodes import unexported, inject_attribute, local_names
from parser_ast import Node, ParseIssue

# SEP-123: the checks of a module before it is rewritten.

export class Checks:
    unit: ModuleInjection
    units: map[string, ModuleInjection]
    managed_type: bool

    fn new(unit: ModuleInjection, units: map[string, ModuleInjection], managed_type: bool):
        self.unit = unit
        self.units = units
        self.managed_type = managed_type

    fn named(self, name: string) -> Option[Routine]:
        let own = self.unit.routines.get(name)
        if own is Routine:
            return own
        return self.unit.visible.get(name)

    pub fn check_signature(self, routine: Routine) -> Result[None, ParseIssue]:
        let at = routine.marker ?? routine.node.token
        let name = routine.name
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
    pub fn check_crossing(self, consumer: Routine, order: list[Routine]) -> Result[None, ParseIssue]:
        let members = [consumer, ...order]
        let resources = false
        for routine in members:
            resources := resources or routine.resource()
        if not resources:
            return Ok(None)
        for routine in members:
            for requirement in routine.node.children.get(4).children:
                if requirement.value != 'Blocking':
                    let text = `The effect '{requirement.value}' of '{routine.name}' cannot cross a resource scope`
                    let at = routine.owner == self.unit.name ? requirement.token : consumer.marker ?? consumer.node.token
                    return Err(issue(text, at, help='Handle the effect inside the function'))
        return Ok(None)

    fn check_reference(self, node: Node, hidden: set[string]) -> Result[None, ParseIssue]:
        if node.kind == 'TypeAnnotation' and node.value == 'Resource' and self.managed_type:
            return Err(issue('Resource[T] is only the return type of a function of a module', node.token))
        if node.kind in ['Identifier', 'CallExpression', 'ClassMemberAccess']:
            let written = node.value
            if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
                written := `{node.value}.{node.children.get(0).value}`
            let target = self.named(written)
            if target is Routine and target.resource() and not hidden.contains(node.value):
                return Err(issue(`'{node.value}' provides a resource; only @inject can acquire it`, node.token))
        for child in node.children:
            try self.check_reference(child, hidden)
        return Ok(None)

    pub fn check_references(self, nodes: list[Node]) -> Result[None, ParseIssue]:
        for node in nodes:
            if node.kind == 'ImportStatement' or node.kind == 'ExportDeclaration' and node.value == 'names':
                continue
            let subject = unexported(node)
            if inject_attribute(subject):
                subject := unexported(subject.children.get(1))
            let hidden: set[string] = {}
            local_names(node, hidden, false)
            if subject.kind == 'TestDeclaration':
                subject := subject.children.get(0)
            let routine = subject.kind == 'FunctionDeclaration' ? self.unit.routines.get(subject.value) : None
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

    # The consumer's error type, checked against what the graph can raise.
    fn consumer_error(self, consumer: Routine) -> Result[None, ParseIssue]:
        let order = try plan(consumer, {})
        let failing: Option[Routine] = None
        for routine in order:
            if failing is None and routine.error is Node:
                failing := routine
        if failing is not Routine:
            return Ok(None)
        let at = consumer.marker ?? consumer.node.token
        let raised = failing.error ?? consumer.node
        let returned = consumer.returned()
        if returned is not Node or returned.value != 'Result' or returned.children.len() != 2:
            let text = type_text(raised, failing.aliases)
            return Err(issue(`provider '{failing.name}' can fail with {text} during setup or release`, at,
                             help=`'{consumer.name}' must return a Result whose error type accepts {text}`, code='E0440'))
        for statement in consumer.statements():
            if statement.kind == 'ContractClause':
                return Err(issue('A function with a fallible injection cannot have contracts yet', statement.token))
        return Ok(None)

    pub fn check_injected(self, consumer: Routine) -> Result[None, ParseIssue]:
        try check_edges(consumer)
        if not consumer.resource() and not consumer.test:
            try self.consumer_error(consumer)
        let order = try plan(consumer, {})
        for provider in order:
            try self.check_signature(provider)
            if provider.waits() and not consumer.waits():
                let at = consumer.marker ?? consumer.node.token
                return Err(issue(`Synchronous '{consumer.name}' cannot inject the async provider '{provider.name}'`, at,
                                 help='Declare it async, or use a synchronous provider'))
        return self.check_crossing(consumer, order)

    pub fn check_loans(self) -> Result[None, ParseIssue]:
        let units: map[string, ModuleInjection] = {}
        for name, unit in self.units:
            units.set(name, unit)
        units.set(self.unit.name, self.unit)
        let loans = Loans(units, self.unit)
        let sharing = Sharing(units)
        for _, routine in self.unit.routines:
            if routine.resource():
                try sharing.check(routine)
            for parameter in routine.roots:
                let provider = routine.links.get(parameter)
                if provider is Routine and provider.resource():
                    let at = routine.marker ?? routine.node.token
                    # The hidden tests of a test with rows or cases have a mark after its name.
                    let scope = routine.name.replace('\u{1}case', '').replace('\u{1}rows', '')
                    loans.boundary := `Injected from '{provider.name}' at line {at.line} and released when '{scope}' ends. `
                    try loans.check(routine, parameter, routine.resource())
        return Ok(None)
