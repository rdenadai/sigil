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
        # A name of the module is hidden only by a parameter or an earlier
        # declaration of this body.
        let locals: set[string] = {}
        for parameter in routine.parameters():
            locals.add(parameter.value)
        for statement in routine.statements():
            if statement.kind == 'YieldStatement':
                break
            self.declare(statement, locals)
        if self.shares(value, unit, locals):
            return Err(self.shared(routine.name, value))
        if value.kind != 'Identifier':
            return Ok(None)
        let related = self.contributors(routine, value.value)
        let found = self.first_shared(routine, unit, related)
        if found is Node:
            return Err(self.shared(routine.name, found))
        return Ok(None)

    fn declare(self, statement: Node, locals: set[string]):
        if statement.kind in ['VariableDeclaration', 'ConstantDeclaration']:
            locals.add(statement.value)

    # The first statement of a body that reads a module value, among those
    # that mention `related` if it is not empty.
    fn first_shared(self, routine: Routine, unit: ModuleInjection, related: set[string]) -> Option[Node]:
        let locals: set[string] = {}
        for parameter in routine.parameters():
            locals.add(parameter.value)
        for statement in routine.statements():
            if (related.len() == 0 or self.mentions_any(statement, related)) and self.shares(statement, unit, locals):
                return statement
            self.declare(statement, locals)
        return None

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
    fn shares(self, node: Node, unit: ModuleInjection, locals: set[string]) -> bool:
        if node.kind in ['Identifier', 'ClassMemberAccess'] and unit.globals.contains(node.value):
            return not locals.contains(node.value)
        if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
            if unit.globals.contains(`{node.value}.{node.children.get(0).value}`):
                return true
        if node.kind == 'ClassMemberAccess' and node.children.len() != 0 and node.children.get(0).kind == 'CallExpression':
            let qualified = unit.visible.get(`{node.value}.{node.children.get(0).value}`)
            if qualified is Routine and self.routine_shares(qualified):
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
                if member.kind == 'CallExpression' and self.method_shares(member.value):
                    return true
        for child in node.children:
            if self.shares(child, unit, locals):
                return true
        return false

    fn gives(self, returned: Option[Node]) -> bool:
        return returned is Node and returned.value not in ['NONE', 'BOOL', 'STRING', 'INT32', 'INT64', 'FLOAT64']

    fn routine_shares(self, callee: Routine) -> bool:
        let owner = self.units.get(callee.owner)
        if owner is not ModuleInjection or not self.seen.add(callee.id()):
            return false
        let found = self.first_shared(callee, owner, {}) is Node
        let _ = self.seen.remove(callee.id())
        return found

    # The type of the receiver is not known here, so any class can answer. The
    # classes of the standard modules hold no value of a program.
    fn method_shares(self, name: string) -> bool:
        for unit_name, owner in self.units:
            if unit_name.starts_with('std.') or not self.seen.add(`{unit_name}..{name}`):
                continue
            let found = false
            for method in owner.methods.get(name) ?? []:
                found := found or self.first_shared(Routine(name, normalized(method)), owner, {}) is Node
            let _ = self.seen.remove(`{unit_name}..{name}`)
            if found:
                return true
        return false
