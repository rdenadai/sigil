# What verification reads of an analyzed program: types, constants, and the
# functions that it can follow. Port of src/verification/program.py.
from analyzer_comptime_eval import constant_site
from analyzer_records import RecordLayouts, RecordLayout, EnumLayout, RefinementLayout, contract_truth
from analyzer_scalars import integer_literal, integer_type, refinement_storage
from analyzer_symbols import Signature
from lexer_core import Token
from parser_ast import Node
from parser_decorators import attribute_wrapper
from source_text import decode_source_text
from source_unit import CompileUnit

# The cases of a type, each with the names and the types of its fields. A record or a tuple has one.
export class CaseShape:
    pub name: string
    pub names: list[string]
    pub kinds: list[string]

    fn new(name: string, names: list[string], kinds: list[string]):
        self.name = name
        self.names = names
        self.kinds = kinds

export class ModuleConstant:
    pub kind: string
    pub number: Option[int64] = None
    pub text: Option[string] = None

    fn new(kind: string):
        self.kind = kind

# A function of the program, in the unit that declares it.
export class Target:
    pub unit: int64
    pub routine: Signature

    fn new(unit: int64, routine: Signature):
        self.unit = unit
        self.routine = routine

export fn proof_site(kind: string, token: Token, value: string) -> string:
    return `{token.line}:{token.column}:{kind}:{value}`

export fn node_site(node: Node) -> string:
    return proof_site(node.kind, node.token, node.value)

fn unwrapped(node: Node) -> Node:
    let found = node
    loop (found.kind == 'ExportDeclaration' or attribute_wrapper(found.kind)) and found.children.len() != 0:
        found := found.children.get(found.children.len() - 1)
    return found

export class UnitFacts:
    pub unit: CompileUnit
    pub records: RecordLayouts = RecordLayouts()
    pub kinds: map[string, string] = {}
    pub comparisons: set[string] = {}
    pub lengths: set[string] = {}
    pub routines: map[string, Signature] = {}
    pub constants: map[string, ModuleConstant] = {}
    # The declarations of records and refinements, by their names in the source.
    pub declared: set[string] = {}

    fn new(unit: CompileUnit):
        self.unit = unit
        self.records := unit.analysis.records
        for routine in unit.analysis.signatures:
            if not routine.class_callable:
                self.routines.set(routine.name, routine)
        for annotation in unit.analysis.annotations:
            let site = proof_site(annotation.kind, annotation.token, annotation.value)
            self.kinds.set(site, annotation.inferred)
            if annotation.kind == 'CallExpression' and annotation.value == 'len' and annotation.reference_module == '':
                self.lengths.add(site)
            if annotation.reference_module == '@assert-comparison':
                self.comparisons.add(site)
        for item in unit.nodes:
            let node = unwrapped(item)
            if node.kind == 'RecordDeclaration' or node.kind == 'RefinementDeclaration':
                self.declared.add(node.value)
            if node.kind == 'ConstantDeclaration':
                self.constant(node)

    fn constant(self, node: Node) -> None:
        if node.children.len() == 0:
            return
        let value = node.children.get(node.children.len() - 1)
        let kind = self.kinds.get(node_site(value), '')
        let found = ModuleConstant(kind)
        if value.kind == 'StringLiteral':
            let text = match decode_source_text(value.value):
                Ok(decoded) => decoded
                Err(_) => ''
            found.text := text
        else if value.kind == 'IntegerLiteral':
            found.number := integer_literal(value.value)
        else:
            for binding in self.unit.analysis.bindings:
                if binding.name == node.value and binding.scope == '':
                    found.number := binding.integer_value
        self.constants.set(node.value, found)

const ENDING: list[string] = [
    'FunctionDeclaration', 'VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement', 'AssertStatement',
    'ConditionalStatement', 'ForStatement', 'LoopStatement', 'RangeExpression', 'BreakStatement', 'ContinueStatement',
    'IfStatement', 'ElseIfStatement', 'ElseStatement', 'IntegerLiteral', 'ByteLiteral', 'BooleanLiteral',
    'StringLiteral', 'StringTemplate', 'TemplateText', 'Identifier', 'UnaryExpression', 'BinaryExpression',
    'LogicalExpression', 'ChainedComparisonExpression', 'ComparisonOperands', 'ComparisonOperators', 'ComparisonOperator',
    'TernaryExpression', 'CastExpression', 'AssignmentExpression', 'CallExpression', 'ClassMemberAccess',
    'ReceiverMember', 'Parenthesized', 'Block', 'ForBindings', 'Condition', 'ContractClause', 'ContractMessage',
    'SourceEnd', 'SourceStart', 'PassStatement', 'NoneLiteral', 'RecordLiteral', 'NamedArgument',
    'CoalesceExpression', 'TypeTest', 'MatchExpression', 'MatchArm', 'MapEntry',
    'ShorthandPattern', 'WildcardPattern', 'IdentifierPattern', 'TypePattern', 'BindingPattern', 'OrPattern',
    'ResultPattern', 'RangePattern', 'StructPattern', 'BareStructPattern', 'RestPattern', 'TupleLiteral',
    'ListLiteral', 'ArrayLiteral', 'TuplePattern', 'SpreadExpression', 'DestructuringDeclaration',
    'DestructuringAssignment', 'TypeAnnotation',
]

export class Program:
    pub units: list[UnitFacts] = []
    modules: map[string, int64] = {}
    # For each unit, the names that its imports give to functions and modules of other units.
    imported: list[map[string, int64]] = []
    imported_names: list[map[string, string]] = []
    aliases: list[map[string, int64]] = []
    endless: map[string, bool] = {}
    recursive: map[string, bool] = {}

    fn new(units: list[CompileUnit]):
        for index in 0..units.len():
            let unit = units.get(index)
            self.units.append(UnitFacts(unit))
            self.modules.set(unit.analysis.module_name, index)
        for unit in units:
            let functions: map[string, int64] = {}
            let originals: map[string, string] = {}
            let modules: map[string, int64] = {}
            for node in unit.nodes:
                if node.kind != 'ImportStatement':
                    continue
                let target = self.modules.get(node.value, -1)
                if target < 0:
                    continue
                if node.children.len() == 0:
                    modules.set(node.value.split('.').pop() ?? node.value, target)
                for child in node.children:
                    if child.kind == 'ModuleAlias':
                        modules.set(child.value, target)
                    else if child.kind == 'ImportedName':
                        let local_name = child.children.len() == 0 ? child.value : child.children.get(0).value
                        functions.set(local_name, target)
                        originals.set(local_name, child.value)
            self.imported.append(functions)
            self.imported_names.append(originals)
            self.aliases.append(modules)

    pub fn find(self, unit: int64, name: string) -> Option[Target]:
        let own = self.units.get(unit).routines.get(name)
        if own is Signature and own.module_name == '':
            return Target(unit, own)
        let other = self.imported.get(unit).get(name, -1)
        if other >= 0:
            let routine = self.units.get(other).routines.get(self.imported_names.get(unit).get(name, name))
            if routine is Signature:
                return Target(other, routine)
            return None
        if own is Signature:
            return Target(unit, own)
        return None

    pub fn module_alias(self, unit: int64, name: string) -> Option[int64]:
        let found = self.aliases.get(unit).get(name, -1)
        return found < 0 ? None : found

    pub fn member_function(self, unit: int64, name: string) -> Option[Target]:
        let routine = self.units.get(unit).routines.get(name)
        if routine is Signature:
            return Target(unit, routine)
        return None

    # Whether a function is one of the program itself, not of a package or of `std`.
    pub fn verifies(self, unit: int64) -> bool:
        return not self.units.get(unit).unit.is_dependency

    pub fn source_of(self, target: Target) -> string:
        return `{target.unit} {target.routine.name}`

    # The unit that declares a record or a refinement, which has the annotations of its conditions.
    pub fn declaring(self, unit: int64, name: string) -> int64:
        if self.units.get(unit).declared.contains(name):
            return unit
        for index in 0..self.units.len():
            if self.units.get(index).declared.contains(name):
                return index
        return unit

    pub fn base(self, unit: int64, kind: string) -> string:
        return self.units.get(unit).records.base(kind)

    pub fn arguments(self, unit: int64, kind: string) -> list[string]:
        return self.units.get(unit).records.arguments(kind)

    pub fn shown(self, unit: int64, kind: string) -> string:
        return self.units.get(unit).records.shown(kind, source_types=true)

    pub fn record(self, unit: int64, kind: string) -> Option[RecordLayout]:
        let records = self.units.get(unit).records
        let base = records.base(kind)
        if records.class_layouts.contains(base) or records.protocols.contains(base):
            return None
        let found = records.get(kind)
        if found is None and base != kind:
            return records.get(base)  # An instance of a generic record has the fields of its declaration.
        return found

    pub fn enumeration(self, unit: int64, kind: string) -> Option[EnumLayout]:
        if kind.starts_with('.'):
            return None
        return self.units.get(unit).records.enum_type(kind)

    pub fn is_list(self, unit: int64, kind: string) -> bool:
        let base = self.base(unit, kind)
        return (base == 'list' or base == 'array') and kind != 'list' and kind != 'array'

    pub fn element_of(self, unit: int64, kind: string) -> string:
        return self.arguments(unit, kind).get(0)

    pub fn is_tuple(self, unit: int64, kind: string) -> bool:
        return self.base(unit, kind) == 'tuple' and not kind.ends_with(', ...]')

    # Whether a value has fields and only one case: a record, or a tuple with a fixed length.
    pub fn is_product(self, unit: int64, kind: string) -> bool:
        if self.is_tuple(unit, kind):
            return true
        if self.enumeration(unit, kind) is not None:
            return false
        return self.record(unit, kind) is not None

    pub fn is_option(self, unit: int64, kind: string) -> bool:
        return kind.starts_with('Option[') or self.base(unit, kind) == 'Option'

    pub fn is_result(self, unit: int64, kind: string) -> bool:
        return kind.starts_with('Result[') or self.base(unit, kind) == 'Result'

    pub fn is_sum(self, unit: int64, kind: string) -> bool:
        if self.is_option(unit, kind) or self.is_result(unit, kind):
            return true
        if self.enumeration(unit, kind) is not None:
            return true
        return self.is_product(unit, kind)

    fn field_shape(self, unit: int64, layout: RecordLayout, kind: string, name: string) -> CaseShape:
        let records = self.units.get(unit).records
        let arguments = records.arguments(kind)
        let bindings: map[string, string] = {}
        if arguments.len() == layout.generics.names.len():
            for index in 0..arguments.len():
                bindings.set(`${layout.generics.names.get(index)}`, arguments.get(index))
        let names: list[string] = []
        let kinds: list[string] = []
        for field in layout.fields:
            names.append(field.name)
            kinds.append(bindings.len() == 0 ? field.kind : records.substitute(field.kind, bindings))
        return CaseShape(name, names, kinds)

    pub fn cases(self, unit: int64, kind: string) -> list[CaseShape]:
        let records = self.units.get(unit).records
        if self.is_option(unit, kind):
            let inner = records.arguments(kind).get(0)
            return [CaseShape('None', [], []), CaseShape('', [''], [inner])]
        if self.is_result(unit, kind):
            let arguments = records.arguments(kind)
            return [CaseShape('Ok', [''], [arguments.get(0)]), CaseShape('Err', [''], [arguments.get(1)])]
        if self.is_tuple(unit, kind):
            let parts = records.arguments(kind)
            let names: list[string] = []
            for index in 0..parts.len():
                names.append(string(index))
            return [CaseShape('', names, parts)]
        let found: list[CaseShape] = []
        let enumeration = self.enumeration(unit, kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                # A variant whose declared result is another instance is never a value of this one.
                let result = enumeration.variant_results.get(variant, '')
                if result != '' and not self.could_be(unit, result, kind, enumeration.generics.names):
                    continue
                let layout = records.get(enumeration.records.get(variant, ''))
                let short = variant.split('.').pop() ?? variant
                if layout is RecordLayout:
                    let shape = self.field_shape(unit, layout, kind, short)
                    found.append(shape)
                else:
                    found.append(CaseShape(short, [], []))
            return found
        let layout = self.record(unit, kind)
        if layout is RecordLayout:
            found.append(self.field_shape(unit, layout, kind, ''))
        return found

    # Whether a type that a variant declares, with parameters in it, can be the type `actual`.
    fn could_be(self, unit: int64, template: string, actual: string, generics: list[string]) -> bool:
        if template == actual or generics.contains(template.replace('$', '')):
            return true
        let records = self.units.get(unit).records
        let wanted = records.arguments(template)
        let found = records.arguments(actual)
        if records.base(template) != records.base(actual) or wanted.len() != found.len() or wanted.len() == 0:
            return false
        for index in 0..wanted.len():
            if not self.could_be(unit, wanted.get(index), found.get(index), generics):
                return false
        return true

    # Whether a comparison or the text of such a value runs no code of the program.
    pub fn runs_no_method(self, unit: int64, kind: string, seen: set[string] = {}) -> bool:
        if kind == '':
            return false
        let wide = refinement_storage(kind)
        if wide in ['none', 'bool', 'string', 'char', 'int8', 'int32', 'int64', 'byte', 'float32', 'float64'] or seen.contains(wide):
            return true
        seen.add(wide)
        if self.is_sum(unit, wide):
            for shape in self.cases(unit, wide):
                for part in shape.kinds:
                    if not self.runs_no_method(unit, part, seen):
                        return false
            return true
        if self.is_list(unit, wide):
            return self.runs_no_method(unit, self.element_of(unit, wide), seen)
        let base = self.base(unit, wide)
        if base == 'map' or base == 'set':
            for part in self.arguments(unit, wide):
                if not self.runs_no_method(unit, part, seen):
                    return false
            return true
        return false

    # Whether no code can change a value of a type, nor anything that it leads to.
    pub fn never_changes(self, unit: int64, kind: string, seen: set[string] = {}) -> bool:
        let wide = refinement_storage(kind)
        if seen.contains(wide) or wide in ['none', 'bool', 'byte', 'char', 'string', 'int8', 'int32', 'int64', 'float32', 'float64']:
            return true
        if not self.is_sum(unit, wide):
            return false
        seen.add(wide)
        for shape in self.cases(unit, wide):
            for part in shape.kinds:
                if not self.never_changes(unit, part, seen):
                    return false
        let _ = seen.remove(wide)
        return true

    pub fn can_hold_list(self, unit: int64, kind: string) -> bool:
        let wide = refinement_storage(kind)
        if self.is_option(unit, wide):
            return self.can_hold_list(unit, self.arguments(unit, wide).get(0))
        if self.is_result(unit, wide):
            let parts = self.arguments(unit, wide)
            return self.can_hold_list(unit, parts.get(0)) or self.can_hold_list(unit, parts.get(1))
        return self.is_list(unit, wide)

    # The refinements of a type, the one of its base first.
    pub fn refinements(self, unit: int64, kind: string) -> list[RefinementLayout]:
        let chain: list[RefinementLayout] = []
        let current = kind
        loop current.starts_with('.refined.'):
            let layout = self.units.get(unit).records.refinements.get(current)
            if layout is not RefinementLayout:
                break
            chain.insert(0, layout)
            current := layout.parent
        return chain

    # The functions that a body calls by their names.
    fn callees(self, target: Target) -> list[Target]:
        let found: list[Target] = []
        for node in nodes_of(target.routine.body):
            if node.kind == 'CallExpression':
                let callee = self.find(target.unit, node.value)
                if callee is Target:
                    found.append(callee)
                    continue
            self.condition_callees(target.unit, node, found, {})
        return found

    # Whether the condition that a conversion or a literal runs may not end.
    pub fn condition_may_not_end(self, unit: int64, node: Node) -> bool:
        let found: list[Target] = []
        self.condition_callees(unit, node, found, {})
        for target in found:
            if self.may_not_end(target):
                return true
        return false

    # A conversion to a refined type, or a literal of a record with an `invariant`, runs the functions of the condition.
    fn condition_callees(self, unit: int64, node: Node, found: list[Target], seen: set[string]) -> None:
        if node.kind != 'CallExpression' and node.kind != 'RecordLiteral':
            return
        let kind = self.units.get(unit).kinds.get(node_site(node), '')
        if kind == '' or seen.contains(kind) or (node.kind == 'CallExpression') != kind.starts_with('.refined.'):
            return
        seen.add(kind)
        self.type_callees(unit, kind, found, seen)

    # The functions that the conditions of a type call.
    fn type_callees(self, unit: int64, kind: string, found: list[Target], seen: set[string]) -> None:
        let conditions: list[Node] = []
        let name = ''
        if kind.starts_with('.refined.'):
            for layout in self.refinements(unit, kind):
                conditions.append(layout.node.children.get(1))
                name := layout.node.value
        else:
            let layout = self.record(unit, kind)
            if layout is RecordLayout:
                for clause in layout.invariants:
                    conditions.append(clause)
                name := layout.source_name
        if conditions.len() == 0:
            return
        let owner = self.declaring(unit, name)
        for part in nodes_of(conditions):
            if part.kind == 'CallExpression':
                let callee = self.find(owner, part.value)
                if callee is Target:
                    found.append(callee)
                    continue
            self.condition_callees(owner, part, found, seen)

    # Whether the conditions of a type lead back to themselves, so that only their result is known.
    pub fn type_recurs(self, unit: int64, kind: string) -> bool:
        let pending: list[Target] = []
        self.type_callees(unit, kind, pending, {kind})
        let seen: set[string] = {}
        let index: int64 = 0
        loop index < pending.len():
            let current = pending.get(index)
            index += 1
            if not seen.add(self.source_of(current)):
                continue
            for node in nodes_of(current.routine.body):
                if (node.kind == 'CallExpression' or node.kind == 'RecordLiteral') and self.units.get(current.unit).kinds.get(node_site(node), '') == kind:
                    return true
            for callee in self.callees(current):
                pending.append(callee)
        return false

    pub fn reaches(self, start: Target, wanted: string) -> bool:
        let pending: list[Target] = [start]
        let seen: set[string] = {self.source_of(start)}
        let index: int64 = 0
        loop index < pending.len():
            let current = pending.get(index)
            index += 1
            for callee in self.callees(current):
                let source = self.source_of(callee)
                if source == wanted:
                    return true
                if not seen.contains(source):
                    seen.add(source)
                    pending.append(callee)
        return false

    pub fn calls_itself(self, target: Target) -> bool:
        # Each call that is followed asks this, and the answer walks the whole call graph below the function.
        let source = self.source_of(target)
        let known = self.recursive.get(source)
        if known is bool:
            return known
        let result = self.reaches(target, source)
        self.recursive.set(source, result)
        return result

    pub fn has_measure(self, routine: Signature) -> bool:
        for node in routine.body:
            if node.kind == 'ContractClause' and node.value == 'decreases':
                return true
        return false

    # Whether a function calls itself in some way, or has anything that is not known to end.
    pub fn may_not_end(self, target: Target) -> bool:
        return self.reaches_loop(target, [])

    fn reaches_loop(self, target: Target, open: list[Target]) -> bool:
        let source = self.source_of(target)
        let known = self.endless.get(source)
        if known is bool:
            return known
        for index in 0..open.len():
            if self.source_of(open.get(index)) == source:
                # A recursion ends when each call of it passes a value on that gets smaller.
                for place in index..open.len():
                    if not self.has_measure(open.get(place).routine):
                        return true
                return false
        let result = self.may_stay(target)
        if not result:
            let longer: list[Target] = [...open, target]
            for callee in self.callees(target):
                if (callee.routine.proof_only and not target.routine.proof_only and
                        not self.reaches(callee, source)):
                    continue
                if self.reaches_loop(callee, longer):
                    result := true
                    break
        # A function outside every cycle cannot lead back to an open one, so its answer holds on every path.
        # Without this a long chain of calls is walked again from each of its functions.
        if result or open.len() == 0 or not self.calls_itself(target):
            self.endless.set(source, result)
        return result

    fn may_stay(self, target: Target) -> bool:
        let unit = target.unit
        let facts = self.units.get(unit)
        # A call in a clause passes no measure on, so a clause that leads back to its function may not end.
        let source = self.source_of(target)
        for clause in target.routine.body:
            if clause.kind != 'ContractClause':
                continue
            for node in nodes_of([clause]):
                if node.kind == 'CallExpression':
                    let callee = self.find(unit, node.value)
                    if callee is Target and (self.source_of(callee) == source or self.reaches(callee, source)):
                        return true
        let body: list[Node] = []
        for part in target.routine.body:
            if part.kind != 'ContractClause' or not always_true(part):
                body.append(part)
        for node in nodes_of(body):
            if node.kind not in ENDING:
                return true
            if node.kind == 'LoopStatement' and not loop_has_measure(node):
                return true
            if node.kind == 'ForStatement' and self.may_grow(target, node):
                return true
            if node.kind == 'CallExpression':
                continue
            if node.kind in ['LogicalExpression', 'ChainedComparisonExpression', 'StringTemplate']:
                for child in node.children:
                    if child.kind in ['NoneLiteral', 'RangeExpression', 'ComparisonOperands', 'ComparisonOperators', 'ComparisonOperator']:
                        continue
                    let kind = facts.kinds.get(node_site(child), '')
                    if kind != '' and not self.runs_no_method(unit, kind):
                        return true
        # A method call ends when it is one of a list, or `clone`, that runs no code of the program.
        for node in nodes_of(target.routine.body):
            if node.kind == 'ClassMemberAccess' or node.kind == 'ReceiverMember':
                for child in node.children:
                    if child.kind == 'CallExpression' and child.value not in ['get', 'set', 'contains', 'append', 'len', 'clone']:
                        if self.find(unit, child.value) is None:
                            return true
        return false

    # Whether a loop over a list can make that list longer, so that it does not end.
    fn may_grow(self, target: Target, node: Node) -> bool:
        let source = node.children.get(1)
        if source.kind == 'RangeExpression':
            return false
        if target.routine.pure and source.kind == 'Identifier' and target.routine.parameter_index(source.value) >= 0:
            return false
        for item in nodes_of([node]):
            if item.kind == 'CallExpression':
                if item.value == 'append':
                    return true
                let callee = self.find(target.unit, item.value)
                if callee is Target and not callee.routine.pure:
                    return true
        return false


# A clause that folds to true is no check of the program, so the reference drops it.
export fn always_true(clause: Node) -> bool:
    return contract_truth(clause.children.get(0), {}, {}) ?? false

export fn loop_has_measure(node: Node) -> bool:
    for block in node.children:
        if block.kind == 'Block':
            for part in block.children:
                if part.kind == 'ContractClause' and part.value == 'decreases':
                    return true
    return false

# Every node of a body, in the order of the source.
export fn nodes_of(roots: list[Node]) -> list[Node]:
    let found: list[Node] = []
    let pending: list[Node] = []
    let index = roots.len()
    loop index > 0:
        index -= 1
        pending.append(roots.get(index))
    loop pending.len() != 0:
        let node = pending.get(pending.len() - 1)
        let _ = pending.pop()
        found.append(node)
        let place = node.children.len()
        loop place > 0:
            place -= 1
            pending.append(node.children.get(place))
    return found
