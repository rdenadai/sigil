from injection_model import Routine, ModuleInjection, issue
from parser_ast import Node, ParseIssue

# SEP-123: a managed value belongs to its provider, or to a dependency that
# outlives it. A value that a module also holds would still be reachable
# after the release, so a provider cannot hand one off.

fn yielded(routine: Routine) -> Option[Node]:
    for statement in routine.statements():
        if statement.kind == 'YieldStatement':
            return statement.children.get(0)
    return None

export class Sharing:
    units: map[string, ModuleInjection]
    seen: set[string] = {}

    fn new(units: map[string, ModuleInjection]):
        self.units = units

    pub fn check(self, routine: Routine) -> Result[None, ParseIssue]:
        let value = yielded(routine)
        let unit = self.units.get(routine.owner)
        if value is not Node or unit is not ModuleInjection or routine.provided_scalar():
            return Ok(None)
        if self.shares(value, unit):
            return Err(self.shared(routine.name, value))
        if value.kind != 'Identifier':
            return Ok(None)
        for statement in routine.statements():
            if self.mentions(statement, value.value) and self.shares(statement, unit):
                return Err(self.shared(routine.name, statement))
        return Ok(None)

    fn shared(self, name: string, at: Node) -> ParseIssue:
        return issue(`Provider '{name}' cannot hand off a value that a module also holds`, at.token,
                     help='Create the value in the provider, or borrow it from a dependency', code='E0441')

    fn mentions(self, node: Node, name: string) -> bool:
        if node.value == name and node.kind not in ['StringLiteral', 'NamedArgument', 'TypeAnnotation']:
            return true
        for child in node.children:
            if self.mentions(child, name):
                return true
        return false

    # Whether it reads a module value, itself or in a function that it calls.
    fn shares(self, node: Node, unit: ModuleInjection) -> bool:
        if node.kind in ['Identifier', 'ClassMemberAccess'] and unit.globals.contains(node.value):
            return not unit.locals.contains(node.value)
        if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
            if unit.globals.contains(`{node.value}.{node.children.get(0).value}`):
                return true
        if node.kind == 'CallExpression':
            let callee = unit.visible.get(node.value)
            if callee is Routine and self.seen.add(callee.id()):
                let owner = self.units.get(callee.owner)
                if owner is ModuleInjection:
                    for statement in callee.statements():
                        if self.shares(statement, owner):
                            let _ = self.seen.remove(callee.id())
                            return true
                let _ = self.seen.remove(callee.id())
        for child in node.children:
            if self.shares(child, unit):
                return true
        return false
