from injection_model import Routine, ModuleInjection, issue, normalized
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
        let related = self.contributors(routine, value.value)
        for statement in routine.statements():
            if self.mentions_any(statement, related) and self.shares(statement, unit):
                return Err(self.shared(routine.name, statement))
        return Ok(None)

    # The value and the local values that take part in making it.
    fn contributors(self, routine: Routine, value: string) -> set[string]:
        let declared: set[string] = {}
        for statement in routine.statements():
            if statement.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                declared.add(statement.value)
        let related: set[string] = {value}
        let found: int64 = 0
        loop found != related.len():
            found := related.len()
            for statement in routine.statements():
                if self.mentions_any(statement, related):
                    self.gather(statement, declared, related)
        return related

    fn gather(self, node: Node, declared: set[string], related: set[string]):
        if node.kind in ['Identifier', 'CallExpression', 'ClassMemberAccess'] and declared.contains(node.value):
            related.add(node.value)
        for child in node.children:
            self.gather(child, declared, related)

    fn mentions_any(self, node: Node, names: set[string]) -> bool:
        if names.contains(node.value) and node.kind not in ['StringLiteral', 'NamedArgument', 'TypeAnnotation']:
            return true
        for child in node.children:
            if self.mentions_any(child, names):
                return true
        return false

    fn shared(self, name: string, at: Node) -> ParseIssue:
        return issue(`Provider '{name}' cannot hand off a value that a module also holds`, at.token,
                     help='Create the value in the provider, or borrow it from a dependency', code='E0441')

    # Whether it reads a module value, itself or in a function that it calls.
    fn shares(self, node: Node, unit: ModuleInjection) -> bool:
        if node.kind in ['Identifier', 'ClassMemberAccess'] and unit.globals.contains(node.value):
            return not unit.locals.contains(node.value)
        if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
            if unit.globals.contains(`{node.value}.{node.children.get(0).value}`):
                return true
        if node.kind == 'CallExpression':
            let callee = unit.visible.get(node.value)
            if callee is Routine and self.routine_shares(callee):
                return true
        # A function passed as a value can be what makes the value.
        if node.kind == 'Identifier':
            let passed = unit.visible.get(node.value)
            if passed is Routine and self.gives(passed.returned()) and self.routine_shares(passed):
                return true
        if node.kind in ['ClassMemberAccess', 'ReceiverMember', 'SafeMemberExpression']:
            for member in node.children:
                if member.kind == 'CallExpression' and self.method_shares(member.value, unit):
                    return true
        for child in node.children:
            if self.shares(child, unit):
                return true
        return false

    fn gives(self, returned: Option[Node]) -> bool:
        return returned is Node and returned.value not in ['NONE', 'BOOL', 'STRING', 'INT32', 'INT64', 'FLOAT64']

    fn routine_shares(self, callee: Routine) -> bool:
        let owner = self.units.get(callee.owner)
        if owner is not ModuleInjection or not self.seen.add(callee.id()):
            return false
        let found = false
        for statement in callee.statements():
            found := found or self.shares(statement, owner)
        let _ = self.seen.remove(callee.id())
        return found

    # The type of the receiver is not known here, so any class can answer.
    fn method_shares(self, name: string, unit: ModuleInjection) -> bool:
        for kind, declared in unit.classes:
            let owner = self.units.get(unit.class_owners.get(kind) ?? unit.name)
            if owner is not ModuleInjection:
                continue
            for entry in declared.children:
                if entry.kind != 'ClassMethod' or entry.value != name or not self.seen.add(`{owner.name}.{kind}.{name}`):
                    continue
                let found = self.shares(normalized(entry.children.get(1)), owner)
                let _ = self.seen.remove(`{owner.name}.{kind}.{name}`)
                if found:
                    return true
        return false
